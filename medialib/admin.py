"""Django admin registration for the media library."""
from __future__ import annotations

from django.contrib import admin

from .models import MediaAsset


@admin.register(MediaAsset)
class MediaAssetAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "media_type",
        "property",
        "unit",
        "version",
        "is_current",
        "upload_status",
        "thumbnail_status",
        "uploaded_by",
        "created_at",
        "deleted_at",
    )
    list_filter = (
        "media_type",
        "upload_status",
        "thumbnail_status",
        "is_current",
        "captured_with_camera",
        "storage_backend",
    )
    search_fields = (
        "title",
        "caption",
        "original_filename",
        "storage_key",
        "property__property_number",
        "unit__unit_number",
    )
    raw_id_fields = ("property", "unit", "uploaded_by", "replaces", "content_type")
    filter_horizontal = ("tags",)
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    list_select_related = ("property", "unit", "uploaded_by")
