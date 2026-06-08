"""App config for the AI keys / BYOK domain (Step 13)."""
from __future__ import annotations

from django.apps import AppConfig


class AiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ai"
    verbose_name = "AI Keys & BYOK"
