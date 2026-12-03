"""
Optional Twilio SMS delivery (Step 12).

A thin, dependency-tolerant wrapper. SMS is best-effort and entirely optional:
when Twilio is unconfigured (no SID/token/from-number) or the library is
absent, :func:`send_sms` is a no-op that returns ``False`` so notification
delivery never fails because SMS is off.
"""
from __future__ import annotations

import logging

from django.conf import settings

logger = logging.getLogger(__name__)


def is_configured() -> bool:
    return bool(
        not settings.OFFLINE
        and getattr(settings, "TWILIO_ACCOUNT_SID", "")
        and getattr(settings, "TWILIO_AUTH_TOKEN", "")
        and getattr(settings, "TWILIO_FROM_NUMBER", "")
    )


def send_sms(to_number: str, body: str) -> bool:
    """Send an SMS via Twilio. Returns True on success, False otherwise."""
    if not to_number or not is_configured():
        return False
    try:
        from twilio.rest import Client  # imported lazily; optional dependency
    except Exception:  # pragma: no cover - library not installed
        logger.warning("Twilio library not available; skipping SMS.")
        return False
    try:
        client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
        client.messages.create(
            to=to_number, from_=settings.TWILIO_FROM_NUMBER, body=body[:1600]
        )
        return True
    except Exception as exc:  # pragma: no cover - network/credentials issues
        logger.warning("Twilio SMS send failed: %s", exc)
        return False
