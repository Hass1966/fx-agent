from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class CBStatement(Base, TimestampMixin):
    """A single central bank communication (statement, minutes, press conf).

    `kind` distinguishes statement / minutes / speech / press_conference so
    we can weight more authoritative documents higher at retrieval time.
    """

    __tablename__ = "cb_statements"
    __table_args__ = (
        UniqueConstraint("bank", "url", name="uq_cb_statement_bank_url"),
        Index("ix_cb_statements_bank_ts", "bank", "published_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bank: Mapped[str] = mapped_column(String(16), nullable=False)  # FED, ECB, BOE, ...
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # LLM-extracted structured stance (stored once at ingestion):
    extracted: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class CBChunk(Base):
    """A retrievable chunk of a CB statement.

    The FAISS index stores vectors keyed by `chunk.id`; this table holds the
    text and metadata. Keeping both in Postgres makes rebuilding the FAISS
    index from scratch cheap.
    """

    __tablename__ = "cb_chunks"
    __table_args__ = (
        Index("ix_cb_chunks_statement", "statement_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    statement_id: Mapped[int] = mapped_column(
        ForeignKey("cb_statements.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None] = mapped_column()
    embedding_model: Mapped[str | None] = mapped_column(String(128))
    embedded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
