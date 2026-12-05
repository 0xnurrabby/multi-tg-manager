"""Telegram Stars: cached balances per account and paid reactions.

Balances come from ``payments.GetStarsStatus`` and are cached on the account
row, so the dashboard can show a total without hitting Telegram on every page
load. Sending stars is only possible where Telegram allows it: a *paid
reaction* on a channel post that enabled paid reactions. The channel decides
how many stars one reaction costs, so the app cannot choose an amount.
"""

from __future__ import annotations

import asyncio
import random
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.functions.messages import SendPaidReactionRequest
from telethon.tl.functions.payments import (
    ConvertStarGiftRequest,
    GetSavedStarGiftsRequest,
    GetStarsStatusRequest,
    SaveStarGiftRequest,
)
from telethon.tl.types import InputPeerSelf, InputSavedStarGiftUser

from ..db import AsyncSessionLocal, get_db
from ..models import Account
from ..schemas import StarsGiftConvertIn, StarsScanIn, StarsSendIn
from ..utils import bulk_stream
from .messaging import _parse_post_link

router = APIRouter(prefix="/api/stars", tags=["stars"])


def _balance_of(status) -> int:
    balance = getattr(status, "balance", 0)
    amount = getattr(balance, "amount", None)
    if amount is None:
        try:
            amount = int(balance or 0)
        except (TypeError, ValueError):
            amount = 0
    return max(0, int(amount or 0))


async def _save_stats(
    account_id: int,
    amount: int | None = None,
    gifts_count: int | None = None,
    gifts_stars: int | None = None,
    gifts_convertible: int | None = None,
) -> None:
    async with AsyncSessionLocal() as session:
        acc = await session.get(Account, account_id)
        if not acc:
            return
        now = datetime.utcnow()
        if amount is not None:
            acc.stars_balance = amount
            acc.stars_checked_at = now
        if gifts_count is not None:
            acc.gifts_count = gifts_count
            acc.gifts_stars = gifts_stars or 0
            acc.gifts_convertible = gifts_convertible or 0
            acc.gifts_checked_at = now
        await session.commit()


async def _saved_gifts(cli, max_items: int = 300) -> list:
    """Every saved star gift of the current account (paged)."""
    gifts: list = []
    offset = ""
    while True:
        result = await cli(GetSavedStarGiftsRequest(
            peer=InputPeerSelf(), offset=offset, limit=50,
        ))
        batch = list(result.gifts or [])
        gifts.extend(batch)
        offset = result.next_offset or ""
        if not offset or not batch or len(gifts) >= max_items:
            break
    return gifts


# Telegram's default convert window: stargifts_convert_period_max = 7 days.
CONVERT_WINDOW_SECONDS = 7 * 24 * 3600


def _gift_value(gifts: list) -> int:
    return sum(int(getattr(g, "convert_stars", 0) or 0) for g in gifts)


def _gift_is_convertible(gift) -> bool:
    """A gift only converts inside the 7-day window after it was received."""
    date = getattr(gift, "date", None)
    if not date:
        return False
    now = datetime.now(date.tzinfo) if date.tzinfo else datetime.utcnow()
    return (now - date).total_seconds() <= CONVERT_WINDOW_SECONDS


def _convertible_value(gifts: list) -> int:
    return sum(
        int(getattr(g, "convert_stars", 0) or 0)
        for g in gifts
        if _gift_is_convertible(g)
    )


@router.post("/scan")
async def scan(body: StarsScanIn, db: AsyncSession = Depends(get_db)):
    """Refresh the cached Stars balance (streaming progress)."""
    query = select(Account)
    if body.account_ids:
        query = query.where(Account.id.in_(body.account_ids))
    else:
        query = query.where(Account.status == "connected")
    res = await db.execute(query.order_by(Account.id))
    rows = list(res.scalars().all())
    if not rows:
        raise HTTPException(400, "No accounts to scan")

    accounts = [
        (a.id, a.phone, (f"{a.first_name or ''} {a.last_name or ''}".strip() or a.phone))
        for a in rows
    ]

    async def _do(cli, aid):
        status = await cli(GetStarsStatusRequest(peer=InputPeerSelf()))
        amount = _balance_of(status)
        gifts = await _saved_gifts(cli)
        value = _gift_value(gifts)
        convertible = _convertible_value(gifts)
        await _save_stats(
            aid,
            amount=amount,
            gifts_count=len(gifts),
            gifts_stars=value,
            gifts_convertible=convertible,
        )
        return "ok", f"{amount} stars · {len(gifts)} gift(s) ({value}★, {convertible}★ convertible)"

    return StreamingResponse(bulk_stream(accounts, _do), media_type="application/x-ndjson")


