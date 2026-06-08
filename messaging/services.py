"""
Shared messaging services (Step 12).

Business logic used by both the DRF viewsets and the Channels consumers:
creating messages (with @-mention parsing, attachments, system entries),
ensuring participants, and marking a conversation read (read receipts).
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from django.utils import timezone

from . import realtime
from .models import (
    Conversation,
    ConversationParticipant,
    Message,
    MessageAttachment,
    MessageMention,
    MessageReceipt,
)

_MENTION_RE = re.compile(r"@([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|[A-Za-z0-9_.-]+)")


def ensure_participant(conversation: Conversation, user, *, is_admin: bool = False):
    """Idempotently add ``user`` to ``conversation``."""
    obj, _ = ConversationParticipant.objects.get_or_create(
        conversation=conversation,
        user=user,
        defaults={"is_admin": is_admin},
    )
    return obj


def participant_users(conversation: Conversation):
    """Return the users who should receive this conversation's messages.

    Broadcast channels fan out to the whole active organization; everything
    else is limited to explicit participants.
    """
    from accounts.models import User

    if conversation.is_broadcast or conversation.scope == Conversation.Scope.BROADCAST:
        return list(
            User.objects.filter(
                organization_id=conversation.organization_id, is_active=True
            )
        )
    return list(
        User.objects.filter(
            conversation_memberships__conversation=conversation
        ).distinct()
    )


def resolve_mentions(organization_id: int, body: str, candidates=None):
    """Resolve ``@token`` mentions in ``body`` to users in the organization."""
    from accounts.models import User

    tokens = {t.lower() for t in _MENTION_RE.findall(body or "")}
    if not tokens:
        return []
    qs = User.objects.filter(organization_id=organization_id, is_active=True)
    matched = []
    for u in qs:
        email = (u.email or "").lower()
        handle = email.split("@")[0]
        full = (u.get_full_name() or "").lower().replace(" ", "")
        if email in tokens or handle in tokens or (full and full in tokens):
            matched.append(u)
    return matched


def create_message(
    *,
    conversation: Conversation,
    sender,
    body: str = "",
    kind: str = Message.Kind.TEXT,
    reply_to: Optional[Message] = None,
    attachments: Optional[Iterable[dict]] = None,
    organization=None,
) -> Message:
    """Create a message, attachments, mentions; bump the room; broadcast + notify."""
    org = organization or conversation.organization
    message = Message.objects.create(
        organization=org,
        conversation=conversation,
        sender=sender,
        body=body or "",
        kind=kind,
        reply_to=reply_to,
    )

    # Attachments.
    for att in attachments or []:
        MessageAttachment.objects.create(
            message=message,
            media_asset_id=att.get("media_asset"),
            external_url=att.get("external_url", "") or "",
            name=att.get("name", "") or "",
            content_type=att.get("content_type", "") or "",
            size=att.get("size"),
        )

    # Mentions.
    mentioned = []
    if kind == Message.Kind.TEXT and body:
        mentioned = resolve_mentions(org.id if org else None, body)
        for u in mentioned:
            MessageMention.objects.get_or_create(message=message, user=u)

    # Bump conversation activity + sender's own read pointer.
    conversation.touch()
    if sender is not None:
        ensure_participant(conversation, sender)
        ConversationParticipant.objects.filter(
            conversation=conversation, user=sender
        ).update(last_read_at=timezone.now(), last_read_message=message)

    # Realtime fan-out to the room.
    realtime.broadcast_message(conversation.id, serialize_message(message))

    # Personal notifications (mentions first, then generic new-message).
    _notify_recipients(conversation, message, sender, mentioned)

    return message


def _notify_recipients(conversation, message, sender, mentioned):
    from .notifications import notify

    mentioned_ids = {u.id for u in mentioned}
    link = f"/app/messages/?c={conversation.id}"
    title_room = conversation.display_title
    sender_name = (
        (sender.get_full_name() or sender.email) if sender is not None else "Someone"
    )

    # Mention notifications.
    for u in mentioned:
        if sender is not None and u.id == sender.id:
            continue
        notify(
            recipient=u,
            category="mention",
            level="info",
            title=f"{sender_name} mentioned you",
            body=(message.body or "")[:280],
            link_url=link,
            actor=sender,
            subject=message,
            organization=conversation.organization,
            email=True,
        )

    # New-message notifications to the other (non-muted) participants.
    for participant in conversation.participants.select_related("user").all():
        u = participant.user
        if sender is not None and u.id == sender.id:
            continue
        if u.id in mentioned_ids or participant.is_muted:
            continue
        notify(
            recipient=u,
            category="message",
            level="info",
            title=f"New message in {title_room}",
            body=f"{sender_name}: {(message.body or '')[:200]}",
            link_url=link,
            actor=sender,
            subject=message,
            organization=conversation.organization,
        )


def mark_conversation_read(conversation_id: int, user) -> int:
    """Mark all of ``user``'s unread messages in a conversation as read.

    Returns the number of newly-acknowledged messages and broadcasts a receipt.
    """
    try:
        conversation = Conversation.all_objects.get(pk=conversation_id)
    except Conversation.DoesNotExist:
        return 0

    last = conversation.messages.order_by("-created_at", "-id").first()
    now = timezone.now()
    ConversationParticipant.objects.update_or_create(
        conversation=conversation,
        user=user,
        defaults={"last_read_at": now, "last_read_message": last},
    )

    unread = conversation.messages.exclude(sender=user).exclude(
        receipts__user=user
    )
    created = 0
    for msg in unread:
        _, was_created = MessageReceipt.objects.get_or_create(
            message=msg, user=user, defaults={"read_at": now}
        )
        if was_created:
            created += 1

    if created:
        realtime.broadcast_receipt(
            conversation.id,
            {
                "user_id": user.id,
                "name": (user.get_full_name() or user.email),
                "last_read_message_id": last.id if last else None,
                "read_at": now.isoformat(),
            },
        )
    return created


def serialize_message(message: Message) -> dict:
    sender = message.sender
    return {
        "id": message.id,
        "conversation": message.conversation_id,
        "kind": message.kind,
        "body": message.body,
        "sender_id": sender.id if sender else None,
        "sender_name": (
            (sender.get_full_name() or sender.email) if sender else "System"
        ),
        "reply_to": message.reply_to_id,
        "edited_at": message.edited_at.isoformat() if message.edited_at else None,
        "created_at": message.created_at.isoformat() if message.created_at else None,
        "mentions": list(
            message.mentions.values_list("user_id", flat=True)
        ),
        "attachments": [
            {
                "id": a.id,
                "name": a.name,
                "url": a.url,
                "content_type": a.content_type,
                "size": a.size,
                "media_asset": a.media_asset_id,
            }
            for a in message.attachments.all()
        ],
    }
