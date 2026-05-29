from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from ...db.models import PriceBar
from ..deps import SessionDep

router = APIRouter(prefix="/prices", tags=["prices"])


class PriceBarOut(BaseModel):
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


@router.get("/{pair}", response_model=list[PriceBarOut])
async def get_prices(
    pair: str,
    session: SessionDep,
    granularity: str = "D",
    limit: int = Query(200, le=2000),
) -> list[PriceBarOut]:
    rows = (
        await session.execute(
            select(PriceBar)
            .where(PriceBar.pair == pair, PriceBar.granularity == granularity)
            .order_by(PriceBar.ts.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        PriceBarOut(
            ts=r.ts, open=r.open, high=r.high, low=r.low, close=r.close, volume=r.volume
        )
        for r in reversed(rows)
    ]
