from __future__ import annotations

import httpx

from ..config import get_settings
from ..logging_setup import get_logger

_log = get_logger(__name__)


async def send_discord(text: str) -> bool:
    settings = get_settings()
    url = settings.discord_webhook_url.get_secret_value()
    if not url:
        _log.info("alerts.discord.skipped", reason="not configured")
        return False
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            await client.post(url, json={"content": text})
            return True
        except Exception as e:
            _log.error("alerts.discord.failed", error=str(e))
            return False
