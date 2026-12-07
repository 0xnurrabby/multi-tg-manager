from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select, func, delete, or_
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timedelta
import asyncio
import json
import logging
import tempfile
from pathlib import Path

from ..db import get_db, AsyncSessionLocal
from ..models import Account, SecurityMessage, PendingLogin, GoneAccount
from ..schemas import (
    AccountOut, GoneAccountOut, StatsOut, SendCodeIn, SignInIn,
    QrStartOut, QrPollIn, QrSubmit2faIn, RemoveAllAccountsIn, ScanConnectionsIn,
)
from ..tg_manager import manager, record_gone_account
from ..auth import verify_app_password
from ..utils import friendly_error

router = APIRouter(prefix="/api", tags=["accounts"])
log = logging.getLogger("accounts")


async def _account_to_out(acc: Account, db: AsyncSession, unread: int | None = None) -> AccountOut:
    if unread is None:
        unread = await db.scalar(
            select(func.count(SecurityMessage.id)).where(
                SecurityMessage.account_id == acc.id, SecurityMessage.is_read == False  # noqa: E712
            )
        )
    return AccountOut(
        id=acc.id,
        phone=acc.phone,
        tg_user_id=acc.tg_user_id,
        first_name=acc.first_name,
        last_name=acc.last_name,
        username=acc.username,
        bio=acc.bio,
        status=acc.status,
        has_2fa=acc.has_2fa,
        login_email_pattern=acc.login_email_pattern or "",
        login_email_address=acc.login_email_address or "",
        recovery_email=acc.recovery_email or "",
        email_checked_at=acc.email_checked_at,
        stars_balance=acc.stars_balance or 0,
        stars_checked_at=acc.stars_checked_at,
        gifts_count=acc.gifts_count or 0,
        gifts_stars=acc.gifts_stars or 0,
        gifts_convertible=acc.gifts_convertible or 0,
        gifts_checked_at=acc.gifts_checked_at,
        sell_source=acc.sell_source or "",
        tdata_done_at=acc.tdata_done_at,
        is_online=acc.is_online,
        last_seen=acc.last_seen,
        unread_security=unread or 0,
        created_at=acc.created_at,
        tg_since=acc.tg_since,
    )


def _account_fallback(acc: Account) -> AccountOut:
    return AccountOut(
        id=acc.id,
        phone=acc.phone,
        tg_user_id=acc.tg_user_id,
        first_name=acc.first_name,
        last_name=acc.last_name,
        username=acc.username,
        bio=acc.bio,
        status=acc.status,
        has_2fa=acc.has_2fa,
        login_email_pattern=acc.login_email_pattern or "",
        login_email_address=acc.login_email_address or "",
        recovery_email=acc.recovery_email or "",
        email_checked_at=acc.email_checked_at,
        stars_balance=acc.stars_balance or 0,
        stars_checked_at=acc.stars_checked_at,
        gifts_count=acc.gifts_count or 0,
        gifts_stars=acc.gifts_stars or 0,
        gifts_convertible=acc.gifts_convertible or 0,
        gifts_checked_at=acc.gifts_checked_at,
        sell_source=acc.sell_source or "",
        tdata_done_at=acc.tdata_done_at,
        is_online=acc.is_online,
        last_seen=acc.last_seen,
        unread_security=0,
        created_at=acc.created_at,
        tg_since=acc.tg_since,
    )


@router.get("/accounts", response_model=list[AccountOut])
async def list_accounts(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(Account).order_by(Account.id))
    accounts = list(res.scalars().all())
    unread_res = await db.execute(
        select(SecurityMessage.account_id, func.count(SecurityMessage.id))
        .where(SecurityMessage.is_read == False)  # noqa: E712
        .group_by(SecurityMessage.account_id)
    )
    unread = {aid: count for aid, count in unread_res.all()}
    return [
        await _account_to_out(acc, db, unread.get(acc.id, 0))
        for acc in accounts
    ]


@router.post("/accounts/remove_all")
async def remove_all_accounts(body: RemoveAllAccountsIn, db: AsyncSession = Depends(get_db)):
    if not verify_app_password(body.password):
        raise HTTPException(400, "Wrong password")

    res = await db.execute(select(Account).order_by(Account.id))
    accounts = list(res.scalars().all())
    removed = 0
    for acc in accounts:
        if acc.status != "banned":
            await record_gone_account(db, acc, "removed")
        await manager.remove_account_instance(acc)
        await db.delete(acc)
        removed += 1
    await db.commit()
    return {"ok": True, "removed": removed}


