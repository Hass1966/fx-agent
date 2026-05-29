"""FAISS-backed vector store with a pickle sidecar for metadata.

We use IndexFlatIP because:
  - Embeddings are already L2-normalised so inner product == cosine.
  - Corpus is small (<<100k chunks) — no need for IVF/HNSW.
  - Flat indexes are trivially rebuildable from the DB.
"""

from __future__ import annotations

import pickle
from dataclasses import dataclass, field
from pathlib import Path

import faiss
import numpy as np

from ..logging_setup import get_logger

_log = get_logger(__name__)


@dataclass
class ChunkMeta:
    chunk_id: int
    statement_id: int
    bank: str
    published_at_iso: str
    title: str
    text: str


@dataclass
class FAISSStore:
    dim: int
    index_path: Path
    meta_path: Path
    index: faiss.IndexFlatIP = field(init=False)
    metas: list[ChunkMeta] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.index_path.exists():
            self.index = faiss.read_index(str(self.index_path))
            with self.meta_path.open("rb") as fh:
                self.metas = pickle.load(fh)
        else:
            self.index = faiss.IndexFlatIP(self.dim)
            self.metas = []

    def add(self, vectors: np.ndarray, metas: list[ChunkMeta]) -> None:
        if vectors.size == 0:
            return
        if vectors.shape[1] != self.dim:
            raise ValueError(f"dim mismatch: {vectors.shape[1]} vs {self.dim}")
        self.index.add(vectors.astype("float32"))
        self.metas.extend(metas)

    def search(self, query: np.ndarray, top_k: int = 8) -> list[tuple[float, ChunkMeta]]:
        if self.index.ntotal == 0:
            return []
        q = query.astype("float32").reshape(1, -1)
        scores, idxs = self.index.search(q, top_k)
        out: list[tuple[float, ChunkMeta]] = []
        for score, i in zip(scores[0].tolist(), idxs[0].tolist(), strict=True):
            if i < 0 or i >= len(self.metas):
                continue
            out.append((float(score), self.metas[i]))
        return out

    def persist(self) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self.meta_path.parent.mkdir(parents=True, exist_ok=True)
        faiss.write_index(self.index, str(self.index_path))
        with self.meta_path.open("wb") as fh:
            pickle.dump(self.metas, fh)
        _log.info("rag.store.persisted", n=self.index.ntotal,
                  index_path=str(self.index_path))
