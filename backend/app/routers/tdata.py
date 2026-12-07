"""Tdata export workspace.

Telegram's ``tdata`` format can only be written by Telegram Desktop itself, so
this module never invents one. It validates the folders you export from
Telegram Desktop, matches each folder to an account by phone number, and builds
the exact bundle AccsMarket asks for:

    <phone>/key_datas
    <phone>/D877F783D5D3EF8C/...
    accounts.txt          # "<phone>:<password>", one line per account

The zip is written to ``<sessions>/tdata_exports`` and can be downloaded or
deleted from the Tdata tab. Nothing here touches a live Telegram session.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import secrets_store
from ..config import settings
from ..db import AsyncSessionLocal, get_db
from ..models import Account
from ..schemas import TdataConvertIn, TdataExportIn, TdataPublishIn, TdataScanIn

router = APIRouter(prefix="/api/tdata", tags=["tdata"])

EXPORT_DIRNAME = "tdata_exports"
PASSWORD_PLACEHOLDER = "-"
TDATA_NAMES = ("tdata", "Telegram Desktop")


# ---------------------------------------------------------------------------
# Path / phone helpers
# ---------------------------------------------------------------------------

def _digits(value: str) -> str:
    return re.sub(r"\D", "", str(value or ""))


def norm_phone(value: str) -> str:
    """"+88 017-1234 5678" -> "+8801712345678" (empty when there is no digit)."""
    digits = _digits(value)
    return f"+{digits}" if digits else ""


def export_dir() -> Path:
    path = settings.sessions_path / EXPORT_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def _resolve_dir(raw: str) -> Path:
    text = (raw or "").strip().strip('"').strip("'")
    if not text:
        raise HTTPException(400, "Folder path is required")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise HTTPException(400, "Use a full folder path, for example C:\\Users\\you\\tdata")
    try:
        path = path.resolve()
    except OSError as exc:
        raise HTTPException(400, f"Invalid folder: {exc}") from exc
    if not path.exists() or not path.is_dir():
        raise HTTPException(400, f"Folder not found: {path}")
    if path.parent == path:
        raise HTTPException(400, "Pick the folder that holds your tdata folders, not a drive root")
    return path


def _has_key_datas(folder: Path) -> bool:
    try:
        return any(p.is_file() and p.name.lower() == "key_datas" for p in folder.iterdir())
    except OSError:
        return False


def _find_tdata_root(folder: Path) -> Path | None:
    """Return the folder that directly contains ``key_datas``, or None."""
    if not folder.is_dir():
        return None
    if _has_key_datas(folder):
        return folder
    for name in TDATA_NAMES:
        sub = folder / name
        if sub.is_dir() and _has_key_datas(sub):
            return sub
    return None


def _folder_phone(folder: Path) -> str:
    """Phone number a tdata folder belongs to.

    Accepts ``+88017...`` directly, or ``+88017.../tdata`` and
    ``+88017.../Telegram Desktop/tdata`` layouts.
    """
    current = folder
    for _ in range(3):
        if current.name.lower() not in ("tdata", "telegram desktop"):
            break
        current = current.parent
    return norm_phone(current.name)


def _index_folders(root: Path) -> dict[str, Path]:
    """Map normalised phone -> folder that contains key_datas."""
    candidates: list[Path] = []
    if _find_tdata_root(root) is not None:
        candidates.append(root)
    else:
        try:
            candidates.extend(sorted(p for p in root.iterdir() if p.is_dir()))
        except OSError:
            pass

    index: dict[str, Path] = {}
    for folder in candidates:
        tdata = _find_tdata_root(folder)
        if not tdata:
            continue
        phone = _folder_phone(folder)
        if phone:
            index.setdefault(phone, tdata)
    return index


# ---------------------------------------------------------------------------
# Account rows
# ---------------------------------------------------------------------------

def _row(acc: Account) -> dict:
    age_days = None
    if acc.tg_since:
        age_days = max(0, (datetime.utcnow() - acc.tg_since).days)
    return {
        "id": acc.id,
        "phone": acc.phone,
        "name": (f"{acc.first_name or ''} {acc.last_name or ''}".strip() or acc.phone),
        "username": acc.username or "",
        "has_2fa": bool(acc.has_2fa),
        "status": acc.status,
        "tg_since": acc.tg_since.isoformat() if acc.tg_since else None,
        "age_days": age_days,
    }


@router.get("/overview")
async def overview(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(Account).order_by(Account.id))
    items = [_row(a) for a in res.scalars().all()]
    return {
        "total": len(items),
        "with_2fa": sum(1 for i in items if i["has_2fa"]),
        "without_2fa": sum(1 for i in items if not i["has_2fa"]),
        "aged_30d": sum(1 for i in items if (i["age_days"] or 0) >= 30),
        "items": items,
    }


# ---------------------------------------------------------------------------
# Scan a folder of tdata exports
# ---------------------------------------------------------------------------

def _scan_sync(root: Path, accounts: list[Account]) -> list[dict]:
    by_phone = {norm_phone(a.phone): a for a in accounts}
    index = _index_folders(root)
    rows: list[dict] = []

    for phone, tdata in sorted(index.items()):
        acc = by_phone.get(phone)
        rows.append({
            "phone": phone,
            "folder": str(tdata),
            "account_id": acc.id if acc else None,
            "account_phone": acc.phone if acc else "",
            "name": (f"{acc.first_name or ''} {acc.last_name or ''}".strip() if acc else ""),
            "has_2fa": bool(acc.has_2fa) if acc else False,
            "status": "ready" if acc else "no_account",
        })

    # Folders that exist but are not a valid tdata export, so the UI can show
    # them instead of silently ignoring the mistake.
    known = {str(p) for p in index.values()}
    candidates: list[Path] = []
    if _find_tdata_root(root) is not None:
        candidates.append(root)
    else:
        try:
            candidates.extend(sorted(p for p in root.iterdir() if p.is_dir()))
        except OSError:
            pass
    for folder in candidates:
        tdata = _find_tdata_root(folder)
        if tdata and str(tdata) in known:
            continue
        rows.append({
            "phone": _folder_phone(folder),
            "folder": str(tdata or folder),
            "account_id": None,
            "account_phone": "",
            "name": "",
            "has_2fa": False,
            "status": "not_tdata" if tdata is None else "duplicate",
        })
    return rows


@router.post("/scan")
async def scan(body: TdataScanIn, db: AsyncSession = Depends(get_db)):
    root = _resolve_dir(body.source_dir)
    res = await db.execute(select(Account).order_by(Account.id))
    accounts = list(res.scalars().all())
    rows = await asyncio.to_thread(_scan_sync, root, accounts)
    return {
        "source_dir": str(root),
        "folders": rows,
        "ready": sum(1 for r in rows if r["status"] == "ready"),
        "no_account": sum(1 for r in rows if r["status"] == "no_account"),
        "not_tdata": sum(1 for r in rows if r["status"] == "not_tdata"),
    }


# ---------------------------------------------------------------------------
# Build the zip
# ---------------------------------------------------------------------------

def _build_zip(target: Path, jobs: list[tuple[Account, Path]], passwords: dict[int, str]) -> dict:
    written: list[dict] = []
    used: set[str] = set()
    lines: list[str] = []

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for acc, tdata in jobs:
            phone = norm_phone(acc.phone)
            if not phone or phone in used:
                continue

            files = 0
            for path in sorted(tdata.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(tdata).as_posix()
                zf.write(path, arcname=f"{phone}/{rel}")
                files += 1
            if files == 0:
                continue

            used.add(phone)
            password = passwords.get(acc.id) or PASSWORD_PLACEHOLDER
            lines.append(f"{phone}:{password}")
            written.append({
                "id": acc.id,
                "phone": acc.phone,
                "name": (f"{acc.first_name or ''} {acc.last_name or ''}".strip() or acc.phone),
                "files": files,
            })

        zf.writestr("accounts.txt", "\n".join(lines) + ("\n" if lines else ""))

    return {"written": written, "lines": len(lines)}


def _build_per_account(target: Path, jobs: list[tuple[Account, Path]], passwords: dict[int, str]) -> dict:
    """Bundle one ``<phone>.zip`` per account (AccsMarket takes one link per line)."""
    written: list[dict] = []
    used: set[str] = set()

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for acc, tdata in jobs:
            phone = norm_phone(acc.phone)
            if not phone or phone in used:
                continue

            buf = io.BytesIO()
            files = 0
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as inner:
                for path in sorted(tdata.rglob("*")):
                    if not path.is_file():
                        continue
                    inner.write(path, arcname=f"{phone}/{path.relative_to(tdata).as_posix()}")
                    files += 1
            if files == 0:
                continue

            used.add(phone)
            bundle.writestr(f"{phone}.zip", buf.getvalue())
            written.append({
                "id": acc.id,
                "phone": acc.phone,
                "name": (f"{acc.first_name or ''} {acc.last_name or ''}".strip() or acc.phone),
                "files": files,
            })

    return {"written": written, "lines": len(written)}


async def _mark_tdata_done(account_ids: list[int]) -> None:
    if not account_ids:
        return
    async with AsyncSessionLocal() as session:
        for account_id in account_ids:
            acc = await session.get(Account, account_id)
            if acc:
                acc.tdata_done_at = datetime.utcnow()
        await session.commit()


async def _prepare_jobs(
    db: AsyncSession,
    account_ids: list[int],
    source_dir: str,
) -> tuple[list[Account], list[tuple[Account, Path]], list[dict], list[dict]]:
    """Resolve selected accounts to tdata folders, splitting out blocked/missing."""
    root = _resolve_dir(source_dir)
    res = await db.execute(select(Account).where(Account.id.in_(account_ids)))
    by_id = {a.id: a for a in res.scalars().all()}
    ordered = [by_id[i] for i in account_ids if i in by_id]
    if not ordered:
        raise HTTPException(400, "None of the selected accounts exist")

    index = await asyncio.to_thread(_index_folders, root)

    jobs: list[tuple[Account, Path]] = []
    blocked: list[dict] = []
    missing: list[dict] = []
    for acc in ordered:
        name = f"{acc.first_name or ''} {acc.last_name or ''}".strip() or acc.phone
        if acc.has_2fa:
            blocked.append({
                "id": acc.id, "phone": acc.phone, "name": name,
                "reason": "2FA is still on",
            })
            continue
        tdata = index.get(norm_phone(acc.phone))
        if not tdata:
            missing.append({
                "id": acc.id, "phone": acc.phone, "name": name,
                "reason": "No tdata folder for this phone number",
            })
            continue
        jobs.append((acc, tdata))
    return ordered, jobs, blocked, missing


@router.post("/export")
async def export(body: TdataExportIn, db: AsyncSession = Depends(get_db)):
    if not body.account_ids:
        raise HTTPException(400, "Select at least one account")

    _, jobs, blocked, missing = await _prepare_jobs(db, body.account_ids, body.source_dir)

    if not jobs:
        return {
            "ok": False,
            "error": "Nothing to export. Fix the blocked/missing rows and try again.",
            "included": [],
            "blocked": blocked,
            "missing": missing,
            "filename": "",
            "size": 0,
        }

    passwords: dict[int, str] = {}
    if body.include_saved_password:
        for acc, _ in jobs:
            saved = await secrets_store.get_2fa(acc.phone)
            if saved:
                passwords[acc.id] = saved

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = export_dir() / f"tg_tdata_{stamp}{'_single' if body.per_account else ''}.zip"
    builder = _build_per_account if body.per_account else _build_zip
    try:
        built = await asyncio.to_thread(builder, target, jobs, passwords)
    except Exception as exc:  # noqa: BLE001 - surface a readable error
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(500, f"Could not build the zip: {str(exc)[:180]}") from exc

    if not built["written"]:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return {
            "ok": False,
            "error": "No account could be written. Check that each folder really contains key_datas.",
            "included": [],
            "blocked": blocked,
            "missing": missing,
            "filename": "",
            "size": 0,
        }

    await _mark_tdata_done([row["id"] for row in built["written"]])

    return {
        "ok": True,
        "error": "",
        "filename": target.name,
        "size": target.stat().st_size,
        "included": built["written"],
        "blocked": blocked,
        "missing": missing,
        "lines": built["lines"],
        "per_account": bool(body.per_account),
    }


# ---------------------------------------------------------------------------
# Publish: one archive per account on catbox, one link per line
# ---------------------------------------------------------------------------

CATBOX_ENDPOINT = "https://catbox.moe/user/api.php"


def _account_zip_bytes(phone: str, tdata: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as inner:
        for path in sorted(tdata.rglob("*")):
            if path.is_file():
                inner.write(path, arcname=f"{phone}/{path.relative_to(tdata).as_posix()}")
    return buf.getvalue()


async def _catbox_upload(name: str, data: bytes) -> str:
    import httpx

    last = ""
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                res = await client.post(
                    CATBOX_ENDPOINT,
                    data={"reqtype": "fileupload"},
                    files={"fileToUpload": (name, data, "application/zip")},
                )
            text = (res.text or "").strip()
            if res.status_code == 200 and text.startswith("http"):
                return text
            last = f"{res.status_code} {text[:120]}"
        except Exception as exc:  # noqa: BLE001 - retried below
            last = str(exc)[:120]
        await asyncio.sleep(1.5 * (attempt + 1))
    raise ValueError(last or "catbox upload failed")


@router.post("/publish")
async def publish(body: TdataPublishIn, db: AsyncSession = Depends(get_db)):
    """Upload one zip per account to catbox and write a lines-of-links file."""
    if not body.account_ids:
        raise HTTPException(400, "Select at least one account")

    _, jobs, blocked, missing = await _prepare_jobs(db, body.account_ids, body.source_dir)
    if not jobs:
        return {
            "ok": False,
            "error": "Nothing to publish. Fix the blocked/missing rows and try again.",
            "items": [],
            "blocked": blocked,
            "missing": missing,
        }

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    supply_name = f"supply_{stamp}.txt"
    links_name = f"links_{stamp}.tsv"
    total = len(jobs)

    supply_path = export_dir() / supply_name
    links_path = export_dir() / links_name

    async def gen():
        items: list[dict] = []
        failed = 0
        # written after every successful upload, so a dropped connection or a
        # restart never loses the links that already exist
        supply_path.write_text("", encoding="utf-8")
        links_path.write_text("", encoding="utf-8")
        for index, (acc, tdata) in enumerate(jobs, start=1):
            phone = norm_phone(acc.phone)
            display = f"{acc.first_name or ''} {acc.last_name or ''}".strip() or acc.phone
            try:
                payload = await asyncio.to_thread(_account_zip_bytes, phone, tdata)
                url = await _catbox_upload(f"{phone}.zip", payload)
                items.append({"phone": phone, "name": display, "url": url})
                with supply_path.open("a", encoding="utf-8") as fh:
                    fh.write(url + "\n")
                with links_path.open("a", encoding="utf-8") as fh:
                    fh.write(f"{phone}\t{url}\n")
                status, detail = "ok", url
            except Exception as exc:  # noqa: BLE001 - one account must not stop the run
                failed += 1
                status, detail = "failed", str(exc)[:180]
            yield json.dumps({
                "type": "progress",
                "total": total,
                "current": index,
                "success": len(items),
                "failed": failed,
                "skipped": 0,
                "pending": total - index,
                "account_name": display,
                "status": status,
                "detail": detail,
            }) + "\n"
            await asyncio.sleep(0.4)

        if not items:
            supply_path.unlink(missing_ok=True)
            links_path.unlink(missing_ok=True)

        yield json.dumps({
            "type": "done",
            "total": total,
            "success": len(items),
            "failed": failed,
            "skipped": 0,
            "pending": 0,
            "items": items,
            "supply": supply_name if items else "",
            "links": links_name if items else "",
            "blocked": blocked,
            "missing": missing,
        }) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@router.get("/supply/{name}")
async def download_supply(name: str):
    clean = Path(name or "").name
    if clean != name or not (clean.startswith("supply_") or clean.startswith("links_")):
        raise HTTPException(400, "Invalid file name")
    path = export_dir() / clean
    if not path.is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(path, media_type="text/plain; charset=utf-8", filename=clean)


# ---------------------------------------------------------------------------
# Offline session -> tdata conversion
# ---------------------------------------------------------------------------

CONVERT_SOURCE_DIRNAME = "source"


def _source_dir() -> Path:
    path = export_dir() / CONVERT_SOURCE_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def _clone_session(src: Path, dst: Path) -> None:
    """Copy a Telethon SQLite session safely, even while the app holds it open.

    The copy is normalised before conversion: Telethon leaves ``takeout_id`` as
    an empty BLOB, which TGConvertor rejects.
    """
    src_con = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
    dst_con = sqlite3.connect(dst)
    try:
        src_con.backup(dst_con)
        dst_con.execute("UPDATE sessions SET takeout_id = 0")
        dst_con.commit()
    finally:
        dst_con.close()
        src_con.close()


async def _convert_one(acc: Account, out_root: Path) -> dict:
    """Turn one account's Telethon session into a tdata folder (offline)."""
    from ..tg_manager import manager

    phone = norm_phone(acc.phone)
    if not phone:
        raise ValueError("Account has no usable phone number")

    user_id = acc.tg_user_id
    if not user_id:
        cli = manager.get(acc.id)
        if cli:
            try:
                me = await cli.get_me()
                user_id = getattr(me, "id", None)
            except Exception:  # noqa: BLE001 - fall through to the clear error
                user_id = None
    if not user_id:
        raise ValueError("Telegram user id is unknown - connect this account once first")

    src = Path(manager.session_path_for_account(acc) + ".session")
    if not src.exists():
        raise ValueError("Session file not found on disk")

    try:
        from TGConvertor import convert
        from opentele2.td import TDesktop
    except ImportError as exc:
        raise ValueError(
            "tgconvertor is not installed. Run: pip install \"tgconvertor[tdata]\""
        ) from exc

    target = out_root / phone / "tdata"
    if target.parent.exists():
        shutil.rmtree(target.parent, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)

    work = Path(tempfile.mkdtemp(prefix="tdata_conv_"))
    try:
        patched = work / "session.session"
        await asyncio.to_thread(_clone_session, src, patched)
        await convert(patched, "telethon", "tdata", str(target), user_id=int(user_id))
    finally:
        shutil.rmtree(work, ignore_errors=True)

    if not (target / "key_datas").is_file():
        raise ValueError("The converter produced no key_datas")

    tdesk = await asyncio.to_thread(TDesktop, str(target))
    if not tdesk.isLoaded():
        raise ValueError("The converted tdata does not load")
    if not (getattr(tdesk, "accounts", None) or []):
        raise ValueError("The converted tdata has no account")

    return {"phone": phone, "user_id": int(user_id), "path": str(target)}


