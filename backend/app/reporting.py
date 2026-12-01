"""Mass-report engine: target parsing, proxy binding, warm-up and safety logic.

The report tab is deliberately separate from the bulk-stream helpers because it
needs a long-running, pausable queue (not one HTTP request), strict 1-to-1 proxy
binding and a 24-hour cooldown per account after a Telegram flood error.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import ssl
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

from sqlalchemy import select, update
from telethon import TelegramClient
from telethon.errors import (
    FloodPremiumWaitError,
    FloodWaitError,
    PeerFloodError,
    UserDeactivatedBanError,
    UserDeactivatedError,
)
from telethon.tl.functions.account import ReportPeerRequest
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.functions.contacts import ResolveUsernameRequest
from telethon.tl.functions.messages import ReportRequest
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import (
    Channel,
    Chat,
    InputReportReasonFake,
    InputReportReasonIllegalDrugs,
    InputReportReasonOther,
    InputReportReasonSpam,
    PeerChannel,
    PeerChat,
    PeerUser,
    ReportResultChooseOption,
    User,
)

from .config import settings
from .db import AsyncSessionLocal
from .models import Account, AppSetting, ReportCampaign, ReportCooldown, ReportLog
from .tg_manager import manager
from .utils import friendly_error

log = logging.getLogger("reports")

# Telegram's official report reasons. Scam and Fake share InputReportReasonFake
# (this is exactly what the official apps send for both options).
REASON_MAP = {
    "spam": ("Spam", InputReportReasonSpam),
    "fake": ("Fake Account / Impersonation", InputReportReasonFake),
    "scam": ("Scam / Fraud", InputReportReasonFake),
    "illegal": ("Illegal Content", InputReportReasonIllegalDrugs),
    "other": ("Other", InputReportReasonOther),
}

MAX_REPORT_MESSAGE = 255
MAX_LOGS_IN_MEMORY = 1000
MAX_RUNS_IN_MEMORY = 40
REPORT_COOLDOWN_HOURS = 24
BREAKER_THRESHOLD = 3

_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,31}$")
_INVITE_RE = re.compile(r"^\+?[A-Za-z0-9_-]{8,}$")


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


# ---------------------------------------------------------------------------
# Target parsing
# ---------------------------------------------------------------------------

@dataclass
class TargetSpec:
    raw: str
    key: str
    kind: str                       # peer | message | invite | user | channel
    label: str = ""
    username: str = ""
    invite: str = ""
    channel_id: int = 0
    user_id: int = 0
    msg_ids: list[int] = field(default_factory=list)


def _target_from_path(path: str, raw: str) -> TargetSpec:
    parts = [p for p in (path or "").split("/") if p]
    if not parts:
        raise ValueError("Target link is empty")

    # t.me/s/channel/123 (public preview links)
    if parts[0] == "s" and len(parts) > 1:
        parts = parts[1:]

    # Private supergroup/channel links: t.me/c/123456789/42
    if parts[0] == "c" and len(parts) >= 3 and parts[1].isdigit():
        channel_id = int(f"-100{parts[1]}")
        msg_ids = [int(parts[2])] if parts[2].isdigit() else []
        key = f"msg:channel:{channel_id}:{','.join(map(str, msg_ids))}" if msg_ids else f"peer:channel:{channel_id}"
        return TargetSpec(
            raw=raw, key=key, kind="message" if msg_ids else "channel",
            label=raw, channel_id=channel_id, msg_ids=msg_ids,
        )

    # Invite links: t.me/+hash, t.me/joinchat/hash
    if parts[0].startswith("+") or (parts[0] == "joinchat" and len(parts) > 1):
        token = parts[1] if parts[0] == "joinchat" else parts[0]
        invite = f"https://t.me/+{token.lstrip('+')}"
        return TargetSpec(
            raw=raw, key=f"invite:{token.lstrip('+')}", kind="invite",
            label=raw, invite=invite,
        )

    username = parts[0].lstrip("@")
    if not _USERNAME_RE.match(username):
        raise ValueError("Target must be @username, a t.me link, or t.me/channel/123")
    msg_ids = [int(x) for x in parts[1:] if x.isdigit()][:3]
    if msg_ids:
        key = f"msg:{username.lower()}:{','.join(map(str, msg_ids))}"
        kind = "message"
    else:
        key = f"peer:{username.lower()}"
        kind = "peer"
    return TargetSpec(
        raw=raw, key=key, kind=kind, label=f"@{username}",
        username=username, msg_ids=msg_ids,
    )


def parse_target(raw: str) -> TargetSpec:
    """Accept @username, t.me links, post links, tg:// links and numeric ids."""
    value = (raw or "").strip()
    if not value:
        raise ValueError("Target is required")

    if value.startswith("tg://"):
        parsed = urlparse(value)
        qs = parse_qs(parsed.query or "")
        if parsed.netloc == "resolve" and qs.get("domain"):
            return _target_from_path(f"/{qs['domain'][0]}", value)
        if parsed.netloc == "user" and qs.get("id") and qs["id"][0].isdigit():
            uid = int(qs["id"][0])
            return TargetSpec(raw=value, key=f"user:{uid}", kind="user",
                              label=f"user {uid}", user_id=uid)
        raise ValueError("Unsupported tg:// link")

    if re.match(r"^(https?://)?(www\.)?(t\.me|telegram\.me|telegram\.dog)/", value, re.I):
        if not re.match(r"^https?://", value, re.I):
            value = "https://" + value
        parsed = urlparse(value)
        return _target_from_path(parsed.path, raw.strip())

    if value.startswith("@"):
        username = value[1:].strip()
        if not _USERNAME_RE.match(username):
            raise ValueError("Invalid @username")
        return TargetSpec(raw=raw.strip(), key=f"peer:{username.lower()}",
                          kind="peer", label=f"@{username}", username=username)

    if _USERNAME_RE.match(value):
        return TargetSpec(raw=raw.strip(), key=f"peer:{value.lower()}",
                          kind="peer", label=f"@{value}", username=value)

    if re.match(r"^-\d{5,}$", value):
        cid = int(value)
        return TargetSpec(raw=value, key=f"peer:channel:{cid}", kind="channel",
                          label=value, channel_id=cid)
    if value.isdigit():
        uid = int(value)
        return TargetSpec(raw=value, key=f"user:{uid}", kind="user",
                          label=f"user {uid}", user_id=uid)

    # A bare invite hash is a common paste from Telegram's "copy link" menu.
    if _INVITE_RE.match(value.lstrip("@")):
        token = value.lstrip("+")
        return TargetSpec(raw=value, key=f"invite:{token}", kind="invite",
                          label=value, invite=f"https://t.me/+{token}")

    raise ValueError("Target must be @username, a t.me link, or t.me/channel/123")