@router.post("/accounts/remove_disconnected")
async def remove_disconnected_accounts(db: AsyncSession = Depends(get_db)):
    """Delete every account that is not connected any more (not banned)."""
    res = await db.execute(
        select(Account).where(Account.status.notin_(["connected", "banned"]))
    )
    accounts = list(res.scalars().all())
    for acc in accounts:
        try:
            await record_gone_account(db, acc, "removed")
        except Exception:
            pass
        try:
            await manager.remove_account_instance(acc)
        except Exception:
            pass
        await db.delete(acc)
    if accounts:
        await db.commit()
    return {"ok": True, "removed": len(accounts)}


@router.post("/accounts/scan_connections")
async def scan_connections(body: ScanConnectionsIn, db: AsyncSession = Depends(get_db)):
    """Really connect every account and rewrite its status.

    Stale "connected" rows (client lost) become "disconnected", so the existing
    Remove disconnected action can clean them out.
    """
    query = select(Account)
    if body.account_ids:
        query = query.where(Account.id.in_(body.account_ids))
    res = await db.execute(query.order_by(Account.id))
    rows = list(res.scalars().all())
    if not rows:
        raise HTTPException(400, "No accounts to scan")

    total = len(rows)
    names = {
        a.id: (f"{a.first_name or ''} {a.last_name or ''}".strip() or a.phone)
        for a in rows
    }
    queue: asyncio.Queue = asyncio.Queue()
    sem = asyncio.Semaphore(20)

    async def one(acc: Account):
        async with sem:
            status, detail = "failed", "not connected"
            try:
                cli = manager.get(acc.id)
                if cli is None:
                    cli = await asyncio.wait_for(
                        manager.start_client(acc, sync_profile=False, backfill=False),
                        timeout=30,
                    )
                elif not cli.is_connected():
                    await asyncio.wait_for(cli.connect(), timeout=30)
                    if not await cli.is_user_authorized():
                        raise RuntimeError("not authorized")
                if cli and cli.is_connected():
                    status, detail = "ok", "connected"
            except asyncio.TimeoutError:
                detail = "timeout"
            except Exception as exc:  # noqa: BLE001 - reported per account
                detail = str(exc)[:140] or type(exc).__name__

            try:
                async with AsyncSessionLocal() as session:
                    row = await session.get(Account, acc.id)
                    if row:
                        row.status = "connected" if status == "ok" else "disconnected"
                        await session.commit()
            except Exception:  # noqa: BLE001 - keep scanning
                pass
            await queue.put({"id": acc.id, "status": status, "detail": detail})

    tasks = [asyncio.create_task(one(acc)) for acc in rows]

    async def gen():
        finished = connected = failed = 0
        while finished < total:
            item = await queue.get()
            finished += 1
            if item["status"] == "ok":
                connected += 1
            else:
                failed += 1
            yield json.dumps({
                "type": "progress",
                "total": total,
                "current": finished,
                "success": connected,
                "failed": failed,
                "skipped": 0,
                "pending": total - finished,
                "account_name": names.get(item["id"], ""),
                "status": item["status"],
                "detail": item["detail"],
            }) + "\n"
        yield json.dumps({
            "type": "done",
            "total": total,
            "success": connected,
            "failed": failed,
            "skipped": 0,
            "pending": 0,
            "not_connected": failed,
        }) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@router.get("/accounts/{account_id}", response_model=AccountOut)
async def get_account(account_id: int, db: AsyncSession = Depends(get_db)):
    acc = await db.get(Account, account_id)
    if not acc:
        raise HTTPException(404, "Account not found")
    return await _account_to_out(acc, db)


@router.delete("/accounts/{account_id}")
async def delete_account(account_id: int, db: AsyncSession = Depends(get_db)):
    acc = await db.get(Account, account_id)
    if not acc:
        raise HTTPException(404, "Account not found")
    # Tombstone the departing account so it shows in Gone/Banned history. Skip
    # if it's already banned — that was logged at the ban transition (no dupes).
    if acc.status != "banned":
        await record_gone_account(db, acc, "removed")
    await manager.remove_account_instance(acc)
    await db.delete(acc)
    await db.commit()
    return {"ok": True}