@router.post("/convert")
async def convert_sessions(body: TdataConvertIn, db: AsyncSession = Depends(get_db)):
    """Offline: rebuild tdata from the stored sessions (no login, no code)."""
    if not body.account_ids:
        raise HTTPException(400, "Select at least one account")

    res = await db.execute(select(Account).where(Account.id.in_(body.account_ids)))
    by_id = {a.id: a for a in res.scalars().all()}
    ordered = [by_id[i] for i in body.account_ids if i in by_id]
    if not ordered:
        raise HTTPException(400, "None of the selected accounts exist")

    out_root = _source_dir()
    total = len(ordered)

    async def gen():
        done = failed = 0
        for index, acc in enumerate(ordered, start=1):
            name = f"{acc.first_name or ''} {acc.last_name or ''}".strip() or acc.phone
            try:
                await _convert_one(acc, out_root)
                await _mark_tdata_done([acc.id])
                done += 1
                status, detail = "ok", "tdata ready"
            except Exception as exc:  # noqa: BLE001 - one account must not stop the run
                failed += 1
                status, detail = "failed", str(exc)[:180]
            yield json.dumps({
                "type": "progress",
                "total": total,
                "current": index,
                "success": done,
                "failed": failed,
                "skipped": 0,
                "pending": total - index,
                "account_id": acc.id,
                "account_name": name,
                "status": status,
                "detail": detail,
            }) + "\n"

        yield json.dumps({
            "type": "done",
            "total": total,
            "success": done,
            "failed": failed,
            "skipped": 0,
            "pending": 0,
            # absolute: the UI feeds this straight back into scan/export
            "source_dir": str(out_root.resolve()),
        }) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@router.post("/done/sync")
