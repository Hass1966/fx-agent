"""Top-level driver: run one strategy across all pairs, aggregate, compare."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ..constants import MAJOR_USD_PAIRS
from ..logging_setup import get_logger
from ..ml.datasets import load_panel
from ..strategy.base import Strategy
from .costs import CostModel, default_cost_model
from .metrics import BacktestMetrics, summarise
from .walkforward import WalkForwardConfig, walk_forward_simulate

_log = get_logger(__name__)


@dataclass(slots=True)
class BacktestResult:
    strategy_name: str
    by_pair_metrics: dict[str, BacktestMetrics] = field(default_factory=dict)
    by_pair_curves: dict[str, pd.DataFrame] = field(default_factory=dict)
    aggregate_metrics: BacktestMetrics | None = None
    aggregate_curve: pd.DataFrame | None = None

    def as_dict(self) -> dict:
        return {
            "strategy": self.strategy_name,
            "aggregate": self.aggregate_metrics.as_dict() if self.aggregate_metrics else {},
            "by_pair": {p: m.as_dict() for p, m in self.by_pair_metrics.items()},
        }


async def run_backtest(
    strategy: Strategy,
    pair: str,
    *,
    cfg: WalkForwardConfig | None = None,
    costs: CostModel | None = None,
) -> tuple[BacktestMetrics, pd.DataFrame]:
    panel = await load_panel(pair)
    if panel.empty:
        return summarise(pd.DataFrame()), pd.DataFrame()
    curve = walk_forward_simulate(panel, strategy, pair=pair, cfg=cfg, costs=costs)
    return summarise(curve), curve


async def run_backtest_all_pairs(
    strategy: Strategy,
    pairs: list[str] | None = None,
    *,
    cfg: WalkForwardConfig | None = None,
    costs: CostModel | None = None,
) -> BacktestResult:
    """Run a strategy across `pairs`. Aggregate is the equal-weighted basket."""
    pairs = pairs or list(MAJOR_USD_PAIRS)
    cfg = cfg or WalkForwardConfig()
    costs = costs or default_cost_model()

    result = BacktestResult(strategy_name=strategy.name)

    for p in pairs:
        m, curve = await run_backtest(strategy, p, cfg=cfg, costs=costs)
        result.by_pair_metrics[p] = m
        if not curve.empty:
            result.by_pair_curves[p] = curve
            _log.info("backtest.pair_done",
                      strategy=strategy.name, pair=p,
                      sharpe=round(m.sharpe, 3),
                      total_return=round(m.total_return, 4),
                      max_dd=round(m.max_drawdown, 4))

    if result.by_pair_curves:
        # Equal-weight basket: mean net_ret across pairs at each timestamp.
        basket = (
            pd.concat(
                [c["net_ret"].rename(p) for p, c in result.by_pair_curves.items()],
                axis=1,
            )
            .fillna(0.0)
        )
        basket["net_ret"] = basket.mean(axis=1)
        # Reconstruct an aggregate frame with the same column shape as a pair curve
        agg = pd.DataFrame({"net_ret": basket["net_ret"]})
        agg["turnover"] = (
            pd.concat([c["turnover"].rename(p) for p, c in result.by_pair_curves.items()], axis=1)
            .fillna(0.0).mean(axis=1)
        )
        agg["gross_ret"] = (
            pd.concat([c["gross_ret"].rename(p) for p, c in result.by_pair_curves.items()], axis=1)
            .fillna(0.0).mean(axis=1)
        )
        agg["spread_cost"] = (
            pd.concat([c["spread_cost"].rename(p) for p, c in result.by_pair_curves.items()], axis=1)
            .fillna(0.0).mean(axis=1)
        )
        agg["swap_ret"] = (
            pd.concat([c["swap_ret"].rename(p) for p, c in result.by_pair_curves.items()], axis=1)
            .fillna(0.0).mean(axis=1)
        )
        result.aggregate_curve = agg
        result.aggregate_metrics = summarise(agg)

    return result


async def compare_strategies(
    strategies: list[Strategy],
    pairs: list[str] | None = None,
    *,
    cfg: WalkForwardConfig | None = None,
    costs: CostModel | None = None,
) -> dict[str, BacktestResult]:
    """Run all strategies on the same pairs and return keyed results."""
    out: dict[str, BacktestResult] = {}
    for s in strategies:
        out[s.name] = await run_backtest_all_pairs(s, pairs, cfg=cfg, costs=costs)
    return out


def format_report(results: dict[str, BacktestResult]) -> str:
    """A side-by-side text report.

    Columns are strategies; rows are headline metrics for each pair and
    the aggregate basket.
    """
    if not results:
        return "(no results)"
    strat_names = list(results.keys())

    def fmt(v: float, kind: str) -> str:
        if kind == "pct":
            return f"{v*100:+.2f}%"
        if kind == "ratio":
            return f"{v:+.2f}"
        if kind == "int":
            return f"{int(v):d}"
        return f"{v:.4f}"

    rows: list[list[str]] = []
    header = ["metric", "pair"] + strat_names
    rows.append(header)

    # Per-pair Sharpe + total return + max DD
    sample = next(iter(results.values()))
    pairs = list(sample.by_pair_metrics.keys())
    for pair in pairs:
        for label, attr, kind in (
            ("sharpe", "sharpe", "ratio"),
            ("total_ret", "total_return", "pct"),
            ("max_dd", "max_drawdown", "pct"),
        ):
            row = [label, pair]
            for sn in strat_names:
                m = results[sn].by_pair_metrics.get(pair)
                row.append(fmt(getattr(m, attr), kind) if m else "-")
            rows.append(row)
    # Aggregate basket
    for label, attr, kind in (
        ("sharpe", "sharpe", "ratio"),
        ("sortino", "sortino", "ratio"),
        ("total_ret", "total_return", "pct"),
        ("cagr", "cagr", "pct"),
        ("max_dd", "max_drawdown", "pct"),
        ("calmar", "calmar", "ratio"),
        ("hit_rate", "hit_rate", "pct"),
        ("profit_factor", "profit_factor", "ratio"),
        ("ev_per_bar", "ev_per_bar", "pct"),
        ("n_trades", "n_trades", "int"),
        ("spread_drag", "spread_drag", "pct"),
        ("swap_contribution", "swap_contribution", "pct"),
    ):
        row = [label, "ALL"]
        for sn in strat_names:
            m = results[sn].aggregate_metrics
            row.append(fmt(getattr(m, attr), kind) if m else "-")
        rows.append(row)

    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    out_lines = []
    for i, row in enumerate(rows):
        line = "  ".join(c.ljust(widths[j]) for j, c in enumerate(row))
        out_lines.append(line)
        if i == 0:
            out_lines.append("-" * len(line))
    return "\n".join(out_lines)
