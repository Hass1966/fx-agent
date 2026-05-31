"""Shared state object passed between LangGraph nodes."""

from __future__ import annotations

from datetime import datetime
from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # ---- inputs ----
    tick_id: str
    pair: str
    ts: datetime
    mode: str                          # supervised | autonomous

    # ---- calendar agent ----
    upcoming_high_impact: list[dict[str, Any]]
    last_surprise: dict[str, Any] | None

    # ---- communications agent ----
    cb_stance: dict[str, float]        # ccy -> hawkishness
    cb_evidence: list[dict[str, Any]]  # top-k RAG hits

    # ---- signal agent ----
    prob_up: float
    confidence: float
    expected_return: float | None
    feature_attribution: dict[str, float]
    model_id: int | None

    # ---- risk agent ----
    risk_ok: bool
    risk_reason: str
    side: str | None                   # LONG/SHORT or None
    units: int | None
    stop_loss_price: float | None
    take_profit_price: float | None
    risk_gbp: float | None
    sizing_multiplier: float

    # Close-on-flip: Risk Agent sets these when the opposite-side signal
    # has enough conviction to flatten the existing position.
    close_existing: bool
    close_existing_side: str           # the side we're closing (LONG/SHORT)
    close_reason: str

    # ---- execution agent ----
    executed: bool
    outcome: str                       # OPEN/CLOSE/HOLD/REJECT
    order_id: int | None
    rationale: str

    # ---- audit ----
    decision_id: int | None
    step_traces: list[dict[str, Any]]
    errors: list[str]
