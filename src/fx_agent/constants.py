"""Static constants used across the codebase.

These never change at runtime. Anything that can be overridden by env or
the UI lives in `config.py` or in the `risk_config` DB table instead.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final

# ---------------------------------------------------------------------------
# The base reporting currency. All P&L, equity, and risk are quoted in GBP.
# This is fixed for this build — multi-base support would require a richer
# accounting model and is out of scope.
# ---------------------------------------------------------------------------
BASE_CURRENCY: Final[str] = "GBP"

# The seven major USD pairs in OANDA naming convention.
MAJOR_USD_PAIRS: Final[tuple[str, ...]] = (
    "EUR_USD",
    "GBP_USD",
    "USD_JPY",
    "USD_CHF",
    "USD_CAD",
    "AUD_USD",
    "NZD_USD",
)


class Side(StrEnum):
    """Trade direction."""

    LONG = "LONG"
    SHORT = "SHORT"


class Session(StrEnum):
    """The four classical FX sessions, in UTC bands.

    Used for bias monitoring (we want to detect if the agent only trades
    one session, which is a fairness/distribution issue, not just a
    performance one).
    """

    SYDNEY = "SYDNEY"      # 21:00 - 06:00 UTC
    TOKYO = "TOKYO"        # 00:00 - 09:00 UTC
    LONDON = "LONDON"      # 07:00 - 16:00 UTC
    NEW_YORK = "NEW_YORK"  # 12:00 - 21:00 UTC


class DecisionOutcome(StrEnum):
    """What the agent decided at the end of a tick."""

    OPEN = "OPEN"           # open new position
    CLOSE = "CLOSE"         # close existing position
    HOLD = "HOLD"           # do nothing
    REJECT = "REJECT"       # signal was rejected by risk layer


class OrderStatus(StrEnum):
    PENDING = "PENDING"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class PositionStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class AgentMode(StrEnum):
    """Whether the LangGraph orchestrator auto-executes trades or pauses
    at the Execution agent for human approval."""

    SUPERVISED = "supervised"
    AUTONOMOUS = "autonomous"


# Mapping from OANDA-style pair to its quote currency (the right-hand currency).
# Used by fx_conversion when computing GBP-equivalent P&L.
PAIR_QUOTE_CCY: Final[dict[str, str]] = {
    "EUR_USD": "USD",
    "GBP_USD": "USD",
    "USD_JPY": "JPY",
    "USD_CHF": "CHF",
    "USD_CAD": "CAD",
    "AUD_USD": "USD",
    "NZD_USD": "USD",
}

PAIR_BASE_CCY: Final[dict[str, str]] = {
    "EUR_USD": "EUR",
    "GBP_USD": "GBP",
    "USD_JPY": "USD",
    "USD_CHF": "USD",
    "USD_CAD": "USD",
    "AUD_USD": "AUD",
    "NZD_USD": "NZD",
}

# Pip size — JPY pairs are 0.01, all others 0.0001.
def pip_size(pair: str) -> float:
    return 0.01 if "JPY" in pair else 0.0001
