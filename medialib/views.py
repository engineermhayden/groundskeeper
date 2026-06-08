"""
DRF views for the media library (Step 9).

Two upload paths are exposed:

* **Presigned direct-to-S3**, ``initiate`` hands back either a single presigned
  ``PUT`` URL or a multipart ``UploadId`` (with ``sign-part`` / ``complete`` /
  ``abort``). The browser streams bytes straight to object storage; Django only
  records metadata. This is the no-cap, large-video path.
* **Server-side direct**, ``uploads/direct/`` accepts ``multipart/form-data``
  in a single request (camera-friendly for field staff and the local-dev
  fallback when S3 is not configured).

All assets are tenant-scoped, soft-delete aware (``restore``/``?include_deleted``
inherited from :class:`TenantModelViewSet`), property/unit auto-matched
(Step 7), and support **versioning** via ``replaces`` / the ``new-version``
action.
"""
from __future__ import annotations

from django.contrib.contenttypes.models import ContentType
from rest_framework import status as http_status
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasRolePermission, IsActiveOrgMember
from core.viewsets import TenantModelViewSet
from properties.resolution import resolve_property

from . import s3
from .models import MediaAsset
from .serializers import (
    AbortUploadSerializer,
    CompleteUploadSerializer,
    DirectUploadSerializer,
    InitiateUploadSerializer,
    MediaAssetSerializer,
    SignPartSerializer,
    resolve_parent_content_type,
)
from .tasks import generate_thumbnail

UPLOAD_PERMISSION = "upload-media"


def _current_org(request):
    return getattr(request, "organization", None) or getattr(
        getattr(request, "user", None), "organization", None
    )


def _enqueue_thumbnail(asset):
    """Kick the thumbnail task, tolerating a broker being unavailable."""
    try:
        generate_thumbnail.delay(asset.id)
    except Exception:  # noqa: BLE001 - run inline so dev without a worker still works
        try:
            generate_thumbnail(asset.id)
        except Exception:  # noqa: BLE001
            pass


def _resolve_scope(request, data):
    """Auto-match property/unit from the request using the Step-7 engine."""
    prop = data.get("property")
    unit = data.get("unit")
    result = resolve_property(
        request.user,
        property_id=getattr(prop, "pk", None),
        property_number=data.get("property_number") or None,
        unit_id=getattr(unit, "pk", None),
    )
    if result.error in {"property_out_of_scope", "property_not_found"}:
        return None, None, result.error
    resolved_prop = result.property or prop
    resolved_unit = unit or result.unit
    return resolved_prop, resolved_unit, None


def _resolve_parent(request, data):
    """Resolve + tenant-validate the optional generic parent association."""
    parent_type = data.get("parent_type")
    parent_id = data.get("parent_id")
    if not parent_type or not parent_id:
        return None, None, None
    ct = resolve_parent_content_type(parent_type)
    if ct is None:
        return None, None, "unknown_parent_type"
    model = ct.model_class()
    if model is None:
        return None, None, "unknown_parent_type"
    manager = getattr(model, "all_objects", model._default_manager)
    obj = manager.filter(pk=parent_id).first()
    if obj is None:
        return None, None, "parent_not_found"
    org = _current_org(request)
    obj_org = getattr(obj, "organization_id", None)
    if org is not None and obj_org is not None and obj_org != org.id:
        return None, None, "parent_out_of_scope"
    return ct, obj.pk, None


def _build_asset(request, data, *, storage_backend):
    """Create (but do not persist file bytes for) a MediaAsset from a request."""
    org = _current_org(request)
    prop, unit, scope_err = _resolve_scope(request, data)
    if scope_err:
        return None, {"property": "This property is outside your assignments."}

    ct, obj_id, parent_err = _resolve_parent(request, data)
    if parent_err:
        return None, {"parent": parent_err}

    filename = data.get("filename") or getattr(data.get("file"), "name", "") or "file"
    mime = data.get("content_type") or getattr(data.get("file"), "content_type", "") or ""
    media_type = MediaAsset.classify_media_type(mime)

    replaces = data.get("replaces")
    version = 1
    if replaces is not None:
        if org is not None and replaces.organization_id != org.id:
            return None, {"replaces": "Unknown asset."}
        version = (replaces.version or 1) + 1
        # Inherit scope/parent from the superseded asset when not supplied.
        prop = prop or replaces.property
        unit = unit or replaces.unit
        if ct is None and replaces.content_type_id:
            ct, obj_id = replaces.content_type, replaces.object_id

    asset = MediaAsset(
        organization=org,
        uploaded_by=request.user,
        title=data.get("title", "") or "",
        caption=data.get("caption", "") or "",
        property=prop,
        unit=unit,
        kind=data.get("kind"),
        content_type=ct,
        object_id=obj_id,
        original_filename=filename,
        mime_type=mime,
        media_type=media_type,
        file_size=data.get("size"),
        storage_backend=storage_backend,
        captured_with_camera=bool(data.get("captured_with_camera")),
        version=version,
        replaces=replaces,
        upload_status=MediaAsset.UploadStatus.PENDING,
    )
    return asset, None


