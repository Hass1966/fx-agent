"""Sentiment features derived from central-bank statement extractions.

The RAG layer writes a structured `extracted` JSONB onto each
`cb_statements` row (hawk/dove score, key drivers). We collapse those
into a per-currency rolling stance series here.
"""

from __future__ import annotations

import pandas as pd

# Map our internal bank codes -> currency that bank governs.
BANK_TO_CCY: dict[str, str] = {
    "FED": "USD",
    "ECB": "EUR",
    "BOE": "GBP",
    "BOJ": "JPY",
    "SNB": "CHF",
    "BOC": "CAD",
    "RBA": "AUD",
    "RBNZ": "NZD",
}


def add_stance_features(
    price_df: pd.DataFrame,
    statements_df: pd.DataFrame,
    ccy: str,
) -> pd.DataFrame:
    """Add `stance_{ccy}` (-1 dovish .. +1 hawkish) to the price panel.

    Source row must already have an `extracted` payload with
    `{"hawkishness": float in [-1,+1]}` produced by `rag/extractor.py`.
    """
    out = price_df.copy()
    col = f"stance_{ccy}"
    if statements_df.empty:
        out[col] = 0.0
        return out
    rel = statements_df[
        statements_df["bank"].map(BANK_TO_CCY).eq(ccy)
        & statements_df["extracted"].notna()
    ].copy()
    if rel.empty:
        out[col] = 0.0
        return out

    def _hawk(x: object) -> float:
        if isinstance(x, dict):
            v = x.get("hawkishness", 0.0)
            try:
                return float(v)
            except (TypeError, ValueError):
                return 0.0
        return 0.0

    rel["ts"] = pd.to_datetime(rel["published_at"])
    rel["hawk"] = rel["extracted"].map(_hawk)
    rel = rel.sort_values("ts").set_index("ts")
    # last-90d EWMA of hawkishness
    rolled = rel["hawk"].ewm(halflife="30D", times=rel.index).mean()
    out[col] = rolled.reindex(out.index, method="ffill").fillna(0.0)
    return out
