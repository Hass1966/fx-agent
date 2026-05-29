from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from ...config import get_settings
from ...db.engine import get_session
from ...db.models import RiskConfig

router = APIRouter(prefix="/mode", tags=["mode"])

_MODE_KEY = "agent_mode_override"


class ModeOut(BaseModel):
    mode: str


@router.get("", response_model=ModeOut)
async def get_mode() -> ModeOut:
    """Active mode is the DB override if present, else `.env` default."""
    async with get_session() as session:
        row = await session.scalar(select(RiskConfig).where(RiskConfig.key == _MODE_KEY))
    if row is not None:
        return ModeOut(mode=str(row.value))
    return ModeOut(mode=get_settings().agent_mode)


class ModePatch(BaseModel):
    mode: str


@router.put("", response_model=ModeOut)
async def set_mode(payload: ModePatch) -> ModeOut:
    if payload.mode not in {"supervised", "autonomous"}:
        raise HTTPException(400, "mode must be supervised|autonomous")
    async with get_session() as session:
        row = await session.scalar(select(RiskConfig).where(RiskConfig.key == _MODE_KEY))
        if row is None:
            row = RiskConfig(key=_MODE_KEY, value=payload.mode,
                             description="UI override for AGENT_MODE; takes precedence over env")
            session.add(row)
        else:
            row.value = payload.mode
        await session.commit()
    return ModeOut(mode=payload.mode)
