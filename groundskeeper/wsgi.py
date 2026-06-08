"""WSGI entrypoint (used by gunicorn for sync fallbacks)."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "groundskeeper.settings.dev")

application = get_wsgi_application()
