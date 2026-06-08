"""App config for the properties (portfolio) app."""
from __future__ import annotations

from django.apps import AppConfig


class PropertiesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "properties"
    verbose_name = "Properties & Units"
