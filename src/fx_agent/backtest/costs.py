"""Cost model — spread + swap (carry/financing).

Two ways FX paper-trading "doesn't pay" but real-money does:

1. **Spread**: every round-trip pays bid/ask. Modelled as a fraction of
   notional per trade. Default values are typical OANDA practice
   typical spreads (in pips); we convert to a fractional return at the
   trade level.

2. **Swap / financing**: every day you hold a position you accrue the
   *cross-currency interest differential* (or lose it, if carry is
   negative). This is THE carry P&L and must be modelled or carry will
   look free.

Both cost knobs are pair-by-pair. They're calibrated to broadly match
OANDA practice values for the seven majors; you can edit the dict in
`default_cost_model()`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


# Typical OANDA practice spreads (in pips, mid -> ask or bid -> mid).
# Round-trip cost = 2 * pip_spread * pip_size / mid_price.
# These are intentionally a touch wider than the tightest practice
# values so backtest results lean conservative.
DEFAULT_TYPICAL_SPREAD_PIPS: dict[str, float] = {
    "EUR_USD": 1.2,
    "GBP_USD": 1.6,
    "USD_JPY": 1.3,
    "USD_CHF": 2.0,
    "USD_CAD": 2.0,
    "AUD_USD": 1.5,
    "NZD_USD": 2.0,
}


@dataclass(slots=True)
class CostModel:
    """All values are configurable per-pair; defaults from `default_cost_model`."""

    spread_pips: dict[str, float] = field(default_factory=dict)
    pip_size_overrides: dict[str, float] = field(default_factory=dict)
    swap_annual_floor_pct: float = -0.005      # safety floor on swap rates

    def pip_size(self, pair: str) -> float:
        if pair in self.pip_size_overrides:
            return self.pip_size_overrides[pair]
        return 0.01 if "JPY" in pair else 0.0001

    def round_trip_fractional_cost(self, pair: str, ref_price: float) -> float:
        """Round-trip spread cost as a fraction of notional.

        For a 1.2-pip EUR_USD spread at price 1.10:
            cost_quote = 1.2 * 0.0001 = 0.00012 (12 micro-pips)
            fraction   = 0.00012 / 1.10 ≈ 1.09e-4
        """
        pips = self.spread_pips.get(pair, 2.0)
        return (pips * self.pip_size(pair)) / max(ref_price, 1e-9)

    def daily_swap_return(
        self, pair: str, side_sign: float, rate_diff_pct: pd.Series
    ) -> pd.Series:
        """Daily fractional swap accrued while holding a position.

        side_sign:  +1 long, -1 short.
        rate_diff_pct: base policy rate − quote policy rate, in percent
                       (e.g. 1.5 means base is 150 bp above quote).

        We approximate:
            daily_swap = side * (rate_diff_pct / 100) / 252
        Real broker swap rates have a margin tacked on by the broker; we
        clip negative swaps with `swap_annual_floor_pct` so a runaway
        rate_diff value doesn't blow up the simulation.
        """
        diff = rate_diff_pct.clip(lower=-20.0, upper=20.0) / 100.0
        annual = side_sign * diff
        # Floor: if you're paying carry, cap how bad it gets.
        annual = annual.where(annual >= self.swap_annual_floor_pct, self.swap_annual_floor_pct)
        return annual / 252.0


def default_cost_model() -> CostModel:
    return CostModel(spread_pips=dict(DEFAULT_TYPICAL_SPREAD_PIPS))
