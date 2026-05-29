"""Calendar agent: surfaces upcoming high-impact events for the pair's currencies."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY
from ..db.engine import get_session
from ..db.models import MacroEvent
from ..logging_setup import get_logger
from ..metrics import agent_step_duration_seconds
from .reasoning_log import write_step
from .state import AgentState

_log = get_logger(__name__)


async def calendar_node(state: AgentState) -> AgentState:
    started_at = datetime.now(tz=UTC)
    pair = state["pair"]
    base = PAIR_BASE_CCY[pair]
    quote = PAIR_QUOTE_CCY[pair]
    horizon_end = started_at + timedelta(days=3)
    upcoming: list[dict] = []
    last_surprise = None
    async with get_session() as session:
        rows = (
            await session.execute(
                select(MacroEvent)
                .where(
                    MacroEvent.currency.in_((base, quote)),
                    MacroEvent.ts >= started_at,
                    MacroEvent.ts <= horizon_end,
                )
                .order_by(MacroEvent.ts.asc())
                .limit(15)
            )
        ).scalars().all()
        upcoming = [
            {
                "ts": r.ts.isoformat(),
                "currency": r.currency,
                "name": r.name,
                "impact": r.impact,
                "forecast": r.forecast,
                "previous": r.previous,
            }
            for r in rows
        ]
        last = await session.scalar(
            select(MacroEvent)
            .where(
                MacroEvent.currency.in_((base, quote)),
                MacroEvent.surprise.is_not(None),
                MacroEvent.ts <= started_at,
            )
            .order_by(MacroEvent.ts.desc())
            .limit(1)
        )
        if last is not None:
            last_surprise = {
                "ts": last.ts.isoformat(),
                "currency": last.currency,
                "name": last.name,
                "surprise": last.surprise,
            }

    finished_at = datetime.now(tz=UTC)
    agent_step_duration_seconds.labels(agent="calendar").observe(
        (finished_at - started_at).total_seconds()
    )

    state["upcoming_high_impact"] = upcoming
    state["last_surprise"] = last_surprise
    decision_id = state.get("decision_id")
    if decision_id is not None:
        await write_step(
            decision_id=decision_id,
            agent="calendar",
            started_at=started_at,
            finished_at=finished_at,
            inputs={"pair": pair, "ccys": [base, quote]},
            outputs={"upcoming": upcoming, "last_surprise": last_surprise},
            error=None,
        )
    state.setdefault("step_traces", []).append({"agent": "calendar", "n_events": len(upcoming)})
    return state
