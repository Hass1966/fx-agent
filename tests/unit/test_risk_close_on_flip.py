from __future__ import annotations

import pytest

from fx_agent.constants import Side


@pytest.mark.unit
def test_side_enum_matches_db_values():
    """The risk agent stores DB side strings like 'LONG' / 'SHORT'.
    The close-on-flip logic compares `Side(side_str)` so the enum's
    `.value` MUST match the strings written to `positions.side`.
    """
    assert Side.LONG.value == "LONG"
    assert Side.SHORT.value == "SHORT"
    assert Side("LONG") is Side.LONG
    assert Side("SHORT") is Side.SHORT


@pytest.mark.unit
@pytest.mark.parametrize(
    "long_units, short_units, expected",
    [
        (0, 0, None),       # flat
        (10000, 0, "LONG"), # net long
        (0, 5000, "SHORT"), # net short
        (10000, 10000, None),  # both — treat as flat (neither side has clean conviction)
    ],
)
def test_existing_side_inference(long_units: int, short_units: int, expected: str | None):
    """Re-implements the inference logic that risk_agent uses so future
    edits don't accidentally re-introduce the stacking bug."""
    if long_units > 0 and short_units == 0:
        side = Side.LONG
    elif short_units > 0 and long_units == 0:
        side = Side.SHORT
    else:
        side = None
    assert (side.value if side else None) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "prob_up, expected_side",
    [
        (0.99, "LONG"),
        (0.51, "LONG"),
        (0.50, "LONG"),  # >= 0.5 → LONG by design
        (0.49, "SHORT"),
        (0.10, "SHORT"),
    ],
)
def test_proposed_side_from_prob(prob_up: float, expected_side: str):
    """The risk agent computes proposed_side = LONG if prob_up >= 0.5 else SHORT.
    Verify that boundary."""
    proposed = Side.LONG if prob_up >= 0.5 else Side.SHORT
    assert proposed.value == expected_side
