"""Bank of England monetary policy summary + MPC minutes."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin

from .base import CBScraper, StatementMeta

_BASE = "https://www.bankofengland.co.uk"
_INDEX = f"{_BASE}/monetary-policy-summary-and-minutes"


class BoEScraper(CBScraper):
    bank_code = "BOE"

    async def list_statements(self, *, since: datetime | None = None, limit: int = 20) -> list[StatementMeta]:
        soup = await self._get_soup(_INDEX)
        out: list[StatementMeta] = []
        for a in soup.select("a"):
            href = a.get("href") or ""
            if "/monetary-policy-summary-and-minutes/" not in href:
                continue
            url = urljoin(_BASE, href)
            title = a.get_text(" ", strip=True)
            if not title:
                continue
            # BoE URLs include year/month: /monetary-policy-summary-and-minutes/2026/march-2026
            published_at = _parse_year_month(href) or datetime.now(tz=UTC)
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
        node = soup.select_one("main, .container")
        return (node or soup).get_text("\n", strip=True)


def _parse_year_month(href: str) -> datetime | None:
    months = {
        "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
        "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
        "november": 11, "december": 12,
    }
    parts = href.lower().rstrip("/").split("/")
    for p in parts[-2:]:
        for name, num in months.items():
            if name in p:
                year_part = "".join(c for c in p if c.isdigit())
                if year_part.isdigit():
                    return datetime(int(year_part), num, 1, tzinfo=UTC)
    return None
