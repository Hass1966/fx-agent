"""Domain exception hierarchy.

Rationale: distinguish *recoverable* errors (e.g. transient broker outage —
retry & alert important) from *fatal* errors (configuration broken, refuse
to run) from *risk* errors (the agent tried to do something the risk layer
forbids — log, reject, surface). Generic `Exception` catches lose this.
"""

from __future__ import annotations


class FXAgentError(Exception):
    """Root of all fx-agent exceptions."""


# ---------- configuration ----------
class ConfigError(FXAgentError):
    """A required configuration value is missing or malformed."""


# ---------- data ingestion ----------
class IngestionError(FXAgentError):
    """Generic data ingestion failure."""


class TransientIngestionError(IngestionError):
    """A transient error (HTTP 5xx, timeout). Retryable."""


class BrokerError(FXAgentError):
    """OANDA-specific."""


class BrokerDisconnected(BrokerError):
    """Stream or REST lost. Kill switch should trigger."""


class BrokerRejected(BrokerError):
    """Broker rejected an order. Not retryable without inspection."""


# ---------- model / ML ----------
class ModelError(FXAgentError):
    """Generic ML failure."""


class ModelNotFound(ModelError):
    """No artifact registered for the requested pair/version."""


class CalibrationStale(ModelError):
    """Calibration check shows ECE above threshold — recommend retrain."""


# ---------- risk ----------
class RiskError(FXAgentError):
    """The risk layer refused something. Always recoverable (we just don't act)."""


class RiskLimitBreached(RiskError):
    """A hard limit (per-trade / daily DD / monthly hard) was hit."""


class CircuitBreakerOpen(RiskError):
    """Trading is paused until manually re-enabled."""


# ---------- agents ----------
class AgentError(FXAgentError):
    """LangGraph orchestration failure."""


class AgentTimeout(AgentError):
    """An agent step exceeded the per-decision timeout."""


# ---------- rag ----------
class RAGError(FXAgentError):
    """Generic RAG layer failure."""


class ExtractionFailed(RAGError):
    """LLM extraction returned malformed JSON."""
