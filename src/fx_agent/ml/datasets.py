"""Dataset builders for training and inference.

Reads `feature_snapshots` for a given pair, flattens the JSONB feature
payload into a wide DataFrame, attaches labels, and produces train/val/
test splits in time order (no shuffling — leakage matters for finance).
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from sqlalchemy import select

from ..db.engine import get_session
from ..db.models import FeatureSnapshot
from ..logging_setup import get_logger

_log = get_logger(__name__)


@dataclass(slots=True)
class Splits:
    X_train: pd.DataFrame
    X_val: pd.DataFrame
    X_test: pd.DataFrame
    y_train: pd.Series
    y_val: pd.Series
    y_test: pd.Series
    feature_list: list[str]


async def load_panel(pair: str) -> pd.DataFrame:
    """Materialise feature_snapshots rows for `pair` into a wide DataFrame."""
    async with get_session() as session:
        rows = (
            await session.execute(
                select(
                    FeatureSnapshot.ts,
                    FeatureSnapshot.features,
                    FeatureSnapshot.label_next_day_return,
                    FeatureSnapshot.label_next_day_direction,
                )
                .where(FeatureSnapshot.pair == pair)
                .order_by(FeatureSnapshot.ts.asc())
            )
        ).all()
    if not rows:
        return pd.DataFrame()
    frame_rows = []
    for ts, feats, lab_ret, lab_dir in rows:
        rec = dict(feats or {})
        rec["ts"] = pd.to_datetime(ts)
        rec["label_next_day_return"] = lab_ret
        rec["label_next_day_direction"] = lab_dir
        frame_rows.append(rec)
    df = pd.DataFrame(frame_rows).set_index("ts").sort_index()
    return df


def time_ordered_split(
    df: pd.DataFrame,
    *,
    target_col: str,
    train_frac: float = 0.7,
    val_frac: float = 0.15,
) -> Splits:
    """Time-ordered chronological split. No shuffling."""
    if df.empty:
        raise ValueError("cannot split empty frame")
    df = df.dropna(subset=[target_col]).copy()
    n = len(df)
    n_train = int(n * train_frac)
    n_val = int(n * val_frac)
    train = df.iloc[:n_train]
    val = df.iloc[n_train : n_train + n_val]
    test = df.iloc[n_train + n_val :]
    drop = ["label_next_day_return", "label_next_day_direction"]
    feats = [c for c in df.columns if c not in drop]
    return Splits(
        X_train=train[feats],
        X_val=val[feats],
        X_test=test[feats],
        y_train=train[target_col],
        y_val=val[target_col],
        y_test=test[target_col],
        feature_list=feats,
    )


def make_classification_target(y: pd.Series) -> pd.Series:
    """Map -1/0/+1 -> 0/1 (up vs not-up), since we trade direction."""
    return (y > 0).astype(int)
