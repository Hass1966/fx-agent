"""FRED REST client (read-only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
from pydantic import BaseModel
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ...config import get_settings
from ...exceptions import IngestionError, TransientIngestionError
from ...logging_setup import get_logger

_log = get_logger(__name__)
_BASE_URL = "https://api.stlouisfed.org/fred"


class FREDObservation(BaseModel):
    series_id: str
    date: datetime
    value: float | None


class FREDClient:
    def __init__(self, timeout: float = 20.0) -> None:
        settings = get_settings()
        self._key = settings.fred_api_key.get_secret_value()
        if not self._key:
            _log.warning("fred.key_missing")
        self._client = httpx.AsyncClient(base_url=_BASE_URL, timeout=httpx.Timeout(timeout))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> FREDClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        params = {**params, "api_key": self._key, "file_type": "json"}
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(5),
            wait=wait_exponential(multiplier=1, min=0.5, max=10),
            retry=retry_if_exception_type(
                (httpx.TimeoutException, httpx.NetworkError, TransientIngestionError)
            ),
            reraise=True,
        ):
            with attempt:
                resp = await self._client.get(path, params=params)
                if 500 <= resp.status_code < 600:
                    raise TransientIngestionError(f"FRED 5xx: {resp.status_code}")
                if resp.status_code >= 400:
                    raise IngestionError(f"FRED {resp.status_code}: {resp.text[:200]}")
                return resp.json()
        raise RuntimeError("unreachable")  # pragma: no cover

    async def get_observations(
        self,
        series_id: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 100_000,
    ) -> list[FREDObservation]:
        params: dict[str, Any] = {"series_id": series_id, "limit": limit, "sort_order": "asc"}
        if start is not None:
            params["observation_start"] = start.date().isoformat()
        if end is not None:
            params["observation_end"] = end.date().isoformat()
        data = await self._get("/series/observations", params)
        out: list[FREDObservation] = []
        for obs in data.get("observations", []):
            val = obs.get("value")
            try:
                v: float | None = float(val) if val not in (".", None, "") else None
            except ValueError:
                v = None
            out.append(
                FREDObservation(
                    series_id=series_id,
                    date=datetime.fromisoformat(obs["date"]),
                    value=v,
                )
            )
        return out

    async def get_release_dates(
        self,
        release_id: int,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[datetime]:
        params: dict[str, Any] = {"release_id": release_id, "sort_order": "asc"}
        if start is not None:
            params["realtime_start"] = start.date().isoformat()
        if end is not None:
            params["realtime_end"] = end.date().isoformat()
        data = await self._get("/release/dates", params)
        return [datetime.fromisoformat(d["date"]) for d in data.get("release_dates", [])]