# ---------------------------------------------------------------------------
# Spintax / variation picker
# ---------------------------------------------------------------------------

_SPIN_RE = re.compile(r"\{([^{}]*)\}")


def expand_spintax(text: str, rng: random.Random) -> str:
    """Expand {a|b|c} groups, innermost first, until none are left."""
    for _ in range(64):
        match = _SPIN_RE.search(text)
        if not match:
            break
        options = [part.strip() for part in match.group(1).split("|")] or [""]
        text = text[:match.start()] + rng.choice(options) + text[match.end():]
    return text


def _message_lines(text: str) -> list[str]:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines or [""]


def compose_report_message(text: str, note: str, used: set[str],
                           rng: random.Random) -> str:
    """Pick a unique variation for one account.

    Multiple lines and {spintax} both work. If the variation pool is smaller
    than the batch, a short neutral suffix is added so two accounts never send
    byte-identical text.
    """
    lines = _message_lines(text)
    note = (note or "").strip()

    def build(base: str) -> str:
        body = base.strip()
        if note:
            body = f"{body}\n\nNote: {note}"
        return body[:MAX_REPORT_MESSAGE]

    for _ in range(80):
        candidate = build(expand_spintax(rng.choice(lines), rng))
        if candidate not in used:
            used.add(candidate)
            return candidate

    suffixes = [
        "", " Please review.", " Kindly check.", " Thanks.",
        " Please take action.", " Reported for review.",
    ]
    for suffix in suffixes:
        for _ in range(30):
            candidate = build(expand_spintax(rng.choice(lines), rng) + suffix)
            if candidate not in used:
                used.add(candidate)
                return candidate

    for n in range(1, 10000):
        candidate = build(f"{expand_spintax(rng.choice(lines), rng)} ({n})")
        if candidate not in used:
            used.add(candidate)
            return candidate
    return build(expand_spintax(rng.choice(lines), rng))


# ---------------------------------------------------------------------------
# Proxies (DataImpulse / SOCKS5 / HTTP)
# ---------------------------------------------------------------------------

@dataclass
class ProxySpec:
    raw: str
    scheme: str
    host: str
    port: int
    username: str = ""
    password: str = ""

    @property
    def display(self) -> str:
        auth = ""
        if self.username:
            auth = f"{self.username}:***@" if self.password else f"{self.username}@"
        return f"{self.scheme}://{auth}{self.host}:{self.port}"

    @property
    def canonical(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}|{self.username}|{self.password}"

    def telethon(self) -> dict:
        return {
            "proxy_type": self.scheme,
            "addr": self.host,
            "port": self.port,
            "username": self.username or None,
            "password": self.password or None,
            "rdns": True,
        }


def parse_proxy(line: str) -> ProxySpec:
    raw = (line or "").strip()
    if not raw:
        raise ValueError("Empty proxy line")
    if "://" not in raw:
        # DataImpulse sometimes gives host:port:user:pass
        if re.match(r"^[^:@/\s]+:\d+:[^:@/\s]+:[^:@/\s]+$", raw):
            host, port, user, password = raw.split(":", 3)
            raw = f"socks5://{user}:{password}@{host}:{port}"
        elif re.match(r"^[^:@/\s]+:[^@/\s]+@[^:@/\s]+:\d+$", raw):
            raw = "socks5://" + raw
        else:
            raw = "socks5://" + raw
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "socks5").lower()
    if scheme == "socks5h":
        scheme = "socks5"
    if scheme == "https":
        scheme = "http"
    if scheme not in {"socks5", "socks4", "http"}:
        raise ValueError(f"Unsupported proxy scheme: {parsed.scheme}")
    if not parsed.hostname:
        raise ValueError("Proxy host is missing")
    try:
        port = int(parsed.port or 0)
    except ValueError:
        raise ValueError("Invalid proxy port")
    if not (1 <= port <= 65535):
        raise ValueError("Invalid proxy port")
    return ProxySpec(
        raw=line.strip(), scheme=scheme, host=parsed.hostname, port=port,
        username=unquote(parsed.username or ""),
        password=unquote(parsed.password or ""),
    )


def render_proxy_template(template: str, account_id: int, phone: str = "") -> str:
    def repl(match: re.Match) -> str:
        token = match.group(1).lower()
        if token in ("id", "session"):
            return f"rpt{account_id}"
        if token == "account":
            return str(account_id)
        if token == "phone":
            return re.sub(r"\D", "", phone or "") or f"rpt{account_id}"
        if token == "rand":
            return uuid.uuid4().hex[:8]
        return match.group(0)

    return re.sub(r"\{(\w+)\}", repl, template or "")


def build_proxy_assignments(accounts: list[Account], lines: list[str],
                            template: str) -> list[tuple[Account, ProxySpec]]:
    """Strict 1-to-1 proxy per account. Never returns the same proxy twice."""
    template = (template or "").strip()
    if template:
        if not re.search(r"\{(?:id|session|rand)\}", template, re.I):
            raise ValueError(
                "Sticky session template needs {id} or {session} so every "
                "account gets its own IP."
            )
        return [
            (acc, parse_proxy(render_proxy_template(template, acc.id, acc.phone)))
            for acc in accounts
        ]

    parsed: list[ProxySpec] = []
    seen: set[str] = set()
    for line in lines or []:
        if not (line or "").strip():
            continue
        spec = parse_proxy(line)
        if spec.canonical in seen:
            continue
        seen.add(spec.canonical)
        parsed.append(spec)
    if len(parsed) < len(accounts):
        raise ValueError(
            f"Need {len(accounts)} unique proxy line(s) for this batch; "
            f"only {len(parsed)} found. Add more proxies or use a {{id}} template."
        )
    return list(zip(accounts, parsed))


