from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from ..deps import SessionDep

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(session: SessionDep) -> dict[str, str]:
    await session.execute(text("SELECT 1"))
    return {"status": "ready"}


@router.get("/api/v1/health/overnight")
async def overnight_report() -> dict[str, Any]:
    """Returns the latest overnight health report (or 404 if none yet)."""
    from ...health.overnight import load_latest_report

    rep = load_latest_report()
    if rep is None:
        raise HTTPException(404, "no overnight report on disk yet")
    return rep


@router.post("/api/v1/health/overnight/run")
async def overnight_run() -> dict[str, Any]:
    """Trigger the overnight health check on demand (the dashboard 'run' button)."""
    from ...health.overnight import run_overnight_check

    report = await run_overnight_check(alert_on_critical=False)
    return report.as_dict()
