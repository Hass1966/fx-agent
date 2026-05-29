"""Risk agent: decide whether and how to size the trade."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select

from ..constants import PositionStatus, Side
from ..data.fx_conversion import FXConverter, OandaRateProvider
from ..data.oanda.rest import OandaREST
from ..db.engine import get_session
from ..db.models import EquityPoint, Position, PriceBar
from ..logging_setup import get_logger
from ..metrics import agent_decisions_rejected_total, agent_step_duration_seconds
from ..risk.circuit_breaker import CircuitBreaker
from ..risk.correlation import build_correlation_clusters
from ..risk.drawdown import DrawdownStateMachine
from ..risk.limits import load_risk_limits
from ..risk.sizing import PositionSizer
from .reasoning_log import write_step
from .state import AgentState

_log = get_logger(__name__)


async def _latest_equity_gbp(default: float) -> float:
    async with get_session() as session:
        row = await session.scalar(
            select(EquityPoint).order_by(EquityPoint.id.desc()).limit(1)
        )
    return float(row.equity_gbp) if row else default


async def _atr14(pair: str) -> float:
    """Cheap ATR(14) from the last 30 bars."""
    async with get_session() as session:
        rows = (
            await session.execute(
                select(PriceBar.high, PriceBar.low, PriceBar.close)
                .where(PriceBar.pair == pair, PriceBar.granularity == "D")
                .order_by(PriceBar.ts.desc())
                .limit(30)
            )
        ).all()
    if len(rows) < 15:
        return 0.0
    rows = list(reversed(rows))
    trs: list[float] = []
    prev_close = rows[0][2]
    for high, low, close in rows[1:]:
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
        prev_close = close
    return sum(trs[-14:]) / 14.0


async def risk_node(state: AgentState) -> AgentState:
    started_at = datetime.now(tz=UTC)
    pair = state["pair"]
    confidence = state.get("confidence", 0.0) or 0.0
    prob_up = state.get("prob_up", 0.5) or 0.5

    limits = await load_risk_limits()
    breaker = CircuitBreaker()
    if await breaker.is_open():
        state.update(
            risk_ok=False, risk_reason="kill_switch_active",
            side=None, units=0, stop_loss_price=None, take_profit_price=None,
            risk_gbp=0.0, sizing_multiplier=0.0,
        )
        agent_decisions_rejected_total.labels(pair=pair, reason="kill_switch").inc()
        await _record(state, started_at, "kill_switch_active")
        return state

    if confidence < limits.min_signal_confidence:
        state.update(
            risk_ok=False, risk_reason="confidence_below_min",
            side=None, units=0, stop_loss_price=None, take_profit_price=None,
            risk_gbp=0.0, sizing_multiplier=1.0,
        )
        agent_decisions_rejected_total.labels(pair=pair, reason="low_confidence").inc()
        await _record(state, started_at, "confidence_below_min")
        return state

    # respect max open positions
    async with get_session() as session:
        n_open = await session.scalar(
            select(func.count(Position.id)).where(Position.status == PositionStatus.OPEN.value)
        )
    if (n_open or 0) >= limits.max_open_positions:
        state.update(
            risk_ok=False, risk_reason="max_positions_reached",
            side=None, units=0, stop_loss_price=None, take_profit_price=None,
            risk_gbp=0.0, sizing_multiplier=1.0,
        )
        agent_decisions_rejected_total.labels(pair=pair, reason="max_positions").inc()
        await _record(state, started_at, "max_positions_reached")
        return state

    dd = DrawdownStateMachine(limits)
    dd_view = await dd.load()
    if dd_view.sizing_multiplier <= 0:
        state.update(
            risk_ok=False, risk_reason=f"drawdown_state_{dd_view.state.value}",
            side=None, units=0, stop_loss_price=None, take_profit_price=None,
            risk_gbp=0.0, sizing_multiplier=0.0,
        )
        agent_decisions_rejected_total.labels(pair=pair, reason="drawdown").inc()
        await _record(state, started_at, "drawdown_halt")
        return state

    # correlation cluster size — bigger cluster -> smaller per-trade slice
    clusters = await build_correlation_clusters(
        list({pair} | {p[0] for p in await _open_pairs()}),
        window_days=limits.correlation_window_days,
        threshold=limits.correlation_high_threshold,
    )
    cluster_size_for_pair = 1
    for c in clusters:
        if pair in c.pairs:
            cluster_size_for_pair = max(1, len(c.pairs))
            break

    side = Side.LONG if prob_up >= 0.5 else Side.SHORT
    atr = await _atr14(pair)

    # ref price = latest bar close (intraday-aware version would use bid/ask)
    async with get_session() as session:
        last_close = await session.scalar(
            select(PriceBar.close)
            .where(PriceBar.pair == pair, PriceBar.granularity == "D")
            .order_by(PriceBar.ts.desc())
            .limit(1)
        )
    if last_close is None or atr <= 0:
        state.update(
            risk_ok=False, risk_reason="missing_price_or_atr",
            side=None, units=0, stop_loss_price=None, take_profit_price=None,
            risk_gbp=0.0, sizing_multiplier=dd_view.sizing_multiplier,
        )
        await _record(state, started_at, "missing_price_or_atr")
        return state

    # sizing
    rest = OandaREST()
    try:
        fx = FXConverter(rate_provider=OandaRateProvider(rest))
        equity_gbp = await _latest_equity_gbp(limits.starting_capital_gbp)
        sizer = PositionSizer(limits=limits, fx=fx)
        sized = await sizer.size(
            pair=pair, side=side, equity_gbp=equity_gbp,
            atr=atr, ref_price=float(last_close),
            sizing_multiplier=dd_view.sizing_multiplier,
            cluster_size=cluster_size_for_pair,
        )
    finally:
        await rest.aclose()

    if sized.units == 0:
        state.update(
            risk_ok=False, risk_reason=f"zero_units:{sized.reason}",
            side=None, units=0, stop_loss_price=None, take_profit_price=None,
            risk_gbp=0.0, sizing_multiplier=dd_view.sizing_multiplier,
        )
        agent_decisions_rejected_total.labels(pair=pair, reason="zero_units").inc()
        await _record(state, started_at, sized.reason)
        return state

    state.update(
        risk_ok=True,
        risk_reason="ok",
        side=side.value,
        units=sized.units,
        stop_loss_price=sized.stop_loss_price,
        take_profit_price=sized.take_profit_price,
        risk_gbp=sized.risk_gbp,
        sizing_multiplier=dd_view.sizing_multiplier,
    )
    await _record(state, started_at, "ok")
    return state


async def _open_pairs() -> list[tuple[str]]:
    async with get_session() as session:
        rows = (
            await session.execute(
                select(Position.pair).where(Position.status == PositionStatus.OPEN.value)
            )
        ).all()
    return [(r[0],) for r in rows]


async def _record(state: AgentState, started_at: datetime, reason: str) -> None:
    finished_at = datetime.now(tz=UTC)
    agent_step_duration_seconds.labels(agent="risk").observe(
        (finished_at - started_at).total_seconds()
    )
    decision_id = state.get("decision_id")
    if decision_id is None:
        return
    await write_step(
        decision_id=decision_id,
        agent="risk",
        started_at=started_at,
        finished_at=finished_at,
        inputs={
            "confidence": state.get("confidence"),
            "prob_up": state.get("prob_up"),
        },
        outputs={
            "risk_ok": state.get("risk_ok"),
            "risk_reason": reason,
            "side": state.get("side"),
            "units": state.get("units"),
            "stop_loss_price": state.get("stop_loss_price"),
            "take_profit_price": state.get("take_profit_price"),
            "risk_gbp": state.get("risk_gbp"),
            "sizing_multiplier": state.get("sizing_multiplier"),
        },
        error=None,
    )
    state.setdefault("step_traces", []).append(
        {"agent": "risk", "ok": state.get("risk_ok"), "reason": reason}
    )
