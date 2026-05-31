"""AI-overlay backtest runner.

Per pair:
  1. Load feature panel.
  2. Build an AIView (walk-forward retraining, no leakage by default).
  3. Construct AIOverlayStrategy(baseline_factory(), ai_view).
  4. Walk-forward simulate; compute metrics.
Aggregate to a basket like the regular runner.

Static (single-fit) predictor is available behind `use_walkforward=False`
for fast sanity checking; its numbers are *inflated* and must not be
reported as honest AI lift.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import pandas as pd

from ..constants import MAJOR_USD_PAIRS
from ..logging_setup import get_logger
from ..ml.datasets import load_panel
from ..strategy import (
    AIOverlayParams,
    AIOverlayStrategy,
    BaselineCombiner,
    CarryStrategy,
    Strategy,
    TrendStrategy,
    ValueStrategy,
)
from ..strategy.predictors import (
    build_static_ai_view,
    build_walkforward_ai_view,
)
from .costs import CostModel, default_cost_model
from .metrics import summarise
from .runner import BacktestResult
from .walkforward import WalkForwardConfig, walk_forward_simulate

_log = get_logger(__name__)


def default_baseline() -> Strategy:
    return BaselineCombiner([CarryStrategy(), TrendStrategy(), ValueStrategy()])


async def run_ai_overlay_all_pairs(
    pairs: list[str] | None = None,
    *,
    baseline_factory: Callable[[], Strategy] = default_baseline,
    overlay_params: AIOverlayParams | None = None,
    cfg: WalkForwardConfig | None = None,
    costs: CostModel | None = None,
    use_walkforward: bool = True,
    name: str | None = None,
) -> BacktestResult:
    """Run baseline + AI overlay across `pairs`. Returns aggregate basket too."""
    pairs = pairs or list(MAJOR_USD_PAIRS)
    cfg = cfg or WalkForwardConfig()
    costs = costs or default_cost_model()
    overlay_params = overlay_params or AIOverlayParams()

    result_name = name or ("baseline+ai" if use_walkforward else "baseline+ai_static")
    result = BacktestResult(strategy_name=result_name)

    builder = build_walkforward_ai_view if use_walkforward else build_static_ai_view

    started = time.monotonic()
    for p in pairs:
        panel = await load_panel(p)
        if panel.empty:
            continue

        ai_view = await builder(p, panel)
        baseline = baseline_factory()
        overlay = AIOverlayStrategy(baseline=baseline, ai=ai_view, params=overlay_params)
        curve = walk_forward_simulate(panel, overlay, pair=p, cfg=cfg, costs=costs)
        if curve.empty:
            continue
        m = summarise(curve)
        result.by_pair_metrics[p] = m
        result.by_pair_curves[p] = curve
        _log.info(
            "backtest.ai.pair_done",
            pair=p, sharpe=round(m.sharpe, 3),
            total_return=round(m.total_return, 4),
            max_dd=round(m.max_drawdown, 4),
            walkforward=use_walkforward,
        )

    if result.by_pair_curves:
        basket = pd.concat(
            [c["net_ret"].rename(p) for p, c in result.by_pair_curves.items()],
            axis=1,
        ).fillna(0.0)
        agg = pd.DataFrame({"net_ret": basket.mean(axis=1)})
        agg["turnover"] = pd.concat(
            [c["turnover"].rename(p) for p, c in result.by_pair_curves.items()], axis=1
        ).fillna(0.0).mean(axis=1)
        agg["gross_ret"] = pd.concat(
            [c["gross_ret"].rename(p) for p, c in result.by_pair_curves.items()], axis=1
        ).fillna(0.0).mean(axis=1)
        agg["spread_cost"] = pd.concat(
            [c["spread_cost"].rename(p) for p, c in result.by_pair_curves.items()], axis=1
        ).fillna(0.0).mean(axis=1)
        agg["swap_ret"] = pd.concat(
            [c["swap_ret"].rename(p) for p, c in result.by_pair_curves.items()], axis=1
        ).fillna(0.0).mean(axis=1)
        result.aggregate_curve = agg
        result.aggregate_metrics = summarise(agg)

    elapsed = time.monotonic() - started
    _log.info("backtest.ai.done", pairs=len(pairs), elapsed_s=round(elapsed, 1),
              walkforward=use_walkforward)
    return result
