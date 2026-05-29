"""Label utilities.

We model the *direction* of the next-day close return, not its magnitude:
  y = 1 if next-day return > 0 else 0
This is the most-calibratable target for daily FX (the magnitude is
dominated by event noise, the sign is what we size against).
"""

from __future__ import annotations

import pandas as pd


def directional_label(close: pd.Series) -> pd.Series:
    nxt = close.shift(-1) / close - 1.0
    return (nxt > 0).astype("Int8")
