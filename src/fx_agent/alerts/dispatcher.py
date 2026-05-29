from __future__ import annotations

from ..logging_setup import get_logger
from .base import Alert, AlertTier
from .discord import send_discord
from .email import send_email
from .telegram import send_telegram

_log = get_logger(__name__)


class AlertDispatcher:
    """Tier -> channel router.

    CRITICAL  -> Telegram + Discord (loud)
    IMPORTANT -> Discord
    INFO      -> email (daily summary)

    Each channel is best-effort; a failed send is logged but does not
    abort delivery to the other channels.
    """

    async def send(self, alert: Alert) -> dict[str, bool]:
        text = f"*[{alert.tier.value.upper()}] {alert.title}*\n{alert.body}"
        result: dict[str, bool] = {}
        if alert.tier == AlertTier.CRITICAL:
            result["telegram"] = await send_telegram(text)
            result["discord"] = await send_discord(text)
        elif alert.tier == AlertTier.IMPORTANT:
            result["discord"] = await send_discord(text)
        elif alert.tier == AlertTier.INFO:
            result["email"] = await send_email(f"fx-agent: {alert.title}", alert.body)
        _log.info("alerts.sent", tier=alert.tier.value, title=alert.title, result=result)
        return result
