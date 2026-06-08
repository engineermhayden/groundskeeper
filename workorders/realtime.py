"""
Realtime helpers for the work-order thread (Step 8).

Centralises Channels group naming and the synchronous broadcast helpers the
DRF viewset calls after a comment, status change, assignment, approval, or
media addition. Broadcasts are best-effort: if the channel layer is
unavailable the API request still succeeds.
"""
from __future__ import annotations

from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer


def group_for_work_order(work_order_id: int) -> str:
    return f"workorder.{work_order_id}"


def _broadcast(work_order_id: int, message_type: str, payload: dict[str, Any]) -> None:
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(
            group_for_work_order(work_order_id),
            {"type": message_type, "payload": payload},
        )
    except Exception:  # pragma: no cover - never break the request on broadcast
        pass


def broadcast_comment(work_order_id: int, comment: dict[str, Any]) -> None:
    _broadcast(work_order_id, "wo.comment", comment)


def broadcast_status(work_order_id: int, payload: dict[str, Any]) -> None:
    _broadcast(work_order_id, "wo.status", payload)


def broadcast_updated(work_order_id: int, payload: dict[str, Any]) -> None:
    _broadcast(work_order_id, "wo.updated", payload)


def broadcast_media(work_order_id: int, payload: dict[str, Any]) -> None:
    _broadcast(work_order_id, "wo.media", payload)
