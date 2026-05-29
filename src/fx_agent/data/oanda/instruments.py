"""OANDA instrument metadata (margin rates, min trade size etc.)."""

from __future__ import annotations

from typing import Any

from .client import OandaClient


async def list_instruments(client: OandaClient | None = None) -> list[dict[str, Any]]:
    c = client or OandaClient()
    try:
        resp = await c.request(
            "GET", f"/v3/accounts/{c.account_id}/instruments"
        )
        return resp.json().get("instruments", [])
    finally:
        if client is None:
            await c.aclose()