@router.get("/gone_accounts", response_model=list[GoneAccountOut])
async def list_gone_accounts(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(GoneAccount).order_by(GoneAccount.gone_at.desc()))
    return res.scalars().all()


@router.delete("/gone_accounts")
async def clear_gone_accounts(db: AsyncSession = Depends(get_db)):
    await db.execute(delete(GoneAccount))
    await db.commit()
    return {"ok": True}


@router.delete("/gone_accounts/{gid}")
async def delete_gone_account(gid: int, db: AsyncSession = Depends(get_db)):
    g = await db.get(GoneAccount, gid)
    if g:
        await db.delete(g)
        await db.commit()
    return {"ok": True}


@router.get("/stats", response_model=StatsOut)
async def stats(db: AsyncSession = Depends(get_db)):
    total = await db.scalar(select(func.count(Account.id))) or 0
    connected = await db.scalar(select(func.count(Account.id)).where(Account.status == "connected")) or 0
    banned = await db.scalar(select(func.count(Account.id)).where(Account.status == "banned")) or 0
    with_2fa = await db.scalar(select(func.count(Account.id)).where(Account.has_2fa == True)) or 0  # noqa: E712
    with_email = await db.scalar(
        select(func.count(Account.id)).where(
            Account.login_email_pattern.is_not(None),
            Account.login_email_pattern != "",
        )
    ) or 0
    unread = await db.scalar(select(func.count(SecurityMessage.id)).where(SecurityMessage.is_read == False)) or 0  # noqa: E712
    reset_cutoff = datetime.utcnow() - timedelta(days=8)
    reset_requests = await db.scalar(
        select(func.count(SecurityMessage.id)).where(
            SecurityMessage.received_at >= reset_cutoff,
            or_(
                SecurityMessage.message_text.ilike("%reset account%"),
                SecurityMessage.message_text.ilike("%cancel the deletion%"),
            ),
            or_(
                SecurityMessage.action_status.is_(None),
                SecurityMessage.action_status == "",
            ),
        )
    ) or 0
    return StatsOut(
        total=total, connected=connected, banned=banned, with_2fa=with_2fa,
        with_email=with_email, unread_security=unread,
        reset_requests=reset_requests,
    )


# ----- Auth -----
@router.post("/auth/send_code")
async def send_code(body: SendCodeIn):
    async with AsyncSessionLocal() as db:
        exists = await db.scalar(select(Account).where(Account.phone == body.phone))
        if exists:
            raise HTTPException(400, "This phone is already added. Remove the old account first.")
    try:
        await asyncio.wait_for(manager.send_code(body.phone), timeout=90)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Telegram took too long to respond. Try again.")
    except Exception as e:
        raise HTTPException(400, f"send_code failed: {e}")
    return {"ok": True}


async def _persist_account(db: AsyncSession, phone: str, me) -> Account:
    res = await db.execute(select(Account).where(Account.phone == phone))
    acc = res.scalar_one_or_none()
    if acc and manager.get(acc.id):
        await manager.stop_client(acc.id)
    session_file = await manager.promote_phone_session(phone, me)
    if not acc:
        acc = Account(
            phone=phone,
            tg_user_id=me.id,
            first_name=me.first_name or "",
            last_name=me.last_name or "",
            username=me.username or "",
            session_file=session_file,
            status="connected",
        )
        db.add(acc)
    else:
        acc.tg_user_id = me.id
        acc.first_name = me.first_name or ""
        acc.last_name = me.last_name or ""
        acc.username = me.username or ""
        acc.session_file = session_file
        acc.status = "connected"
    await db.commit()
    await db.refresh(acc)
    try:
        await manager.start_client(acc)
    except Exception:
        pass
    return acc


def _import_error(e: Exception) -> str:
    if type(e).__name__ == "RuntimeError":
        return str(e) or "Import failed"
    return friendly_error(e)


