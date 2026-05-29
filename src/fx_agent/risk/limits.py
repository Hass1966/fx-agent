"""Risk limits loaded from `risk_config` table.

The Risk node reads these every tick (cheap; <1ms). Defaults sit in the
config & migration so the UI can override at runtime.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select

from ..db.engine import get_session
from ..db.models import RiskConfig
from ..logging_setup import get_logger

_log = get_logger(__name__)


@dataclass(slots=True)
class RiskLimits:
    starting_capital_gbp: float
    risk_per_trade_pct: float
    daily_drawdown_hard_pct: float
    monthly_drawdown_soft_pct: float
    monthly_drawdown_hard_pct: float
    max_open_positions: int
    max_correlated_cluster_risk_pct: float
    min_signal_confidence: float
    correlation_window_days: int
    correlation_high_threshold: float


_DEFAULTS = RiskLimits(
    starting_capital_gbp=100_000.0,  # matches the funded OANDA practice account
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


async def load_risk_limits() -> RiskLimits:
    """Read all values; missing keys fall back to defaults."""
    async with get_session() as session:
        rows = (await session.execute(select(RiskConfig.key, RiskConfig.value))).all()
    by_key = {k: v for k, v in rows}

    def _get(k: str, fallback):
        v = by_key.get(k)
        if v is None:
            return fallback
        # JSONB returns python primitives directly
        return v

    return RiskLimits(
        starting_capital_gbp=float(_get("starting_capital_gbp", _DEFAULTS.starting_capital_gbp)),
        risk_per_trade_pct=float(_get("risk_per_trade_pct", _DEFAULTS.risk_per_trade_pct)),
        daily_drawdown_hard_pct=float(_get("daily_drawdown_hard_pct", _DEFAULTS.daily_drawdown_hard_pct)),
        monthly_drawdown_soft_pct=float(_get("monthly_drawdown_soft_pct", _DEFAULTS.monthly_drawdown_soft_pct)),
        monthly_drawdown_hard_pct=float(_get("monthly_drawdown_hard_pct", _DEFAULTS.monthly_drawdown_hard_pct)),
        max_open_positions=int(_get("max_open_positions", _DEFAULTS.max_open_positions)),
        max_correlated_cluster_risk_pct=float(_get("max_correlated_cluster_risk_pct", _DEFAULTS.max_correlated_cluster_risk_pct)),
        min_signal_confidence=float(_get("min_signal_confidence", _DEFAULTS.min_signal_confidence)),
        correlation_window_days=int(_get("correlation_window_days", _DEFAULTS.correlation_window_days)),
        correlation_high_threshold=float(_get("correlation_high_threshold", _DEFAULTS.correlation_high_threshold)),
    )
