"""Model & feature drift monitoring.

We compute Population Stability Index (PSI) per feature comparing a
recent window against a baseline (e.g. training window). PSI is the
industry standard for tabular feature drift detection.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..logging_setup import get_logger
from ..metrics import feature_psi as feature_psi_gauge

_log = get_logger(__name__)


def population_stability_index(
    baseline: pd.Series,
    current: pd.Series,
    *,
    n_bins: int = 10,
    eps: float = 1e-6,
) -> float:
    """PSI between two distributions of the same feature.

    < 0.1 means stable, 0.1–0.25 minor shift, > 0.25 significant.
    """
    baseline = baseline.dropna().astype(float)
    current = current.dropna().astype(float)
    if len(baseline) < 50 or len(current) < 50:
        return 0.0
    quantiles = np.linspace(0, 1, n_bins + 1)
    edges = np.quantile(baseline, quantiles)
    # de-duplicate consecutive edges to avoid zero-width bins
    edges = np.unique(edges)
    if edges.size < 3:
        return 0.0
    base_counts, _ = np.histogram(baseline, bins=edges)
    cur_counts, _ = np.histogram(current, bins=edges)
    base_pct = base_counts / max(base_counts.sum(), 1)
    cur_pct = cur_counts / max(cur_counts.sum(), 1)
    psi = float(
        np.sum(
            (cur_pct - base_pct) * np.log((cur_pct + eps) / (base_pct + eps))
        )
    )
    return psi


def export_psi(baseline: pd.DataFrame, current: pd.DataFrame) -> dict[str, float]:
    out: dict[str, float] = {}
    cols = set(baseline.columns) & set(current.columns)
    for c in cols:
        try:
            psi = population_stability_index(baseline[c], current[c])
            out[c] = psi
            feature_psi_gauge.labels(feature=c).set(psi)
        except Exception as e:  # pragma: no cover
            _log.warning("psi.failed", feature=c, error=str(e))
    return out
