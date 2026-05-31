"""Value / mean-reversion strategy — STUB.

True FX value (PPP / REER deviation) needs multi-year horizons and barely
moves on a 2-year sample. We keep the class so the combiner has a stable
interface, but the score is always 0 for now. Flesh out when you have
>5 years of daily history.
"""

from __future__ import annotations

import pandas as pd

from .base import Strategy


class ValueStrategy(Strategy):
    name = "value"

    def score(self, panel: pd.DataFrame) -> pd.Series:
        return pd.Series(0.0, index=panel.index, name=self.name)
