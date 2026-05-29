from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage

from ..config import get_settings
from ..logging_setup import get_logger

_log = get_logger(__name__)


def _send_email_sync(subject: str, body: str) -> bool:
    settings = get_settings()
    host = settings.email_smtp_host
    if not host or not settings.email_from or not settings.email_daily_summary_to:
        return False
    msg = EmailMessage()
    msg["From"] = settings.email_from
    msg["To"] = settings.email_daily_summary_to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(host, settings.email_smtp_port, timeout=15) as s:
            s.starttls()
            if settings.email_smtp_user:
                s.login(
                    settings.email_smtp_user,
                    settings.email_smtp_password.get_secret_value(),
                )
            s.send_message(msg)
        return True
    except Exception as e:
        _log.error("alerts.email.failed", error=str(e))
        return False


async def send_email(subject: str, body: str) -> bool:
    return await asyncio.to_thread(_send_email_sync, subject, body)
