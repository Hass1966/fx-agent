"""Embedding layer.

Primary: sentence-transformers `all-MiniLM-L6-v2` running locally on CPU.
Fallback: Ollama's `nomic-embed-text` (already pulled on this host).

We pick MiniLM as primary because it's tiny (80MB) and good enough for
short-paragraph retrieval; Ollama is the fallback so we don't hard-fail
when sentence-transformers can't load model weights for any reason.
"""

from __future__ import annotations

from typing import Protocol

import httpx
import numpy as np

from ..config import get_settings
from ..exceptions import RAGError
from ..logging_setup import get_logger

_log = get_logger(__name__)


class Embedder(Protocol):
    dim: int

    def encode(self, texts: list[str]) -> np.ndarray: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str | None = None) -> None:
        settings = get_settings()
        from sentence_transformers import SentenceTransformer  # local import: heavy
        name = model_name or settings.rag_embed_model_local
        self._model = SentenceTransformer(name, device="cpu")
        self.model_name = name
        self.dim = int(self._model.get_sentence_embedding_dimension())

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype="float32")
        vecs = self._model.encode(
            texts, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False
        )
        return np.asarray(vecs, dtype="float32")


class OllamaEmbedder:
    """Fallback embedder via Ollama HTTP API."""

    def __init__(self, host: str | None = None, model: str | None = None) -> None:
        settings = get_settings()
        self._host = (host or settings.ollama_host).rstrip("/")
        self.model_name = model or settings.ollama_embed_model
        self._client = httpx.Client(timeout=60.0)
        # probe dim by encoding once
        v = self._encode_one("probe")
        self.dim = v.size

    def _encode_one(self, text: str) -> np.ndarray:
        resp = self._client.post(
            f"{self._host}/api/embeddings",
            json={"model": self.model_name, "prompt": text},
        )
        resp.raise_for_status()
        data = resp.json()
        emb = np.asarray(data.get("embedding", []), dtype="float32")
        if emb.size == 0:
            raise RAGError("Ollama returned empty embedding")
        # normalise to unit length for cosine via inner-product index
        norm = np.linalg.norm(emb)
        if norm > 0:
            emb = emb / norm
        return emb

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype="float32")
        return np.stack([self._encode_one(t) for t in texts], axis=0)


def make_embedder() -> Embedder:
    """Try local sentence-transformers; on failure fall back to Ollama."""
    try:
        return SentenceTransformerEmbedder()
    except Exception as e:
        _log.warning("rag.embedder.local_failed_fallback_ollama", error=str(e))
        return OllamaEmbedder()
