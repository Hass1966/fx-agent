"""Recency-aware top-k retriever.

Plain cosine retrieval over FAISS, then multiplied by a recency decay
so that an older near-identical statement doesn't outrank a fresh one.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime

from ..config import get_settings
from ..logging_setup import get_logger
from .embeddings import make_embedder
from .vectorstore import ChunkMeta, FAISSStore

_log = get_logger(__name__)


@dataclass(slots=True)
class RetrievedHit:
    score: float
    cosine: float
    recency_weight: float
    meta: ChunkMeta


class Retriever:
    def __init__(
        self,
        *,
        store: FAISSStore | None = None,
        embedder=None,
        recency_half_life_days: float = 60.0,
    ) -> None:
        settings = get_settings()
        self._embedder = embedder or make_embedder()
        self._store = store or FAISSStore(
            dim=self._embedder.dim,
            index_path=settings.rag_index_path,
            meta_path=settings.rag_meta_path,
        )
        self._half_life = recency_half_life_days

    def search(
        self,
        query: str,
        *,
        top_k: int = 8,
        bank_filter: str | None = None,
    ) -> list[RetrievedHit]:
        q = self._embedder.encode([query])[0]
        raw = self._store.search(q, top_k=top_k * 3)
        if not raw:
            return []
        now = datetime.now(tz=UTC)
        rescored: list[RetrievedHit] = []
        for cos, meta in raw:
            if bank_filter is not None and meta.bank != bank_filter:
                continue
            try:
                pub_at = datetime.fromisoformat(meta.published_at_iso)
            except ValueError:
                pub_at = now
            if pub_at.tzinfo is None:
                pub_at = pub_at.replace(tzinfo=UTC)
            age_days = max(0.0, (now - pub_at).total_seconds() / 86400.0)
            recency = math.exp(-math.log(2) * age_days / self._half_life)
            rescored.append(
                RetrievedHit(
                    score=cos * recency,
                    cosine=cos,
                    recency_weight=recency,
                    meta=meta,
                )
            )
        rescored.sort(key=lambda r: -r.score)
        return rescored[:top_k]
