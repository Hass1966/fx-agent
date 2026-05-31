from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, text as sql_text

from ...db.models import Decision, DecisionStep, ReasoningLog
from ..deps import SessionDep

router = APIRouter(prefix="/decisions", tags=["decisions"])


class StepOut(BaseModel):
    agent: str
    started_at: datetime
    finished_at: datetime
    inputs: dict | None
    outputs: dict | None
    error: str | None


class DecisionOut(BaseModel):
    id: int
    ts: datetime
    pair: str
    outcome: str
    side: str | None
    confidence: float | None
    rationale: str | None
    requested_units: int | None
    risk_gbp: float | None
    mode: str
    approved_by: str | None
    risk_reason: str | None = None      # NEW — joined from risk decision_step
    steps: list[StepOut] = []
    reasoning: list[dict] = []


@router.get("", response_model=list[DecisionOut])
async def list_decisions(
    session: SessionDep,
    pair: str | None = None,
    outcome: str | None = None,
    risk_reason: str | None = None,
    limit: int = 100,
) -> list[DecisionOut]:
    """
    Returns recent decisions, each annotated with the Risk agent's
    `risk_reason` so the dashboard can show *why* something was rejected
    without a second round-trip.
    """
    q = select(Decision).order_by(Decision.ts.desc()).limit(limit * 3 if risk_reason else limit)
    if pair:
        q = q.where(Decision.pair == pair)
    if outcome:
        q = q.where(Decision.outcome == outcome)
    rows = (await session.execute(q)).scalars().all()
    if not rows:
        return []

    # Bulk fetch the risk_reason for these decision ids in one query.
    ids = [d.id for d in rows]
    reason_rows = (
        await session.execute(
            select(
                DecisionStep.decision_id,
                DecisionStep.outputs["risk_reason"].astext.label("reason"),
            )
            .where(
                DecisionStep.decision_id.in_(ids),
                DecisionStep.agent == "risk",
                DecisionStep.outputs["risk_reason"].astext.is_not(None),
            )
        )
    ).all()
    reason_by_did = {did: r for did, r in reason_rows if r}

    out: list[DecisionOut] = []
    for d in rows:
        reason = reason_by_did.get(d.id)
        if risk_reason and reason != risk_reason:
            continue
        out.append(DecisionOut(
            id=d.id, ts=d.ts, pair=d.pair, outcome=d.outcome, side=d.side,
            confidence=d.confidence, rationale=d.rationale,
            requested_units=d.requested_units, risk_gbp=d.risk_gbp,
            mode=d.mode, approved_by=d.approved_by,
            risk_reason=reason,
        ))
        if len(out) >= limit:
            break
    return out


@router.get("/{decision_id}", response_model=DecisionOut)
async def get_decision(decision_id: int, session: SessionDep) -> DecisionOut:
    d = await session.scalar(select(Decision).where(Decision.id == decision_id))
    if d is None:
        raise HTTPException(404, "decision not found")
    steps = (
        await session.execute(
            select(DecisionStep)
            .where(DecisionStep.decision_id == decision_id)
            .order_by(DecisionStep.id)
        )
    ).scalars().all()
    reasoning = (
        await session.execute(
            select(ReasoningLog)
            .where(ReasoningLog.decision_id == decision_id)
            .order_by(ReasoningLog.id)
        )
    ).scalars().all()
    return DecisionOut(
        id=d.id, ts=d.ts, pair=d.pair, outcome=d.outcome, side=d.side,
        confidence=d.confidence, rationale=d.rationale,
        requested_units=d.requested_units, risk_gbp=d.risk_gbp,
        mode=d.mode, approved_by=d.approved_by,
        steps=[
            StepOut(
                agent=s.agent, started_at=s.started_at, finished_at=s.finished_at,
                inputs=s.inputs, outputs=s.outputs, error=s.error,
            )
            for s in steps
        ],
        reasoning=[{"kind": r.kind, "ts": r.ts, "payload": r.payload} for r in reasoning],
    )


class ApprovePayload(BaseModel):
    approved_by: str
    note: str | None = None


@router.post("/{decision_id}/approve")
async def approve_decision(
    decision_id: int, payload: ApprovePayload, session: SessionDep
) -> dict[str, str]:
    """Supervised-mode approval handshake.

    The agent staged a decision (OPEN) while in supervised mode. This
    endpoint marks it approved and (later) the execution job can dispatch.
    For now we just record approval; full broker submit from supervised
    approval is deferred to a manual run of `fx agent execute-decision`.
    """
    d = await session.scalar(select(Decision).where(Decision.id == decision_id))
    if d is None:
        raise HTTPException(404, "decision not found")
    if d.outcome != "OPEN":
        raise HTTPException(409, f"decision not in OPEN-pending state (was {d.outcome})")
    d.approved_by = payload.approved_by
    if payload.note:
        d.rationale = f"{d.rationale or ''} | approved: {payload.note}"
    await session.commit()
    return {"status": "approved", "decision_id": str(decision_id)}
