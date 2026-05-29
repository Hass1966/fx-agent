"""Abstract base class for central bank scrapers.

A scraper exposes:
  - bank_code:       "FED", "ECB" etc.
  - list_statements(): returns recent statement metadata (URL + title + date)
  - fetch_body(url):  returns the full plain-text body

Each subclass owns its CSS selectors and date-parsing quirks. The base
class provides retry-aware HTTP, PDF extraction, and a polite UA string.
"""

from __future__ import annotations

import io
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ...exceptions import IngestionError, TransientIngestionError
from ...logging_setup import get_logger

_log = get_logger(__name__)
_UA = "fx-agent/0.1 (research)"


@dataclass(slots=True)
class StatementMeta:
    bank: str
    kind: str             # "statement" | "minutes" | "speech" | "press_conference"
    title: str
    url: str
    published_at: datetime


class CBScraper(ABC):
    """Base for all central bank scrapers."""

    bank_code: str = "UNKNOWN"
    timeout: float = 30.0

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout),
            headers={"User-Agent": _UA},
            follow_redirects=True,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> CBScraper:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    # -------------- subclass API --------------
    @abstractmethod
    async def list_statements(self, *, since: datetime | None = None, limit: int = 20) -> list[StatementMeta]:
        ...

    @abstractmethod
    async def fetch_body(self, meta: StatementMeta) -> str:
        ...

    # -------------- helpers --------------
    async def _get(self, url: str) -> httpx.Response:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(4),
            wait=wait_exponential(multiplier=1, min=0.5, max=10),
            retry=retry_if_exception_type(
                (httpx.TimeoutException, httpx.NetworkError, TransientIngestionError)
            ),
            reraise=True,
        ):
            with attempt:
                resp = await self._client.get(url)
                if 500 <= resp.status_code < 600:
                    raise TransientIngestionError(f"{url} -> {resp.status_code}")
                if resp.status_code >= 400:
                    raise IngestionError(f"{url} -> {resp.status_code}")
                return resp
        raise RuntimeError("unreachable")  # pragma: no cover

    async def _get_soup(self, url: str) -> BeautifulSoup:
        resp = await self._get(url)
        return BeautifulSoup(resp.text, "lxml")

    async def _get_pdf_text(self, url: str) -> str:
        resp = await self._get(url)
        reader = PdfReader(io.BytesIO(resp.content))
        parts: list[str] = []
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception as e:  # pragma: no cover
                _log.warning("pdf.page_extract_failed", url=url, error=str(e))
        return "\n".join(parts).strip()


def parse_dt(text: str, *fmts: str) -> datetime | None:
    text = text.strip()
    for f in fmts:
        try:
            return datetime.strptime(text, f).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None
