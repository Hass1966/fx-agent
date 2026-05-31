"""Register all ORM models so Alembic autogenerate sees them.

Importing this module is enough — every model registers itself with
`Base.metadata` upon import.
"""

from __future__ import annotations

from .communications import CBChunk, CBStatement
from .decisions import Decision, DecisionStep, ReasoningLog
from .events import COTReport, MacroEvent
from .features import FeatureSnapshot
from .instruments import Pair
from .calibration_live import PredictionOutcome
from .ml import Calibration, ModelArtifact, Prediction
from .prices import PriceBar
from .risk import DrawdownState, KillSwitchState, RiskConfig, RiskEvent
from .trading import EquityPoint, Fill, Order, Position

__all__ = [
    "CBChunk",
    "CBStatement",
    "COTReport",
    "Calibration",
    "Decision",
    "DecisionStep",
    "DrawdownState",
    "EquityPoint",
    "FeatureSnapshot",
    "Fill",
    "KillSwitchState",
    "MacroEvent",
    "ModelArtifact",
    "Order",
    "Pair",
    "PredictionOutcome",
    "Position",
    "Prediction",
    "PriceBar",
    "ReasoningLog",
    "RiskConfig",
    "RiskEvent",
]
