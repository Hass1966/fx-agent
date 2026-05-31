"""Long-running orchestrator loop.

Each tick:
  1. Refresh broker pricing snapshot for active pairs.
  2. For each pair: spin up an AgentState, run the LangGraph.
  3. Write a single equity_curve point at the end of the tick.
  4. Sleep for `agent_loop_interval_s` seconds.

Exposes a tiny Prometheus /metrics endpoint on its own port (8282) so
`fx-agent-loop.service` can be scraped independently of FastAPI.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import time
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from sqlalchemy import select

from ..config import get_settings
from ..constants import AgentMode
from ..data.fx_conversion import FXConverter, OandaRateProvider
from ..data.oanda.rest import OandaREST
from ..db.engine import get_session
from ..db.models import Pair
from ..execution.broker import Broker
from ..execution.equity import EquityWriter
from ..execution.pnl import compute_open_pnl_gbp
from ..execution.reconcile import reconcile_positions
from ..logging_setup import get_logger
from ..metrics import agent_mode as agent_mode_metric
from ..metrics import render
from ..risk.limits import load_risk_limits
from .graph import build_graph
from .reasoning_log import create_decision
from .state import AgentState

_log = get_logger(__name__)


def _start_metrics_server(port: int) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_response(404)
                self.end_headers()
                return
            body, ctype = render()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):  # silence the default access log
            return

    srv = HTTPServer(("0.0.0.0", port), Handler)
    Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def _active_pairs() -> list[str]:
    async with get_session() as session:
        rows = (
            await session.execute(select(Pair.symbol).where(Pair.active.is_(True)))
        ).all()
    return [r[0] for r in rows] or list(get_settings().active_pairs)


async def run_loop_once() -> dict[str, int]:
    """Single iteration — useful for tests and CLI dry-runs."""
    settings = get_settings()
    graph = build_graph()
    pairs = await _active_pairs()
    rest = OandaREST()
    broker = Broker(rest=rest)
    limits = await load_risk_limits()
    equity_writer = EquityWriter(limits)
    fx = FXConverter(rate_provider=OandaRateProvider(rest))
    outcomes: dict[str, int] = {"OPEN": 0, "CLOSE": 0, "HOLD": 0, "REJECT": 0}
    try:
        try:
            pricing = await broker.pricing(pairs)
        except Exception as e:
            _log.warning("loop.pricing_failed", error=str(e))
            pricing = {}

        # reconcile broker truth
        with contextlib.suppress(Exception):
            await reconcile_positions(broker)

        # run graph for each pair
        for pair in pairs:
            tick_id = uuid.uuid4().hex[:12]
            decision_id = await create_decision(pair=pair, mode=settings.agent_mode)
            state: AgentState = {
                "tick_id": tick_id,
                "pair": pair,
                "ts": datetime.now(tz=UTC),
                "mode": settings.agent_mode,
                "decision_id": decision_id,
                "step_traces": [],
                "errors": [],
            }
            agent_mode_metric.set(1 if settings.agent_mode == AgentMode.AUTONOMOUS else 0)
            try:
                final = await asyncio.wait_for(
                    graph.ainvoke(state),
                    timeout=settings.agent_decision_timeout_s,
                )
            except TimeoutError:
                _log.error("loop.tick_timeout", pair=pair, tick_id=tick_id)
                final = state
                final["outcome"] = "REJECT"
            except Exception as e:  # noqa: BLE001 - per-pair containment
                # One pair's failure must not abort the whole tick.
                _log.error("loop.pair_failed", pair=pair, tick_id=tick_id,
                           error_type=type(e).__name__, error=str(e)[:300])
                final = state
                final["outcome"] = "REJECT"
            outcome = (final or state).get("outcome", "HOLD")
            outcomes[outcome] = outcomes.get(outcome, 0) + 1

        # equity tick
        try:
            account = await broker.account()
            cash_gbp = float(account.get("balance", limits.starting_capital_gbp))
        except Exception:
            cash_gbp = limits.starting_capital_gbp
        try:
            open_pnl_gbp, _ = await compute_open_pnl_gbp(pricing, fx)
        except Exception as e:
            _log.warning("loop.pnl_failed", error=str(e))
            open_pnl_gbp = 0.0
        await equity_writer.write(
            cash_gbp=cash_gbp,
            open_pnl_gbp=open_pnl_gbp,
            realised_pnl_today_gbp=0.0,    # left at 0 until intraday reconciliation
            pricing=pricing,
            fx=fx,
        )
        return outcomes
    finally:
        await broker.aclose()


async def run_forever(*, metrics_port: int = 8282) -> None:
    settings = get_settings()
    _start_metrics_server(metrics_port)
    _log.info("loop.started", interval_s=settings.agent_loop_interval_s, mode=settings.agent_mode)

    stop = asyncio.Event()

    def _stop(*_):
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _stop)

    while not stop.is_set():
        started = time.monotonic()
        try:
            await run_loop_once()
        except Exception as e:
            _log.error("loop.tick_failed", error=str(e))
        elapsed = time.monotonic() - started
        wait = max(0.0, settings.agent_loop_interval_s - elapsed)
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait)
        except TimeoutError:
            pass
    _log.info("loop.stopped")
