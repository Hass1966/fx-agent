from __future__ import annotations

import pytest

from fx_agent.data.fx_conversion import FXConverter, StaticRateProvider


@pytest.mark.unit
async def test_to_gbp_passthrough():
    fx = FXConverter(StaticRateProvider({("USD", "GBP"): 0.8}))
    assert await fx.to_gbp(100.0, "GBP") == 100.0


@pytest.mark.unit
async def test_to_gbp_usd():
    fx = FXConverter(StaticRateProvider({("USD", "GBP"): 0.8}))
    assert await fx.to_gbp(100.0, "USD") == pytest.approx(80.0)


@pytest.mark.unit
async def test_inverse_lookup():
    # provider only has GBP->USD = 1.25; FXConverter must invert to USD->GBP
    fx = FXConverter(StaticRateProvider({("GBP", "USD"): 1.25}))
    assert await fx.to_gbp(100.0, "USD") == pytest.approx(80.0)


@pytest.mark.unit
async def test_pip_value_gbp_eur_usd():
    # EUR_USD pip = 0.0001, units = 10_000 -> 1 USD per pip
    # USD -> GBP at 0.8 -> 0.8 GBP per pip
    fx = FXConverter(StaticRateProvider({("USD", "GBP"): 0.8}))
    pv = await fx.pip_value_gbp("EUR_USD", 10_000, 0.0001)
    assert pv == pytest.approx(0.8, rel=1e-9)


@pytest.mark.unit
async def test_pip_value_gbp_usd_jpy():
    # USD_JPY pip = 0.01, units = 10_000 -> 100 JPY per pip
    # JPY -> GBP at 0.0055 -> 0.55 GBP per pip
    fx = FXConverter(StaticRateProvider({("JPY", "GBP"): 0.0055}))
    pv = await fx.pip_value_gbp("USD_JPY", 10_000, 0.01)
    assert pv == pytest.approx(0.55, rel=1e-9)


@pytest.mark.unit
async def test_position_notional_gbp_jpy():
    # USD_JPY notional in JPY = units * price; convert to GBP
    fx = FXConverter(StaticRateProvider({("JPY", "GBP"): 0.0055}))
    notional = await fx.position_notional_gbp("USD_JPY", 10_000, 150.0)
    # 10_000 * 150 = 1_500_000 JPY * 0.0055 = 8250 GBP
    assert notional == pytest.approx(8250.0, rel=1e-9)
