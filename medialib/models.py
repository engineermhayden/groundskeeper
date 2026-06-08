"""
Unlimited media library models for Groundskeeper™ (Step 9).

``MediaAsset`` is the single, tenant-owned record behind every photo, video,
document, and audio clip on the platform. It is designed for **direct-from-the-
browser S3 presigned (multipart) uploads** so field staff can shoot unlimited
photos and videos of a unit or job from a phone with no per-property/per-unit
cap.

Key capabilities:

* **Generic parent association**, an asset can hang off *any* model (work
  order, expense, invoice, move-out file, message, …) via a ``GenericForeignKey``
  while also carrying convenience ``property``/``unit`` FKs so the **per-unit**
  and **per-property** media libraries are a single indexed query.
* **Versioning**, re-uploading an asset creates a new ``MediaAsset`` that
  ``replaces`` the prior one; only the latest is ``is_current`` but the whole
  chain is retained.
* **Thumbnails**, a Celery task fills ``thumbnail_key`` after upload completes.
* **Soft delete + restore**, inherited from ``TenantScopedModel``.

Object storage is S3-compatible (MinIO in dev, AWS S3 in prod). When S3 is not
configured the asset falls back to Django's default ``FileField`` storage so the
camera/direct upload path still works in local development.
"""
from __future__ import annotations

import builtins

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models

from core.models import TenantScopedModel


def media_upload_path(instance, filename):
    """Local-storage fallback path: medialib/<org>/<yyyy>/<mm>/<filename>."""
    from django.utils import timezone

    now = timezone.now()
    org_id = instance.organization_id or "shared"
    return f"medialib/{org_id}/{now:%Y}/{now:%m}/{filename}"


class MediaAsset(TenantScopedModel):
    """A single uploaded photo / video / document / audio asset."""

    class MediaType(models.TextChoices):
        IMAGE = "image", "Image"
        VIDEO = "video", "Video"
        DOCUMENT = "document", "Document"
        AUDIO = "audio", "Audio"
        OTHER = "other", "Other"

    class StorageBackend(models.TextChoices):
        S3 = "s3", "S3 / MinIO"
        LOCAL = "local", "Local filesystem"
        EXTERNAL = "external", "External URL"

    class UploadStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        UPLOADING = "uploading", "Uploading"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    class ThumbnailStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        SKIPPED = "skipped", "Skipped"
        FAILED = "failed", "Failed"

    # -- Generic parent association ----------------------------------------
    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="media_assets",
    )
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    parent = GenericForeignKey("content_type", "object_id")

    # -- Library scoping (per-property / per-unit) -------------------------
    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="media_assets",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="media_assets",
    )

    # -- Classification (dynamic reference data) ---------------------------
    kind = models.ForeignKey(
        "reference.MediaKind",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="media_assets",
    )
    tags = models.ManyToManyField(
        "reference.MediaTag", blank=True, related_name="media_assets"
    )

    uploaded_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_media",
    )

    title = models.CharField(max_length=255, blank=True)
    caption = models.CharField(max_length=500, blank=True)

    # -- Storage -----------------------------------------------------------
    storage_backend = models.CharField(
        max_length=10, choices=StorageBackend.choices, default=StorageBackend.S3
    )
    bucket = models.CharField(max_length=255, blank=True)
    storage_key = models.CharField(max_length=1024, blank=True, db_index=True)
    file = models.FileField(
        upload_to=media_upload_path, blank=True, null=True, max_length=1024
    )
    external_url = models.URLField(max_length=1024, blank=True)

    # -- File metadata -----------------------------------------------------
    media_type = models.CharField(
        max_length=12,
        choices=MediaType.choices,
        default=MediaType.OTHER,
        db_index=True,
    )
    original_filename = models.CharField(max_length=512, blank=True)
    mime_type = models.CharField(max_length=180, blank=True)
    file_size = models.PositiveBigIntegerField(null=True, blank=True)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    checksum = models.CharField(max_length=128, blank=True)

    # -- Thumbnails --------------------------------------------------------
    thumbnail_key = models.CharField(max_length=1024, blank=True)
    thumbnail_status = models.CharField(
        max_length=12,
        choices=ThumbnailStatus.choices,
        default=ThumbnailStatus.PENDING,
    )

    # -- Direct-upload lifecycle (S3 presigned / multipart) ----------------
    upload_status = models.CharField(
        max_length=12,
        choices=UploadStatus.choices,
        default=UploadStatus.PENDING,
        db_index=True,
    )
    upload_id = models.CharField(max_length=255, blank=True)
    is_multipart = models.BooleanField(default=False)
    captured_with_camera = models.BooleanField(default=False)

    # -- Versioning --------------------------------------------------------
    version = models.PositiveIntegerField(default=1)
    is_current = models.BooleanField(default=True, db_index=True)
    replaces = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="superseded_by",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "media_type"]),
            models.Index(fields=["organization", "property"]),
            models.Index(fields=["organization", "unit"]),
            models.Index(fields=["content_type", "object_id"]),
            models.Index(fields=["organization", "is_current"]),
        ]

    def __str__(self) -> str:
        return self.title or self.original_filename or f"MediaAsset #{self.pk}"

    # -- Helpers -----------------------------------------------------------
    @builtins.property
    def is_image(self) -> bool:
        return self.media_type == self.MediaType.IMAGE

    @builtins.property
    def is_completed(self) -> bool:
        return self.upload_status == self.UploadStatus.COMPLETED

    @builtins.property
    def has_thumbnail(self) -> bool:
        return bool(self.thumbnail_key) and (
            self.thumbnail_status == self.ThumbnailStatus.READY
        )

    @classmethod
    def classify_media_type(cls, mime_type: str | None) -> str:
        """Map a MIME type to a coarse media bucket for UI / thumbnailing."""
        mime = (mime_type or "").lower()
        if mime.startswith("image/"):
            return cls.MediaType.IMAGE
        if mime.startswith("video/"):
            return cls.MediaType.VIDEO
        if mime.startswith("audio/"):
            return cls.MediaType.AUDIO
        if mime.startswith("application/") or mime.startswith("text/"):
            return cls.MediaType.DOCUMENT
        return cls.MediaType.OTHER

    def mark_completed(self, *, save=True):
        self.upload_status = self.UploadStatus.COMPLETED
        if save:
            self.save(update_fields=["upload_status", "updated_at"])
