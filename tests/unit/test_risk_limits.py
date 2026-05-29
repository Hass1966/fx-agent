from __future__ import annotations

import pytest

from fx_agent.constants import Side
from fx_agent.data.fx_conversion import FXConverter, StaticRateProvider
from fx_agent.risk.limits import RiskLimits
from fx_agent.risk.sizing import PositionSizer


def _limits(**overrides) -> RiskLimits:
    base = RiskLimits(
        starting_capital_gbp=250_000.0,
        risk_per_trade_pct=0.01,
        daily_drawdown_hard_pct=0.02,
        monthly_drawdown_soft_pct=0.05,
        monthly_drawdown_hard_pct=0.10,
        max_open_positions=7,
        max_correlated_cluster_risk_pct=0.01,
        min_signal_confidence=0.55,
        correlation_window_days=60,
        correlation_high_threshold=0.6,
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


@pytest.mark.unit
async def test_sizing_respects_per_trade_budget_eur_usd():
    fx = FXConverter(StaticRateProvider({("USD", "GBP"): 0.8}))
    sizer = PositionSizer(limits=_limits(), fx=fx, stop_atr_multiple=1.5)
    res = await sizer.size(
        pair="EUR_USD", side=Side.LONG,
        equity_gbp=250_000.0, atr=0.0050, ref_price=1.0900,
        sizing_multiplier=1.0, cluster_size=1,
    )
    # budget = 0.01 * 250_000 = 2_500 GBP
    # stop distance = 1.5 * 0.0050 = 0.0075 -> 75 pips
    # pip value GBP per unit = 0.0001 * 0.8 = 8e-5
    # units = 2500 / (75 * 8e-5) = 2500 / 0.006 ≈ 416_666
    assert abs(res.units) > 0
    assert res.risk_gbp == pytest.approx(2_500.0, rel=0.01)


@pytest.mark.unit
async def test_sizing_halved_under_soft_dd():
    fx = FXConverter(StaticRateProvider({("USD", "GBP"): 0.8}))
    sizer = PositionSizer(limits=_limits(), fx=fx, stop_atr_multiple=1.5)
    full = await sizer.size(
        pair="EUR_USD", side=Side.LONG,
        equity_gbp=250_000.0, atr=0.0050, ref_price=1.0900,
        sizing_multiplier=1.0,
    )
    half = await sizer.size(
        pair="EUR_USD", side=Side.LONG,
        equity_gbp=250_000.0, atr=0.0050, ref_price=1.0900,
        sizing_multiplier=0.5,
    )
    assert abs(half.units) < abs(full.units)
    assert half.risk_gbp == pytest.approx(full.risk_gbp / 2, rel=0.05)


@pytest.mark.unit
async def test_sizing_correlation_cluster_splits_budget():
    fx = FXConverter(StaticRateProvider({("USD", "GBP"): 0.8}))
    sizer = PositionSizer(limits=_limits(), fx=fx, stop_atr_multiple=1.5)
    one = await sizer.size(
        pair="EUR_USD", side=Side.LONG,
        equity_gbp=250_000.0, atr=0.0050, ref_price=1.0900,
        sizing_multiplier=1.0, cluster_size=1,
    )
    four = await sizer.size(
        pair="EUR_USD", side=Side.LONG,
        equity_gbp=250_000.0, atr=0.0050, ref_price=1.0900,
        sizing_multiplier=1.0, cluster_size=4,
    )
    assert four.risk_gbp == pytest.approx(one.risk_gbp / 4, rel=0.05)


@pytest.mark.unit
async def test_zero_atr_returns_zero_units():
    fx = FXConverter(StaticRateProvider({("USD", "GBP"): 0.8}))
    sizer = PositionSizer(limits=_limits(), fx=fx)
    res = await sizer.size(
        pair="EUR_USD", side=Side.LONG,
        equity_gbp=250_000.0, atr=0.0, ref_price=1.0900,
    )
    assert res.units == 0
