"""Feature engineering layer.

Reads from price_bars / macro_events / cot_reports / cb_statements,
writes one JSONB-payload row per (pair, ts) into feature_snapshots.
"""

from __future__ import annotations

from .pipeline import FeaturePipeline, build_snapshots_for_pair

__all__ = ["FeaturePipeline", "build_snapshots_for_pair"]
