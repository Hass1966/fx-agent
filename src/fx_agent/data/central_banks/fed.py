"""Federal Reserve scraper — FOMC statements + minutes."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin

from .base import CBScraper, StatementMeta, parse_dt

_BASE = "https://www.federalreserve.gov"
_FOMC_INDEX = f"{_BASE}/monetarypolicy/fomccalendars.htm"


class FedScraper(CBScraper):
    bank_code = "FED"

    async def list_statements(self, *, since: datetime | None = None, limit: int = 20) -> list[StatementMeta]:
        soup = await self._get_soup(_FOMC_INDEX)
        out: list[StatementMeta] = []
        # FOMC calendar lists statements and minutes per meeting.
        for a in soup.select("a[href*='/newsevents/pressreleases/monetary'], a[href*='/monetarypolicy/fomcminutes']"):
            href = a.get("href") or ""
            url = urljoin(_BASE, href)
            txt = a.get_text(" ", strip=True)
            if not txt:
                continue
            kind = "minutes" if "fomcminutes" in href else "statement"
            # Try to infer date from URL: e.g. /monetary20240731a.htm or /fomcminutes20240501.htm
            yyyymmdd = "".join(c for c in href if c.isdigit())[:8]
            published_at = parse_dt(yyyymmdd, "%Y%m%d") or datetime.now(tz=UTC)
            if since and published_at < since:
                continue
            out.append(
                StatementMeta(
                    bank=self.bank_code,
                    kind=kind,
                    title=txt[:240],
                    url=url,
                    published_at=published_at,
                )
            )
            if len(out) >= limit:
                break
        return out

    async def fetch_body(self, meta: StatementMeta) -> str:
        if meta.url.endswith(".pdf"):
            return await self._get_pdf_text(meta.url)
        soup = await self._get_soup(meta.url)
        node = soup.select_one("#article, .col-md-8, .content")
        if node is None:
            node = soup
        return node.get_text("\n", strip=True)
