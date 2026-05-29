"""Swiss National Bank monetary policy assessment."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin

from .base import CBScraper, StatementMeta, parse_dt

_BASE = "https://www.snb.ch"
_INDEX_EN = f"{_BASE}/en/iabout/monpol/monpoldec/id/monpol_current"


class SNBScraper(CBScraper):
    bank_code = "SNB"

    async def list_statements(self, *, since: datetime | None = None, limit: int = 20) -> list[StatementMeta]:
        # SNB's most reliable URL is the current assessment page; we also crawl
        # the press release listing for the rolling archive.
        listings = [_INDEX_EN, f"{_BASE}/en/ifor/media/id/media_releases_archive"]
        out: list[StatementMeta] = []
        seen: set[str] = set()
        for url in listings:
            try:
                soup = await self._get_soup(url)
            except Exception:
                continue
            for a in soup.select("a"):
                href = a.get("href") or ""
                if not href or "javascript:" in href:
                    continue
                title = a.get_text(" ", strip=True)
                if "monetary policy" not in title.lower():
                    continue
                full = urljoin(_BASE, href)
                if full in seen:
                    continue
                seen.add(full)
                yyyymmdd = "".join(c for c in href if c.isdigit())[:8]
                published_at = parse_dt(yyyymmdd, "%Y%m%d") or datetime.now(tz=UTC)
                if since and published_at < since:
                    continue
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
        if meta.url.lower().endswith(".pdf"):
            return await self._get_pdf_text(meta.url)
        soup = await self._get_soup(meta.url)
        return soup.get_text("\n", strip=True)