def _dechunk(body: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(body):
        end = body.find("\r\n", index)
        if end < 0:
            break
        try:
            size = int(body[index:end].split(";", 1)[0], 16)
        except ValueError:
            break
        if size == 0:
            break
        start = end + 2
        out.append(body[start:start + size])
        index = start + size + 2
    return "".join(out)


async def proxy_exit_ip(spec: ProxySpec, timeout: float = 15.0) -> str:
    """Open HTTPS through the proxy and return the real exit IP."""
    try:
        from python_socks import ProxyType
        from python_socks.async_.asyncio import Proxy
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise RuntimeError(
            "python-socks is not installed. Run: pip install 'python-socks[asyncio]'"
        ) from exc

    ptype = {
        "socks5": ProxyType.SOCKS5,
        "socks4": ProxyType.SOCKS4,
        "http": ProxyType.HTTP,
    }[spec.scheme]
    proxy = Proxy.create(
        ptype, spec.host, spec.port,
        username=spec.username or None, password=spec.password or None, rdns=True,
    )
    sock = await proxy.connect(dest_host="api.ipify.org", dest_port=443, timeout=timeout)
    context = ssl.create_default_context()
    reader, writer = await asyncio.open_connection(
        sock=sock, ssl=context, server_hostname="api.ipify.org"
    )
    try:
        writer.write(
            b"GET /?format=json HTTP/1.1\r\n"
            b"Host: api.ipify.org\r\n"
            b"Accept: application/json\r\n"
            b"User-Agent: MultiTGManager/1.0\r\n"
            b"Connection: close\r\n\r\n"
        )
        await writer.drain()
        data = await asyncio.wait_for(reader.read(), timeout=timeout)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass

    text = data.decode("utf-8", "replace")
    head, _, body = text.partition("\r\n\r\n")
    if "transfer-encoding: chunked" in head.lower():
        body = _dechunk(body)
    match = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", body)
    if match:
        return match.group(0)
    try:
        return str(json.loads(body.strip())["ip"])
    except Exception:
        pass
    raise RuntimeError("Proxy responded but did not return an IP")


async def test_proxies(lines: list[str], template: str = "",
                       limit: int = 50, concurrency: int = 5) -> list[dict]:
    entries: list[tuple[int, ProxySpec | None, str, str]] = []
    template = (template or "").strip()
    if template:
        try:
            spec = parse_proxy(render_proxy_template(template, 0))
            entries.append((0, spec, spec.display, ""))
        except Exception as exc:
            entries.append((0, None, template, str(exc)))
    else:
        for index, line in enumerate((lines or [])[:limit]):
            try:
                spec = parse_proxy(line)
                entries.append((index, spec, spec.display, ""))
            except Exception as exc:
                entries.append((index, None, (line or "").strip(), str(exc)))

    results: list[dict] = [None] * len(entries)  # type: ignore[list-item]
    sem = asyncio.Semaphore(max(1, concurrency))

    async def check(index: int, spec: Optional[ProxySpec], display: str, error: str):
        if spec is None:
            results[index] = {"line": display, "ok": False, "ip": "", "ms": 0, "error": error}
            return
        async with sem:
            started = time.perf_counter()
            try:
                ip = await proxy_exit_ip(spec, timeout=15.0)
                results[index] = {
                    "line": display, "ok": True, "ip": ip,
                    "ms": round((time.perf_counter() - started) * 1000),
                    "error": "",
                }
            except Exception as exc:
                results[index] = {
                    "line": display, "ok": False, "ip": "",
                    "ms": round((time.perf_counter() - started) * 1000),
                    "error": str(exc)[:200],
                }

    await asyncio.gather(*(check(i, spec, display, err)
                           for i, (_idx, spec, display, err) in enumerate(entries)))
    return results


# ---------------------------------------------------------------------------
# DataImpulse gateway (stored once, unique sticky session per account)
# ---------------------------------------------------------------------------

PROVIDER_DEFAULTS = {
    "host": "gw.dataimpulse.com",
    "port": 823,
    "protocol": "http",
    "country": "",
}
PROVIDER_KEYS = {
    "host": "dataimpulse_host",
    "port": "dataimpulse_port",
    "protocol": "dataimpulse_protocol",
    "login": "dataimpulse_login",
    "password": "dataimpulse_password",
    "country": "dataimpulse_country",
}


async def get_provider_config(include_password: bool = False) -> dict:
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(AppSetting).where(AppSetting.key.in_(PROVIDER_KEYS.values()))
        )
        values = {row.key: row.value for row in res.scalars().all()}
    protocol = (values.get(PROVIDER_KEYS["protocol"]) or "http").lower()
    default_port = 824 if protocol == "socks5" else 823
    config = {
        "host": values.get(PROVIDER_KEYS["host"]) or PROVIDER_DEFAULTS["host"],
        "port": int(values.get(PROVIDER_KEYS["port"]) or default_port),
        "protocol": protocol if protocol in ("http", "socks5") else "http",
        "login": values.get(PROVIDER_KEYS["login"]) or "",
        "country": (values.get(PROVIDER_KEYS["country"]) or "").lower(),
        "has_password": bool(values.get(PROVIDER_KEYS["password"])),
    }
    if include_password:
        config["password"] = values.get(PROVIDER_KEYS["password"]) or ""
    return config


async def save_provider_config(payload) -> dict:
    protocol = (payload.protocol or "http").strip().lower()
    if protocol not in ("http", "socks5"):
        raise ValueError("Protocol must be http or socks5")
    host = (payload.host or PROVIDER_DEFAULTS["host"]).strip()
    if not host:
        raise ValueError("Gateway host is required")
    try:
        port = int(payload.port or (824 if protocol == "socks5" else 823))
    except (TypeError, ValueError):
        raise ValueError("Invalid gateway port")
    if not (1 <= port <= 65535):
        raise ValueError("Invalid gateway port")
    login = (payload.login or "").strip()
    country = (payload.country or "").strip().lower()

    if login and not payload.password and not payload.clear_password:
        current = await get_provider_config()
        if not current.get("has_password"):
            raise ValueError("Password is required for a new DataImpulse login")

    async def upsert(key: str, value: str):
        row = await db.get(AppSetting, key)
        if row is None:
            db.add(AppSetting(key=key, value=value))
        else:
            row.value = value

    async with AsyncSessionLocal() as db:
        await upsert(PROVIDER_KEYS["host"], host)
        await upsert(PROVIDER_KEYS["port"], str(port))
        await upsert(PROVIDER_KEYS["protocol"], protocol)
        await upsert(PROVIDER_KEYS["login"], login)
        await upsert(PROVIDER_KEYS["country"], country)
        if payload.clear_password:
            await upsert(PROVIDER_KEYS["password"], "")
        elif payload.password:
            await upsert(PROVIDER_KEYS["password"], payload.password)
        await db.commit()
    return await get_provider_config()


