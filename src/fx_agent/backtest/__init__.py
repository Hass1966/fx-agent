"""Walk-forward backtest engine.

The validation discipline. Every strategy (no-AI baseline, AI overlay,
anything you add later) reports performance through this single harness:

  - Expanding-window walk-forward with an embargo gap (no leakage).
  - Spread + swap (carry/financing) cost model.
  - Per-pair and aggregate metrics: Sharpe, Sortino, max DD, hit rate,
    profit factor, EV/trade, turnover, cost drag.
  - Side-by-side comparison report (`compare()`).
"""

from __future__ import annotations

from .ai_runner import run_ai_overlay_all_pairs
from .costs import CostModel, default_cost_model
from .metrics import BacktestMetrics, summarise
from .runner import (
    BacktestResult,
    compare_strategies,
    run_backtest,
    run_backtest_all_pairs,
)
from .walkforward import WalkForwardConfig, walk_forward_simulate

__all__ = [
    "BacktestMetrics",
    "BacktestResult",
    "CostModel",
    "WalkForwardConfig",
    "compare_strategies",
    "default_cost_model",
    "run_ai_overlay_all_pairs",
    "run_backtest",
    "run_backtest_all_pairs",
    "summarise",
    "walk_forward_simulate",
]
