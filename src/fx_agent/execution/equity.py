"""Equity curve writer.

Appends one row to `equity_curve` per tick, updating Prometheus gauges
along the way. Also pings the drawdown SM so the state transitions
land in the same write batch.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from ..db.engine import get_session
from ..db.models import EquityPoint, Position
from ..logging_setup import get_logger
from ..metrics import (
    equity_gbp as equity_gbp_metric,
)
from ..metrics import (
    open_positions,
    pnl_daily_gbp,
)
from ..risk.drawdown import DrawdownStateMachine
from ..risk.limits import RiskLimits

_log = get_logger(__name__)


class EquityWriter:
    def __init__(self, limits: RiskLimits) -> None:
        self._limits = limits
        self._dd = DrawdownStateMachine(limits)

    async def write(
        self,
        *,
        cash_gbp: float,
        open_pnl_gbp: float,
        realised_pnl_today_gbp: float,
    ) -> EquityPoint:
        equity = cash_gbp + open_pnl_gbp
        now = datetime.now(tz=UTC)
        async with get_session() as session:
            n_open = await session.scalar(
                select(EquityPoint.id).order_by(EquityPoint.id.desc()).limit(1)
            )  # no-op, just to keep session warm
            n_open_pos = (
                await session.execute(
                    select(Position).where(Position.status == "OPEN")
                )
            ).scalars().all()
            open_positions.set(len(n_open_pos))
            ep = EquityPoint(
                ts=now,
                equity_gbp=equity,
                cash_gbp=cash_gbp,
                open_pnl_gbp=open_pnl_gbp,
                realised_pnl_today_gbp=realised_pnl_today_gbp,
                drawdown_pct=0.0,
                peak_equity_gbp=None,
            )
            session.add(ep)
            await session.commit()

        view = await self._dd.update_after_equity(equity)
        # backfill the metrics that are easier to set here
        equity_gbp_metric.set(equity)
        pnl_daily_gbp.set(realised_pnl_today_gbp + open_pnl_gbp)

        _log.info(
            "equity.tick",
            equity_gbp=round(equity, 2),
            open_pnl=round(open_pnl_gbp, 2),
            realised_today=round(realised_pnl_today_gbp, 2),
            dd_state=view.state.value,
            dd_daily=round(view.daily_dd_pct, 4),
            dd_monthly=round(view.monthly_dd_pct, 4),
        )
        return ep
