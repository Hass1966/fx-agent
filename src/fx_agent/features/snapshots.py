"""Persist computed features into the `feature_snapshots` table."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import pandas as pd
from sqlalchemy.dialects.postgresql import insert

from ..db.engine import get_session
from ..db.models import FeatureSnapshot
from ..logging_setup import get_logger

_log = get_logger(__name__)


def _row_to_features(row: pd.Series) -> dict[str, Any]:
    """Convert a row -> JSON-safe dict (drop NaN/inf, leave the rest)."""
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            continue
        if isinstance(v, (pd.Timestamp, datetime)):
            continue
        out[str(k)] = v.item() if hasattr(v, "item") else v
    return out


async def persist_feature_panel(pair: str, panel: pd.DataFrame) -> int:
    """Upsert the rows of `panel` into feature_snapshots for `pair`."""
    if panel.empty:
        return 0
    panel = panel.copy()
    panel.index = pd.to_datetime(panel.index)
    rows: list[dict[str, Any]] = []
    for ts, row in panel.iterrows():
        rows.append(
            {
                "pair": pair,
                "ts": ts.to_pydatetime(),
                "features": _row_to_features(row),
                "label_next_day_return": (
                    float(row["label_next_day_return"])
                    if "label_next_day_return" in row and not pd.isna(row["label_next_day_return"])
                    else None
                ),
                "label_next_day_direction": (
                    int(row["label_next_day_direction"])
                    if "label_next_day_direction" in row and not pd.isna(row["label_next_day_direction"])
                    else None
                ),
            }
        )
    async with get_session() as session:
        stmt = insert(FeatureSnapshot).values(rows).on_conflict_do_update(
            constraint="uq_feature_snapshot",
            set_={"features": insert(FeatureSnapshot).excluded.features,
                  "label_next_day_return": insert(FeatureSnapshot).excluded.label_next_day_return,
                  "label_next_day_direction": insert(FeatureSnapshot).excluded.label_next_day_direction},
        )
        await session.execute(stmt)
        await session.commit()
    _log.info("features.persisted", pair=pair, rows=len(rows))
    return len(rows)
