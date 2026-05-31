"""Execution agent: submit the order (autonomous) or stage it (supervised).

If `state["mode"]` is "supervised" we record an OPEN-pending decision and
let the UI approve it via the /decisions/{id}/approve endpoint. In
autonomous mode we submit immediately through the Broker.

Close-on-flip: when Risk Agent set `state["close_existing"]=True` (the
opposite-side signal cleared the conviction gate), this node flattens the
broker position via `close_all_for_pair` regardless of mode. Closing a
losing position is the SAFE action and doesn't need human approval.
"""

from __future__ import annotations

from datetime import UTC, datetime

from ..constants import Side
from ..exceptions import BrokerError
from ..execution.broker import Broker
from ..execution.orders import OrderRequest, close_all_for_pair, submit_order
from ..features.price_features import dominant_session_for_ts
from ..logging_setup import get_logger
from ..metrics import agent_step_duration_seconds
from .reasoning_log import finalise_decision, write_step
from .state import AgentState

_log = get_logger(__name__)


async def execution_node(state: AgentState) -> AgentState:
    started_at = datetime.now(tz=UTC)
    pair = state["pair"]
    decision_id = state.get("decision_id")

    # ---- CLOSE-ON-FLIP — fires regardless of mode; safer than holding ----
    if state.get("close_existing"):
        return await _close_existing(state, pair, started_at)

    if not state.get("risk_ok"):
        # risk already rejected — write HOLD/REJECT and stop here
        outcome = "REJECT" if state.get("risk_reason") not in (None, "ok") else "HOLD"
        await _finalise(state, outcome, "risk rejected" if outcome == "REJECT" else "no action")
        await _trace(state, started_at, executed=False)
        return state

    mode = state.get("mode", "supervised")
    if mode != "autonomous":
        await _finalise(state, "OPEN", "awaiting human approval (supervised mode)")
        await _trace(state, started_at, executed=False)
        return state

    side = Side(state["side"]) if state.get("side") else Side.LONG
    units = int(state.get("units") or 0)
    if units == 0:
        await _finalise(state, "HOLD", "zero units")
        await _trace(state, started_at, executed=False)
        return state
    signed_units = units if side is Side.LONG else -abs(units)

    session_label = dominant_session_for_ts(started_at).value
    broker = Broker()
    try:
        req = OrderRequest(
            pair=pair,
            side=side,
            units=signed_units,
            stop_loss_price=float(state["stop_loss_price"] or 0.0),
            take_profit_price=state.get("take_profit_price"),
            decision_id=decision_id,
            session_label=session_label,
        )
        try:
            order = await submit_order(req, broker=broker)
            state["order_id"] = order.id
            state["executed"] = True
            await _finalise(state, "OPEN", f"executed: units={signed_units}")
        except BrokerError as e:
            await _finalise(state, "REJECT", f"broker rejected: {e}")
    finally:
        await broker.aclose()
    await _trace(state, started_at, executed=state.get("executed", False))
    return state


async def _close_existing(state: AgentState, pair: str, started_at: datetime) -> AgentState:
    """Flatten the existing position for `pair` (close-on-signal-flip)."""
    reason = state.get("close_reason") or "close_on_flip"
    broker = Broker()
    closed_count = 0
    error: str | None = None
    try:
        try:
            closed_count = await close_all_for_pair(pair, broker=broker, reason=reason)
        except BrokerError as e:
            error = str(e)
            _log.error("execution.close_failed", pair=pair, error=str(e))
    finally:
        await broker.aclose()

    outcome = "CLOSE" if closed_count > 0 and error is None else "REJECT"
    rationale = (
        f"close-on-flip: closed {closed_count} positions ({reason})"
        if outcome == "CLOSE" else f"close-on-flip failed: {error}"
    )
    await _finalise(state, outcome, rationale)
    state["executed"] = outcome == "CLOSE"
    await _trace(state, started_at, executed=state["executed"])
    return state


async def _finalise(state: AgentState, outcome: str, rationale: str) -> None:
    state["outcome"] = outcome
    state["rationale"] = rationale
    if state.get("decision_id") is None:
        return
    await finalise_decision(
        decision_id=state["decision_id"],
        outcome=outcome,
        side=state.get("side"),
        confidence=state.get("confidence"),
        rationale=rationale,
        requested_units=state.get("units"),
        risk_gbp=state.get("risk_gbp"),
        approved_by=None,
    )


async def _trace(state: AgentState, started_at, executed: bool) -> None:
    finished_at = datetime.now(tz=UTC)
    agent_step_duration_seconds.labels(agent="execution").observe(
        (finished_at - started_at).total_seconds()
    )
    if state.get("decision_id") is None:
        return
    await write_step(
        decision_id=state["decision_id"],
        agent="execution",
        started_at=started_at,
        finished_at=finished_at,
        inputs={
            "mode": state.get("mode"),
            "side": state.get("side"),
            "units": state.get("units"),
            "stop_loss_price": state.get("stop_loss_price"),
            "take_profit_price": state.get("take_profit_price"),
        },
        outputs={
            "executed": executed,
            "outcome": state.get("outcome"),
            "rationale": state.get("rationale"),
        },
        error=None,
    )
    state.setdefault("step_traces", []).append(
        {"agent": "execution", "outcome": state.get("outcome"), "executed": executed}
    )
