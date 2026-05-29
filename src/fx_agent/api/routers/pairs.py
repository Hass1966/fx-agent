from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ...constants import MAJOR_USD_PAIRS, pip_size
from ...db.models import Pair
from ..deps import SessionDep

router = APIRouter(prefix="/pairs", tags=["pairs"])


class PairOut(BaseModel):
    symbol: str
    base_ccy: str
    quote_ccy: str
    active: bool
    display_name: str | None = None
    pip_size: float = 0.0001


class PairCreate(BaseModel):
    symbol: str = Field(..., min_length=5, max_length=16)
    active: bool = True
    display_name: str | None = None


@router.get("", response_model=list[PairOut])
async def list_pairs(session: SessionDep) -> list[PairOut]:
    rows = (await session.execute(select(Pair))).scalars().all()
    return [
        PairOut(
            symbol=p.symbol,
            base_ccy=p.base_ccy,
            quote_ccy=p.quote_ccy,
            active=p.active,
            display_name=p.display_name,
            pip_size=p.pip_size,
        )
        for p in rows
    ]


@router.post("", response_model=PairOut, status_code=201)
async def create_pair(payload: PairCreate, session: SessionDep) -> PairOut:
    sym = payload.symbol.upper().replace("/", "_")
    if "_" not in sym or len(sym.split("_")) != 2:
        raise HTTPException(400, "symbol must look like AAA_BBB")
    base, quote = sym.split("_")
    if await session.scalar(select(Pair).where(Pair.symbol == sym)):
        raise HTTPException(409, "pair already exists")
    p = Pair(
        symbol=sym,
        base_ccy=base,
        quote_ccy=quote,
        pip_size=pip_size(sym),
        active=payload.active,
        display_name=payload.display_name or f"{base}/{quote}",
    )
    session.add(p)
    await session.commit()
    return PairOut(
        symbol=p.symbol,
        base_ccy=p.base_ccy,
        quote_ccy=p.quote_ccy,
        active=p.active,
        display_name=p.display_name,
        pip_size=p.pip_size,
    )


class PairPatch(BaseModel):
    active: bool | None = None
    display_name: str | None = None


@router.patch("/{symbol}", response_model=PairOut)
async def update_pair(symbol: str, payload: PairPatch, session: SessionDep) -> PairOut:
    sym = symbol.upper()
    p = await session.scalar(select(Pair).where(Pair.symbol == sym))
    if p is None:
        raise HTTPException(404, "pair not found")
    if payload.active is not None:
        p.active = payload.active
    if payload.display_name is not None:
        p.display_name = payload.display_name
    await session.commit()
    return PairOut(
        symbol=p.symbol,
        base_ccy=p.base_ccy,
        quote_ccy=p.quote_ccy,
        active=p.active,
        display_name=p.display_name,
        pip_size=p.pip_size,
    )


@router.get("/seed-known")
async def seeded_known_pairs() -> dict[str, list[str]]:
    return {"majors": list(MAJOR_USD_PAIRS)}