def _provider_spec(config: dict, session_id: str) -> ProxySpec:
    if not config.get("login") or not config.get("password"):
        raise ValueError(
            "DataImpulse gateway is not configured. Save the provider login and "
            "password in the Report tab first."
        )
    scheme = "socks5" if config.get("protocol") == "socks5" else "http"
    port = int(config.get("port") or (824 if scheme == "socks5" else 823))
    country = (config.get("country") or "").strip().lower()
    prefix = f"__cr.{country};" if country else "__"
    username = f"{config['login']}{prefix}sessid.{session_id}"
    password = quote(config["password"], safe="")
    line = f"{scheme}://{username}:{password}@{config['host']}:{port}"
    return parse_proxy(line)


async def build_provider_assignments(
    accounts: list[Account],
) -> list[tuple[Account, ProxySpec]]:
    config = await get_provider_config(include_password=True)
    if not config.get("login") or not config.get("password"):
        raise ValueError(
            "DataImpulse gateway is not configured. Add the login/password in "
            "the Report tab, or switch to manual proxies."
        )
    return [
        (account, _provider_spec(config, f"rpt{account.id}"))
        for account in accounts
    ]


async def test_provider() -> dict:
    config = await get_provider_config(include_password=True)
    spec = _provider_spec(config, "rptcheck")
    started = time.perf_counter()
    ip = await proxy_exit_ip(spec, timeout=20.0)
    return {
        "ok": True,
        "ip": ip,
        "ms": round((time.perf_counter() - started) * 1000),
        "line": spec.display,
        "error": "",
    }


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

async def cooldown_for(account_id: int) -> Optional[ReportCooldown]:
    async with AsyncSessionLocal() as db:
        row = await db.get(ReportCooldown, account_id)
        if row and row.until and row.until > datetime.utcnow():
            return row
    return None


async def set_cooldown(account_id: int, until: datetime, reason: str,
                       target: str) -> None:
    async with AsyncSessionLocal() as db:
        row = await db.get(ReportCooldown, account_id)
        if row is None:
            row = ReportCooldown(account_id=account_id, created_at=datetime.utcnow())
            db.add(row)
        row.until = until
        row.reason = reason
        row.target = target
        row.updated_at = datetime.utcnow()
        await db.commit()


async def already_reported(account_id: int, target_key: str) -> bool:
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(ReportLog.id)
            .join(ReportCampaign, ReportLog.campaign_id == ReportCampaign.id)
            .where(
                ReportLog.account_id == account_id,
                ReportLog.status == "ok",
                ReportCampaign.target_key == target_key,
                ReportCampaign.dry_run == False,  # noqa: E712 — dry runs never count
            )
            .limit(1)
        )
        return res.scalar_one_or_none() is not None


async def select_accounts(db, body) -> list[Account]:
    res = await db.execute(select(Account))
    accounts = list(res.scalars().all())
    by_id = {acc.id: acc for acc in accounts}

    if body.account_ids:
        wanted = list(dict.fromkeys(body.account_ids))
        selected = [by_id[aid] for aid in wanted if aid in by_id]
    else:
        filters = body.filters
        needle = (filters.search or "").strip().lower()
        cutoff = (
            datetime.utcnow() - timedelta(days=filters.min_age_days)
            if filters.min_age_days and filters.min_age_days > 0 else None
        )
        selected = []
        for acc in accounts:
            if acc.status != "connected":
                continue
            if filters.twofa == "on" and not acc.has_2fa:
                continue
            if filters.twofa == "off" and acc.has_2fa:
                continue
            if cutoff is not None:
                since = acc.tg_since or acc.created_at
                if not since or since > cutoff:
                    continue
            if needle and needle not in (
                f"{acc.first_name or ''} {acc.last_name or ''} "
                f"{acc.username or ''} {acc.phone or ''}"
            ).lower():
                continue
            selected.append(acc)
        if filters.count and filters.count > 0:
            selected = selected[:filters.count]

    selected.sort(key=lambda acc: acc.tg_since or acc.created_at or datetime.max)
    return selected


# ---------------------------------------------------------------------------
# Telethon helpers
# ---------------------------------------------------------------------------

def _fingerprint(client: Optional[TelegramClient]) -> dict:
    """Copy the live client's device parameters.

    Telethon 1.44 no longer stores these in the session file, so the only way to
    keep an identical fingerprint is to copy them from the client that is already
    connected for that account (instead of letting a fresh client use defaults).
    """
    request = getattr(client, "_init_request", None) if client else None
    if not request:
        return {}
    out = {}
    for name in ("device_model", "system_version", "app_version",
                 "lang_code", "system_lang_code"):
        value = getattr(request, name, None)
        if value:
            out[name] = value
    return out


def _make_client(session_path: str, proxy: ProxySpec, fingerprint: dict) -> TelegramClient:
    return TelegramClient(
        session_path,
        settings.TG_API_ID,
        settings.TG_API_HASH,
        proxy=proxy.telethon(),
        receive_updates=False,      # no background update sync over the proxy
        catch_up=False,
        flood_sleep_threshold=0,    # raise FloodWait immediately, never sleep
        request_retries=1,
        connection_retries=1,
        retry_delay=0,
        timeout=20,
        auto_reconnect=False,
        **fingerprint,
    )


def _pick_resolved(result) -> Optional[object]:
    peer = getattr(result, "peer", None)
    users = list(getattr(result, "users", None) or [])
    chats = list(getattr(result, "chats", None) or [])
    if isinstance(peer, PeerUser):
        for user in users:
            if getattr(user, "id", None) == peer.user_id:
                return user
    elif isinstance(peer, PeerChannel):
        for chat in chats:
            if getattr(chat, "id", None) == peer.channel_id:
                return chat
    elif isinstance(peer, PeerChat):
        for chat in chats:
            if getattr(chat, "id", None) == peer.chat_id:
                return chat
    return (users or chats or [None])[0]