@router.post("/auth/import_sessions")
async def import_sessions(files: list[UploadFile] = File(...)):
    if not files:
        raise HTTPException(400, "No session files uploaded")

    async def one(upload: UploadFile, idx: int) -> dict:
        filename = upload.filename or f"session_{idx}.session"
        row = {
            "filename": filename,
            "phone": "",
            "name": "",
            "account_id": None,
            "status": "failed",
            "detail": "",
        }
        temp_base = ""
        promoted = False
        try:
            if not filename.lower().endswith(".session"):
                row["status"] = "skipped"
                row["detail"] = "Only .session files can be imported"
                return row
            data = await upload.read()
            if not data:
                row["status"] = "skipped"
                row["detail"] = "File is empty"
                return row
            with tempfile.NamedTemporaryFile(prefix="mtm_import_", suffix=".session", delete=False) as tmp:
                tmp.write(data)
                temp_base = str(Path(tmp.name).with_suffix(""))

            async with manager._import_sem:
                me, phone = await manager.inspect_imported_session(temp_base)
            row["phone"] = phone
            row["name"] = f"{me.first_name or ''} {me.last_name or ''}".strip() or phone

            async with manager._import_db_lock:
                async with AsyncSessionLocal() as db:
                    res = await db.execute(select(Account).where(Account.phone == phone))
                    acc = res.scalar_one_or_none()
                    replacing = bool(acc)
                    if acc and manager.get(acc.id):
                        await manager.stop_client(acc.id)
                    session_file = await manager.promote_imported_session(temp_base, phone, me)
                    promoted = True
                    if not acc:
                        acc = Account(
                            phone=phone,
                            tg_user_id=me.id,
                            first_name=me.first_name or "",
                            last_name=me.last_name or "",
                            username=me.username or "",
                            session_file=session_file,
                            status="connected",
                        )
                        db.add(acc)
                    else:
                        acc.tg_user_id = me.id
                        acc.first_name = me.first_name or ""
                        acc.last_name = me.last_name or ""
                        acc.username = me.username or ""
                        acc.session_file = session_file
                        acc.status = "connected"
                    await db.commit()
                    await db.refresh(acc)
                    row["account_id"] = acc.id
                    row["status"] = "ok"
                    row["detail"] = (
                        "Updated existing account" if replacing else "Imported"
                    ) + "; connecting in background"
                    manager._schedule_client_start(acc)
            return row
        except Exception as e:
            row["status"] = "failed"
            row["detail"] = _import_error(e)
            return row
        finally:
            if temp_base and not promoted:
                manager._remove_session_files(temp_base)

    results = await asyncio.gather(*(one(upload, i) for i, upload in enumerate(files, start=1)))
    success = sum(1 for r in results if r.get("status") == "ok")
    failed = sum(1 for r in results if r.get("status") == "failed")
    skipped = sum(1 for r in results if r.get("status") == "skipped")
    return {
        "ok": True,
        "total": len(files),
        "success": success,
        "failed": failed,
        "skipped": skipped,
        "results": results,
    }


@router.post("/auth/sync_sessions_folder")
async def sync_sessions_folder():
    return await manager.sync_session_folder(force=True)


@router.post("/auth/sign_in")
async def sign_in(body: SignInIn, db: AsyncSession = Depends(get_db)):
    """Step 1: submit the SMS code. If 2FA is enabled, returns
    {"needs_2fa": true} with HTTP 200 (NOT 401, which would log the user out)."""
    try:
        me, needs_2fa = await asyncio.wait_for(
            manager.submit_code(body.phone, body.code), timeout=45
        )
    except asyncio.TimeoutError:
        raise HTTPException(504, "Telegram took too long. Try again.")
    except Exception as e:
        raise HTTPException(400, f"sign_in failed: {e}")

    if needs_2fa:
        return {"needs_2fa": True}

    try:
        acc = await _persist_account(db, body.phone, me)
    except Exception as e:
        log.exception("sign_in persist failed for %s", body.phone)
        res = await db.execute(select(Account).where(Account.phone == body.phone))
        acc = res.scalar_one_or_none()
        if not acc:
            raise HTTPException(400, f"sign_in failed: {e}")
    try:
        out = await _account_to_out(acc, db)
    except Exception:
        log.exception("sign_in response build failed for %s", body.phone)
        out = _account_fallback(acc)
    return {"needs_2fa": False, "account": out.model_dump(mode="json")}


