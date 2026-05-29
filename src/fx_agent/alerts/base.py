from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum


class AlertTier(StrEnum):
    CRITICAL = "critical"     # kill switch, broker disconnect
    IMPORTANT = "important"   # drawdown breach, model retrain failures
    INFO = "info"             # daily summary, ingest completion


@dataclass(slots=True)
class Alert:
    tier: AlertTier
    title: str
    body: str
    ts: datetime = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.ts is None:
            self.ts = datetime.now(tz=UTC)
