"""API for the Report tab (mass reporting with proxies and safety controls)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from .. import reporting
from ..db import get_db
from ..schemas import ReportProxyTestIn, ReportProviderIn, ReportStartIn

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.post("/proxy/test")
async def proxy_test(body: ReportProxyTestIn):
    try:
        results = await reporting.test_proxies(
            body.proxies, template=body.template, limit=50, concurrency=5,
        )
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"results": results}


@router.get("/provider")
async def get_provider():
    return await reporting.get_provider_config()


@router.put("/provider")
async def save_provider(body: ReportProviderIn):
    try:
        return await reporting.save_provider_config(body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/provider/test")
async def test_provider():
    try:
        return await reporting.test_provider()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"Gateway test failed: {str(exc)[:180]}") from exc



@router.post("/start")
async def start_report(body: ReportStartIn, db: AsyncSession = Depends(get_db)):
    try:
        return await reporting.start_campaign(db, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/runs/{run_id}")
async def get_run(
    run_id: str,
    log_limit: int = Query(300, ge=1, le=1000),
):
    snapshot = await reporting.snapshot_for(run_id, log_limit=log_limit)
    if snapshot is None:
        raise HTTPException(404, "Report run not found")
    return snapshot


@router.post("/runs/{run_id}/pause")
async def pause_run(run_id: str):
    run = reporting.get_run(run_id)
    if run is None:
        raise HTTPException(404, "Report run not found")
    run.pause()
    await reporting.set_campaign_status(run.campaign_id, run.status, run.breaker)
    return run.snapshot()


@router.post("/runs/{run_id}/resume")
async def resume_run(run_id: str):
    run = reporting.get_run(run_id)
    if run is None:
        raise HTTPException(404, "Report run not found")
    run.resume()
    await reporting.set_campaign_status(run.campaign_id, run.status, run.breaker)
    return run.snapshot()


@router.post("/runs/{run_id}/stop")
async def stop_run(run_id: str):
    run = reporting.get_run(run_id)
    if run is None:
        raise HTTPException(404, "Report run not found")
    run.stop()
    await reporting.set_campaign_status(run.campaign_id, run.status, run.breaker)
    return run.snapshot()


@router.get("/history")
async def history(limit: int = Query(50, ge=1, le=200)):
    return await reporting.list_campaigns(limit=limit)


@router.get("/cooldowns")
async def cooldowns():
    return await reporting.list_cooldowns()


@router.delete("/cooldowns/{account_id}")
async def clear_cooldown(account_id: int):
    removed = await reporting.clear_cooldown(account_id)
    if not removed:
        raise HTTPException(404, "No cooldown for that account")
    return {"ok": True}


@router.get("/target_history")
async def target_history(
    target: str = Query(..., min_length=1),
    limit: int = Query(200, ge=1, le=500),
):
    try:
        return await reporting.target_history(target, limit=limit)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