async def resolve_target(cli: TelegramClient, spec: TargetSpec):
    """Resolve a target to (entity, input peer) for the report call."""
    if spec.invite:
        entity = await cli.get_entity(spec.invite)
    elif spec.username:
        result = await cli(ResolveUsernameRequest(spec.username))
        entity = _pick_resolved(result)
        if entity is None:
            entity = await cli.get_entity(result.peer)
    elif spec.channel_id:
        try:
            entity = await cli.get_entity(PeerChannel(spec.channel_id))
        except Exception:
            entity = await cli.get_entity(spec.channel_id)
    elif spec.user_id:
        entity = await cli.get_entity(PeerUser(spec.user_id))
    else:
        raise ValueError("Unsupported target")
    if entity is None:
        raise ValueError("Target could not be resolved")
    peer = await cli.get_input_entity(entity)
    return entity, peer


async def inspect_target(cli: TelegramClient, entity, peer,
                         spec: TargetSpec) -> None:
    """Human warm-up: open the entity and read 1-2 messages."""
    try:
        if isinstance(entity, User):
            await cli(GetFullUserRequest(entity))
        elif isinstance(entity, (Channel, Chat)):
            try:
                await cli(GetFullChannelRequest(entity))
            except Exception:
                pass
    except Exception:
        pass
    if spec.msg_ids:
        try:
            await cli.get_messages(peer, ids=spec.msg_ids[:1])
        except Exception:
            pass
    try:
        await cli.get_messages(peer, limit=2)
    except Exception:
        pass


def _choose_option(options, reason_key: str):
    buckets = {
        "spam": ("spam", "advertis"),
        "fake": ("fake", "impersonat"),
        "scam": ("scam", "fraud", "fake"),
        "illegal": ("illegal", "drug", "violence", "abuse"),
        "other": ("other",),
    }
    tokens = buckets.get(reason_key, ())
    for option in options:
        text = (getattr(option, "text", "") or "").lower()
        if any(token in text for token in tokens):
            return option
    return options[0] if options else None


async def send_report(cli: TelegramClient, peer, spec: TargetSpec,
                      reason_cls, reason_key: str, message: str):
    if spec.msg_ids:
        result = await cli(ReportRequest(
            peer=peer,
            id=spec.msg_ids[:3],
            option=bytes(reason_cls()),
            message=message,
        ))
        # Some reasons open a second menu ("Choose a reason") on first call.
        if isinstance(result, ReportResultChooseOption) and result.options:
            chosen = _choose_option(result.options, reason_key)
            if chosen is not None:
                result = await cli(ReportRequest(
                    peer=peer,
                    id=spec.msg_ids[:3],
                    option=chosen.option,
                    message=message,
                ))
        return result
    result = await cli(ReportPeerRequest(
        peer=peer, reason=reason_cls(), message=message,
    ))
    if result is False:
        raise RuntimeError("Telegram did not accept the report")
    return result

def describe_report_result(result) -> str:
    if isinstance(result, bool):
        return "True" if result else "False"
    name = type(result).__name__
    if name == "ReportResultChooseOption":
        return f"{name} ({len(getattr(result, 'options', []) or [])} options)"
    if name == "ReportResultReported":
        return "ReportResultReported"
    return name


# ---------------------------------------------------------------------------
# Run engine
# ---------------------------------------------------------------------------

@dataclass
class ReportItem:
    account: Account
    proxy: ProxySpec


