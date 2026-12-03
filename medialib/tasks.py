"""Create a local preview while finalizing a direct upload."""
from __future__ import annotations

import io
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

THUMBNAIL_MAX = 480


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

    try:
        from PIL import Image

        with asset.file.open("rb") as stream, Image.open(stream) as original:
            width, height = original.size
            original.thumbnail((THUMBNAIL_MAX, THUMBNAIL_MAX))
            image = original.copy()
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=82, optimize=True)
        thumb_bytes = buffer.getvalue()
    except Exception:  # noqa: BLE001
        asset.thumbnail_status = MediaAsset.ThumbnailStatus.FAILED
        asset.save(update_fields=["thumbnail_status", "updated_at"])
        return "decode-failed"

    try:
        thumb_key = default_storage.save(asset.file.name + ".thumb.jpg", ContentFile(thumb_bytes))
    except OSError:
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
