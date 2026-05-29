from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class Decision(Base, TimestampMixin):
    """The final output of one LangGraph tick.

    Every decision — including HOLD and REJECT — is persisted with its full
    reasoning chain for Responsible-AI audit. This is the table the
    research / explainability surfaces query.
    """

    __tablename__ = "decisions"
    __table_args__ = (
        Index("ix_decisions_pair_ts", "pair", "ts"),
        Index("ix_decisions_outcome_ts", "outcome", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pair: Mapped[str] = mapped_column(
        ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False
    )
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)    # OPEN/CLOSE/HOLD/REJECT
    side: Mapped[str | None] = mapped_column(String(8))                 # LONG/SHORT
    confidence: Mapped[float | None] = mapped_column()
    rationale: Mapped[str | None] = mapped_column(Text)
    requested_units: Mapped[int | None] = mapped_column()
    risk_gbp: Mapped[float | None] = mapped_column()
    mode: Mapped[str] = mapped_column(String(16), nullable=False)       # supervised/autonomous
    approved_by: Mapped[str | None] = mapped_column(String(64))         # null for autonomous
    inputs_digest: Mapped[str | None] = mapped_column(String(64))       # hash of upstream state


class DecisionStep(Base):
    """One LangGraph node's contribution to a Decision.

    There are typically 5 rows per Decision: calendar, communications,
    signal, risk, execution. Each holds its inputs/outputs as JSONB for
    later inspection in the UI.
    """

    __tablename__ = "decision_steps"
    __table_args__ = (
        Index("ix_decision_steps_decision", "decision_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    decision_id: Mapped[int] = mapped_column(
        ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False
    )
    agent: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    inputs: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    outputs: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)


class ReasoningLog(Base):
    """Free-form reasoning blobs (e.g. LLM completions) keyed back to a step.

    Kept in its own table because these can be large and we don't always
    want them eagerly loaded with the Decision.
    """

    __tablename__ = "reasoning_log"
    __table_args__ = (
        Index("ix_reasoning_log_decision", "decision_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    decision_id: Mapped[int] = mapped_column(
        ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False
    )
    step_id: Mapped[int | None] = mapped_column(
        ForeignKey("decision_steps.id", ondelete="CASCADE")
    )
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)   # llm | rule | metric | rag
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
