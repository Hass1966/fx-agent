"""Data ingestion layer.

Each sub-package is one external source. Every client returns parsed,
typed records (Pydantic models) and never persists directly — persistence
is handled in `data/flows.py` so we can compose them into Prefect flows.
"""

from __future__ import annotations
