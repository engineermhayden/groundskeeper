"""
Shared DRF viewsets for Groundskeeper™.

`ReferenceDataViewSet` is the common base for every dynamic reference-data
endpoint. It enforces the admin-write/all-roles-read contract, soft-delete
semantics, and `is_system` protection (system rows can be edited but never
deleted, and their immutable identity key cannot be repointed).
"""
from __future__ import annotations

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from accounts.permissions import HasRolePermission, IsActiveOrgMember
from core.permissions import IsAdminOrReadOnly


class ReferenceDataViewSet(viewsets.ModelViewSet):
    """
    Base viewset for dynamic reference data.

    * All authenticated roles may read; only admins may write.
    * Destroy performs a soft delete (model inherits ``SoftDeleteModel``).
    * ``is_system`` rows are protected from deletion.
    * A ``restore`` action revives a soft-deleted row (admin only).
    """

    permission_classes = [IsAdminOrReadOnly]

    def get_queryset(self):
        """Admins see the trash (soft-deleted rows); everyone else sees live."""
        qs = self.queryset.model.all_objects.all()
        user = self.request.user
        include_deleted = (
            self.request.query_params.get("include_deleted") == "true"
            and (user.is_staff or user.is_superuser)
        )
        if not include_deleted:
            qs = qs.filter(deleted_at__isnull=True)
        return qs

    def perform_destroy(self, instance):
        if getattr(instance, "is_system", False):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied(
                "System reference data is protected and cannot be deleted."
            )
        instance.delete()  # soft delete

    @action(detail=True, methods=["post"], url_path="restore")
    def restore(self, request, *args, **kwargs):
        instance = self.queryset.model.all_objects.get(pk=kwargs["pk"])
        if not (request.user.is_staff or request.user.is_superuser):
            return Response(status=status.HTTP_403_FORBIDDEN)
        instance.restore()
        serializer = self.get_serializer(instance)
        return Response(serializer.data, status=status.HTTP_200_OK)


class TenantModelViewSet(viewsets.ModelViewSet):
    """
    Base viewset for tenant-owned (``TenantScopedModel``) business data.

    * Querysets are auto-scoped to the request's active organization.
    * ``perform_create`` stamps the row with the current tenant.
    * ``destroy`` performs a soft delete; a ``restore`` action revives it and a
      ``?include_deleted=true`` trash view exposes soft-deleted rows.
    * RBAC is enforced via ``HasRolePermission`` (configure ``required_*`` on the
      subclass) on top of an active-org-membership check.
    """

    permission_classes = [IsActiveOrgMember, HasRolePermission]

    def get_queryset(self):
        model = self.queryset.model
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        qs = model.all_objects.all()
        if org is not None:
            qs = qs.filter(organization=org)
        if self.request.query_params.get("include_deleted") != "true":
            qs = qs.filter(deleted_at__isnull=True)
        return qs

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        serializer.save(organization=org)

    def perform_destroy(self, instance):
        instance.delete()  # soft delete

    @action(detail=True, methods=["post"], url_path="restore")
    def restore(self, request, *args, **kwargs):
        instance = self.get_queryset().model.all_objects.get(pk=kwargs["pk"])
        org = getattr(request, "organization", None) or getattr(
            request.user, "organization", None
        )
        if org is not None and instance.organization_id != org.id:
            return Response(status=status.HTTP_404_NOT_FOUND)
        instance.restore()
        serializer = self.get_serializer(instance)
        return Response(serializer.data, status=status.HTTP_200_OK)
