"""Bank of Japan policy statement (Statement on Monetary Policy)."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin

from .base import CBScraper, StatementMeta, parse_dt

_BASE = "https://www.boj.or.jp"
_INDEX_EN = f"{_BASE}/en/mopo/mpmsche_minu/index.htm"


class BoJScraper(CBScraper):
    bank_code = "BOJ"

    async def list_statements(self, *, since: datetime | None = None, limit: int = 20) -> list[StatementMeta]:
        soup = await self._get_soup(_INDEX_EN)
        out: list[StatementMeta] = []
        for a in soup.select("a[href$='.htm'], a[href$='.pdf']"):
            href = a.get("href") or ""
            if "mpmsche_minu" not in href and "k" not in href:
                continue
            text = a.get_text(" ", strip=True)
            if not text:
                continue
            url = urljoin(_BASE, href)
            yyyymmdd = "".join(c for c in href if c.isdigit())[:8]
            published_at = parse_dt(yyyymmdd, "%Y%m%d") or datetime.now(tz=UTC)
            kind = "minutes" if "minu" in text.lower() else "statement"
            if since and published_at < since:
                continue
            out.append(
                StatementMeta(
                    bank=self.bank_code,
                    kind=kind,
                    title=text[:240],
                    url=url,
                    published_at=published_at,
                )
            )
            if len(out) >= limit:
                break
        return out

    async def fetch_body(self, meta: StatementMeta) -> str:
        if meta.url.lower().endswith(".pdf"):
            return await self._get_pdf_text(meta.url)
        soup = await self._get_soup(meta.url)
        return soup.get_text("\n", strip=True)
