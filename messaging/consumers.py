"""
WebSocket consumers for messaging + personal notifications (Step 12).

* ``ConversationConsumer`` (``/ws/conversations/<id>/``), a single chat room:
  live message stream, typing indicators, presence, and read-receipt fan-out.
  Access is tenant- and participant-scoped.
* ``NotificationConsumer`` (``/ws/notifications/``), the connecting user's
  private notification channel (approvals, quota warnings, new assignments,
  mentions, new messages) plus a live unread badge.
"""
from __future__ import annotations

from typing import Any

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .realtime import group_for_conversation, group_for_user


class ConversationConsumer(AsyncJsonWebsocketConsumer):
    """Realtime room for a single conversation."""

    async def connect(self) -> None:
        user = self.scope.get("user")
        if user is None or not getattr(user, "is_authenticated", False):
            await self.close(code=4401)
            return
        try:
            self.conversation_id = int(
                self.scope["url_route"]["kwargs"]["conversation_id"]
            )
        except (KeyError, ValueError, TypeError):
            await self.close(code=4400)
            return

        if not await self._can_access():
            await self.close(code=4403)
            return

        self.group_name = group_for_conversation(self.conversation_id)
        self.user_id = user.id
        self.username = user.get_username()
        self.display_name = (user.get_full_name() or "").strip() or self.username

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send_json(
            {"type": "connected", "conversation_id": self.conversation_id}
        )
        await self._presence("join")

    async def disconnect(self, code: int) -> None:
        if hasattr(self, "group_name"):
            await self._presence("leave")
            await self.channel_layer.group_discard(
                self.group_name, self.channel_name
            )

    async def receive_json(self, content: dict[str, Any], **kwargs) -> None:
        action = content.get("action")
        if action == "typing":
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "chat.typing",
                    "payload": {
                        "user_id": self.user_id,
                        "name": self.display_name,
                        "is_typing": bool(content.get("is_typing", True)),
                    },
                },
            )
        elif action == "presence_ping":
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "chat.presence",
                    "payload": {
                        "event": "here",
                        "user_id": self.user_id,
                        "name": self.display_name,
                    },
                },
            )
        elif action == "read":
            # Mark messages read up to the latest, then fan out a receipt.
            await self._mark_read()

    async def _presence(self, event: str) -> None:
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type": "chat.presence",
                "payload": {
                    "event": event,
                    "user_id": self.user_id,
                    "name": self.display_name,
                },
            },
        )

    @database_sync_to_async
    def _can_access(self) -> bool:
        from .models import Conversation, ConversationParticipant

        user = self.scope["user"]
        convo = (
            Conversation.all_objects.filter(pk=self.conversation_id)
            .only("id", "organization_id", "is_broadcast")
            .first()
        )
        if convo is None:
            return False
        if user.is_superuser:
            return True
        if convo.organization_id != getattr(user, "organization_id", None):
            return False
        if convo.is_broadcast:
            return True
        return ConversationParticipant.objects.filter(
            conversation_id=self.conversation_id, user_id=user.id
        ).exists()

    @database_sync_to_async
    def _mark_read(self):
        from .services import mark_conversation_read

        return mark_conversation_read(self.conversation_id, self.scope["user"])

    # ---- Group event handlers ---------------------------------------------
    async def chat_message(self, event: dict) -> None:
        await self.send_json({"type": "message", "payload": event["payload"]})

    async def chat_message_update(self, event: dict) -> None:
        await self.send_json({"type": "message_update", "payload": event["payload"]})

    async def chat_receipt(self, event: dict) -> None:
        await self.send_json({"type": "receipt", "payload": event["payload"]})

    async def chat_typing(self, event: dict) -> None:
        payload = event["payload"]
        if payload.get("user_id") == getattr(self, "user_id", None):
            return
        await self.send_json({"type": "typing", "payload": payload})

    async def chat_presence(self, event: dict) -> None:
        await self.send_json({"type": "presence", "payload": event["payload"]})


class NotificationConsumer(AsyncJsonWebsocketConsumer):
    """The connecting user's private notification + unread-badge channel."""

    async def connect(self) -> None:
        user = self.scope.get("user")
        if user is None or not getattr(user, "is_authenticated", False):
            await self.close(code=4401)
            return
        self.user_id = user.id
        self.group_name = group_for_user(self.user_id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send_json(
            {"type": "connected", "unread": await self._unread_count()}
        )

    async def disconnect(self, code: int) -> None:
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name, self.channel_name
            )

    @database_sync_to_async
    def _unread_count(self) -> int:
        from .notifications import unread_count

        return unread_count(self.scope["user"])

    # ---- Group event handlers ---------------------------------------------
    async def user_notification(self, event: dict) -> None:
        await self.send_json({"type": "notification", "payload": event["payload"]})

    async def user_unread(self, event: dict) -> None:
        await self.send_json({"type": "unread", "payload": event["payload"]})
