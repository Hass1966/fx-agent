from __future__ import annotations

import pytest

from fx_agent.alerts.base import Alert, AlertTier


@pytest.mark.unit
def test_alert_tier_routing_lookup():
    a = Alert(tier=AlertTier.CRITICAL, title="t", body="b")
    assert a.tier == AlertTier.CRITICAL


@pytest.mark.unit
async def test_dispatcher_skips_when_unconfigured(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("EMAIL_SMTP_HOST", raising=False)

    from fx_agent.config import get_settings
    get_settings.cache_clear()  # type: ignore[attr-defined]

    from fx_agent.alerts.dispatcher import AlertDispatcher

    d = AlertDispatcher()
    res = await d.send(Alert(tier=AlertTier.CRITICAL, title="t", body="b"))
    assert isinstance(res, dict)
    # All channels return False when unconfigured.
    assert all(v is False for v in res.values())