class ReportRun:
    def __init__(
        self,
        campaign_id: int,
        spec: TargetSpec,
        reason_key: str,
        reason_label: str,
        reason_cls,
        raw_messages: str,
        note: str,
        assignments: list[tuple[Account, ProxySpec]],
        delay_min: float,
        delay_max: float,
        concurrency: int,
        skip_reported: bool,
        dry_run: bool = False,
    ):
        self.id = uuid.uuid4().hex[:12]
        self.campaign_id = campaign_id
        self.spec = spec
        self.reason_key = reason_key
        self.reason_label = reason_label
        self.reason_cls = reason_cls
        self.raw_messages = raw_messages
        self.note = note
        self.assignments = [ReportItem(acc, proxy) for acc, proxy in assignments]
        self.delay_min = delay_min
        self.delay_max = delay_max
        self.concurrency = concurrency
        self.skip_reported = skip_reported
        self.dry_run = dry_run

        self.status = "running"
        self.stop_flag = False
        self.breaker = False
        self.consecutive_failures = 0
        self.total = len(self.assignments)
        self.completed = 0
        self.success = 0
        self.failed = 0
        self.skipped = 0
        self.cooling = 0
        self.error = ""
        self.started_at = datetime.utcnow()
        self.finished_at: Optional[datetime] = None

        self.logs: list[dict] = []
        self.used_ips: set[str] = set()
        self.used_messages: set[str] = set()
        self.proxy_ip_cache: dict[str, object] = {}
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self.workers: list[asyncio.Task] = []
        self._restart_tasks: set[asyncio.Task] = set()
        self._db_lock = asyncio.Lock()
        self._msg_lock = asyncio.Lock()
        self._rng = random.Random()

    # ----- public controls -----
    def pause(self) -> None:
        if self.status in ("completed", "stopped", "interrupted"):
            return
        self.status = "paused"
        self.pause_event.clear()

    def resume(self) -> None:
        if self.status in ("completed", "stopped", "interrupted"):
            return
        self.breaker = False
        self.consecutive_failures = 0
        self.status = "running"
        self.pause_event.set()

    def stop(self) -> None:
        if self.status in ("completed", "stopped", "interrupted"):
            return
        self.status = "stopped"
        self.stop_flag = True
        self.pause_event.set()
        for task in self.workers:
            if not task.done():
                task.cancel()

    # ----- snapshot -----
    def snapshot(self, log_limit: int = 300) -> dict:
        return {
            "run_id": self.id,
            "campaign_id": self.campaign_id,
            "status": self.status,
            "target": self.spec.raw,
            "target_key": self.spec.key,
            "target_kind": self.spec.kind,
            "reason": self.reason_key,
            "reason_label": self.reason_label,
            "messages": self.raw_messages,
            "note": self.note,
            "total": self.total,
            "completed": self.completed,
            "success": self.success,
            "failed": self.failed,
            "skipped": self.skipped,
            "cooling": self.cooling,
            "breaker": self.breaker,
            "concurrency": self.concurrency,
            "delay_min": self.delay_min,
            "delay_max": self.delay_max,
            "dry_run": self.dry_run,
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
            "error": self.error,
            "logs": self.logs[-log_limit:],
            "selected": [
                {
                    "id": item.account.id,
                    "name": self._name(item.account),
                    "phone": item.account.phone,
                    "proxy": item.proxy.display,
                }
                for item in self.assignments
            ],
        }

    @staticmethod
    def _name(account: Account) -> str:
        return (f"{account.first_name or ''} {account.last_name or ''}".strip()
                or account.phone)

    # ----- workers -----
    async def start(self) -> None:
        queue: asyncio.Queue = asyncio.Queue()
        for item in self.assignments:
            queue.put_nowait(item)
        count = max(1, min(self.concurrency, self.total))
        self.workers = [asyncio.create_task(self._worker(queue))
                        for _ in range(count)]
        await asyncio.gather(*self.workers, return_exceptions=True)
        await self._finalize()

    async def _worker(self, queue: asyncio.Queue) -> None:
        while True:
            await self.pause_event.wait()
            if self.stop_flag:
                return
            try:
                item: ReportItem = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                result = await self._process(item)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # defensive: never kill the worker
                result = self._result(item, "failed", friendly_error(exc),
                                      type(exc).__name__, "")
            await self._record(item, result)
            if self.stop_flag:
                return
            if not queue.empty():
                await self._sleep_interruptible(
                    self._rng.uniform(self.delay_min, self.delay_max)
                )

    async def _sleep_interruptible(self, seconds: float) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + max(0.0, seconds)
        while not self.stop_flag:
            if not self.pause_event.is_set():
                await self.pause_event.wait()
                continue
            remaining = end - loop.time()
            if remaining <= 0:
                return
            await asyncio.sleep(min(remaining, 0.5))
        raise asyncio.CancelledError

    async def _human_pause(self) -> None:
        # 3-7 seconds of "reading" before the report, exactly like a person.
        await self._sleep_interruptible(self._rng.uniform(3.0, 7.0))

    async def _proxy_ip(self, spec: ProxySpec) -> str:
        key = spec.canonical
        if key not in self.proxy_ip_cache:
            try:
                self.proxy_ip_cache[key] = await proxy_exit_ip(spec)
            except Exception as exc:
                self.proxy_ip_cache[key] = exc
        value = self.proxy_ip_cache[key]
        if isinstance(value, Exception):
            raise value
        return str(value)

    def _result(self, item: ReportItem, status: str, detail: str,
                response: str = "", proxy_ip: str = "",
                message: str = "") -> dict:
        account = item.account
        return {
            "status": status,
            "detail": detail,
            "response": response,
            "proxy_ip": proxy_ip,
            "message": message,
            "account_id": account.id,
            "phone": account.phone,
            "name": self._name(account),
            "proxy": item.proxy.display,
        }

    async def _process(self, item: ReportItem) -> dict:
        aid = item.account.id
        async with AsyncSessionLocal() as db:
            account = await db.get(Account, aid)
            if account is None:
                return self._result(item, "skipped", "account removed")
            if account.status != "connected":
                return self._result(item, "skipped", "not connected")
            account_id = account.id
            account_phone = account.phone
            account_name = self._name(account)

        cool = await cooldown_for(account_id)
        if cool:
            return self._result(
                item, "skipped",
                f"cooling down until {cool.until.strftime('%Y-%m-%d %H:%M')} UTC",
            )
        if self.skip_reported and await already_reported(account_id, self.spec.key):
            return self._result(item, "skipped", "already reported this target")

        try:
            ip = await self._proxy_ip(item.proxy)
        except Exception as exc:
            return self._result(item, "failed", f"proxy unreachable: {exc}",
                                type(exc).__name__)
        if ip in self.used_ips:
            return self._result(
                item, "skipped", f"duplicate proxy exit IP {ip} (1-to-1 enforced)",
                proxy_ip=ip,
            )
        self.used_ips.add(ip)

        session_path = manager.session_path_for_account(account)
        if not Path(str(session_path) + ".session").exists():
            return self._result(item, "skipped", "session file missing", proxy_ip=ip)

        async with self._msg_lock:
            message = compose_report_message(
                self.raw_messages, self.note, self.used_messages, self._rng,
            )

        existing = manager.get(account_id)
        fingerprint = _fingerprint(existing)
        # Take the account offline on its normal IP while it works through the
        # dedicated proxy, then put it back online in the background.
        await manager.stop_client(account_id)

        client = None
        try:
            client = _make_client(str(session_path), item.proxy, fingerprint)
            await client.connect()
            if not await client.is_user_authorized():
                raise RuntimeError("session is not authorized")
            me = await client.get_me()
            if me is None:
                raise RuntimeError("could not read account info")
            if getattr(me, "restricted", False) or getattr(me, "deleted", False):
                return self._result(item, "skipped", "account is frozen/restricted",
                                    proxy_ip=ip, message=message)

            entity, peer = await resolve_target(client, self.spec)
            await inspect_target(client, entity, peer, self.spec)
            await self._human_pause()
            if self.stop_flag:
                raise asyncio.CancelledError

            if self.dry_run:
                return self._result(
                    item, "ok", "warm-up only (dry run)", "DryRun",
                    proxy_ip=ip, message=message,
                )

            result = await send_report(
                client, peer, self.spec, self.reason_cls,
                self.reason_key, message,
            )
            return self._result(
                item, "ok", "reported", describe_report_result(result),
                proxy_ip=ip, message=message,
            )
        except asyncio.CancelledError:
            raise
        except (FloodWaitError, PeerFloodError, FloodPremiumWaitError) as exc:
            seconds = getattr(exc, "seconds", 0) or 0
            await set_cooldown(
                account_id,
                datetime.utcnow() + timedelta(hours=REPORT_COOLDOWN_HOURS),
                type(exc).__name__,
                self.spec.raw,
            )
            return self._result(
                item, "cooling",
                f"{type(exc).__name__}{f' {seconds}s' if seconds else ''} "
                f"— cooling down {REPORT_COOLDOWN_HOURS}h",
                type(exc).__name__, proxy_ip=ip, message=message,
            )
        except Exception as exc:
            return self._result(
                item, "failed", friendly_error(exc),
                f"{type(exc).__name__}: {str(exc)[:180]}",
                proxy_ip=ip, message=message,
            )
        finally:
            if client is not None:
                try:
                    await client.disconnect()
                except Exception:
                    pass
            self._schedule_restart(account_id)
            log.debug("report: account %s (%s) done", account_name, account_phone)

    def _schedule_restart(self, account_id: int) -> None:
        async def restart():
            try:
                async with AsyncSessionLocal() as db:
                    account = await db.get(Account, account_id)
                if account:
                    await manager.start_client(account, sync_profile=False)
            except (UserDeactivatedBanError, UserDeactivatedError):
                try:
                    await manager._mark_banned(account_id)
                except Exception:
                    pass
            except Exception as exc:
                log.warning("report: could not restart client %s: %s", account_id, exc)
                try:
                    await manager._set_status(account_id, "disconnected")
                except Exception:
                    pass

        task = asyncio.create_task(restart(), name=f"report-restart-{account_id}")
        self._restart_tasks.add(task)
        task.add_done_callback(self._restart_tasks.discard)

    async def _record(self, item: ReportItem, result: dict) -> None:
        status = result["status"]
        self.completed += 1
        if status == "ok":
            self.success += 1
            self.consecutive_failures = 0
        elif status == "cooling":
            self.cooling += 1
            self.consecutive_failures += 1
        elif status == "skipped":
            self.skipped += 1
        else:
            self.failed += 1
            self.consecutive_failures += 1

        if (self.consecutive_failures >= BREAKER_THRESHOLD
                and self.status == "running" and not self.stop_flag):
            self.breaker = True
            self.status = "paused"
            self.pause_event.clear()
            log.warning("report: circuit breaker opened after %d consecutive failures",
                        self.consecutive_failures)

        entry = {
            "ts": _iso(datetime.utcnow()),
            **result,
            "target": self.spec.raw,
            "reason": self.reason_key,
        }
        self.logs.append(entry)
        if len(self.logs) > MAX_LOGS_IN_MEMORY:
            del self.logs[:-MAX_LOGS_IN_MEMORY]

        async with self._db_lock:
            async with AsyncSessionLocal() as db:
                db.add(ReportLog(
                    campaign_id=self.campaign_id,
                    run_id=self.id,
                    account_id=result.get("account_id"),
                    phone=result.get("phone", ""),
                    name=result.get("name", ""),
                    proxy=result.get("proxy", ""),
                    proxy_ip=result.get("proxy_ip", ""),
                    target=self.spec.raw,
                    reason=self.reason_key,
                    status=status,
                    detail=result.get("detail", ""),
                    response=result.get("response", ""),
                    message_text=result.get("message", ""),
                    created_at=datetime.utcnow(),
                ))
                campaign = await db.get(ReportCampaign, self.campaign_id)
                if campaign:
                    campaign.status = self.status
                    campaign.completed = self.completed
                    campaign.success = self.success
                    campaign.failed = self.failed
                    campaign.skipped = self.skipped
                    campaign.cooling = self.cooling
                    campaign.breaker = self.breaker
                    campaign.error = self.error
                    await db.commit()

    async def _finalize(self) -> None:
        if self.status == "error":
            pass
        elif self.stop_flag or self.status == "stopped":
            self.status = "stopped"
        else:
            self.status = "completed"
        remaining = max(0, self.total - self.completed)
        if remaining:
            self.completed += remaining
            self.skipped += remaining
        self.finished_at = datetime.utcnow()
        async with self._db_lock:
            async with AsyncSessionLocal() as db:
                campaign = await db.get(ReportCampaign, self.campaign_id)
                if campaign:
                    campaign.status = self.status
                    campaign.completed = self.completed
                    campaign.success = self.success
                    campaign.failed = self.failed
                    campaign.skipped = self.skipped
                    campaign.cooling = self.cooling
                    campaign.breaker = self.breaker
                    campaign.error = self.error
                    campaign.finished_at = self.finished_at
                    await db.commit()


