"""Position sizing in GBP, correlation-aware.

The atom: for a single proposed trade,
  risk_gbp_budget = equity * risk_per_trade_pct * sizing_multiplier
  stop_distance_price = stop_atr_multiple * ATR(14)
  pip_value_gbp       = fx_conversion.pip_value_gbp(pair, units=1, pip_size)
  stop_distance_pips  = stop_distance_price / pip_size
  units               = risk_gbp_budget / (stop_distance_pips * pip_value_gbp)

If the new trade is in the same correlation cluster as existing or
co-proposed positions, the cluster's combined risk respects the same
budget (configurable via `max_correlated_cluster_risk_pct`).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..constants import Side
from ..constants import pip_size as pair_pip_size
from ..data.fx_conversion import FXConverter
from ..logging_setup import get_logger
from .limits import RiskLimits

_log = get_logger(__name__)


@dataclass(slots=True)
class SizingResult:
    pair: str
    side: Side
    units: int
    stop_loss_price: float
    take_profit_price: float | None
    risk_gbp: float
    reason: str = ""


class PositionSizer:
    def __init__(
        self,
        *,
        limits: RiskLimits,
        fx: FXConverter,
        stop_atr_multiple: float = 1.5,
        tp_rr: float = 2.0,
    ) -> None:
        self._limits = limits
        self._fx = fx
        self._stop_atr = stop_atr_multiple
        self._rr = tp_rr

    async def size(
        self,
        *,
        pair: str,
        side: Side,
        equity_gbp: float,
        atr: float,
        ref_price: float,
        sizing_multiplier: float = 1.0,
        cluster_size: int = 1,
    ) -> SizingResult:
        ps = pair_pip_size(pair)
        budget_gbp = (
            equity_gbp
            * self._limits.risk_per_trade_pct
            * sizing_multiplier
            / max(1, cluster_size)
        )
        if budget_gbp <= 0 or atr <= 0:
            return SizingResult(
                pair=pair, side=side, units=0,
                stop_loss_price=ref_price, take_profit_price=None,
                risk_gbp=0.0, reason="zero budget or atr",
            )
        stop_distance_price = self._stop_atr * atr
        pip_value_gbp_per_unit = await self._fx.pip_value_gbp(pair, 1, ps)
        if pip_value_gbp_per_unit <= 0:
            return SizingResult(
                pair=pair, side=side, units=0,
                stop_loss_price=ref_price, take_profit_price=None,
                risk_gbp=0.0, reason="non-positive pip value",
            )
        stop_distance_pips = stop_distance_price / ps
        units_raw = budget_gbp / (stop_distance_pips * pip_value_gbp_per_unit)
        units = max(0, int(units_raw))
        if units <= 0:
            return SizingResult(
                pair=pair, side=side, units=0,
                stop_loss_price=ref_price, take_profit_price=None,
                risk_gbp=0.0, reason="rounded to zero units",
            )

        if side is Side.LONG:
            sl = ref_price - stop_distance_price
            tp = ref_price + self._rr * stop_distance_price
            signed_units = units
        else:
            sl = ref_price + stop_distance_price
            tp = ref_price - self._rr * stop_distance_price
            signed_units = -units

        risk_gbp = stop_distance_pips * pip_value_gbp_per_unit * units
        return SizingResult(
            pair=pair, side=side, units=signed_units,
            stop_loss_price=sl, take_profit_price=tp,
            risk_gbp=risk_gbp,
        )