@router.get("/post-state")
async def post_state(account_id: int, post_link: str):
    """Reaction counts on a post, to see whether a paid reaction landed."""
    from telethon.tl.functions.messages import GetMessagesReactionsRequest
    from ..tg_manager import manager

    cli = manager.get(account_id)
    if not cli:
        raise HTTPException(400, "Account is not connected")
    chan, msg_id = _parse_post_link(post_link)
    entity = await cli.get_entity(chan)

    member = None
    try:
        from telethon.tl.functions.channels import GetParticipantRequest

        resolved = await cli.get_input_entity(entity)
        await cli(GetParticipantRequest(channel=resolved, participant="me"))
        member = True
    except Exception:  # noqa: BLE001 - USerNotParticipant / channel type
        member = False

    paid_available = None
    try:
        full = await cli(GetFullChannelRequest(channel=entity))
        paid_available = bool(getattr(full.full_chat, "paid_reactions_available", False))
    except Exception:  # noqa: BLE001 - not a channel
        paid_available = False

    result = await cli(GetMessagesReactionsRequest(peer=entity, id=[msg_id]))

    rows = []
    for update in getattr(result, "updates", []) or []:
        reactions = getattr(update, "reactions", None)
        if not reactions:
            continue
        rows.append({
            "post": getattr(update, "msg_id", msg_id),
            "results": [
                {"type": type(rc.reaction).__name__, "count": rc.count}
                for rc in (reactions.results or [])
            ],
            "recent": [
                {
                    "paid": bool(getattr(item, "paid", False)),
                    "reaction": type(getattr(item, "reaction", None)).__name__,
                    "peer": type(getattr(item, "peer_id", None)).__name__,
                }
                for item in (getattr(reactions, "recent_reactions", None) or [])
            ],
        })
    return {
        "ok": True,
        "msg_id": msg_id,
        "member": member,
        "paid_reactions_available": paid_available,
        "updates": rows,
    }


@router.get("/gifts")
async def gifts(account_id: int, db: AsyncSession = Depends(get_db)):
    """Raw saved-gift fields for one account (debugging / inspection)."""
    from ..tg_manager import manager

    acc = await db.get(Account, account_id)
    if not acc:
        raise HTTPException(404, "Account not found")
    cli = manager.get(account_id)
    if not cli:
        raise HTTPException(400, "Account is not connected")

    rows = []
    for gift in await _saved_gifts(cli):
        payload = getattr(gift, "gift", None)
        rows.append({
            "msg_id": getattr(gift, "msg_id", None),
            "saved_id": getattr(gift, "saved_id", None),
            "convert_stars": getattr(gift, "convert_stars", None),
            "unsaved": bool(getattr(gift, "unsaved", False)),
            "refunded": bool(getattr(gift, "refunded", False)),
            "date": gift.date.isoformat() if getattr(gift, "date", None) else None,
            "gift_class": type(payload).__name__ if payload else None,
            "gift_id": getattr(payload, "id", None),
            "slug": getattr(payload, "slug", None),
            "title": getattr(payload, "title", None),
            "stars": getattr(payload, "stars", None),
            "gift_convert_stars": getattr(payload, "convert_stars", None),
        })
    return {"account_id": account_id, "count": len(rows), "gifts": rows}


