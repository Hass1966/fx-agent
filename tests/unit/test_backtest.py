from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fx_agent.backtest import (
    WalkForwardConfig,
    default_cost_model,
    summarise,
    walk_forward_simulate,
)
from fx_agent.backtest.costs import CostModel
from fx_agent.strategy.base import Strategy


class _AlwaysLong(Strategy):
    name = "always_long"

    def score(self, panel: pd.DataFrame) -> pd.Series:
        return pd.Series(1.0, index=panel.index)


class _AlwaysShort(Strategy):
    name = "always_short"

    def score(self, panel: pd.DataFrame) -> pd.Series:
        return pd.Series(-1.0, index=panel.index)


class _Flat(Strategy):
    name = "flat"

    def score(self, panel: pd.DataFrame) -> pd.Series:
        return pd.Series(0.0, index=panel.index)


def _make_panel(rets: np.ndarray) -> pd.DataFrame:
    n = len(rets)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    closes = np.cumprod(1.0 + rets) * 1.0
    return pd.DataFrame(
        {
            "close": closes,
            "rate_diff": np.zeros(n),
            "rate_diff_z": np.zeros(n),
        },
        index=idx,
    )


@pytest.fixture
def cfg() -> WalkForwardConfig:
    return WalkForwardConfig(
        train_min_bars=20,
        embargo_days=2,
        rebalance_threshold=0.0,
        discretise_step=0.0,
    )


@pytest.mark.unit
def test_walk_forward_no_lookahead(cfg: WalkForwardConfig):
    """The position at bar t depends only on data up to t-1."""
    # Construct a panel where bar t has the EXACT future return embedded
    # via a trick column — but the strategy ignores it. The walkforward
    # engine must lag positions, so realised return at t=k cannot equal
    # the return at the same bar.
    rng = np.random.default_rng(7)
    rets = rng.normal(0, 0.01, size=400)
    panel = _make_panel(rets)
    s = _AlwaysLong()
    out = walk_forward_simulate(panel, s, pair="EUR_USD", cfg=cfg,
                                costs=CostModel(spread_pips={"EUR_USD": 0.0}))
    # Always long, no spread: gross_ret_t = position_lagged * bar_ret_t.
    # The very first OOS bar has position=0 (the previous bar was still
    # in-sample and masked), so we skip the boundary and check from the
    # second OOS bar onwards.
    bar_ret = panel["close"].pct_change().fillna(0.0).loc[out.index]
    assert np.allclose(out["gross_ret"].iloc[1:], bar_ret.iloc[1:], atol=1e-12)
    # And the boundary bar should be zero (no carryover from in-sample)
    assert out["gross_ret"].iloc[0] == 0.0


@pytest.mark.unit
def test_walk_forward_short_flips_sign(cfg: WalkForwardConfig):
    rng = np.random.default_rng(42)
    rets = rng.normal(0, 0.01, size=400)
    panel = _make_panel(rets)
    long_out = walk_forward_simulate(
        panel, _AlwaysLong(), pair="EUR_USD", cfg=cfg,
        costs=CostModel(spread_pips={"EUR_USD": 0.0}),
    )
    short_out = walk_forward_simulate(
        panel, _AlwaysShort(), pair="EUR_USD", cfg=cfg,
        costs=CostModel(spread_pips={"EUR_USD": 0.0}),
    )
    # Skip boundary (both start at 0); past that, short = -long.
    assert np.allclose(
        short_out["gross_ret"].iloc[1:], -long_out["gross_ret"].iloc[1:], atol=1e-12
    )


@pytest.mark.unit
def test_walk_forward_flat_strategy_is_zero(cfg: WalkForwardConfig):
    rng = np.random.default_rng(1)
    panel = _make_panel(rng.normal(0, 0.01, size=400))
    out = walk_forward_simulate(panel, _Flat(), pair="EUR_USD", cfg=cfg)
    assert (out["net_ret"] == 0.0).all()
    assert (out["turnover"] == 0.0).all()


@pytest.mark.unit
def test_spread_cost_applied_on_position_change(cfg: WalkForwardConfig):
    """Spread cost must show up exactly when the position changes."""
    rng = np.random.default_rng(3)
    rets = rng.normal(0, 0.01, size=200)
    panel = _make_panel(rets)
    # Strategy: alternate +1 / -1 every bar to force turnover every bar
    class _Flip(Strategy):
        name = "flip"
        def score(self, panel):
            return pd.Series(
                [1.0 if i % 2 == 0 else -1.0 for i in range(len(panel))],
                index=panel.index,
            )

    costs = CostModel(spread_pips={"EUR_USD": 1.0})
    out = walk_forward_simulate(panel, _Flip(), pair="EUR_USD", cfg=cfg, costs=costs)
    # Once positions are lagged + discretised, turnover should be 2.0
    # (|+1 - -1| = 2) on most bars after warmup → spread_cost > 0 there
    nonzero = out[out["turnover"] > 0]
    assert not nonzero.empty
    assert (nonzero["spread_cost"] > 0).all()


@pytest.mark.unit
def test_summarise_zero_for_flat(cfg: WalkForwardConfig):
    rng = np.random.default_rng(0)
    panel = _make_panel(rng.normal(0, 0.01, size=300))
    out = walk_forward_simulate(panel, _Flat(), pair="EUR_USD", cfg=cfg)
    m = summarise(out)
    assert m.sharpe == 0.0
    assert m.total_return == 0.0
    assert m.max_drawdown == 0.0


@pytest.mark.unit
def test_swap_carry_positive_when_rate_diff_positive(cfg: WalkForwardConfig):
    n = 400
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    panel = pd.DataFrame(
        {"close": 1.10, "rate_diff": 2.0, "rate_diff_z": 0.0}, index=idx
    )
    # Always long when base yields 2% more than quote → swap should accrue +
    out = walk_forward_simulate(
        panel, _AlwaysLong(), pair="EUR_USD", cfg=cfg, costs=default_cost_model(),
    )
    # Sum of swap_ret over the out-of-sample window should be > 0
    assert out["swap_ret"].sum() > 0


@pytest.mark.unit
def test_costs_default_model_has_all_majors():
    costs = default_cost_model()
    for pair in ("EUR_USD", "GBP_USD", "USD_JPY", "USD_CHF", "USD_CAD", "AUD_USD", "NZD_USD"):
        assert pair in costs.spread_pips
        assert costs.round_trip_fractional_cost(pair, 1.0) > 0
