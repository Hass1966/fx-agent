"""Risk layer: limits, drawdown SM, correlation sizing, circuit breaker, kill switch.

Public API is small — the agent's Risk node calls `evaluate()` which
returns a `RiskDecision` (allowed/sized/rejected reason)."""

from __future__ import annotations

from .circuit_breaker import CircuitBreaker
from .correlation import CorrelationCluster, build_correlation_clusters
from .drawdown import DrawdownStateMachine
from .kill_switch import KillSwitch
from .limits import RiskLimits, load_risk_limits
from .sizing import PositionSizer, SizingResult

__all__ = [
    "CircuitBreaker",
    "CorrelationCluster",
    "DrawdownStateMachine",
    "KillSwitch",
    "PositionSizer",
    "RiskLimits",
    "SizingResult",
    "build_correlation_clusters",
    "load_risk_limits",
]
