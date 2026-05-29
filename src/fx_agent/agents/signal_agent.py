"""Signal agent: produce the probabilistic forecast for the next day.

Blends three sources:
  1. ML ensemble prob_up (LightGBM + MLP + isotonic).
  2. Communications stance (small additive nudge).
  3. Calendar event proximity (suppress confidence pre high-impact events).
"""

from __future__ import annotations

from datetime import UTC, datetime

from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY
from ..db.engine import get_session
from ..db.models import Prediction
from ..exceptions import ModelNotFound
from ..logging_setup import get_logger
from ..metrics import agent_step_duration_seconds, prediction_confidence
from ..ml.predict import predict_latest
from .reasoning_log import write_step
from .state import AgentState

_log = get_logger(__name__)


async def signal_node(state: AgentState) -> AgentState:
    started_at = datetime.now(tz=UTC)
    pair = state["pair"]

    try:
        pred = await predict_latest(pair)
        base_p = pred.prob_up
        confidence = pred.confidence
        feat_attr = pred.feature_attribution
        model_id = pred.model_id
    except ModelNotFound as e:
        _log.warning("agents.signal.no_model", pair=pair, error=str(e))
        finished_at = datetime.now(tz=UTC)
        agent_step_duration_seconds.labels(agent="signal").observe(
            (finished_at - started_at).total_seconds()
        )
        state["prob_up"] = 0.5
        state["confidence"] = 0.0
        state["feature_attribution"] = {}
        state["model_id"] = None
        if state.get("decision_id"):
            await write_step(
                decision_id=state["decision_id"],
                agent="signal",
                started_at=started_at,
                finished_at=finished_at,
                inputs={"pair": pair},
                outputs={"reason": "no_active_model"},
                error=str(e),
            )
        return state

    # stance nudge — small, bounded
    base = PAIR_BASE_CCY[pair]
    quote = PAIR_QUOTE_CCY[pair]
    stance = state.get("cb_stance") or {}
    stance_diff = float(stance.get(base, 0.0)) - float(stance.get(quote, 0.0))
    nudge = max(min(0.05 * stance_diff, 0.05), -0.05)
    blended_p = max(0.0, min(1.0, base_p + nudge))

    # calendar haircut — if a high-impact event is within 1 day for either ccy,
    # cap confidence at 0.5 (we don't position pre-event blindly).
    upcoming = state.get("upcoming_high_impact") or []
    high_imminent = any(
        (e.get("impact") or "").lower() == "high" for e in upcoming[:3]
    )
    if high_imminent:
        confidence = min(confidence, 0.5)

    finished_at = datetime.now(tz=UTC)
    agent_step_duration_seconds.labels(agent="signal").observe(
        (finished_at - started_at).total_seconds()
    )
    prediction_confidence.labels(pair=pair).set(confidence)

    # persist prediction
    async with get_session() as session:
        session.add(
            Prediction(
                ts=finished_at,
                pair=pair,
                model_id=model_id,
                prob_up=blended_p,
                confidence=confidence,
                expected_return=None,
                feature_attribution=feat_attr,
            )
        )
        await session.commit()

    state["prob_up"] = blended_p
    state["confidence"] = confidence
    state["feature_attribution"] = feat_attr
    state["model_id"] = model_id

    if state.get("decision_id"):
        await write_step(
            decision_id=state["decision_id"],
            agent="signal",
            started_at=started_at,
            finished_at=finished_at,
            inputs={"pair": pair, "stance": stance},
            outputs={
                "base_p": base_p,
                "blended_p": blended_p,
                "confidence": confidence,
                "high_event_imminent": high_imminent,
                "feature_attribution_top": dict(list(feat_attr.items())[:5]),
            },
            error=None,
        )
    state.setdefault("step_traces", []).append(
        {"agent": "signal", "prob_up": blended_p, "confidence": confidence}
    )
    return state
