"""
Notification service (Step 12).

The single entry point other apps call to notify a user:

    from messaging.notifications import notify
    notify(
        recipient=user,
        category="assignment",
        title="You were assigned WO-00012",
        body="Leaky faucet at 123 Main St.",
        link_url="/app/work-orders/12/",
        actor=request.user,
        subject=work_order,
        email=True, sms=False,
    )

It persists a ``Notification`` row, pushes it live over the recipient's private
Channels group, refreshes their unread badge, and fans out an in-app + email +
optional SMS delivery. All delivery is best-effort so a failed channel never
breaks the caller.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from . import realtime, sms
from .models import Notification

logger = logging.getLogger(__name__)


def _subject_ref(subject) -> tuple[str, str]:
    if subject is None:
        return "", ""
    label = f"{subject._meta.app_label}.{subject._meta.model_name}"
    return label, str(getattr(subject, "pk", ""))


def serialize_notification(n: Notification) -> dict[str, Any]:
    return {
        "id": n.id,
        "category": n.category,
        "level": n.level,
        "title": n.title,
        "body": n.body,
        "link_url": n.link_url,
        "is_read": n.is_read,
        "subject_type": n.subject_type,
        "subject_id": n.subject_id,
        "actor": (n.actor.get_full_name() or n.actor.email) if n.actor_id else None,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


def unread_count(user) -> int:
    return Notification.all_objects.filter(
        recipient=user, is_read=False, deleted_at__isnull=True
    ).count()


def _base_url() -> str:
    return (getattr(settings, "FRONTEND_BASE_URL", "") or "").rstrip("/")


def _absolute(link_url: str) -> str:
    if not link_url:
        return ""
    if link_url.startswith("http"):
        return link_url
    return f"{_base_url()}{link_url}" if _base_url() else link_url


def notify(
    *,
    recipient,
    category: str,
    title: str,
    body: str = "",
    link_url: str = "",
    level: str = Notification.Level.INFO,
    actor=None,
    subject=None,
    organization=None,
    email: bool = False,
    sms_message: Optional[str] = None,
) -> Optional[Notification]:
    """Create + deliver a notification. Returns the row (or None if skipped)."""
    if recipient is None:
        return None
    # Don't notify a user about their own action.
    if actor is not None and getattr(actor, "id", None) == getattr(recipient, "id", None):
        return None

    org = organization or getattr(recipient, "organization", None)
    subject_type, subject_id = _subject_ref(subject)

    n = Notification.objects.create(
        organization=org,
        recipient=recipient,
        actor=actor,
        category=category,
        level=level,
        title=title,
        body=body,
        link_url=link_url,
        subject_type=subject_type,
        subject_id=subject_id,
    )

    # In-app realtime push + unread badge refresh.
    def publish():
        try:
            realtime.push_notification(recipient.id, serialize_notification(n))
            realtime.push_unread_count(recipient.id, unread_count(recipient))
        except Exception:  # pragma: no cover
            logger.debug("Realtime notification push failed", exc_info=True)

    transaction.on_commit(publish)

    # Email fan-out (best-effort).
    if email and getattr(recipient, "email", ""):
        _send_email(recipient, title, body, link_url)
        n.emailed_at = timezone.now()
        n.save(update_fields=["emailed_at", "updated_at"])

    # Optional SMS fan-out (best-effort; only if a phone + Twilio configured).
    phone = getattr(recipient, "phone", "")
    if sms_message and phone and sms.is_configured():
        if sms.send_sms(phone, sms_message):
            n.sms_sent_at = timezone.now()
            n.save(update_fields=["sms_sent_at", "updated_at"])

    return n


def _send_email(recipient, title: str, body: str, link_url: str) -> None:
    try:
        link = _absolute(link_url)
        message = body or title
        if link:
            message = f"{message}\n\n{link}"
        send_mail(
            subject=f"[Groundskeeper™] {title}",
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient.email],
            fail_silently=True,
        )
    except Exception:  # pragma: no cover
        logger.debug("Notification email failed", exc_info=True)
