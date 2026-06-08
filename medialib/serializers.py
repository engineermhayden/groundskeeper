"""DRF serializers for the media library (Step 9)."""
from __future__ import annotations

from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers

from properties.models import Property, Unit
from reference.models import MediaKind, MediaTag

from .models import MediaAsset

_AUDIT = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")


def _current_org(context):
    request = context.get("request")
    if request is None:
        return None
    return getattr(request, "organization", None) or getattr(
        getattr(request, "user", None), "organization", None
    )


def _user_label(user):
    if user is None:
        return None
    name = (user.get_full_name() or "").strip()
    return name or user.get_username()


def resolve_parent_content_type(parent_type: str):
    """Resolve ``"app_label.model"`` or ``"model"`` to a ContentType."""
    if not parent_type:
        return None
    value = parent_type.strip().lower()
    if "." in value:
        app_label, model = value.split(".", 1)
        return ContentType.objects.filter(app_label=app_label, model=model).first()
    return ContentType.objects.filter(model=value).first()


class MediaAssetSerializer(serializers.ModelSerializer):
    """Read/update serializer for a media asset.

    Browser-facing URLs (``url``/``thumbnail_url``) are presigned on the fly for
    private S3 objects, or resolved through Django storage for the local
    fallback. The generic parent is exposed as ``parent_type``/``parent_id``.
    """

    is_deleted = serializers.BooleanField(read_only=True)
    url = serializers.SerializerMethodField()
    thumbnail_url = serializers.SerializerMethodField()
    uploaded_by_name = serializers.SerializerMethodField()
    parent_type = serializers.SerializerMethodField()
    parent_id = serializers.IntegerField(source="object_id", read_only=True)
    property_number = serializers.SerializerMethodField()
    unit_number = serializers.SerializerMethodField()
    tag_slugs = serializers.SerializerMethodField()
    kind_slug = serializers.SerializerMethodField()
    version_count = serializers.SerializerMethodField()

    tags = serializers.PrimaryKeyRelatedField(
        many=True, queryset=MediaTag.objects.all(), required=False
    )
    kind = serializers.PrimaryKeyRelatedField(
        queryset=MediaKind.objects.all(), required=False, allow_null=True
    )
    property = serializers.PrimaryKeyRelatedField(
        queryset=Property.all_objects.all(), required=False, allow_null=True
    )
    unit = serializers.PrimaryKeyRelatedField(
        queryset=Unit.all_objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = MediaAsset
        fields = (
            "id",
            "title",
            "caption",
            "property",
            "property_number",
            "unit",
            "unit_number",
            "kind",
            "kind_slug",
            "tags",
            "tag_slugs",
            "parent_type",
            "parent_id",
            "media_type",
            "mime_type",
            "original_filename",
            "file_size",
            "width",
            "height",
            "duration_ms",
            "storage_backend",
            "storage_key",
            "url",
            "thumbnail_url",
            "thumbnail_status",
            "upload_status",
            "captured_with_camera",
            "version",
            "is_current",
            "replaces",
            "version_count",
            "uploaded_by",
            "uploaded_by_name",
            *_AUDIT[1:],
        )
        read_only_fields = (
            *_AUDIT,
            "media_type",
            "mime_type",
            "original_filename",
            "file_size",
            "storage_backend",
            "storage_key",
            "upload_status",
            "thumbnail_status",
            "version",
            "is_current",
            "replaces",
            "uploaded_by",
            "duration_ms",
        )

    # -- Derived display fields -------------------------------------------
    def get_uploaded_by_name(self, obj):
        return _user_label(obj.uploaded_by)

    def get_parent_type(self, obj):
        if obj.content_type_id is None:
            return None
        return f"{obj.content_type.app_label}.{obj.content_type.model}"

    def get_property_number(self, obj):
        return obj.property.property_number if obj.property_id else None

    def get_unit_number(self, obj):
        return obj.unit.unit_number if obj.unit_id else None

    def get_tag_slugs(self, obj):
        return [t.slug for t in obj.tags.all()]

    def get_kind_slug(self, obj):
        return obj.kind.slug if obj.kind_id else None

    def get_version_count(self, obj):
        # Length of the version chain this asset belongs to.
        root = obj
        seen = 0
        cursor = obj
        while cursor and seen < 50:
            root = cursor
            cursor = cursor.replaces
            seen += 1
        count = 1
        nxt = MediaAsset.all_objects.filter(replaces=root).first()
        while nxt and count < 50:
            count += 1
            nxt = MediaAsset.all_objects.filter(replaces=nxt).first()
        return count

    def get_url(self, obj):
        return _asset_url(obj)

    def get_thumbnail_url(self, obj):
        return _asset_thumbnail_url(obj)

    # -- Validation --------------------------------------------------------
    def validate_property(self, value):
        org = _current_org(self.context)
        if value is not None and org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown property.")
        return value

    def validate_unit(self, value):
        org = _current_org(self.context)
        if value is not None and org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown unit.")
        return value


def _asset_url(obj) -> str | None:
    """Resolve a browser-usable URL for the original object."""
    if obj.external_url:
        return obj.external_url
    if obj.storage_backend == obj.StorageBackend.S3 and obj.storage_key:
        from . import s3

        if s3.s3_enabled():
            return s3.presigned_get(
                obj.storage_key, download_name=obj.original_filename or None
            )
        return None
    if obj.file:
        try:
            return obj.file.url
        except ValueError:
            return None
    return None


def _asset_thumbnail_url(obj) -> str | None:
    if not obj.thumbnail_key:
        return None
    if obj.storage_backend == obj.StorageBackend.S3:
        from . import s3

        if s3.s3_enabled():
            return s3.presigned_get(obj.thumbnail_key)
        return None
    try:
        from django.core.files.storage import default_storage

        return default_storage.url(obj.thumbnail_key)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# Upload request serializers
# ---------------------------------------------------------------------------
class _ParentScopeMixin(serializers.Serializer):
    """Shared parent/property/unit/kind/tags fields for upload requests."""

    filename = serializers.CharField(max_length=512)
    content_type = serializers.CharField(
        max_length=180, required=False, allow_blank=True
    )
    size = serializers.IntegerField(required=False, min_value=0)

    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    caption = serializers.CharField(max_length=500, required=False, allow_blank=True)
    captured_with_camera = serializers.BooleanField(required=False, default=False)

    property = serializers.PrimaryKeyRelatedField(
        queryset=Property.all_objects.all(), required=False, allow_null=True
    )
    property_number = serializers.CharField(required=False, allow_blank=True)
    unit = serializers.PrimaryKeyRelatedField(
        queryset=Unit.all_objects.all(), required=False, allow_null=True
    )
    kind = serializers.PrimaryKeyRelatedField(
        queryset=MediaKind.objects.all(), required=False, allow_null=True
    )
    tags = serializers.PrimaryKeyRelatedField(
        many=True, queryset=MediaTag.objects.all(), required=False
    )
    parent_type = serializers.CharField(required=False, allow_blank=True)
    parent_id = serializers.IntegerField(required=False, allow_null=True)
    replaces = serializers.PrimaryKeyRelatedField(
        queryset=MediaAsset.all_objects.all(), required=False, allow_null=True
    )


class InitiateUploadSerializer(_ParentScopeMixin):
    """Request body for ``POST /api/media/uploads/initiate/``."""

    multipart = serializers.BooleanField(required=False, default=False)


class DirectUploadSerializer(_ParentScopeMixin):
    """Request body for the server-side direct (camera/dev) upload."""

    file = serializers.FileField()


class SignPartSerializer(serializers.Serializer):
    asset = serializers.IntegerField()
    part_number = serializers.IntegerField(min_value=1, max_value=10000)


class CompleteUploadSerializer(serializers.Serializer):
    asset = serializers.IntegerField()
    parts = serializers.ListField(child=serializers.DictField(), required=False)


class AbortUploadSerializer(serializers.Serializer):
    asset = serializers.IntegerField()
