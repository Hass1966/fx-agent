"""LLM-driven structured stance extractor.

Uses Ollama llama3.1:8b in JSON-mode. The result is validated through
the `ExtractedStance` Pydantic model — invalid JSON or out-of-range
values raise `ExtractionFailed`, which the caller treats as recoverable
(skip and log).
"""

from __future__ import annotations

import json
from datetime import datetime

import httpx
from pydantic import ValidationError
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ..config import get_settings
from ..exceptions import ExtractionFailed
from ..logging_setup import get_logger
from .prompts import EXTRACTION_SYSTEM, EXTRACTION_USER_TMPL
from .schemas import ExtractedStance

_log = get_logger(__name__)


class StanceExtractor:
    def __init__(
        self,
        host: str | None = None,
        model: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        settings = get_settings()
        self._host = (host or settings.ollama_host).rstrip("/")
        self.model = model or settings.ollama_llm_model
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> StanceExtractor:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def extract(
        self,
        *,
        bank: str,
        title: str,
        published_at: datetime,
        body: str,
        body_token_cap: int = 6000,
    ) -> ExtractedStance:
        # truncate body to fit the model's context window without an extra dep
        body = body[: body_token_cap * 4]  # 4 chars/token heuristic
        user = EXTRACTION_USER_TMPL.format(
            bank=bank,
            title=title[:240],
            published_at=published_at.isoformat(),
            body=body,
        )
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=1, min=1, max=5),
            retry=retry_if_exception_type((httpx.TimeoutException, httpx.NetworkError)),
            reraise=True,
        ):
            with attempt:
                resp = await self._client.post(
                    f"{self._host}/api/chat",
                    json={
                        "model": self.model,
                        "format": "json",
                        "options": {"temperature": 0.0},
                        "stream": False,
                        "messages": [
                            {"role": "system", "content": EXTRACTION_SYSTEM},
                            {"role": "user", "content": user},
                        ],
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                content = data.get("message", {}).get("content", "")
                try:
                    parsed = json.loads(content)
                except json.JSONDecodeError as e:
                    raise ExtractionFailed(f"Ollama returned non-JSON: {content[:200]}") from e
                # The model sometimes omits 'bank' — backfill from caller.
                parsed.setdefault("bank", bank)
                try:
                    return ExtractedStance.model_validate(parsed)
                except ValidationError as e:
                    raise ExtractionFailed(f"schema validation failed: {e}") from e
        raise RuntimeError("unreachable")  # pragma: no cover
