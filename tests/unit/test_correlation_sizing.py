from __future__ import annotations

import pytest

from fx_agent.risk.correlation import CorrelationCluster


@pytest.mark.unit
def test_correlation_cluster_dataclass_roundtrip():
    c = CorrelationCluster(pairs=["EUR_USD", "GBP_USD"])
    assert "EUR_USD" in c.pairs
    assert len(c.pairs) == 2
