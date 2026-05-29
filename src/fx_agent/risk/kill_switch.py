"""Broker-disconnect kill switch wrapper.

When the OANDA stream raises `BrokerDisconnected`, this module:
  1. Trips the circuit breaker.
  2. Submits market-close on every open position (best-effort).
  3. Writes a critical risk event.
"""

from __future__ import annotations

from datetime import UTC, datetime

from ..db.engine import get_session
from ..db.models import RiskEvent
from ..exceptions import BrokerDisconnected, BrokerError
from ..logging_setup import get_logger
from .circuit_breaker import CircuitBreaker

_log = get_logger(__name__)


class KillSwitch:
    def __init__(self, breaker: CircuitBreaker | None = None) -> None:
        self._breaker = breaker or CircuitBreaker()

    async def on_broker_disconnect(self, err: BrokerDisconnected) -> None:
        await self._breaker.trip(
            reason=f"OANDA disconnect: {err}", manual_reenable=True
        )
        # Best-effort: try to flatten via the REST API. If we can't reach
        # OANDA at all, the broker side will already have margin protection;
        # the trip itself stops the agent from opening anything new.
        try:
            from ..data.oanda.rest import OandaREST  # local import to avoid cycles

            rest = OandaREST()
            try:
                positions = await rest.get_open_positions()
                for p in positions:
                    instrument = p.get("instrument")
                    if not instrument:
                        continue
                    try:
                        await rest.close_position(instrument)
                    except BrokerError as e:
                        _log.error("kill_switch.close_failed", pair=instrument, error=str(e))
            finally:
                await rest.aclose()
        except Exception as e:  # pragma: no cover - best effort
            _log.error("kill_switch.flatten_failed", error=str(e))

        async with get_session() as session:
            session.add(
                RiskEvent(
                    ts=datetime.now(tz=UTC),
                    kind="broker_disconnect",
                    severity="critical",
                    message=str(err),
                    context={},
                )
            )
            await session.commit()