# ---------------------------------------------------------------------------
# Run registry + campaign entry point
# ---------------------------------------------------------------------------

REPORT_RUNS: dict[str, ReportRun] = {}


def _prune_runs() -> None:
    if len(REPORT_RUNS) <= MAX_RUNS_IN_MEMORY:
        return
    finished = [
        (run.finished_at or run.started_at, run_id)
        for run_id, run in REPORT_RUNS.items()
        if run.status in ("completed", "stopped", "error", "interrupted")
    ]
    finished.sort()
    for _when, run_id in finished[: max(1, len(REPORT_RUNS) - MAX_RUNS_IN_MEMORY)]:
        REPORT_RUNS.pop(run_id, None)


def get_run(run_id: str) -> Optional[ReportRun]:
    return REPORT_RUNS.get(run_id)


async def start_campaign(db, body) -> dict:
    spec = parse_target(body.target)
    if not (body.messages or "").strip():
        raise ValueError("Add at least one report message variation")
    reason_key = (body.reason or "spam").lower()
    if reason_key not in REASON_MAP:
        raise ValueError("Unknown report reason")
    reason_label, reason_cls = REASON_MAP[reason_key]

    accounts = await select_accounts(db, body)
    if not accounts:
        raise ValueError("No accounts match the current filters")

    active_ids = {
        item.account.id
        for run in REPORT_RUNS.values()
        if run.status in ("running", "paused")
        for item in run.assignments
    }
    overlap = [account for account in accounts if account.id in active_ids]
    if overlap:
        raise ValueError(
            f"{len(overlap)} selected account(s) are already in an active campaign. "
            "Wait for it to finish or stop it first."
        )

    assignments = (
        await build_provider_assignments(accounts)
        if body.use_provider
        else build_proxy_assignments(accounts, body.proxies, body.sticky_template)
    )

    delay_min = max(0.0, float(body.delay_min))
    delay_max = max(delay_min, float(body.delay_max))
    concurrency = max(1, min(3, int(body.concurrency or 1)))

    campaign = ReportCampaign(
        run_id=uuid.uuid4().hex[:12],
        target=spec.raw,
        target_key=spec.key,
        target_kind=spec.kind,
        reason=reason_key,
        message=(body.messages or "")[:4000],
        note=(body.note or "")[:1000],
        account_ids_json=json.dumps([acc.id for acc in accounts]),
        proxy_count=len(assignments),
        concurrency=concurrency,
        delay_min=delay_min,
        delay_max=delay_max,
        status="running",
        dry_run=bool(body.dry_run),
        total=len(assignments),
        started_at=datetime.utcnow(),
    )
    db.add(campaign)
    await db.commit()
    await db.refresh(campaign)

    run = ReportRun(
        campaign_id=campaign.id,
        spec=spec,
        reason_key=reason_key,
        reason_label=reason_label,
        reason_cls=reason_cls,
        raw_messages=body.messages,
        note=body.note or "",
        assignments=assignments,
        delay_min=delay_min,
        delay_max=delay_max,
        concurrency=concurrency,
        skip_reported=bool(body.skip_reported),
        dry_run=bool(body.dry_run),
    )
    # Keep the DB run_id and the in-memory id identical for lookups.
    run.id = campaign.run_id

    REPORT_RUNS[run.id] = run
    _prune_runs()
    asyncio.create_task(run.start(), name=f"report-run-{run.id}")
    return run.snapshot()


