"""Signal agent — produce the probabilistic forecast for the next bar.

Two signal sources, switchable via `SIGNAL_MODE` env / Settings:

  - `baseline_ai` (default): runs the validated `baseline + AI overlay`
    via `strategy.live_signal.get_live_signal`. Score in [-1, +1] is
    converted to `prob_up`/`confidence`. RAG stance is already folded in
    by the overlay, so we do NOT add a second stance nudge here.

  - `ensemble`: original path — `ml.predict.predict_latest` (LightGBM +
    MLP + isotonic) plus a Communications-stance nudge. Kept for
    fallback and A/B comparison.

Calendar haircut (cap confidence at 0.5 when a high-impact event is
imminent) applies in both modes.
"""

from __future__ import annotations

from datetime import UTC, datetime

from ..config import get_settings
from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY
from ..db.engine import get_session
from ..db.models import Prediction
from ..exceptions import ModelNotFound
from ..logging_setup import get_logger
from ..metrics import agent_step_duration_seconds, prediction_confidence
from ..ml.predict import predict_latest
from ..strategy import get_live_signal
from .reasoning_log import write_step
from .state import AgentState

_log = get_logger(__name__)


async def signal_node(state: AgentState) -> AgentState:
    settings = get_settings()
    if settings.signal_mode == "baseline_ai":
        return await _signal_node_baseline_ai(state, embargo_days=settings.signal_ai_embargo_days)
    return await _signal_node_ensemble(state)


# ---------------------------------------------------------------------------
# baseline+ai path
# ---------------------------------------------------------------------------
async def _signal_node_baseline_ai(state: AgentState, *, embargo_days: int) -> AgentState:
    started_at = datetime.now(tz=UTC)
    pair = state["pair"]

    try:
        live = await get_live_signal(pair, embargo_days=embargo_days)
    except Exception as e:  # pragma: no cover - defensive
        _log.warning("agents.signal.live_failed", pair=pair, error=str(e))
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
                decision_id=state["decision_id"], agent="signal",
                started_at=started_at, finished_at=finished_at,
                inputs={"pair": pair, "signal_mode": "baseline_ai"},
                outputs={"reason": "live_signal_failed"},
                error=str(e),
            )
        return state

    confidence = live.confidence
    prob_up = live.prob_up

    # Calendar haircut — same as the ensemble path; applied AFTER the overlay.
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

    feat_attr: dict[str, float] = {
        "signal_mode": 1.0,  # marker (== "baseline_ai") for downstream UI
        "carry": float(live.components.get("carry", 0.0)),
        "trend": float(live.components.get("trend", 0.0)),
        "baseline": float(live.components.get("baseline", 0.0)),
        "ai_prob_up": float(live.components.get("ai_prob_up", 0.5)),
        "ai_confidence": float(live.components.get("ai_confidence", 0.0)),
        "stance_diff": float(live.components.get("stance_diff", 0.0)),
        "final_score": float(live.score),
    }

    async with get_session() as session:
        session.add(
            Prediction(
                ts=finished_at, pair=pair, model_id=None,
                prob_up=prob_up, confidence=confidence,
                expected_return=None,
                feature_attribution=feat_attr,
            )
        )
        await session.commit()

    state["prob_up"] = prob_up
    state["confidence"] = confidence
    state["feature_attribution"] = feat_attr
    state["model_id"] = None

    if state.get("decision_id"):
        await write_step(
            decision_id=state["decision_id"], agent="signal",
            started_at=started_at, finished_at=finished_at,
            inputs={"pair": pair, "signal_mode": "baseline_ai", "embargo_days": embargo_days},
            outputs={
                "score": live.score,
                "baseline_score": live.baseline_score,
                "ai_modulation": live.ai_modulation,
                "prob_up": prob_up,
                "confidence": confidence,
                "high_event_imminent": high_imminent,
                "cached": live.cached,
                "components": live.components,
            },
            error=None,
        )
    state.setdefault("step_traces", []).append(
        {"agent": "signal", "mode": "baseline_ai",
         "prob_up": prob_up, "confidence": confidence,
         "score": live.score, "cached": live.cached}
    )
    return state


# ---------------------------------------------------------------------------
# ensemble path (legacy / fallback)
# ---------------------------------------------------------------------------
async def _signal_node_ensemble(state: AgentState) -> AgentState:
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
                decision_id=state["decision_id"], agent="signal",
                started_at=started_at, finished_at=finished_at,
                inputs={"pair": pair, "signal_mode": "ensemble"},
                outputs={"reason": "no_active_model"},
                error=str(e),
            )
        return state

    # stance nudge — small, bounded (ensemble-path-only)
    base = PAIR_BASE_CCY[pair]
    quote = PAIR_QUOTE_CCY[pair]
    stance = state.get("cb_stance") or {}
    stance_diff = float(stance.get(base, 0.0)) - float(stance.get(quote, 0.0))
    nudge = max(min(0.05 * stance_diff, 0.05), -0.05)
    blended_p = max(0.0, min(1.0, base_p + nudge))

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

    async with get_session() as session:
        session.add(
            Prediction(
                ts=finished_at, pair=pair, model_id=model_id,
                prob_up=blended_p, confidence=confidence,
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
            decision_id=state["decision_id"], agent="signal",
            started_at=started_at, finished_at=finished_at,
            inputs={"pair": pair, "signal_mode": "ensemble", "stance": stance},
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
        {"agent": "signal", "mode": "ensemble",
         "prob_up": blended_p, "confidence": confidence}
    )
    return state
