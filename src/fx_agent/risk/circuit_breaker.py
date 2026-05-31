"""Circuit breaker — flatten all positions and pause trading."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime

from sqlalchemy import select, update

from ..alerts import Alert, AlertDispatcher, AlertTier
from ..db.engine import get_session
from ..db.models import KillSwitchState, RiskEvent
from ..logging_setup import get_logger
from ..metrics import kill_switch_active

_log = get_logger(__name__)


class CircuitBreaker:
    async def trip(self, *, reason: str, manual_reenable: bool = True) -> None:
        async with get_session() as session:
            row = await session.scalar(select(KillSwitchState).where(KillSwitchState.id == 1))
            if row is None:
                row = KillSwitchState(
                    id=1, active=True,
                    triggered_at=datetime.now(tz=UTC),
                    reason=reason,
                    requires_manual_reenable=manual_reenable,
                )
                session.add(row)
            else:
                row.active = True
                row.triggered_at = datetime.now(tz=UTC)
                row.reason = reason
                row.requires_manual_reenable = manual_reenable
            session.add(
                RiskEvent(
                    ts=datetime.now(tz=UTC),
                    kind="circuit_breaker_tripped",
                    severity="critical",
                    message=reason,
                    context={},
                )
            )
            await session.commit()
        kill_switch_active.set(1)
        _log.error("risk.circuit_breaker.tripped", reason=reason)
        # Wake the operator. Failure to dispatch is logged but never raises —
        # the breaker tripping is more important than the page going through.
        with contextlib.suppress(Exception):
            await AlertDispatcher().send(
                Alert(
                    tier=AlertTier.CRITICAL,
                    title="fx-agent kill switch tripped",
                    body=(
                        f"Reason: {reason}\n"
                        f"All new trades blocked until manual reset.\n"
                        f"Open positions remain — flatten via OANDA UI if needed."
                    ),
                )
            )

    async def reset(self, *, reason: str = "manual reset") -> None:
        async with get_session() as session:
            await session.execute(
                update(KillSwitchState)
                .where(KillSwitchState.id == 1)
                .values(active=False, triggered_at=None, reason=None)
            )
            session.add(
                RiskEvent(
                    ts=datetime.now(tz=UTC),
                    kind="circuit_breaker_reset",
                    severity="warning",
                    message=reason,
                    context={},
                )
            )
            await session.commit()
        kill_switch_active.set(0)
        _log.warning("risk.circuit_breaker.reset", reason=reason)

    async def is_open(self) -> bool:
        async with get_session() as session:
            row = await session.scalar(select(KillSwitchState).where(KillSwitchState.id == 1))
        return bool(row and row.active)