def _apply_tags(asset, data):
    tags = data.get("tags")
    if tags:
        asset.tags.set(tags)


def _supersede_previous(asset):
    """When a new version completes, demote the prior version's ``is_current``."""
    if asset.replaces_id:
        MediaAsset.all_objects.filter(pk=asset.replaces_id).update(is_current=False)


class MediaAssetViewSet(TenantModelViewSet):
    """CRUD + library queries for media assets."""

    queryset = MediaAsset.all_objects.select_related(
        "property", "unit", "kind", "uploaded_by", "content_type", "replaces"
    ).prefetch_related("tags").all()
    serializer_class = MediaAssetSerializer
    required_read_permission = UPLOAD_PERMISSION
    required_permission = UPLOAD_PERMISSION
    filterset_fields = (
        "property",
        "unit",
        "kind",
        "media_type",
        "upload_status",
        "is_current",
        "captured_with_camera",
    )
    search_fields = (
        "title",
        "caption",
        "original_filename",
        "property__property_number",
        "property__name",
        "unit__unit_number",
    )
    ordering_fields = ("created_at", "version", "file_size", "original_filename")

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params

        # Per-parent library: ?parent_type=app.model&parent_id=123
        parent_type = params.get("parent_type")
        parent_id = params.get("parent_id")
        if parent_type and parent_id:
            ct = resolve_parent_content_type(parent_type)
            if ct is not None:
                qs = qs.filter(content_type=ct, object_id=parent_id)
            else:
                qs = qs.none()

        # ?tag=before (slug) narrows by a media tag.
        tag = params.get("tag")
        if tag:
            qs = qs.filter(tags__slug=tag)

        # Default to current versions only unless explicitly including history.
        if params.get("include_versions") != "true":
            qs = qs.filter(is_current=True)

        return qs.distinct()

    @action(detail=True, methods=["get"], url_path="versions")
    def versions(self, request, *args, **kwargs):
        """Return the full version chain (oldest → newest) for an asset."""
        asset = self.get_object()
        # Walk to the root, then forward through replacements.
        root = asset
        guard = 0
        while root.replaces_id and guard < 100:
            root = MediaAsset.all_objects.get(pk=root.replaces_id)
            guard += 1
        chain = [root]
        nxt = MediaAsset.all_objects.filter(replaces=root).first()
        guard = 0
        while nxt and guard < 100:
            chain.append(nxt)
            nxt = MediaAsset.all_objects.filter(replaces=nxt).first()
            guard += 1
        serializer = self.get_serializer(chain, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"], url_path="download")
    def download(self, request, *args, **kwargs):
        """Return a fresh presigned/storage URL for the original object."""
        from .serializers import _asset_url

        asset = self.get_object()
        url = _asset_url(asset)
        if not url:
            return Response(
                {"detail": "No downloadable content."},
                status=http_status.HTTP_404_NOT_FOUND,
            )
        return Response({"url": url})


class _UploadBaseView(APIView):
    permission_classes = [IsActiveOrgMember, HasRolePermission]
    required_read_permission = UPLOAD_PERMISSION
    required_permission = UPLOAD_PERMISSION

    def _serialize(self, asset, request):
        return MediaAssetSerializer(asset, context={"request": request}).data


class InitiateUploadView(_UploadBaseView):
    """Begin a presigned direct-to-S3 upload (single PUT or multipart)."""

    def post(self, request, *args, **kwargs):
        serializer = InitiateUploadSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if not s3.s3_enabled():
            # No object store configured, instruct the client to use the
            # single-request server-side direct endpoint instead.
            return Response(
                {
                    "mode": "direct",
                    "direct_url": "/api/media/uploads/direct/",
                    "detail": "Object storage is not configured; use direct upload.",
                },
                status=http_status.HTTP_200_OK,
            )

        asset, errors = _build_asset(
            request, data, storage_backend=MediaAsset.StorageBackend.S3
        )
        if errors:
            return Response(errors, status=http_status.HTTP_400_BAD_REQUEST)

        s3.ensure_bucket()
        key = s3.build_object_key(asset.organization_id, asset.original_filename)
        asset.storage_key = key
        asset.bucket = s3.get_bucket()
        asset.upload_status = MediaAsset.UploadStatus.UPLOADING

        multipart = bool(data.get("multipart"))
        if multipart:
            upload_id = s3.create_multipart_upload(key, content_type=asset.mime_type)
            asset.upload_id = upload_id
            asset.is_multipart = True
            asset.save()
            _apply_tags(asset, data)
            return Response(
                {
                    "mode": "multipart",
                    "asset": asset.id,
                    "key": key,
                    "upload_id": upload_id,
                    "part_size": s3.DEFAULT_PART_SIZE,
                    "media": self._serialize(asset, request),
                },
                status=http_status.HTTP_201_CREATED,
            )

        asset.save()
        _apply_tags(asset, data)
        url = s3.presign_put(key, content_type=asset.mime_type)
        return Response(
            {
                "mode": "put",
                "asset": asset.id,
                "key": key,
                "url": url,
                "media": self._serialize(asset, request),
            },
            status=http_status.HTTP_201_CREATED,
        )


class SignPartView(_UploadBaseView):
    """Return a presigned URL for a single multipart part."""

    def post(self, request, *args, **kwargs):
        serializer = SignPartSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = _current_org(request)
        asset = MediaAsset.all_objects.filter(
            pk=serializer.validated_data["asset"]
        ).first()
        if asset is None or (org is not None and asset.organization_id != org.id):
            return Response(status=http_status.HTTP_404_NOT_FOUND)
        if not asset.is_multipart or not asset.upload_id:
            return Response(
                {"detail": "Asset is not a multipart upload."},
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        url = s3.sign_upload_part(
            asset.storage_key,
            asset.upload_id,
            serializer.validated_data["part_number"],
        )
        return Response({"url": url})


class CompleteUploadView(_UploadBaseView):
    """Finalize an upload (multipart complete or single-PUT confirmation)."""

    def post(self, request, *args, **kwargs):
        serializer = CompleteUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = _current_org(request)
        asset = MediaAsset.all_objects.filter(
            pk=serializer.validated_data["asset"]
        ).first()
        if asset is None or (org is not None and asset.organization_id != org.id):
            return Response(status=http_status.HTTP_404_NOT_FOUND)

        if asset.is_multipart and asset.upload_id:
            parts = serializer.validated_data.get("parts") or []
            if not parts:
                return Response(
                    {"detail": "Multipart completion requires parts."},
                    status=http_status.HTTP_400_BAD_REQUEST,
                )
            try:
                s3.complete_multipart_upload(asset.storage_key, asset.upload_id, parts)
            except Exception as exc:  # noqa: BLE001
                return Response(
                    {"detail": f"Could not complete upload: {exc}"},
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

        # Backfill size from the stored object when the client did not report it.
        if not asset.file_size:
            head = s3.head_object(asset.storage_key)
            if head and head.get("ContentLength"):
                asset.file_size = head["ContentLength"]

        asset.upload_status = MediaAsset.UploadStatus.COMPLETED
        asset.upload_id = ""
        asset.save()
        _supersede_previous(asset)
        _enqueue_thumbnail(asset)
        return Response(self._serialize(asset, request))


class AbortUploadView(_UploadBaseView):
    """Cancel an in-flight upload and clean up S3 parts + the placeholder row."""

    def post(self, request, *args, **kwargs):
        serializer = AbortUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = _current_org(request)
        asset = MediaAsset.all_objects.filter(
            pk=serializer.validated_data["asset"]
        ).first()
        if asset is None or (org is not None and asset.organization_id != org.id):
            return Response(status=http_status.HTTP_404_NOT_FOUND)
        if asset.is_multipart and asset.upload_id and asset.storage_key:
            s3.abort_multipart_upload(asset.storage_key, asset.upload_id)
        asset.upload_status = MediaAsset.UploadStatus.FAILED
        asset.save(update_fields=["upload_status", "updated_at"])
        asset.hard_delete()
        return Response(status=http_status.HTTP_204_NO_CONTENT)


class DirectUploadView(_UploadBaseView):
    """
    Single-request, camera-friendly upload.

    Accepts ``multipart/form-data`` with a ``file`` plus metadata, stores the
    bytes (S3 via django-storages when configured, else local filesystem), and
    returns the completed asset. Ideal for phones in the field.
    """

    def post(self, request, *args, **kwargs):
        serializer = DirectUploadSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        upload = data["file"]

        backend = (
            MediaAsset.StorageBackend.S3
            if s3.s3_enabled()
            else MediaAsset.StorageBackend.LOCAL
        )
        asset, errors = _build_asset(request, data, storage_backend=backend)
        if errors:
            return Response(errors, status=http_status.HTTP_400_BAD_REQUEST)

        asset.file_size = getattr(upload, "size", None)
        asset.upload_status = MediaAsset.UploadStatus.UPLOADING
        asset.save()
        # Persist via Django storage (S3Boto3Storage when USE_S3, else local).
        asset.file.save(asset.original_filename, upload, save=False)
        if backend == MediaAsset.StorageBackend.S3:
            asset.storage_key = asset.file.name
            asset.bucket = s3.get_bucket()
        asset.upload_status = MediaAsset.UploadStatus.COMPLETED
        asset.save()
        _apply_tags(asset, data)
        _supersede_previous(asset)
        _enqueue_thumbnail(asset)
        return Response(
            self._serialize(asset, request), status=http_status.HTTP_201_CREATED
        )
