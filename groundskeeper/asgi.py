"""ASGI entrypoint, HTTP + WebSocket (Channels) routing."""
from groundskeeper.config import configure

from django.core.asgi import get_asgi_application

configure()

# Initialise Django ASGI application early to populate the app registry
# before importing consumers that may touch ORM models at import time.
django_asgi_app = get_asgi_application()

from groundskeeper.body_limit import limit_body
from core.scheduler import lifespan
from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from workorders.routing import (  # noqa: E402
    websocket_urlpatterns as workorder_ws_urlpatterns,
)
from messaging.routing import (  # noqa: E402
    websocket_urlpatterns as messaging_ws_urlpatterns,
)

# WebSocket URL routes contributed by feature apps.
websocket_urlpatterns: list = [
    *workorder_ws_urlpatterns,
    *messaging_ws_urlpatterns,
]

application = ProtocolTypeRouter(
    {
        "lifespan": lifespan,
        "http": limit_body(django_asgi_app),
        "websocket": AllowedHostsOriginValidator(
            AuthMiddlewareStack(URLRouter(websocket_urlpatterns))
        ),
    }
)
