"""WSGI entrypoint (used by gunicorn for sync fallbacks)."""
from groundskeeper.config import configure

from django.core.wsgi import get_wsgi_application

configure()

application = get_wsgi_application()
