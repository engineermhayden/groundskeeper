"""
Realtime helpers for messaging + notifications (Step 12).

Centralises Channels group naming and the synchronous broadcast helpers the
DRF viewsets and the notification service call after a message, typing event,
read receipt, or new notification. Broadcasts are best-effort: if the channel
layer is unavailable the API request still succeeds.
"""
from __future__ import annotations

from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer


def group_for_conversation(conversation_id: int) -> str:
    return f"conversation.{conversation_id}"


def group_for_user(user_id: int) -> str:
    """Private per-user notification + direct-signal group."""
    return f"user.{user_id}"


def _send(group: str, message_type: str, payload: dict[str, Any]) -> None:
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(
            group, {"type": message_type, "payload": payload}
        )
    except Exception:  # pragma: no cover - never break the request on broadcast
        pass


# ---- Conversation broadcasts ----------------------------------------------
def broadcast_message(conversation_id: int, message: dict[str, Any]) -> None:
    _send(group_for_conversation(conversation_id), "chat.message", message)


def broadcast_message_update(conversation_id: int, message: dict[str, Any]) -> None:
    _send(group_for_conversation(conversation_id), "chat.message_update", message)


def broadcast_receipt(conversation_id: int, payload: dict[str, Any]) -> None:
    _send(group_for_conversation(conversation_id), "chat.receipt", payload)


# ---- Personal notification broadcasts -------------------------------------
def push_notification(user_id: int, payload: dict[str, Any]) -> None:
    _send(group_for_user(user_id), "user.notification", payload)


def push_unread_count(user_id: int, count: int) -> None:
    _send(group_for_user(user_id), "user.unread", {"unread": count})
