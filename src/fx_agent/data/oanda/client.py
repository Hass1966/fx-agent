"""Base OANDA async HTTP client (httpx).

Exists so REST and streaming share auth, retry, and timeouts. Each
sub-class (REST, Stream) builds on this.
"""

from __future__ import annotations

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ...config import get_settings
from ...exceptions import BrokerDisconnected, TransientIngestionError
from ...logging_setup import get_logger

_log = get_logger(__name__)


class OandaClient:
    """Thin wrapper over httpx.AsyncClient with OANDA auth and retries."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 30.0,
        stream: bool = False,
    ) -> None:
        settings = get_settings()
        url = base_url or (settings.oanda_stream_url if stream else settings.oanda_api_url)
        token = settings.oanda_api_token.get_secret_value()
        if not token:
            _log.warning("oanda.token_missing")
        self._client = httpx.AsyncClient(
            base_url=url,
            timeout=httpx.Timeout(timeout),
            headers={
                "Authorization": f"Bearer {token}",
                "Accept-Datetime-Format": "RFC3339",
                "Content-Type": "application/json",
            },
        )

    @property
    def account_id(self) -> str:
        return get_settings().oanda_account_id

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> OandaClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
        max_attempts: int = 5,
    ) -> httpx.Response:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(max_attempts),
            wait=wait_exponential(multiplier=1, min=0.5, max=10),
            retry=retry_if_exception_type(
                (httpx.TimeoutException, httpx.NetworkError, TransientIngestionError)
            ),
            reraise=True,
        ):
            with attempt:
                resp = await self._client.request(method, path, params=params, json=json)
                if 500 <= resp.status_code < 600:
                    raise TransientIngestionError(f"OANDA 5xx: {resp.status_code}")
                if resp.status_code == 401:
                    raise BrokerDisconnected("OANDA auth rejected")
                # Surface OANDA's machine-readable rejection details (price/precision
                # mismatch, insufficient margin, etc.) instead of letting httpx raise
                # a bare HTTPStatusError that escapes BrokerError-aware callers.
                if 400 <= resp.status_code < 500:
                    from ...exceptions import BrokerRejected
                    body = (resp.text or "")[:500]
                    raise BrokerRejected(
                        f"OANDA {resp.status_code} {method} {path}: {body}"
                    )
                resp.raise_for_status()
                return resp
        raise RuntimeError("unreachable")  # pragma: no cover

    @property
    def raw(self) -> httpx.AsyncClient:
        return self._client
