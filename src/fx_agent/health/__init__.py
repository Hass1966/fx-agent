"""Silent-badness checks that the agent loop and watchdog can't catch.

The watchdog catches *process death* (loop crashed, API dead). This
package catches *correctness drift*:
  - DB and broker disagree on cash / positions / units
  - Live OANDA prices have drifted from FRED's official close
  - Models are missing for an active pair
  - Drawdown state slipped into SOFT/HARD without you noticing
  - Risk events accumulated overnight

Designed to run as a nightly cron at 03:00 UTC.
"""

from __future__ import annotations

from .overnight import HealthCheck, HealthReport, run_overnight_check

__all__ = ["HealthCheck", "HealthReport", "run_overnight_check"]
