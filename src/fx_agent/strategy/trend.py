"""Time-series momentum strategy.

The canonical "trend" edge in FX: returns over the last 12 months
*excluding* the most recent month tend to continue. The exclusion is
intentional — it filters out the short-term mean reversion that often
follows a single big day.

Formula:
    mom = log(close[t-21]) - log(close[t-252])     # 12m return ex last month
    sig = mom / (k * sigma)                         # scale by realised vol
    score = clip(sig, -1, +1)

We supplement with a 1-month confirmation: if `ret_20` disagrees with the
12-1 signal by a large amount, the gate dampens.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .base import Strategy, _safe_div


@dataclass(slots=True)
class TrendParams:
    long_window: int = 252         # ~ 12 months
    skip_window: int = 21          # ~ 1 month skip (short-term reversal filter)
    vol_window: int = 63           # ~ 3 months realised vol
    vol_scale: float = 4.0         # 4 stdev moves the signal to its cap
    confirmation_window: int = 20  # 1-month confirmation


class TrendStrategy(Strategy):
    name = "trend"

    def __init__(self, params: TrendParams | None = None) -> None:
        self.params = params or TrendParams()

    def score(self, panel: pd.DataFrame) -> pd.Series:
        p = self.params
        if "close" not in panel.columns:
            return pd.Series(0.0, index=panel.index, name=self.name)

        close = panel["close"].astype(float)
        log_c = np.log(close.replace(0, np.nan))

        # 12-1 momentum: log return from t-long to t-skip
        mom = (log_c.shift(p.skip_window) - log_c.shift(p.long_window))

        # Realised vol: daily log-return std, annualised proxy
        log_r1 = log_c.diff()
        vol = log_r1.rolling(p.vol_window, min_periods=p.vol_window // 2).std()

        raw = _safe_div(mom, vol * p.vol_scale).clip(lower=-1.0, upper=1.0)

        # Confirmation: dampen when 1-month and 12-1m disagree strongly
        conf_ret = log_c - log_c.shift(p.confirmation_window)
        same_sign = np.sign(conf_ret).fillna(0) * np.sign(raw).fillna(0)
        # +1 agree, -1 disagree, 0 either zero. Map: 1.0 if agree, 0.6 if 0, 0.3 if disagree.
        damp = same_sign.map({1.0: 1.0, 0.0: 0.6, -1.0: 0.3}).fillna(0.6)

        return raw * damp
