"""Drawdown state machine.

States:
  NORMAL → SOFT (>=5% MTD)  — per-trade risk halved
  NORMAL/SOFT → HARD when:
    - daily DD >= 2% (intraday hard halt; auto-resets after midnight Europe/London)
    - monthly DD >= 10% (hard halt; requires manual re-enable via UI)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import select

from ..db.engine import get_session
from ..db.models import DrawdownState, RiskEvent
from ..logging_setup import get_logger
from ..metrics import (
    drawdown_daily_limit_pct,
    drawdown_daily_pct,
    drawdown_monthly_pct,
)
from .limits import RiskLimits

_log = get_logger(__name__)


class DDState(StrEnum):
    NORMAL = "NORMAL"
    SOFT = "SOFT"
    HARD = "HARD"


@dataclass(slots=True)
class DDView:
    state: DDState
    daily_dd_pct: float
    monthly_dd_pct: float
    daily_start: float
    monthly_start: float
    sizing_multiplier: float


class DrawdownStateMachine:
    def __init__(self, limits: RiskLimits) -> None:
        self._limits = limits
        drawdown_daily_limit_pct.set(limits.daily_drawdown_hard_pct)

    async def load(self) -> DDView:
        async with get_session() as session:
            row = await session.scalar(select(DrawdownState).where(DrawdownState.id == 1))
        if row is None:
            return DDView(
                state=DDState.NORMAL,
                daily_dd_pct=0.0,
                monthly_dd_pct=0.0,
                daily_start=self._limits.starting_capital_gbp,
                monthly_start=self._limits.starting_capital_gbp,
                sizing_multiplier=1.0,
            )
        mult = 1.0
        if row.state == DDState.SOFT.value:
            mult = 0.5
        elif row.state == DDState.HARD.value:
            mult = 0.0
        return DDView(
            state=DDState(row.state),
            daily_dd_pct=row.daily_dd_pct,
            monthly_dd_pct=row.monthly_dd_pct,
            daily_start=row.daily_start_equity_gbp or self._limits.starting_capital_gbp,
            monthly_start=row.monthly_start_equity_gbp or self._limits.starting_capital_gbp,
            sizing_multiplier=mult,
        )

    async def update_after_equity(self, equity_gbp: float) -> DDView:
        """Refresh daily/monthly drawdowns and progress the SM if needed."""
        async with get_session() as session:
            row = await session.scalar(select(DrawdownState).where(DrawdownState.id == 1))
            now = datetime.now(tz=UTC)
            if row is None:
                row = DrawdownState(
                    id=1,
                    state="NORMAL",
                    daily_dd_pct=0.0,
                    monthly_dd_pct=0.0,
                    daily_start_equity_gbp=equity_gbp,
                    monthly_start_equity_gbp=equity_gbp,
                    peak_equity_gbp=equity_gbp,
                    last_reset_at=now,
                )
                session.add(row)
            # roll the day window if calendar day changed
            last = row.last_reset_at or now
            if last.date() != now.date():
                row.daily_start_equity_gbp = equity_gbp
                row.last_reset_at = now
                if last.month != now.month:
                    row.monthly_start_equity_gbp = equity_gbp
                    # leaving HARD state requires manual re-enable per spec —
                    # we do NOT auto-recover from HARD here.
                    if row.state != DDState.HARD.value:
                        row.state = DDState.NORMAL.value

            row.peak_equity_gbp = max(row.peak_equity_gbp or equity_gbp, equity_gbp)
            daily_start = float(row.daily_start_equity_gbp or equity_gbp)
            monthly_start = float(row.monthly_start_equity_gbp or equity_gbp)
            row.daily_dd_pct = max(0.0, (daily_start - equity_gbp) / daily_start)
            row.monthly_dd_pct = max(0.0, (monthly_start - equity_gbp) / monthly_start)

            drawdown_daily_pct.set(row.daily_dd_pct)
            drawdown_monthly_pct.set(row.monthly_dd_pct)

            new_state = row.state
            event: str | None = None
            if row.daily_dd_pct >= self._limits.daily_drawdown_hard_pct:
                new_state = DDState.HARD.value
                event = "daily_hard_breach"
            elif row.monthly_dd_pct >= self._limits.monthly_drawdown_hard_pct:
                new_state = DDState.HARD.value
                event = "monthly_hard_breach"
            elif (
                row.state == DDState.NORMAL.value
                and row.monthly_dd_pct >= self._limits.monthly_drawdown_soft_pct
            ):
                new_state = DDState.SOFT.value
                event = "monthly_soft_breach"

            if new_state != row.state:
                row.state = new_state
                session.add(
                    RiskEvent(
                        ts=now,
                        kind=event or "state_change",
                        severity="critical" if new_state == DDState.HARD.value else "warning",
                        message=f"drawdown SM -> {new_state} (daily={row.daily_dd_pct:.4f}, monthly={row.monthly_dd_pct:.4f})",
                        context={
                            "daily_dd_pct": row.daily_dd_pct,
                            "monthly_dd_pct": row.monthly_dd_pct,
                        },
                    )
                )
                _log.warning("risk.drawdown.state_change", new_state=new_state)
            await session.commit()
            return await self.load()
