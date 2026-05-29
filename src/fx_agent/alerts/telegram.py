from __future__ import annotations

import httpx

from ..config import get_settings
from ..logging_setup import get_logger

_log = get_logger(__name__)


async def send_telegram(text: str) -> bool:
    settings = get_settings()
    token = settings.telegram_bot_token.get_secret_value()
    chat = settings.telegram_chat_id
    if not token or not chat:
        _log.info("alerts.telegram.skipped", reason="not configured")
        return False
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            await client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat, "text": text, "parse_mode": "Markdown"},
            )
            return True
        except Exception as e:
            _log.error("alerts.telegram.failed", error=str(e))
            return False
