"""Correlation-aware clustering for position sizing.

Pulls daily close prices from `price_bars`, computes returns, computes a
rolling correlation matrix over the window, and groups pairs into
clusters via simple agglomeration on |rho| >= threshold.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from sqlalchemy import select

from ..db.engine import get_session
from ..db.models import PriceBar
from ..logging_setup import get_logger

_log = get_logger(__name__)


@dataclass(slots=True)
class CorrelationCluster:
    pairs: list[str]


async def _load_close_panel(pairs: list[str], window_days: int) -> pd.DataFrame:
    async with get_session() as session:
        rows = (
            await session.execute(
                select(PriceBar.pair, PriceBar.ts, PriceBar.close)
                .where(PriceBar.pair.in_(pairs), PriceBar.granularity == "D")
            )
        ).all()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["pair", "ts", "close"])
    df["ts"] = pd.to_datetime(df["ts"])
    wide = df.pivot_table(index="ts", columns="pair", values="close").sort_index().ffill()
    return wide.tail(window_days)


async def build_correlation_clusters(
    pairs: list[str],
    *,
    window_days: int = 60,
    threshold: float = 0.6,
) -> list[CorrelationCluster]:
    if len(pairs) <= 1:
        return [CorrelationCluster(pairs=list(pairs))]
    closes = await _load_close_panel(pairs, window_days)
    if closes.empty or closes.shape[0] < 10:
        return [CorrelationCluster(pairs=[p]) for p in pairs]
    rets = closes.pct_change().dropna(how="all")
    if rets.empty:
        return [CorrelationCluster(pairs=[p]) for p in pairs]
    corr = rets.corr().fillna(0.0)
    # union-find clustering by |rho|>=threshold
    parent: dict[str, str] = {p: p for p in pairs}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i, a in enumerate(pairs):
        for b in pairs[i + 1 :]:
            if a in corr.index and b in corr.columns:
                if abs(float(corr.loc[a, b])) >= threshold:
                    union(a, b)

    clusters: dict[str, list[str]] = {}
    for p in pairs:
        clusters.setdefault(find(p), []).append(p)
    return [CorrelationCluster(pairs=sorted(v)) for v in clusters.values()]
