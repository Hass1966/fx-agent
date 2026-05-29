"""Positioning features derived from CFTC COT."""

from __future__ import annotations

import pandas as pd


def add_cot_features(
    price_df: pd.DataFrame,
    cot_df: pd.DataFrame,
    contract_code: str,
) -> pd.DataFrame:
    """Add non-commercial net position and its z-score for one currency.

    `contract_code` is one of EUR / GBP / JPY / etc (matches the COT
    contracts dict in `data/cot/client.py`).
    """
    out = price_df.copy()
    s = cot_df[cot_df["contract"] == contract_code].copy()
    if s.empty:
        out["cot_net"] = 0.0
        out["cot_net_z"] = 0.0
        return out
    s["ts"] = pd.to_datetime(s["report_date"])
    s = s.set_index("ts").sort_index()
    net = s["non_comm_net"].astype(float)
    net = net.reindex(out.index, method="ffill")
    out["cot_net"] = net.fillna(0.0)
    out["cot_net_z"] = (
        (net - net.rolling(52, min_periods=10).mean())
        / net.rolling(52, min_periods=10).std().replace(0.0, pd.NA)
    ).reindex(out.index).fillna(0.0)
    return out
