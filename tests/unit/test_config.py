from __future__ import annotations

import os

import pytest

from fx_agent.config import Settings


def test_settings_loads_defaults():
    os.environ.pop("OANDA_API_TOKEN", None)
    s = Settings(_env_file=None)
    assert s.base_currency == "GBP"
    assert s.starting_capital_gbp == 250_000
    assert s.risk_per_trade_pct == 0.01
    assert s.daily_drawdown_hard_pct == 0.02
    assert s.monthly_drawdown_soft_pct == 0.05
    assert s.monthly_drawdown_hard_pct == 0.10
    assert s.fx_postgres_port == 5435
    assert s.fx_api_port == 8181


def test_settings_refuses_live_env():
    with pytest.raises(Exception):
        Settings(_env_file=None, oanda_env="live")  # type: ignore[arg-type]


def test_active_pairs_parsing():
    s = Settings(_env_file=None, default_pairs="EUR_USD, GBP_USD ,USD_JPY")
    assert s.active_pairs == ["EUR_USD", "GBP_USD", "USD_JPY"]