async def sync_done(db: AsyncSession = Depends(get_db)):
    """Mark accounts that already have a tdata artifact as done.

    Reads the converted ``source`` folder and every built archive, so accounts
    converted before the Done list existed are picked up too.
    """
    phones: set[str] = set()

    source = export_dir() / CONVERT_SOURCE_DIRNAME
    if source.is_dir():
        for child in source.iterdir():
            if not child.is_dir():
                continue
            if (child / "tdata" / "key_datas").exists() or (child / "key_datas").exists():
                phone = norm_phone(child.name)
                if phone:
                    phones.add(phone)

    for path in export_dir().glob("*.zip"):
        try:
            with zipfile.ZipFile(path) as zf:
                for name in zf.namelist():
                    top = name.split("/")[0]
                    if top.lower().endswith(".zip"):
                        top = top[:-4]
                    phone = norm_phone(top)
                    if phone:
                        phones.add(phone)
        except (OSError, zipfile.BadZipFile):
            continue

    if not phones:
        return {"ok": True, "matched": 0, "marked": 0}

    res = await db.execute(select(Account))
    by_phone = {norm_phone(a.phone): a for a in res.scalars().all()}
    matched = 0
    marked = 0
    now = datetime.utcnow()
    for phone in phones:
        acc = by_phone.get(phone)
        if not acc:
            continue
        matched += 1
        if not acc.tdata_done_at:
            acc.tdata_done_at = now
            marked += 1
    await db.commit()
    return {"ok": True, "matched": matched, "marked": marked}