async def snapshot_for(run_id: str, log_limit: int = 300) -> Optional[dict]:
    run = REPORT_RUNS.get(run_id)
    if run:
        return run.snapshot(log_limit)
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(ReportCampaign).where(ReportCampaign.run_id == run_id)
        )
        campaign = res.scalar_one_or_none()
        if campaign is None:
            return None
        logs_res = await db.execute(
            select(ReportLog)
            .where(ReportLog.campaign_id == campaign.id)
            .order_by(ReportLog.id.desc())
            .limit(log_limit)
        )
        logs = list(reversed(logs_res.scalars().all()))
        return {
            "run_id": campaign.run_id,
            "campaign_id": campaign.id,
            "status": campaign.status,
            "target": campaign.target,
            "target_key": campaign.target_key,
            "target_kind": campaign.target_kind,
            "reason": campaign.reason,
            "reason_label": REASON_MAP.get(campaign.reason, ("Other", None))[0],
            "messages": campaign.message,
            "note": campaign.note,
            "total": campaign.total,
            "completed": campaign.completed,
            "success": campaign.success,
            "failed": campaign.failed,
            "skipped": campaign.skipped,
            "cooling": campaign.cooling,
            "breaker": campaign.breaker,
            "concurrency": campaign.concurrency,
            "delay_min": campaign.delay_min,
            "delay_max": campaign.delay_max,
            "dry_run": campaign.dry_run,
            "started_at": _iso(campaign.started_at),
            "finished_at": _iso(campaign.finished_at),
            "error": campaign.error,
            "logs": [
                {
                    "ts": _iso(row.created_at),
                    "account_id": row.account_id,
                    "phone": row.phone,
                    "name": row.name,
                    "proxy": row.proxy,
                    "proxy_ip": row.proxy_ip,
                    "target": row.target,
                    "reason": row.reason,
                    "status": row.status,
                    "detail": row.detail,
                    "response": row.response,
                    "message": row.message_text,
                }
                for row in logs
            ],
            "selected": [],
        }


async def set_campaign_status(campaign_id: int, status: str, breaker: bool = False) -> None:
    async with AsyncSessionLocal() as db:
        campaign = await db.get(ReportCampaign, campaign_id)
        if campaign:
            campaign.status = status
            campaign.breaker = breaker
            await db.commit()


async def list_campaigns(limit: int = 50) -> list[dict]:
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(ReportCampaign).order_by(ReportCampaign.id.desc()).limit(limit)
        )
        rows = res.scalars().all()
    return [
        {
            "id": row.id,
            "run_id": row.run_id,
            "target": row.target,
            "target_key": row.target_key,
            "target_kind": row.target_kind,
            "reason": row.reason,
            "reason_label": REASON_MAP.get(row.reason, ("Other", None))[0],
            "status": row.status,
            "total": row.total,
            "success": row.success,
            "failed": row.failed,
            "skipped": row.skipped,
            "cooling": row.cooling,
            "success_rate": round((row.success / row.total) * 100, 1) if row.total else 0,
            "breaker": row.breaker,
            "dry_run": row.dry_run,
            "started_at": _iso(row.started_at),
            "finished_at": _iso(row.finished_at),
        }
        for row in rows
    ]


async def list_cooldowns() -> list[dict]:
    now = datetime.utcnow()
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(ReportCooldown)
            .where(ReportCooldown.until > now)
            .order_by(ReportCooldown.until)
        )
        rows = res.scalars().all()
        ids = [row.account_id for row in rows]
        by_id: dict[int, Account] = {}
        if ids:
            acc_res = await db.execute(select(Account).where(Account.id.in_(ids)))
            by_id = {acc.id: acc for acc in acc_res.scalars().all()}
    out = []
    for row in rows:
        account = by_id.get(row.account_id)
        out.append({
            "account_id": row.account_id,
            "phone": account.phone if account else "",
            "name": (
                f"{account.first_name or ''} {account.last_name or ''}".strip()
                if account else ""
            ),
            "until": _iso(row.until),
            "reason": row.reason,
            "target": row.target,
            "remaining_hours": round(
                max(0.0, (row.until - now).total_seconds() / 3600), 1
            ),
        })
    return out


async def clear_cooldown(account_id: int) -> bool:
    async with AsyncSessionLocal() as db:
        row = await db.get(ReportCooldown, account_id)
        if row is None:
            return False
        await db.delete(row)
        await db.commit()
        return True


async def target_history(target: str, limit: int = 200) -> list[dict]:
    spec = parse_target(target)
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(ReportLog)
            .join(ReportCampaign, ReportLog.campaign_id == ReportCampaign.id)
            .where(
                ReportCampaign.target_key == spec.key,
                ReportLog.status == "ok",
                ReportCampaign.dry_run == False,  # noqa: E712
            )
            .order_by(ReportLog.id.desc())
            .limit(limit)
        )
        rows = res.scalars().all()
    seen: set[int] = set()
    out = []
    for row in rows:
        if row.account_id in seen:
            continue
        seen.add(row.account_id)
        out.append({
            "account_id": row.account_id,
            "phone": row.phone,
            "name": row.name,
            "reported_at": _iso(row.created_at),
            "campaign_id": row.campaign_id,
        })
    return out


async def mark_stale_campaigns() -> None:
    """Mark runs that were live when the process stopped (no task on boot)."""
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(ReportCampaign)
            .where(ReportCampaign.status.in_(("running", "paused")))
            .values(status="interrupted", finished_at=datetime.utcnow())
        )
        await db.commit()
