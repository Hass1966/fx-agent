"""Structured outputs that the LLM extractor returns.

Why Pydantic: the LLM produces JSON-as-string; Pydantic validates and
narrows the types so downstream code sees correctly-typed values.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ExtractedStance(BaseModel):
    """One row of structured analysis per central-bank statement."""

    bank: str
    hawkishness: float = Field(..., ge=-1.0, le=1.0, description="-1 dovish, +1 hawkish")
    stance_summary: str = Field("", max_length=500)
    rate_direction: Literal["hike", "cut", "hold", "unclear"]
    key_drivers: list[str] = Field(default_factory=list, max_length=8)
    economic_concerns: list[str] = Field(default_factory=list, max_length=8)
    forward_guidance: str | None = Field(None, max_length=500)
    confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("stance_summary", mode="before")
    @classmethod
    def _coerce_none_summary(cls, v: object) -> str:
        # The LLM occasionally emits `"stance_summary": null` (esp. on
        # index/navigation pages with no policy content). Treat that as an
        # empty summary rather than discarding an otherwise-valid extraction.
        if v is None:
            return ""
        return str(v)[:500]
