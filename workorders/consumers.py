"""
WebSocket consumer for the realtime work-order thread (Step 8).

Endpoint: ``/ws/workorders/<work_order_id>/``

Provides:
* the live comment stream (new comments pushed to every viewer),
* status / assignment / approval updates,
* typing indicators,
* presence (who is currently viewing the work order).

Access is tenant- and RBAC-scoped: a connecting user must belong to the work
order's organization and either hold ``view-work-orders`` or be directly
involved (requester / assignee / vendor).
"""
from __future__ import annotations

from typing import Any

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from core.socket_auth import active_member
from .realtime import group_for_work_order


class WorkOrderConsumer(AsyncJsonWebsocketConsumer):
    """Realtime room for a single work order: comments, status, presence."""

    async def connect(self) -> None:
        user = self.scope.get("user")
        if not await active_member(user):
            await self.close(code=4401)
            return
        try:
            self.work_order_id = int(
                self.scope["url_route"]["kwargs"]["work_order_id"]
            )
        except (KeyError, ValueError, TypeError):
            await self.close(code=4400)
            return

        if not await self._can_view():
            await self.close(code=4403)
            return

        self.group_name = group_for_work_order(self.work_order_id)
        self.user_id = user.id
        self.username = user.get_username()
        self.display_name = (user.get_full_name() or "").strip() or self.username

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send_json(
            {"type": "connected", "work_order_id": self.work_order_id}
        )
        # Announce presence; existing members echo back so the new client can
        # build a complete roster.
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
                    "type": "wo.typing",
                    "payload": {
                        "user_id": self.user_id,
                        "name": self.display_name,
                        "is_typing": bool(content.get("is_typing", True)),
                    },
                },
            )
        elif action == "presence_ping":
            # A newly-joined peer asks who is here; re-announce ourselves.
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "wo.presence",
                    "payload": {
                        "event": "here",
                        "user_id": self.user_id,
                        "name": self.display_name,
                    },
                },
            )

    async def _presence(self, event: str) -> None:
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type": "wo.presence",
                "payload": {
                    "event": event,
                    "user_id": self.user_id,
                    "name": self.display_name,
                },
            },
        )

    @database_sync_to_async
    def _can_view(self) -> bool:
        from .models import WorkOrder

        user = self.scope["user"]
        wo = (
            WorkOrder.all_objects.filter(pk=self.work_order_id, deleted_at__isnull=True)
            .only(
                "id",
                "organization_id",
                "assignee_id",
                "vendor_id",
                "requested_by_id",
            )
            .first()
        )
        if wo is None:
            return False
        if user.is_superuser:
            return True
        if wo.organization_id != getattr(user, "organization_id", None):
            return False
        if user.id in {wo.assignee_id, wo.vendor_id, wo.requested_by_id}:
            return True
        has_perm = getattr(user, "has_role_permission", None)
        return bool(callable(has_perm) and has_perm("view-work-orders"))

    # ---- Group event handlers (names mirror the broadcast "type") ----------
    async def wo_comment(self, event: dict) -> None:
        await self.send_json({"type": "comment", "payload": event["payload"]})

    async def wo_status(self, event: dict) -> None:
        await self.send_json({"type": "status", "payload": event["payload"]})

    async def wo_updated(self, event: dict) -> None:
        await self.send_json({"type": "updated", "payload": event["payload"]})

    async def wo_media(self, event: dict) -> None:
        await self.send_json({"type": "media", "payload": event["payload"]})

    async def wo_typing(self, event: dict) -> None:
        payload = event["payload"]
        if payload.get("user_id") == getattr(self, "user_id", None):
            return  # don't echo the sender's own typing
        await self.send_json({"type": "typing", "payload": payload})

    async def wo_presence(self, event: dict) -> None:
        await self.send_json({"type": "presence", "payload": event["payload"]})
