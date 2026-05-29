"""ECB monetary policy statement & account scraper."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin

from .base import CBScraper, StatementMeta, parse_dt

_BASE = "https://www.ecb.europa.eu"
_INDEX = f"{_BASE}/press/pr/date/2026/html/index.en.html"   # current year — fallback list


class ECBScraper(CBScraper):
    bank_code = "ECB"

    async def list_statements(self, *, since: datetime | None = None, limit: int = 20) -> list[StatementMeta]:
        # Use the press release index; we filter for monetary policy decisions.
        urls = [_INDEX, f"{_BASE}/press/pr/date/2025/html/index.en.html"]
        seen: set[str] = set()
        out: list[StatementMeta] = []
        for url in urls:
            try:
                soup = await self._get_soup(url)
            except Exception:
                continue
            for a in soup.select("a[href$='.en.html']"):
                href = a.get("href") or ""
                if "/press/pr/" not in href:
                    continue
                full = urljoin(_BASE, href)
                if full in seen:
                    continue
                title = a.get_text(" ", strip=True)
                if "monetary policy" not in title.lower():
                    continue
                # ECB URLs include yyyymmdd
                date_part = "".join(c for c in href if c.isdigit())[:8]
                published_at = parse_dt(date_part, "%Y%m%d") or datetime.now(tz=UTC)
                if since and published_at < since:
                    continue
                seen.add(full)
                out.append(
                    StatementMeta(
                        bank=self.bank_code,
                        kind="statement",
                        title=title[:240],
                        url=full,
                        published_at=published_at,
                    )
                )
                if len(out) >= limit:
                    return out
        return out

    async def fetch_body(self, meta: StatementMeta) -> str:
        soup = await self._get_soup(meta.url)
        main = soup.select_one("main, .section, body")
        return (main or soup).get_text("\n", strip=True)