@router.post("/auth/sign_in_2fa")
async def sign_in_2fa(body: SignInIn, db: AsyncSession = Depends(get_db)):
    """Step 2: submit 2FA password. Phone is the same one passed to /sign_in earlier."""
    if not body.password:
        raise HTTPException(400, "password required")
    try:
        me = await asyncio.wait_for(
            manager.submit_2fa(body.phone, body.password), timeout=45
        )
    except asyncio.TimeoutError:
        raise HTTPException(504, "Telegram took too long. Try again.")
    except Exception as e:
        # Likely wrong password. Keep pending session alive so user can retry.
        msg = str(e)
        if "PASSWORD" in msg.upper() or "password" in msg:
            raise HTTPException(400, "Wrong 2FA password")
        raise HTTPException(400, f"2FA failed: {e}")

    try:
        acc = await _persist_account(db, body.phone, me)
    except Exception as e:
        log.exception("sign_in_2fa persist failed for %s", body.phone)
        res = await db.execute(select(Account).where(Account.phone == body.phone))
        acc = res.scalar_one_or_none()
        if not acc:
            raise HTTPException(400, f"2FA failed: {e}")
    try:
        out = await _account_to_out(acc, db)
    except Exception:
        log.exception("sign_in_2fa response build failed for %s", body.phone)
        out = _account_fallback(acc)
    return {"account": out.model_dump(mode="json")}


@router.post("/auth/cancel")
async def auth_cancel(body: SendCodeIn):
    await manager.cancel_pending(body.phone)
    return {"ok": True}


# ----- QR Auth -----
@router.post("/auth/qr/start", response_model=QrStartOut)
async def qr_start():
    try:
        info = await asyncio.wait_for(manager.qr_start(), timeout=45)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Telegram took too long. Try again.")
    except Exception as e:
        raise HTTPException(400, f"qr_start failed: {e}")
    return info


@router.post("/auth/qr/recreate", response_model=QrStartOut)
async def qr_recreate(body: QrPollIn):
    try:
        info = await asyncio.wait_for(manager.qr_recreate(body.qr_id), timeout=45)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Telegram took too long. Try again.")
    except Exception as e:
        raise HTTPException(400, f"qr_recreate failed: {e}")
    return info


@router.post("/auth/qr/poll")
async def qr_poll(body: QrPollIn, db: AsyncSession = Depends(get_db)):
    """Poll the QR session. Possible response shapes:
      {"state": "waiting"}
      {"state": "needs_2fa"}
      {"state": "expired"}
      {"state": "error", "error": "..."}
      {"state": "authorized", "account": {...}}  -- account persisted
    """
    status = await manager.qr_status(body.qr_id)
    if status.get('state') != 'authorized':
        return status
    return await _finalize_qr(body.qr_id, db)


@router.post("/auth/qr/sign_in_2fa")
async def qr_sign_in_2fa(body: QrSubmit2faIn, db: AsyncSession = Depends(get_db)):
    if not body.password:
        raise HTTPException(400, "password required")
    try:
        await asyncio.wait_for(
            manager.qr_submit_2fa(body.qr_id, body.password), timeout=45
        )
    except asyncio.TimeoutError:
        raise HTTPException(504, "Telegram took too long. Try again.")
    except Exception as e:
        msg = str(e)
        if "PASSWORD" in msg.upper() or "password" in msg:
            raise HTTPException(400, "Wrong 2FA password")
        raise HTTPException(400, f"2FA failed: {e}")
    return await _finalize_qr(body.qr_id, db)


@router.post("/auth/qr/cancel")
async def qr_cancel(body: QrPollIn):
    await manager.qr_cancel(body.qr_id)
    return {"ok": True}


async def _finalize_qr(qr_id: str, db: AsyncSession):
    """Promote QR-temp session to phone-keyed session, persist account row,
    start a long-lived client. Returns the response payload for poll/2fa."""
    me, _temp_cli, _temp_path = await manager.qr_finalize(qr_id)
    if not me:
        raise HTTPException(400, "Could not read user info from Telegram")
    phone = me.phone
    if not phone:
        raise HTTPException(400, "Telegram did not return a phone number for this user")
    phone = phone if phone.startswith('+') else f"+{phone}"

    res = await db.execute(select(Account).where(Account.phone == phone))
    existing = res.scalar_one_or_none()
    if existing and manager.get(existing.id):
        await manager.stop_client(existing.id)

    # Move temp session file to canonical acc_<phone>.session, disconnect temp client
    await manager.qr_promote_to_phone(qr_id, phone)

    acc = await _persist_account(db, phone, me)
    out = await _account_to_out(acc, db)
    return {"state": "authorized", "account": out.model_dump(mode="json")}
