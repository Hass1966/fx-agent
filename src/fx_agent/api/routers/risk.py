from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from ...db.models import DrawdownState, KillSwitchState, RiskConfig, RiskEvent
from ...risk.circuit_breaker import CircuitBreaker
from ..deps import SessionDep

router = APIRouter(prefix="/risk", tags=["risk"])


class RiskLimitOut(BaseModel):
    key: str
    value: Any
    description: str | None


@router.get("/limits", response_model=list[RiskLimitOut])
async def get_limits(session: SessionDep) -> list[RiskLimitOut]:
    rows = (await session.execute(select(RiskConfig))).scalars().all()
    return [RiskLimitOut(key=r.key, value=r.value, description=r.description) for r in rows]


class RiskLimitPatch(BaseModel):
    value: Any


@router.put("/limits/{key}", response_model=RiskLimitOut)
async def set_limit(key: str, payload: RiskLimitPatch, session: SessionDep) -> RiskLimitOut:
    r = await session.scalar(select(RiskConfig).where(RiskConfig.key == key))
    if r is None:
        r = RiskConfig(key=key, value=payload.value, description=None)
        session.add(r)
    else:
        r.value = payload.value
    await session.commit()
    return RiskLimitOut(key=r.key, value=r.value, description=r.description)


class DrawdownOut(BaseModel):
    state: str
    daily_dd_pct: float
    monthly_dd_pct: float


@router.get("/drawdown", response_model=DrawdownOut)
async def drawdown(session: SessionDep) -> DrawdownOut:
    row = await session.scalar(select(DrawdownState).where(DrawdownState.id == 1))
    if row is None:
        return DrawdownOut(state="NORMAL", daily_dd_pct=0.0, monthly_dd_pct=0.0)
    return DrawdownOut(
        state=row.state, daily_dd_pct=row.daily_dd_pct, monthly_dd_pct=row.monthly_dd_pct
    )


class KillSwitchOut(BaseModel):
    active: bool
    triggered_at: datetime | None
    reason: str | None
    requires_manual_reenable: bool


@router.get("/kill-switch", response_model=KillSwitchOut)
async def get_kill_switch(session: SessionDep) -> KillSwitchOut:
    row = await session.scalar(select(KillSwitchState).where(KillSwitchState.id == 1))
    if row is None:
        return KillSwitchOut(
            active=False, triggered_at=None, reason=None, requires_manual_reenable=True
        )
    return KillSwitchOut(
        active=row.active,
        triggered_at=row.triggered_at,
        reason=row.reason,
        requires_manual_reenable=row.requires_manual_reenable,
    )


class KillSwitchPatch(BaseModel):
    action: str    # "reset" | "trip"
    reason: str | None = None


@router.post("/kill-switch", response_model=KillSwitchOut)
async def patch_kill_switch(payload: KillSwitchPatch, session: SessionDep) -> KillSwitchOut:
    breaker = CircuitBreaker()
    if payload.action == "trip":
        await breaker.trip(reason=payload.reason or "manual trip")
    elif payload.action == "reset":
        await breaker.reset(reason=payload.reason or "manual reset")
    else:
        from fastapi import HTTPException
        raise HTTPException(400, "action must be 'trip' or 'reset'")
    row = await session.scalar(select(KillSwitchState).where(KillSwitchState.id == 1))
    assert row is not None
    return KillSwitchOut(
        active=row.active,
        triggered_at=row.triggered_at,
        reason=row.reason,
        requires_manual_reenable=row.requires_manual_reenable,
    )


class RiskEventOut(BaseModel):
    ts: datetime
    kind: str
    severity: str
    pair: str | None
    message: str


@router.get("/events", response_model=list[RiskEventOut])
async def risk_events(session: SessionDep, limit: int = 100) -> list[RiskEventOut]:
    rows = (
        await session.execute(
            select(RiskEvent).order_by(RiskEvent.ts.desc()).limit(limit)
        )
    ).scalars().all()
    return [
        RiskEventOut(
            ts=r.ts, kind=r.kind, severity=r.severity, pair=r.pair, message=r.message,
        )
        for r in rows
    ]
