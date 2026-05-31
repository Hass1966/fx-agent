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
    signal_mode: str
    signal_mode_source: str  # "env" | "settings_default"


@router.get("", response_model=ModeOut)
async def get_mode() -> ModeOut:
    """Active execution mode + active signal source.

    Execution mode honours a DB override (`risk_config.agent_mode_override`)
    if present, falling back to the env's `AGENT_MODE`.
    Signal mode is read from env directly (no DB override yet — change via
    `.env` and restart the loop).
    """
    settings = get_settings()
    async with get_session() as session:
        row = await session.scalar(select(RiskConfig).where(RiskConfig.key == _MODE_KEY))
    mode = str(row.value) if row is not None else settings.agent_mode
    return ModeOut(
        mode=mode,
        signal_mode=settings.signal_mode,
        signal_mode_source="env",
    )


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
    settings = get_settings()
    return ModeOut(
        mode=payload.mode,
        signal_mode=settings.signal_mode,
        signal_mode_source="env",
    )
