"""Execution agent: submit the order (autonomous) or stage it (supervised).

If `state["mode"]` is "supervised" we record an OPEN-pending decision and
let the UI approve it via the /decisions/{id}/approve endpoint. In
autonomous mode we submit immediately through the Broker.
"""

from __future__ import annotations

from datetime import UTC, datetime

from ..constants import Side
from ..exceptions import BrokerError
from ..execution.broker import Broker
from ..execution.orders import OrderRequest, submit_order
from ..features.price_features import dominant_session_for_ts
from ..logging_setup import get_logger
from ..metrics import agent_decisions_total, agent_step_duration_seconds
from .reasoning_log import finalise_decision, write_step
from .state import AgentState

_log = get_logger(__name__)


async def execution_node(state: AgentState) -> AgentState:
    started_at = datetime.now(tz=UTC)
    pair = state["pair"]
    decision_id = state.get("decision_id")

    if not state.get("risk_ok"):
        # risk already rejected — write HOLD/REJECT and stop here
        outcome = "REJECT" if state.get("risk_reason") not in (None, "ok") else "HOLD"
        await _finalise(state, outcome, "risk rejected" if outcome == "REJECT" else "no action")
        await _trace(state, started_at, executed=False)
        return state

    mode = state.get("mode", "supervised")
    if mode != "autonomous":
        await _finalise(state, "OPEN", "awaiting human approval (supervised mode)")
        agent_decisions_total.labels(pair=pair, outcome="OPEN").inc()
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
            agent_decisions_total.labels(pair=pair, outcome="OPEN").inc()
        except BrokerError as e:
            await _finalise(state, "REJECT", f"broker rejected: {e}")
            agent_decisions_total.labels(pair=pair, outcome="REJECT").inc()
    finally:
        await broker.aclose()
    await _trace(state, started_at, executed=state.get("executed", False))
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
