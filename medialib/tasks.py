"""
Celery tasks for the media library (Step 9).

``generate_thumbnail`` runs after a direct upload completes. For images it
downloads the object (from S3 or local storage), produces a max-480px JPEG
thumbnail with Pillow, and writes it back next to the original. Non-image media
(video/document/audio) is marked ``skipped``, the UI renders a type icon, so
the platform never blocks on heavyweight transcoding.
"""
from __future__ import annotations

import io

from celery import shared_task


THUMBNAIL_MAX = 480
THUMBNAIL_SUFFIX = ".thumb.jpg"


def _load_original_bytes(asset) -> bytes | None:
    from . import s3

    if asset.storage_backend == asset.StorageBackend.S3 and asset.storage_key:
        return s3.download_bytes(asset.storage_key)
    if asset.file:
        try:
            asset.file.open("rb")
            try:
                return asset.file.read()
            finally:
                asset.file.close()
        except Exception:  # noqa: BLE001
            return None
    return None


def _store_thumbnail(asset, data: bytes) -> str | None:
    """Persist thumbnail bytes; return the stored key/name or ``None``."""
    from django.core.files.base import ContentFile

    from . import s3

    if asset.storage_backend == asset.StorageBackend.S3 and asset.storage_key:
        thumb_key = f"{asset.storage_key}{THUMBNAIL_SUFFIX}"
        if s3.upload_bytes(thumb_key, data, content_type="image/jpeg"):
            return thumb_key
        return None

    # Local-storage fallback.
    from django.core.files.storage import default_storage

    base = asset.file.name if asset.file else f"medialib/{asset.pk}"
    thumb_name = f"{base}{THUMBNAIL_SUFFIX}"
    saved = default_storage.save(thumb_name, ContentFile(data))
    return saved


@shared_task(name="medialib.generate_thumbnail")
def generate_thumbnail(asset_id: int) -> str:
    """Generate (or skip) a thumbnail for a single ``MediaAsset``."""
    from .models import MediaAsset

    try:
        asset = MediaAsset.all_objects.get(pk=asset_id)
    except MediaAsset.DoesNotExist:
        return "missing"

    if asset.media_type != MediaAsset.MediaType.IMAGE:
        asset.thumbnail_status = MediaAsset.ThumbnailStatus.SKIPPED
        asset.save(update_fields=["thumbnail_status", "updated_at"])
        return "skipped"

    asset.thumbnail_status = MediaAsset.ThumbnailStatus.PROCESSING
    asset.save(update_fields=["thumbnail_status", "updated_at"])

    data = _load_original_bytes(asset)
    if not data:
        asset.thumbnail_status = MediaAsset.ThumbnailStatus.FAILED
        asset.save(update_fields=["thumbnail_status", "updated_at"])
        return "no-data"

    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        width, height = image.size
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        image.thumbnail((THUMBNAIL_MAX, THUMBNAIL_MAX))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=82, optimize=True)
        thumb_bytes = buffer.getvalue()
    except Exception:  # noqa: BLE001
        asset.thumbnail_status = MediaAsset.ThumbnailStatus.FAILED
        asset.save(update_fields=["thumbnail_status", "updated_at"])
        return "decode-failed"

    thumb_key = _store_thumbnail(asset, thumb_bytes)
    if not thumb_key:
        asset.thumbnail_status = MediaAsset.ThumbnailStatus.FAILED
        asset.save(update_fields=["thumbnail_status", "updated_at"])
        return "store-failed"

    update_fields = ["thumbnail_key", "thumbnail_status", "updated_at"]
    asset.thumbnail_key = thumb_key
    asset.thumbnail_status = MediaAsset.ThumbnailStatus.READY
    if not asset.width or not asset.height:
        asset.width, asset.height = width, height
        update_fields += ["width", "height"]
    asset.save(update_fields=update_fields)
    return "ready"
