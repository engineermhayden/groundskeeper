"""WebSocket URL routes for the work-order realtime thread (Step 8)."""
from __future__ import annotations

from django.urls import re_path

from . import consumers

websocket_urlpatterns = [
    re_path(
        r"^ws/workorders/(?P<work_order_id>\d+)/$",
        consumers.WorkOrderConsumer.as_asgi(),
    ),
]
