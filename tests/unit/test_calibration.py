from __future__ import annotations

import numpy as np
import pytest

from fx_agent.ml.calibration import expected_calibration_error, fit_calibration


@pytest.mark.unit
def test_isotonic_monotone_calibration():
    rng = np.random.default_rng(0)
    p = rng.uniform(size=2000)
    y = (p + rng.normal(0, 0.2, size=2000) > 0.5).astype(int)
    cal = fit_calibration(p, y)
    transformed = cal.transform(p)
    # Monotone w.r.t. sort order of p
    order = np.argsort(p)
    assert (np.diff(transformed[order]) >= -1e-9).all()


@pytest.mark.unit
def test_ece_zero_perfect_predictor():
    p = np.array([0.0] * 1000 + [1.0] * 1000)
    y = np.array([0] * 1000 + [1] * 1000)
    ece = expected_calibration_error(p, y, n_bins=10)
    assert ece < 1e-6
