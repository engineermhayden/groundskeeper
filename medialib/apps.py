"""App config for the unlimited media library (Step 9)."""
from __future__ import annotations

from django.apps import AppConfig


class MedialibConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "medialib"
    verbose_name = "Media library"
