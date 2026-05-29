"""Tiered alerting: critical -> Telegram, important -> Discord, info -> email."""

from __future__ import annotations

from .base import Alert, AlertTier
from .dispatcher import AlertDispatcher

__all__ = ["Alert", "AlertDispatcher", "AlertTier"]
