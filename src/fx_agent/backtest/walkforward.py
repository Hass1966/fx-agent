"""Walk-forward simulation.

For each "test" window:
  1. **Embargo** the `embargo_days` bars *before* the test window. The
     strategy may still see history up to (test_start − embargo_days);
     beyond that we forbid lookahead.
  2. Compute scores S_t on the *entire* historical panel — but only
     consume values inside the test window. Scores at time t are based
     on data up to t-1 (no lookahead inside `Strategy.score` either).
  3. Position at t is `pos_t = round_to_unit(S_{t-1})` — i.e. signal
     observed at t-1 is acted on at t's open (we use t-1's close → t's
     return as the trade).
  4. Realised return for the bar = `pos_t * close_pct_change_t`
     minus spread when |pos_t − pos_{t-1}| > 0, plus daily swap.

Outputs a DataFrame with: signal, position, gross_ret, spread_cost,
swap_ret, net_ret, turnover. The runner aggregates this across
strategies/pairs.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..logging_setup import get_logger
from ..strategy.base import Strategy
from .costs import CostModel, default_cost_model

_log = get_logger(__name__)


@dataclass(slots=True)
class WalkForwardConfig:
    train_min_bars: int = 252        # warm-up: do not trade until ≥1 year
    embargo_days: int = 5            # gap between train tail and test head
    test_step_days: int = 21         # rebalance/log granularity (1 month)
    rebalance_threshold: float = 0.10  # only retrade if |Δscore| ≥ this
    discretise_step: float = 0.10    # round position to nearest step


def _round_to_step(x: float, step: float) -> float:
    if step <= 0:
        return x
    return float(np.round(x / step) * step)


def walk_forward_simulate(
    panel: pd.DataFrame,
    strategy: Strategy,
    *,
    pair: str,
    cfg: WalkForwardConfig | None = None,
    costs: CostModel | None = None,
) -> pd.DataFrame:
    """Run a single strategy over a single pair's panel.

    Returns one row per panel bar in the *out-of-sample* segment, with
    the full position/return decomposition.
    """
    cfg = cfg or WalkForwardConfig()
    costs = costs or default_cost_model()

    if "close" not in panel.columns or panel.empty:
        return pd.DataFrame(
            columns=["signal", "position", "gross_ret", "spread_cost",
                     "swap_ret", "net_ret", "turnover"]
        )

    panel = panel.sort_index()
    close = panel["close"].astype(float)
    bar_ret = close.pct_change().fillna(0.0)

    # Score over the whole panel (strategy contract: no lookahead inside)
    raw_signal = strategy(panel).reindex(close.index).fillna(0.0)

    # Restrict to the out-of-sample tail and apply rebalance/discretise
    if len(close) <= cfg.train_min_bars + cfg.embargo_days + 1:
        _log.warning(
            "walkforward.insufficient_data",
            pair=pair, n=len(close), needed=cfg.train_min_bars + cfg.embargo_days + 1,
        )
        return pd.DataFrame(
            columns=["signal", "position", "gross_ret", "spread_cost",
                     "swap_ret", "net_ret", "turnover"]
        )

    oos_start = cfg.train_min_bars + cfg.embargo_days
    sig = raw_signal.copy()
    # Mask in-sample (we never *act* on it; this keeps the output clean)
    sig.iloc[:oos_start] = 0.0

    # Rebalance gate + discretise
    positions: list[float] = []
    last_pos = 0.0
    for i, raw in enumerate(sig.tolist()):
        if i < oos_start:
            positions.append(0.0)
            continue
        candidate = _round_to_step(float(raw), cfg.discretise_step)
        if abs(candidate - last_pos) >= cfg.rebalance_threshold:
            last_pos = candidate
        positions.append(last_pos)
    pos = pd.Series(positions, index=sig.index, name="position")

    # Lag positions by 1 bar — act on yesterday's signal at today's open
    traded_pos = pos.shift(1).fillna(0.0)

    # Gross return: traded position × today's bar return
    gross_ret = traded_pos * bar_ret

    # Turnover and spread cost
    turnover = (traded_pos - traded_pos.shift(1).fillna(0.0)).abs()
    spread_unit = costs.round_trip_fractional_cost(pair, float(close.iloc[-1] or 1.0))
    spread_cost = turnover * spread_unit

    # Swap: side sign of held position × daily rate-diff fraction
    rate_diff_pct = panel.get("rate_diff", pd.Series(0.0, index=panel.index)).astype(float)
    swap_ret = costs.daily_swap_return(pair, np.sign(traded_pos), rate_diff_pct) * traded_pos.abs()

    net_ret = gross_ret - spread_cost + swap_ret

    out = pd.DataFrame(
        {
            "signal": sig,
            "position": traded_pos,
            "gross_ret": gross_ret,
            "spread_cost": spread_cost,
            "swap_ret": swap_ret,
            "net_ret": net_ret,
            "turnover": turnover,
        },
        index=sig.index,
    )
    return out.iloc[oos_start:]
