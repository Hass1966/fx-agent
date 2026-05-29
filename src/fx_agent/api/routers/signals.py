from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from ...db.models import ModelArtifact, Prediction
from ..deps import SessionDep

router = APIRouter(prefix="/signals", tags=["signals"])


class SignalOut(BaseModel):
    ts: datetime
    pair: str
    prob_up: float
    confidence: float
    expected_return: float | None
    feature_attribution: dict
    model_id: int | None
    model_name: str | None
    model_version: str | None


@router.get("/latest", response_model=list[SignalOut])
async def latest_signals(session: SessionDep) -> list[SignalOut]:
    rows = (
        await session.execute(
            select(Prediction, ModelArtifact)
            .join(ModelArtifact, ModelArtifact.id == Prediction.model_id, isouter=True)
            .order_by(Prediction.ts.desc())
            .limit(50)
        )
    ).all()
    seen: dict[str, SignalOut] = {}
    for pred, mdl in rows:
        if pred.pair in seen:
            continue
        seen[pred.pair] = SignalOut(
            ts=pred.ts,
            pair=pred.pair,
            prob_up=pred.prob_up,
            confidence=pred.confidence,
            expected_return=pred.expected_return,
            feature_attribution=pred.feature_attribution or {},
            model_id=pred.model_id,
            model_name=mdl.name if mdl else None,
            model_version=mdl.version if mdl else None,
        )
    return list(seen.values())


@router.get("/{pair}", response_model=list[SignalOut])
async def signal_history(pair: str, session: SessionDep, limit: int = 200) -> list[SignalOut]:
    rows = (
        await session.execute(
            select(Prediction, ModelArtifact)
            .join(ModelArtifact, ModelArtifact.id == Prediction.model_id, isouter=True)
            .where(Prediction.pair == pair)
            .order_by(Prediction.ts.desc())
            .limit(limit)
        )
    ).all()
    if not rows:
        raise HTTPException(404, "no signals for pair")
    return [
        SignalOut(
            ts=p.ts, pair=p.pair, prob_up=p.prob_up, confidence=p.confidence,
            expected_return=p.expected_return,
            feature_attribution=p.feature_attribution or {},
            model_id=p.model_id, model_name=m.name if m else None,
            model_version=m.version if m else None,
        )
        for p, m in reversed(rows)
    ]
