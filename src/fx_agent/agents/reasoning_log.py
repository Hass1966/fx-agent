"""Helpers for the structured audit trail.

Every agent step writes one `decision_steps` row plus zero-or-more
`reasoning_log` rows describing internal artefacts (LLM completions,
risk rule firings, RAG hits).
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from ..db.engine import get_session
from ..metrics import agent_decisions_total
from ..db.models import Decision, DecisionStep, ReasoningLog
from ..logging_setup import get_logger

_log = get_logger(__name__)


async def create_decision(
    *,
    pair: str,
    mode: str,
    ts: datetime | None = None,
) -> int:
    async with get_session() as session:
        d = Decision(
            ts=ts or datetime.now(tz=UTC),
            pair=pair,
            outcome="HOLD",   # default; updated at end of tick
            side=None,
            confidence=None,
            rationale=None,
            mode=mode,
        )
        session.add(d)
        await session.flush()
        did = d.id
        await session.commit()
    return did


async def write_step(
    *,
    decision_id: int,
    agent: str,
    started_at: datetime,
    finished_at: datetime,
    inputs: dict[str, Any] | None,
    outputs: dict[str, Any] | None,
    error: str | None,
) -> int:
    async with get_session() as session:
        step = DecisionStep(
            decision_id=decision_id,
            agent=agent,
            started_at=started_at,
            finished_at=finished_at,
            inputs=inputs,
            outputs=outputs,
            error=error,
        )
        session.add(step)
        await session.flush()
        sid = step.id
        await session.commit()
    return sid


async def write_reasoning(
    *,
    decision_id: int,
    step_id: int | None,
    kind: str,
    payload: dict[str, Any],
) -> None:
    async with get_session() as session:
        rl = ReasoningLog(
            decision_id=decision_id,
            step_id=step_id,
            ts=datetime.now(tz=UTC),
            kind=kind,
            payload=payload,
        )
        session.add(rl)
        await session.commit()


async def finalise_decision(
    *,
    decision_id: int,
    outcome: str,
    side: str | None,
    confidence: float | None,
    rationale: str,
    requested_units: int | None,
    risk_gbp: float | None,
    approved_by: str | None,
) -> None:
    async with get_session() as session:
        d = await session.scalar(select(Decision).where(Decision.id == decision_id))
        if d is None:
            return
        d.outcome = outcome
        d.side = side
        d.confidence = confidence
        d.rationale = rationale
        d.requested_units = requested_units
        d.risk_gbp = risk_gbp
        d.approved_by = approved_by
        pair = d.pair
        await session.commit()

    # Single point of truth for the decisions counter: every Decision row
    # that gets finalised increments fx_agent_decisions_total exactly once.
    # (The execution agent previously only inc'd it on autonomous OPEN/REJECT;
    # supervised + HOLD + CLOSE were silently uncounted.)
    with contextlib.suppress(Exception):
        agent_decisions_total.labels(pair=pair, outcome=outcome).inc()
