"""Admin registration for AI keys (Step 13)."""
from __future__ import annotations

from django.contrib import admin

from .models import AIKey, AIResponse


@admin.register(AIKey)
class AIKeyAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "provider",
        "scope",
        "user",
        "key_hint",
        "validation_state",
        "is_active",
        "deleted_at",
    )
    list_filter = ("provider", "scope", "validation_state", "is_active")
    search_fields = ("label", "key_hint", "organization__name", "user__email")
    readonly_fields = ("encrypted_key", "key_hint", "last_validated_at")


@admin.register(AIResponse)
class AIResponseAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "user",
        "feature",
        "status",
        "key_source",
        "total_tokens",
        "created_at",
    )
    list_filter = ("feature", "status", "key_source")
    search_fields = ("prompt", "response_text", "organization__name", "user__email")
    readonly_fields = ("created_at", "updated_at")


