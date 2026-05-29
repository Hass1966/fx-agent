"""Reserve Bank of Australia monetary policy statement."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin

from .base import CBScraper, StatementMeta, parse_dt

_BASE = "https://www.rba.gov.au"
_INDEX = f"{_BASE}/media-releases/"


class RBAScraper(CBScraper):
    bank_code = "RBA"

    async def list_statements(self, *, since: datetime | None = None, limit: int = 20) -> list[StatementMeta]:
        soup = await self._get_soup(_INDEX)
        out: list[StatementMeta] = []
        for a in soup.select("a[href*='/media-releases/']"):
            href = a.get("href") or ""
            title = a.get_text(" ", strip=True)
            if not title or ("cash rate" not in title.lower() and "monetary policy" not in title.lower()):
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
        soup = await self._get_soup(meta.url)
        node = soup.select_one("main, article, .article-text")
        return (node or soup).get_text("\n", strip=True)
