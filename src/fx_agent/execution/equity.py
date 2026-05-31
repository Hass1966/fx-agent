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
from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY
from ..data.fx_conversion import FXConverter
from ..metrics import (
    equity_gbp as equity_gbp_metric,
)
from ..metrics import (
    net_usd_exposure_gbp,
    open_positions,
    pnl_daily_gbp,
    total_exposure_gbp,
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
        pricing: dict[str, dict[str, float]] | None = None,
        fx: FXConverter | None = None,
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

        # Exposure gauges — total notional and net long/short USD position,
        # both expressed in GBP. Pricing & fx are optional; if either is
        # missing the gauges are zeroed (the loop usually passes both).
        if pricing is not None and fx is not None:
            total_gbp = 0.0
            net_usd_gbp = 0.0
            for pos in n_open_pos:
                mid = pricing.get(pos.pair, {}).get("mid")
                if mid is None:
                    continue
                quote_ccy = PAIR_QUOTE_CCY[pos.pair]
                # |notional in quote| → GBP
                try:
                    notional_gbp = await fx.position_notional_gbp(
                        pos.pair, pos.units, mid
                    )
                except Exception:
                    continue
                total_gbp += notional_gbp
                # USD-leg signed (LONG of *USD_*** = short USD when pair has USD as quote)
                base = PAIR_BASE_CCY[pos.pair]
                side_sign = 1 if pos.side == "LONG" else -1
                if base == "USD":
                    # Long USD_JPY = long USD
                    net_usd_gbp += side_sign * notional_gbp
                elif quote_ccy == "USD":
                    # Long EUR_USD = short USD
                    net_usd_gbp -= side_sign * notional_gbp
            total_exposure_gbp.set(total_gbp)
            net_usd_exposure_gbp.set(net_usd_gbp)
        else:
            total_exposure_gbp.set(0.0)
            net_usd_exposure_gbp.set(0.0)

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
