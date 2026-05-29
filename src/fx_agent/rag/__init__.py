"""RAG over central-bank statements.

Pipeline:
  1. `chunker.py`  — split statements into ~512-token sliding windows.
  2. `embeddings.py` — encode with sentence-transformers locally, with
     an Ollama fallback if the local model can't load (rare on CPU).
  3. `vectorstore.py` — FAISS flat IP index + sidecar metadata.
  4. `extractor.py` — Ollama llama3.1:8b extracts a structured Pydantic
     stance object from each statement at ingest time.
  5. `retriever.py` — top-k recency-weighted retrieval given a query.
"""

from __future__ import annotations

from .schemas import ExtractedStance

# Heavier modules (extractor, retriever, ingest, vectorstore, embeddings)
# pull in FAISS / sentence-transformers / Ollama clients and are imported
# directly by their callers rather than re-exported here.

__all__ = ["ExtractedStance"]
