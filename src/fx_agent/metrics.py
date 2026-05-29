"""Prometheus instrumentation.

Single global registry. Each subsystem imports the counters/histograms it
needs. We deliberately keep label cardinality bounded:
  - `pair` is bounded to ~7
  - `session` is bounded to 4
  - `agent` is bounded to 5
Any free-form text goes into logs, not metric labels.
"""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

registry: CollectorRegistry = REGISTRY  # explicit alias

# ---------- HTTP ----------
http_requests_total = Counter(
    "fx_http_requests_total",
    "Total HTTP requests received",
    labelnames=("method", "route", "status"),
)
http_request_duration_seconds = Histogram(
    "fx_http_request_duration_seconds",
    "HTTP request duration in seconds",
    labelnames=("method", "route"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)

# ---------- agent ----------
agent_decisions_total = Counter(
    "fx_agent_decisions_total",
    "Agent decisions emitted",
    labelnames=("pair", "outcome"),
)
agent_decisions_rejected_total = Counter(
    "fx_agent_decisions_rejected_total",
    "Decisions rejected by risk layer",
    labelnames=("pair", "reason"),
)
agent_step_duration_seconds = Histogram(
    "fx_agent_step_duration_seconds",
    "LangGraph node execution time",
    labelnames=("agent",),
    buckets=(0.01, 0.05, 0.1, 0.5, 1, 5, 10, 30, 60),
)
agent_mode = Gauge(
    "fx_agent_mode",
    "0=supervised, 1=autonomous",
)
kill_switch_active = Gauge(
    "fx_kill_switch_active",
    "1 if kill switch tripped",
)

# ---------- trading ----------
trades_total = Counter(
    "fx_trades_total",
    "Trades executed",
    labelnames=("pair", "side", "session"),
)
open_positions = Gauge(
    "fx_open_positions",
    "Number of currently open positions",
)
equity_gbp = Gauge(
    "fx_equity_gbp",
    "Account equity in GBP",
)
pnl_daily_gbp = Gauge(
    "fx_pnl_daily_gbp",
    "Realised + unrealised P&L today in GBP",
)
total_exposure_gbp = Gauge(
    "fx_total_exposure_gbp",
    "Absolute notional exposure across all positions, GBP",
)
net_usd_exposure_gbp = Gauge(
    "fx_net_usd_exposure_gbp",
    "Net long-USD vs short-USD exposure, GBP",
)

# ---------- risk ----------
drawdown_daily_pct = Gauge(
    "fx_drawdown_daily_pct",
    "Today's drawdown as fraction of starting equity",
)
drawdown_monthly_pct = Gauge(
    "fx_drawdown_monthly_pct",
    "MTD drawdown as fraction of month-start equity",
)
drawdown_daily_limit_pct = Gauge(
    "fx_drawdown_daily_limit_pct",
    "Configured daily DD hard limit",
)

# ---------- model ----------
feature_psi = Gauge(
    "fx_feature_psi",
    "Population stability index per feature (drift)",
    labelnames=("feature",),
)
prediction_confidence = Gauge(
    "fx_prediction_confidence",
    "Latest prediction confidence by pair",
    labelnames=("pair",),
)
model_train_duration_seconds = Histogram(
    "fx_model_train_duration_seconds",
    "Model training wall-clock",
    labelnames=("model",),
    buckets=(1, 5, 15, 60, 300, 900, 3600),
)

# ---------- ingestion ----------
ingest_runs_total = Counter(
    "fx_ingest_runs_total",
    "Ingestion runs completed",
    labelnames=("source", "outcome"),
)
ingest_duration_seconds = Histogram(
    "fx_ingest_duration_seconds",
    "Ingestion run duration",
    labelnames=("source",),
    buckets=(0.1, 0.5, 1, 5, 15, 60, 300),
)
broker_disconnects_total = Counter(
    "fx_broker_disconnects_total",
    "OANDA stream disconnects",
)


def render() -> tuple[bytes, str]:
    """Return (body, content_type) for the /metrics endpoint."""
    return generate_latest(registry), CONTENT_TYPE_LATEST
