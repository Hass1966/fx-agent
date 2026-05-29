from __future__ import annotations

import pytest

from fx_agent.risk.drawdown import DDState


@pytest.mark.unit
def test_dd_state_enum():
    assert DDState.NORMAL.value == "NORMAL"
    assert DDState.SOFT.value == "SOFT"
    assert DDState.HARD.value == "HARD"
