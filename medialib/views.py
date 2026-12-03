"""Tenant media library and local uploads."""
from __future__ import annotations

from django.contrib.contenttypes.models import ContentType
from rest_framework import status as http_status
from django.db import transaction
from core.private_files import private_file
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasRolePermission, IsActiveOrgMember
from core.viewsets import TenantModelViewSet
from properties.resolution import resolve_property

from .models import MediaAsset
from .serializers import (
    DirectUploadSerializer,
    InitiateUploadSerializer,
    MediaAssetSerializer,
    resolve_parent_content_type,
)
from .tasks import generate_thumbnail

UPLOAD_PERMISSION = "upload-media"


def _current_org(request):
    return getattr(request, "organization", None) or getattr(
        getattr(request, "user", None), "organization", None
    )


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
    if unit and (unit.organization_id != request.user.organization_id or unit.property_id != getattr(resolved_prop, "pk", None)):
        return None, None, "unit_out_of_scope"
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
        if self.action == "list" and params.get("include_versions") != "true":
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

    @action(detail=True, methods=["get"])
    def download(self, request, **kwargs):
        asset = self.get_object()
        url = self.get_serializer(asset).data["url"]
        if not url:
            return Response({"detail": "Local file unavailable."}, status=404)
        return Response({"url": url})

    @action(detail=True, methods=["get"])
    def content(self, request, **kwargs):
        asset = self.get_object()
        if asset.storage_backend != MediaAsset.StorageBackend.LOCAL or not asset.is_completed:
            return Response({"detail": "Local file unavailable."}, status=404)
        return private_file(asset.file.name, asset.original_filename)

    @action(detail=True, methods=["get"])
    def thumbnail(self, request, **kwargs):
        asset = self.get_object()
        if asset.storage_backend != MediaAsset.StorageBackend.LOCAL or not asset.has_thumbnail:
            return Response(status=404)
        return private_file(asset.thumbnail_key, "thumbnail.jpg")


class _UploadBaseView(APIView):
    permission_classes = [IsActiveOrgMember, HasRolePermission]
    required_read_permission = UPLOAD_PERMISSION
    required_permission = UPLOAD_PERMISSION

    def _serialize(self, asset, request):
        return MediaAssetSerializer(asset, context={"request": request}).data


class InitiateUploadView(_UploadBaseView):
    def post(self, request):
        serializer = InitiateUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response({"mode": "direct", "direct_url": "/api/media/uploads/direct/"})


class DirectUploadView(_UploadBaseView):
    def post(self, request):
        serializer = DirectUploadSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        upload = data["file"]
        asset, errors = _build_asset(request, data, storage_backend=MediaAsset.StorageBackend.LOCAL)
        if errors:
            return Response(errors, status=http_status.HTTP_400_BAD_REQUEST)

        asset.file_size = upload.size
        asset.upload_status = MediaAsset.UploadStatus.COMPLETED
        asset.file.save(upload.name, upload, save=False)
        try:
            with transaction.atomic():
                asset.save()
                _apply_tags(asset, data)
                _supersede_previous(asset)
                generate_thumbnail(asset.pk)
        except Exception:
            asset.file.delete(save=False)
            raise
        asset.refresh_from_db()
        return Response(self._serialize(asset, request), status=http_status.HTTP_201_CREATED)