@router.post("/done/reset")
async def reset_done(body: TdataConvertIn, db: AsyncSession = Depends(get_db)):
    """Move accounts back to the 2FA-off list (forget the tdata-done flag)."""
    if not body.account_ids:
        raise HTTPException(400, "Select at least one account")
    res = await db.execute(select(Account).where(Account.id.in_(body.account_ids)))
    rows = list(res.scalars().all())
    for acc in rows:
        acc.tdata_done_at = None
    await db.commit()
    return {"ok": True, "count": len(rows)}


@router.delete("/source")
async def clear_source():
    root = export_dir() / CONVERT_SOURCE_DIRNAME
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Built archives
# ---------------------------------------------------------------------------

def _safe_archive(name: str) -> Path:
    clean = Path(name or "").name
    if not clean or clean != name or not clean.lower().endswith(".zip"):
        raise HTTPException(400, "Invalid file name")
    path = export_dir() / clean
    if not path.is_file():
        raise HTTPException(404, "Archive not found")
    return path


@router.get("/exports")
async def list_exports():
    items = []
    for path in sorted(export_dir().glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        stat = path.stat()
        items.append({
            "name": path.name,
            "size": stat.st_size,
            "created_at": datetime.utcfromtimestamp(stat.st_mtime).isoformat(),
        })
    return {"items": items}


@router.get("/exports/{name}")
async def download_export(name: str):
    path = _safe_archive(name)
    return FileResponse(path, media_type="application/zip", filename=path.name)


@router.delete("/exports/{name}")
async def delete_export(name: str):
    path = _safe_archive(name)
    try:
        path.unlink()
    except OSError as exc:
        raise HTTPException(500, f"Could not delete: {exc}") from exc
    return {"ok": True}
