"""Probability calibration via isotonic regression + ECE/Brier metrics.

We use isotonic over Platt because:
  - It's non-parametric (better with skewed validation distributions)
  - It naturally handles boundary saturation (0 and 1) without distortion
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import brier_score_loss


@dataclass(slots=True)
class Calibrator:
    iso: IsotonicRegression

    def transform(self, p: np.ndarray) -> np.ndarray:
        return np.asarray(self.iso.predict(p), dtype=float)


def fit_calibration(probs: np.ndarray, y: np.ndarray) -> Calibrator:
    iso = IsotonicRegression(out_of_bounds="clip", y_min=1e-4, y_max=1 - 1e-4)
    iso.fit(probs, y)
    return Calibrator(iso=iso)


def expected_calibration_error(
    probs: np.ndarray, y: np.ndarray, n_bins: int = 10
) -> float:
    bins = np.linspace(0, 1, n_bins + 1)
    inds = np.digitize(probs, bins) - 1
    inds = np.clip(inds, 0, n_bins - 1)
    n = len(y)
    ece = 0.0
    for b in range(n_bins):
        mask = inds == b
        if not mask.any():
            continue
        acc = float(y[mask].mean())
        conf = float(probs[mask].mean())
        ece += (mask.sum() / n) * abs(acc - conf)
    return ece


def brier(probs: np.ndarray, y: np.ndarray) -> float:
    return float(brier_score_loss(y, probs))
