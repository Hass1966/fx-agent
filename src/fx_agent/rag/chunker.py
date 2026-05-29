"""Sliding-window chunker for long-form central bank text."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Crude paragraph splitter — central bank texts are well-structured so
# splitting on blank lines plus an internal length cap is sufficient.
_PARA_RE = re.compile(r"\n\s*\n+")


@dataclass(slots=True)
class Chunk:
    index: int
    text: str
    token_estimate: int


def _estimate_tokens(text: str) -> int:
    # rough 4-chars-per-token heuristic — close enough for sizing.
    return max(1, len(text) // 4)


def chunk_text(text: str, *, max_tokens: int = 512, stride_tokens: int = 64) -> list[Chunk]:
    """Build overlapping chunks of up to `max_tokens` with `stride_tokens` overlap.

    We assemble paragraphs greedily until the next would push us over
    `max_tokens`; on rollover we carry the trailing `stride_tokens`-worth
    of text into the next chunk to preserve cross-paragraph context.
    """
    paragraphs = [p.strip() for p in _PARA_RE.split(text.strip()) if p.strip()]
    chunks: list[Chunk] = []
    current: list[str] = []
    current_tokens = 0
    for p in paragraphs:
        p_tokens = _estimate_tokens(p)
        if current_tokens + p_tokens > max_tokens and current:
            chunks.append(
                Chunk(index=len(chunks), text="\n\n".join(current), token_estimate=current_tokens)
            )
            # carry tail
            tail: list[str] = []
            tail_tokens = 0
            for q in reversed(current):
                qt = _estimate_tokens(q)
                if tail_tokens + qt > stride_tokens:
                    break
                tail.insert(0, q)
                tail_tokens += qt
            current = tail + [p]
            current_tokens = tail_tokens + p_tokens
        else:
            current.append(p)
            current_tokens += p_tokens
    if current:
        chunks.append(
            Chunk(index=len(chunks), text="\n\n".join(current), token_estimate=current_tokens)
        )
    return chunks
