"""Telegram Stars: cached balances per account and paid reactions.

Balances come from ``payments.GetStarsStatus`` and are cached on the account
row, so the dashboard can show a total without hitting Telegram on every page
load. Sending stars is only possible where Telegram allows it: a *paid
reaction* on a channel post that enabled paid reactions. The channel decides
how many stars one reaction costs, so the app cannot choose an amount.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telethon.tl.functions.messages import SendReactionRequest
from telethon.tl.functions.payments import GetStarsStatusRequest
from telethon.tl.types import InputPeerSelf, ReactionPaid

from ..db import AsyncSessionLocal, get_db
from ..models import Account
from ..schemas import StarsScanIn, StarsSendIn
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


async def _save_balance(account_id: int, amount: int) -> None:
    async with AsyncSessionLocal() as session:
        acc = await session.get(Account, account_id)
        if acc:
            acc.stars_balance = amount
            acc.stars_checked_at = datetime.utcnow()
            await session.commit()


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
        await _save_balance(aid, amount)
        return "ok", f"{amount} stars"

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
