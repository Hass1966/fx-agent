from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from ...db.models import EquityPoint, Position
from ..deps import SessionDep

router = APIRouter(prefix="/positions", tags=["positions"])


class PositionOut(BaseModel):
    id: int
    pair: str
    side: str
    units: int
    entry_price: float
    stop_loss: float | None
    take_profit: float | None
    opened_at: datetime
    closed_at: datetime | None
    exit_price: float | None
    status: str
    realised_gbp: float | None
    unrealised_gbp: float | None


@router.get("", response_model=list[PositionOut])
async def list_positions(session: SessionDep, status: str | None = None) -> list[PositionOut]:
    q = select(Position).order_by(Position.opened_at.desc()).limit(200)
    if status:
        q = q.where(Position.status == status.upper())
    rows = (await session.execute(q)).scalars().all()
    return [
        PositionOut(
            id=p.id, pair=p.pair, side=p.side, units=p.units,
            entry_price=p.entry_price, stop_loss=p.stop_loss, take_profit=p.take_profit,
            opened_at=p.opened_at, closed_at=p.closed_at, exit_price=p.exit_price,
            status=p.status, realised_gbp=p.realised_gbp, unrealised_gbp=p.unrealised_gbp,
        )
        for p in rows
    ]


class EquityOut(BaseModel):
    ts: datetime
    equity_gbp: float
    cash_gbp: float
    open_pnl_gbp: float
    realised_pnl_today_gbp: float
    drawdown_pct: float


@router.get("/equity", response_model=list[EquityOut])
async def equity_curve(session: SessionDep, limit: int = 500) -> list[EquityOut]:
    rows = (
        await session.execute(
            select(EquityPoint).order_by(EquityPoint.ts.desc()).limit(limit)
        )
    ).scalars().all()
    return [
        EquityOut(
            ts=e.ts, equity_gbp=e.equity_gbp, cash_gbp=e.cash_gbp,
            open_pnl_gbp=e.open_pnl_gbp,
            realised_pnl_today_gbp=e.realised_pnl_today_gbp,
            drawdown_pct=e.drawdown_pct,
        )
        for e in reversed(rows)
    ]