@router.post("/convert-gifts")
async def convert_gifts(body: StarsGiftConvertIn, db: AsyncSession = Depends(get_db)):
    """Convert every convertible saved gift on the selected accounts into stars."""
    if not body.account_ids:
        raise HTTPException(400, "Select at least one account")

    res = await db.execute(select(Account).where(Account.id.in_(body.account_ids)))
    rows = list(res.scalars().all())
    if not rows:
        raise HTTPException(400, "None of the selected accounts exist")

    accounts = [
        (a.id, a.phone, (f"{a.first_name or ''} {a.last_name or ''}".strip() or a.phone))
        for a in rows
    ]

    async def _do(cli, aid):
        gifts = await _saved_gifts(cli)
        converted = 0
        earned = 0
        skipped = 0
        expired = 0
        last_error = ""
        for gift in gifts:
            stars = int(getattr(gift, "convert_stars", 0) or 0)
            msg_id = getattr(gift, "msg_id", None)
            if stars <= 0 or not msg_id:
                skipped += 1
                continue
            if not _gift_is_convertible(gift):
                expired += 1
                continue
            try:
                ref = InputSavedStarGiftUser(msg_id=msg_id)
                # A gift that was never accepted ("unsaved") has to be saved
                # before Telegram lets it be converted.
                if getattr(gift, "unsaved", False):
                    await cli(SaveStarGiftRequest(stargift=ref, unsave=False))
                    await asyncio.sleep(0.3)
                await cli(ConvertStarGiftRequest(stargift=ref))
                converted += 1
                earned += stars
            except Exception as exc:  # noqa: BLE001 - keep the rest going
                skipped += 1
                raw = str(exc)
                if "STARGIFT_CONVERT_TOO_OLD" in raw:
                    last_error = "this gift is too old to convert to stars"
                elif "STARGIFT_CONVERT" in raw:
                    last_error = f"Telegram refused the conversion: {raw[:110]}"
                else:
                    last_error = f"{type(exc).__name__}: {raw[:110]}"
            await asyncio.sleep(0.25)

        if converted == 0:
            if expired:
                raise ValueError(
                    f"{expired} gift(s) are older than 7 days — Telegram's conversion window — "
                    "so they can no longer become stars"
                )
            raise ValueError(
                last_error
                or f"Nothing to convert ({skipped} gift(s) are unique and cannot become stars)"
            )

        status = await cli(GetStarsStatusRequest(peer=InputPeerSelf()))
        amount = _balance_of(status)
        remaining = await _saved_gifts(cli)
        await _save_stats(
            aid,
            amount=amount,
            gifts_count=len(remaining),
            gifts_stars=_gift_value(remaining),
            gifts_convertible=_convertible_value(remaining),
        )
        return "ok", f"{converted} gift(s) → {earned}★ (balance {amount})"

    return StreamingResponse(bulk_stream(accounts, _do), media_type="application/x-ndjson")


@router.post("/send")
async def send(body: StarsSendIn, db: AsyncSession = Depends(get_db)):
    """Send one paid reaction per account to a channel post.

    Only works on posts whose channel enabled paid reactions, and the channel
    sets the price per reaction. Telegram offers no way to choose an amount.
    """
    if not body.account_ids:
        raise HTTPException(400, "Select at least one account")
    try:
        chan, msg_id = _parse_post_link(body.post_link)
    except Exception as exc:  # noqa: BLE001 - user input
        raise HTTPException(400, f"{exc}. Use https://t.me/<channel>/<post_id>") from exc

    res = await db.execute(select(Account).where(Account.id.in_(body.account_ids)))
    rows = list(res.scalars().all())
    if not rows:
        raise HTTPException(400, "None of the selected accounts exist")

    accounts = [
        (a.id, a.phone, (f"{a.first_name or ''} {a.last_name or ''}".strip() or a.phone))
        for a in rows
    ]

    async def _do(cli, aid):
        entity = await cli.get_entity(chan)

        full = await cli(GetFullChannelRequest(channel=entity))
        if not getattr(full.full_chat, "paid_reactions_available", False):
            raise ValueError("This channel has not enabled paid reactions")

        status = await cli(GetStarsStatusRequest(peer=InputPeerSelf()))
        balance = _balance_of(status)
        count = balance if body.send_all else max(1, int(body.count or 1))
        if count <= 0:
            raise ValueError("No stars left to send")
        if balance < count:
            raise ValueError(f"Not enough stars: has {balance}, needs {count}")

        # sendPaidReaction is the one method that wants a timestamped id:
        # (unixtime << 32) | random32, otherwise RANDOM_ID_EXPIRED.
        random_id = (int(time.time()) << 32) | random.getrandbits(32)
        await cli(SendPaidReactionRequest(
            peer=entity,
            msg_id=msg_id,
            count=count,
            random_id=random_id,
            private=None,
        ))
        await _save_stats(aid, amount=balance - count)
        return "ok", f"sent {count}★ · balance {balance - count}"

    return StreamingResponse(bulk_stream(accounts, _do), media_type="application/x-ndjson")
