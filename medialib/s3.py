"""
S3 / MinIO presigned upload service for the media library (Step 9).

The browser uploads bytes **directly** to object storage; Django only ever
hands out short-lived presigned URLs and records metadata. Two upload shapes
are supported:

* **Single presigned PUT**, one round-trip for small files / quick camera
  snaps (``presign_put`` + ``presigned_get``).
* **Multipart upload**, for large videos: ``create_multipart_upload`` →
  repeated ``sign_upload_part`` (one presigned URL per chunk) →
  ``complete_multipart_upload`` (or ``abort_multipart_upload`` on cancel).

All functions are defensive: if S3 is not configured (``USE_S3=False`` and no
endpoint), :func:`s3_enabled` returns ``False`` and callers fall back to a
server-side direct upload so local dev still works.
"""
from __future__ import annotations

import uuid
from typing import Optional

from django.conf import settings
from django.utils import timezone

# Recommended part size for multipart uploads (8 MiB); S3 requires >= 5 MiB
# for every part except the last.
DEFAULT_PART_SIZE = 8 * 1024 * 1024


def s3_enabled() -> bool:
    """True when an S3-compatible backend is configured for direct uploads."""
    return bool(getattr(settings, "USE_S3", False)) and bool(
        getattr(settings, "AWS_STORAGE_BUCKET_NAME", "")
    )


def get_bucket() -> str:
    return getattr(settings, "AWS_STORAGE_BUCKET_NAME", "") or "groundskeeper-media"


def _client(*, public: bool = False):
    """
    Build a boto3 S3 client.

    ``public=True`` signs URLs against the browser-reachable endpoint
    (``AWS_S3_PUBLIC_ENDPOINT_URL``) so links handed to the client resolve from
    outside the Docker network; otherwise the internal endpoint is used.
    """
    import boto3
    from botocore.config import Config

    endpoint = getattr(settings, "AWS_S3_ENDPOINT_URL", None)
    if public:
        endpoint = (
            getattr(settings, "AWS_S3_PUBLIC_ENDPOINT_URL", None) or endpoint
        )

    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=getattr(settings, "AWS_S3_REGION_NAME", "us-east-1"),
        aws_access_key_id=getattr(settings, "AWS_ACCESS_KEY_ID", "") or None,
        aws_secret_access_key=getattr(settings, "AWS_SECRET_ACCESS_KEY", "") or None,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
        ),
    )


def ensure_bucket() -> None:
    """Create the media bucket if it does not exist (idempotent)."""
    if not s3_enabled():
        return
    client = _client()
    bucket = get_bucket()
    try:
        client.head_bucket(Bucket=bucket)
    except Exception:  # noqa: BLE001 - any miss means we try to create it
        try:
            client.create_bucket(Bucket=bucket)
        except Exception:  # noqa: BLE001 - already-exists races are fine
            pass


def build_object_key(organization_id, filename: str, *, prefix: str = "media") -> str:
    """A collision-proof, tenant-partitioned object key."""
    now = timezone.now()
    safe_name = (filename or "file").replace("\\", "/").split("/")[-1]
    safe_name = "".join(c for c in safe_name if c.isalnum() or c in "._- ").strip()
    safe_name = safe_name.replace(" ", "_") or "file"
    org = organization_id or "shared"
    return f"{prefix}/{org}/{now:%Y/%m/%d}/{uuid.uuid4().hex}_{safe_name}"


# ---------------------------------------------------------------------------
# Single-shot presigned PUT
# ---------------------------------------------------------------------------
def presign_put(key: str, *, content_type: Optional[str] = None, expires: int = 3600):
    """Return a presigned URL the browser can ``PUT`` the file bytes to."""
    params = {"Bucket": get_bucket(), "Key": key}
    if content_type:
        params["ContentType"] = content_type
    return _client(public=True).generate_presigned_url(
        "put_object", Params=params, ExpiresIn=expires
    )


def presigned_get(key: str, *, expires: int = 3600, download_name: Optional[str] = None):
    """Return a presigned URL to read/download a private object."""
    params = {"Bucket": get_bucket(), "Key": key}
    if download_name:
        params["ResponseContentDisposition"] = f'inline; filename="{download_name}"'
    return _client(public=True).generate_presigned_url(
        "get_object", Params=params, ExpiresIn=expires
    )


# ---------------------------------------------------------------------------
# Multipart upload
# ---------------------------------------------------------------------------
def create_multipart_upload(key: str, *, content_type: Optional[str] = None) -> str:
    """Initiate a multipart upload and return the S3 ``UploadId``."""
    params = {"Bucket": get_bucket(), "Key": key}
    if content_type:
        params["ContentType"] = content_type
    resp = _client().create_multipart_upload(**params)
    return resp["UploadId"]


def sign_upload_part(key: str, upload_id: str, part_number: int, *, expires: int = 3600):
    """Return a presigned URL for ``PUT``-ing a single multipart part."""
    return _client(public=True).generate_presigned_url(
        "upload_part",
        Params={
            "Bucket": get_bucket(),
            "Key": key,
            "UploadId": upload_id,
            "PartNumber": int(part_number),
        },
        ExpiresIn=expires,
    )


def complete_multipart_upload(key: str, upload_id: str, parts: list[dict]):
    """
    Finalize a multipart upload.

    ``parts`` is a list of ``{"PartNumber": int, "ETag": str}`` dicts as
    reported by the browser from each part's ``ETag`` response header.
    """
    ordered = sorted(
        (
            {"PartNumber": int(p["PartNumber"]), "ETag": p["ETag"]}
            for p in parts
        ),
        key=lambda p: p["PartNumber"],
    )
    return _client().complete_multipart_upload(
        Bucket=get_bucket(),
        Key=key,
        UploadId=upload_id,
        MultipartUpload={"Parts": ordered},
    )


def abort_multipart_upload(key: str, upload_id: str):
    """Cancel an in-flight multipart upload and release its parts."""
    try:
        return _client().abort_multipart_upload(
            Bucket=get_bucket(), Key=key, UploadId=upload_id
        )
    except Exception:  # noqa: BLE001 - best-effort cleanup
        return None


# ---------------------------------------------------------------------------
# Object helpers
# ---------------------------------------------------------------------------
def head_object(key: str) -> Optional[dict]:
    """Return object metadata (size/content-type) or ``None`` if missing."""
    try:
        return _client().head_object(Bucket=get_bucket(), Key=key)
    except Exception:  # noqa: BLE001
        return None


def download_bytes(key: str) -> Optional[bytes]:
    """Fetch an object's bytes (used by the thumbnail task)."""
    try:
        resp = _client().get_object(Bucket=get_bucket(), Key=key)
        return resp["Body"].read()
    except Exception:  # noqa: BLE001
        return None


def upload_bytes(key: str, data: bytes, *, content_type: Optional[str] = None) -> bool:
    """Store bytes directly (used to write generated thumbnails)."""
    params = {"Bucket": get_bucket(), "Key": key, "Body": data}
    if content_type:
        params["ContentType"] = content_type
    try:
        _client().put_object(**params)
        return True
    except Exception:  # noqa: BLE001
        return False


def delete_object(key: str) -> None:
    try:
        _client().delete_object(Bucket=get_bucket(), Key=key)
    except Exception:  # noqa: BLE001
        pass
