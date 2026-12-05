"""Telegram Stars: cached balances per account and paid reactions.

Balances come from ``payments.GetStarsStatus`` and are cached on the account
row, so the dashboard can show a total without hitting Telegram on every page
load. Sending stars is only possible where Telegram allows it: a *paid
reaction* on a channel post that enabled paid reactions. The channel decides
how many stars one reaction costs, so the app cannot choose an amount.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telethon.tl.functions.messages import SendReactionRequest
from telethon.tl.functions.payments import (
    ConvertStarGiftRequest,
    GetSavedStarGiftsRequest,
    GetStarsStatusRequest,
)
from telethon.tl.types import InputPeerSelf, InputSavedStarGiftUser, ReactionPaid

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


def _gift_value(gifts: list) -> int:
    return sum(int(getattr(g, "convert_stars", 0) or 0) for g in gifts)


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
        await _save_stats(aid, amount=amount, gifts_count=len(gifts), gifts_stars=value)
        return "ok", f"{amount} stars · {len(gifts)} gift(s) ({value}★)"

    return StreamingResponse(bulk_stream(accounts, _do), media_type="application/x-ndjson")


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
        for gift in gifts:
            stars = int(getattr(gift, "convert_stars", 0) or 0)
            msg_id = getattr(gift, "msg_id", None)
            if stars <= 0 or not msg_id:
                skipped += 1
                continue
            try:
                await cli(ConvertStarGiftRequest(stargift=InputSavedStarGiftUser(msg_id=msg_id)))
                converted += 1
                earned += stars
            except Exception:  # noqa: BLE001 - keep the rest going
                skipped += 1
            await asyncio.sleep(0.25)

        if converted == 0:
            raise ValueError(
                f"Nothing to convert ({skipped} gift(s) cannot become stars, e.g. unique gifts)"
            )

        status = await cli(GetStarsStatusRequest(peer=InputPeerSelf()))
        amount = _balance_of(status)
        remaining = await _saved_gifts(cli)
        await _save_stats(
            aid,
            amount=amount,
            gifts_count=len(remaining),
            gifts_stars=_gift_value(remaining),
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
        await cli(SendReactionRequest(
            peer=entity,
            msg_id=msg_id,
            reaction=[ReactionPaid()],
        ))
        return "ok", "paid reaction sent"

    return StreamingResponse(bulk_stream(accounts, _do), media_type="application/x-ndjson")
