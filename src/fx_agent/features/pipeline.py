"""End-to-end feature pipeline.

For a given pair, pulls raw data from the DB, computes price/macro/
positioning/event/sentiment features, attaches labels (next-day return
and direction), and persists.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import select

from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY
from ..db.engine import get_session
from ..db.models import CBStatement, COTReport, MacroEvent, PriceBar
from ..logging_setup import get_logger
from .event_features import (
    add_last_surprise_features,
    add_time_to_event_features,
)
from .macro_features import (
    add_rate_differential,
    add_surprise_index,
    build_rate_diff_panel,
)
from .positioning_features import add_cot_features
from .price_features import add_all_price_features
from .sentiment_features import add_stance_features
from .snapshots import persist_feature_panel

_log = get_logger(__name__)


@dataclass(slots=True)
class FeaturePipeline:
    pair: str

    async def load_prices(self) -> pd.DataFrame:
        async with get_session() as session:
            rows = (
                await session.execute(
                    select(
                        PriceBar.ts,
                        PriceBar.open,
                        PriceBar.high,
                        PriceBar.low,
                        PriceBar.close,
                        PriceBar.volume,
                    )
                    .where(PriceBar.pair == self.pair, PriceBar.granularity == "D")
                    .order_by(PriceBar.ts.asc())
                )
            ).all()
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df["ts"])
        return df.set_index("ts").sort_index()

    async def load_macro(self) -> pd.DataFrame:
        async with get_session() as session:
            rows = (
                await session.execute(
                    select(MacroEvent.ts, MacroEvent.currency, MacroEvent.actual, MacroEvent.name, MacroEvent.source)
                    .where(MacroEvent.source == "fred")
                )
            ).all()
        if not rows:
            return pd.DataFrame(columns=["ts", "ccy", "value"])
        df = pd.DataFrame(rows, columns=["ts", "ccy", "value", "name", "source"])
        df["ts"] = pd.to_datetime(df["ts"])
        # series-level macro -> rate features need a 'rate-only' filter; we
        # leave the surprise frame as-is for the surprise index.
        return df

    async def load_calendar_surprises(self) -> pd.DataFrame:
        async with get_session() as session:
            rows = (
                await session.execute(
                    select(MacroEvent.ts, MacroEvent.currency, MacroEvent.surprise, MacroEvent.impact)
                    .where(MacroEvent.surprise.is_not(None))
                )
            ).all()
        if not rows:
            return pd.DataFrame(columns=["ts", "currency", "surprise", "impact"])
        return pd.DataFrame(rows, columns=["ts", "currency", "surprise", "impact"])

    async def load_cot(self) -> pd.DataFrame:
        async with get_session() as session:
            rows = (
                await session.execute(
                    select(COTReport.contract, COTReport.report_date, COTReport.non_comm_net)
                )
            ).all()
        if not rows:
            return pd.DataFrame(columns=["contract", "report_date", "non_comm_net"])
        return pd.DataFrame(rows, columns=["contract", "report_date", "non_comm_net"])

    async def load_statements(self) -> pd.DataFrame:
        async with get_session() as session:
            rows = (
                await session.execute(
                    select(CBStatement.bank, CBStatement.published_at, CBStatement.extracted)
                    .where(CBStatement.extracted.is_not(None))
                )
            ).all()
        if not rows:
            return pd.DataFrame(columns=["bank", "published_at", "extracted"])
        return pd.DataFrame(rows, columns=["bank", "published_at", "extracted"])

    async def build(self) -> pd.DataFrame:
        prices = await self.load_prices()
        if prices.empty:
            _log.warning("features.no_prices", pair=self.pair)
            return prices

        macro = await self.load_macro()
        surprises = await self.load_calendar_surprises()
        cot = await self.load_cot()
        statements = await self.load_statements()

        df = add_all_price_features(prices)

        # macro: rates panel — we treat the FRED 'value' column for rate
        # series as the policy rate proxy and pivot wide on currency.
        rate_wide = build_rate_diff_panel(
            macro.rename(columns={"value": "value"}).assign(
                ts=lambda d: pd.to_datetime(d["ts"])
            )[["ts", "ccy", "value"]]
        )
        df = add_rate_differential(df, rate_wide, self.pair)

        base_ccy = PAIR_BASE_CCY[self.pair]
        quote_ccy = PAIR_QUOTE_CCY[self.pair]
        df = add_surprise_index(df, surprises, base_ccy)
        df = add_surprise_index(df, surprises, quote_ccy)

        # positioning
        df = add_cot_features(df, cot, base_ccy if base_ccy != "USD" else quote_ccy)

        # events
        df = add_time_to_event_features(df, surprises, (base_ccy, quote_ccy))
        df = add_last_surprise_features(df, surprises, (base_ccy, quote_ccy))

        # sentiment
        for ccy in (base_ccy, quote_ccy):
            df = add_stance_features(df, statements, ccy)

        # labels — next-day log return and its sign
        nxt = df["close"].shift(-1) / df["close"] - 1.0
        df["label_next_day_return"] = nxt
        df["label_next_day_direction"] = np.where(nxt > 0, 1, np.where(nxt < 0, -1, 0))
        return df

    async def build_and_persist(self) -> int:
        panel = await self.build()
        if panel.empty:
            return 0
        # don't persist the rolling-NaN warm-up bars
        feat_cols = [c for c in panel.columns if c not in {"open", "high", "low", "close", "volume"}]
        warm = panel[feat_cols].dropna(how="all")
        return await persist_feature_panel(self.pair, panel.loc[warm.index])


async def build_snapshots_for_pair(pair: str) -> int:
    return await FeaturePipeline(pair).build_and_persist()
