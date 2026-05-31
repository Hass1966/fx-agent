"""Carry strategy — long high-yield, short low-yield.

The canonical FX edge. We use the pre-computed `rate_diff_z` from
`features/macro_features.py` (base policy rate minus quote policy rate,
z-scored over a rolling 1-year window).

  rate_diff_z > 0  -> base ccy yields more -> long pair (+1 max at z=2)
  rate_diff_z < 0  -> quote ccy yields more -> short pair (-1 max at z=-2)

The gate prevents trading the carry when the differential is near
historical neutral, which would otherwise just collect spread.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .base import Strategy


@dataclass(slots=True)
class CarryParams:
    scale_z: float = 2.0          # |z| at which we go full-size
    gate_z_low: float = 0.5       # below this |z|, output is 0
    gate_z_high: float = 1.0      # at this |z|, the gate is fully open
    fallback_to_raw_rate_diff: bool = True
    raw_rate_diff_scale: float = 3.0  # 3 ppts → full size if no z available


class CarryStrategy(Strategy):
    name = "carry"

    def __init__(self, params: CarryParams | None = None) -> None:
        self.params = params or CarryParams()

    def score(self, panel: pd.DataFrame) -> pd.Series:
        p = self.params
        if "rate_diff_z" in panel.columns and panel["rate_diff_z"].abs().sum() > 0:
            z = panel["rate_diff_z"].astype(float)
        elif p.fallback_to_raw_rate_diff and "rate_diff" in panel.columns:
            # No rolling history yet → scale the raw differential
            z = panel["rate_diff"].astype(float) / p.raw_rate_diff_scale
        else:
            return pd.Series(0.0, index=panel.index, name=self.name)

        # Raw directional score
        raw = (z / p.scale_z).clip(lower=-1.0, upper=1.0)

        # Smooth gate on |z| — kills near-neutral trades that lose to spread
        gate_open = (
            ((z.abs() - p.gate_z_low) / (p.gate_z_high - p.gate_z_low))
            .clip(lower=0.0, upper=1.0)
        )
        return raw * gate_open
