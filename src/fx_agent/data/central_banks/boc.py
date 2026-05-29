"""Bank of Canada interest rate announcement + monetary policy report."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin

from .base import CBScraper, StatementMeta, parse_dt

_BASE = "https://www.bankofcanada.ca"
_INDEX = f"{_BASE}/press-releases/"


class BoCScraper(CBScraper):
    bank_code = "BOC"

    async def list_statements(self, *, since: datetime | None = None, limit: int = 20) -> list[StatementMeta]:
        soup = await self._get_soup(_INDEX)
        out: list[StatementMeta] = []
        for a in soup.select("a[href*='/press-releases/'], a[href*='/core-functions/monetary-policy/']"):
            href = a.get("href") or ""
            title = a.get_text(" ", strip=True)
            if not title:
                continue
            tlow = title.lower()
            if not any(k in tlow for k in ("rate", "monetary policy", "mpr")):
                continue
            url = urljoin(_BASE, href)
            yyyymmdd = "".join(c for c in href if c.isdigit())[:8]
            published_at = parse_dt(yyyymmdd, "%Y%m%d") or datetime.now(tz=UTC)
            if since and published_at < since:
                continue
            out.append(
                StatementMeta(
                    bank=self.bank_code,
                    kind="statement",
                    title=title[:240],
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
        node = soup.select_one("main, article, .content-inner")
        return (node or soup).get_text("\n", strip=True)
