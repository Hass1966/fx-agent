"""Event-time features.

These let the model express:
  - "we are 1 day before a high-impact USD event" (pre-event positioning)
  - "the last NFP printed 60bps hot" (post-event reaction)
"""

from __future__ import annotations

import pandas as pd


def add_time_to_event_features(
    price_df: pd.DataFrame,
    events_df: pd.DataFrame,
    relevant_ccys: tuple[str, str],
) -> pd.DataFrame:
    """For each row, compute days-until-next high-impact event for either ccy."""
    out = price_df.copy()
    if events_df.empty:
        out["days_to_next_event"] = 30
        out["next_event_impact_high"] = 0
        return out
    rel = events_df[events_df["currency"].isin(relevant_ccys)].copy()
    if rel.empty:
        out["days_to_next_event"] = 30
        out["next_event_impact_high"] = 0
        return out
    rel["ts"] = pd.to_datetime(rel["ts"])
    rel = rel.sort_values("ts")
    days_to_next: list[float] = []
    high_flag: list[int] = []
    ev_ts = rel["ts"].to_numpy()
    ev_imp = rel["impact"].fillna("low").str.lower().to_numpy()
    for ts in out.index:
        ts_ns = pd.Timestamp(ts).to_numpy().astype("datetime64[ns]")
        forward = ev_ts >= ts_ns
        if not forward.any():
            days_to_next.append(30.0)
            high_flag.append(0)
            continue
        idx = forward.argmax()
        delta = (ev_ts[idx] - ts_ns) / pd.Timedelta(days=1).to_numpy()
        days_to_next.append(min(float(delta), 30.0))
        high_flag.append(1 if ev_imp[idx] == "high" else 0)
    out["days_to_next_event"] = days_to_next
    out["next_event_impact_high"] = high_flag
    return out


def add_last_surprise_features(
    price_df: pd.DataFrame,
    events_df: pd.DataFrame,
    relevant_ccys: tuple[str, str],
) -> pd.DataFrame:
    out = price_df.copy()
    if events_df.empty:
        out["last_surprise"] = 0.0
        return out
    rel = events_df[events_df["currency"].isin(relevant_ccys)].copy()
    rel = rel[rel["surprise"].notna()]
    if rel.empty:
        out["last_surprise"] = 0.0
        return out
    rel["ts"] = pd.to_datetime(rel["ts"])
    rel = rel.sort_values("ts")
    merged = pd.merge_asof(
        out.sort_index().reset_index(),
        rel[["ts", "surprise"]],
        left_on="ts",
        right_on="ts",
        direction="backward",
    ).set_index("ts")
    out["last_surprise"] = merged["surprise"].fillna(0.0).to_numpy()
    return out
