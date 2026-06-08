"""
DRF viewsets for the property portfolio.

All endpoints are tenant-scoped, RBAC-gated (``view-properties`` to read,
``manage-properties`` to write), soft-delete aware, and expose a ``restore``
action plus a ``?include_deleted=true`` trash view via ``TenantModelViewSet``.
"""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsActiveOrgMember
from core.viewsets import TenantModelViewSet

from .models import Appliance, Property, PropertyAssignment, Tenancy, Unit
from .resolution import active_assignments, resolve_property
from .serializers import (
    ApplianceSerializer,
    PropertyAssignmentSerializer,
    PropertySerializer,
    ResolvePropertySerializer,
    TenancySerializer,
    UnitSerializer,
)

class PropertyViewSet(TenantModelViewSet):
    queryset = Property.all_objects.all()
    serializer_class = PropertySerializer
    required_read_permission = "view-properties"
    required_permission = "manage-properties"
    filterset_fields = ("status", "property_type")
    search_fields = ("property_number", "name", "address_line1", "city", "state")
    ordering_fields = ("property_number", "name", "created_at", "status")


class UnitViewSet(TenantModelViewSet):
    queryset = Unit.all_objects.all()
    serializer_class = UnitSerializer
    required_read_permission = "view-properties"
    required_permission = "manage-properties"
    filterset_fields = ("property", "status")
    search_fields = ("unit_number", "floor", "property__property_number")
    ordering_fields = ("unit_number", "created_at", "status", "market_rent_cents")


class ApplianceViewSet(TenantModelViewSet):
    queryset = Appliance.all_objects.all()
    serializer_class = ApplianceSerializer
    required_read_permission = "view-properties"
    required_permission = "manage-properties"
    filterset_fields = ("property", "unit", "category")
    search_fields = ("name", "make", "model_number", "serial_number", "category")
    ordering_fields = ("name", "created_at", "installed_on", "warranty_expires_on")


class TenancyViewSet(TenantModelViewSet):
    queryset = Tenancy.all_objects.all()
    serializer_class = TenancySerializer
    required_read_permission = "view-properties"
    required_permission = "manage-properties"
    filterset_fields = ("unit", "status")
    search_fields = ("tenant_name", "tenant_email", "tenant_phone")
    ordering_fields = ("lease_start", "lease_end", "created_at", "tenant_name")


def _serialize_property(prop):
    if prop is None:
        return None
    return {
        "id": prop.pk,
        "property_number": prop.property_number,
        "name": prop.name,
    }


def _serialize_unit(unit):
    if unit is None:
        return None
    return {
        "id": unit.pk,
        "unit_number": unit.unit_number,
        "property": unit.property_id,
    }


def _resolution_payload(result):
    return {
        "mode": result.mode,
        "scoped": result.scoped,
        "resolved": result.resolved,
        "property": _serialize_property(result.property),
        "unit": _serialize_unit(result.unit),
        "candidates": [_serialize_property(p) for p in result.candidates],
        "error": result.error,
    }


class PropertyAssignmentViewSet(TenantModelViewSet):
    """
    CRUD for user ↔ property-number assignments (Step 7).

    Managers (``manage-properties``) assign staff/vendors to property numbers;
    all org members may read assignments. Two convenience read actions:

    * ``GET /api/property-assignments/mine/``, the caller's own assignments.
    * ``GET /api/property-assignments/resolve/``, run the auto-match engine.
    """

    queryset = PropertyAssignment.all_objects.select_related(
        "user", "property", "role"
    ).all()
    serializer_class = PropertyAssignmentSerializer
    required_read_permission = "view-properties"
    required_permission = "manage-properties"
    filterset_fields = ("user", "property", "role", "is_active", "is_primary")
    search_fields = (
        "user__email",
        "property__property_number",
        "property__name",
        "role__slug",
    )
    ordering_fields = ("created_at", "is_primary", "property__property_number")

    @action(detail=False, methods=["get"], url_path="mine")
    def mine(self, request, *args, **kwargs):
        qs = active_assignments(request.user)
        page = self.paginate_queryset(qs)
        serializer = self.get_serializer(page or qs, many=True)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    @action(detail=False, methods=["get", "post"], url_path="resolve")
    def resolve(self, request, *args, **kwargs):
        """Auto-resolve the property/unit for the acting user."""
        data = request.data if request.method == "POST" else request.query_params
        serializer = ResolvePropertySerializer(data=data)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data
        result = resolve_property(
            request.user,
            property_id=params.get("property"),
            property_number=params.get("property_number") or None,
            unit_id=params.get("unit"),
            unit_number=params.get("unit_number") or None,
            role_slug=params.get("role") or None,
        )
        http_status = (
            status.HTTP_200_OK
            if result.error is None
            else status.HTTP_404_NOT_FOUND
            if result.error == "property_not_found"
            else status.HTTP_403_FORBIDDEN
            if result.error == "property_out_of_scope"
            else status.HTTP_200_OK
        )
        return Response(_resolution_payload(result), status=http_status)


class ResolvePropertyView(APIView):
    """
    Standalone auto-match endpoint (`/api/resolve-property/`).

    Mirrors the viewset ``resolve`` action so work-order, media, time, and
    mileage screens can hit a stable URL without the assignments collection.
    """

    permission_classes = [IsAuthenticated, IsActiveOrgMember]

    def get(self, request, *args, **kwargs):
        return self._resolve(request, request.query_params)

    def post(self, request, *args, **kwargs):
        return self._resolve(request, request.data)

    def _resolve(self, request, data):
        serializer = ResolvePropertySerializer(data=data)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data
        result = resolve_property(
            request.user,
            property_id=params.get("property"),
            property_number=params.get("property_number") or None,
            unit_id=params.get("unit"),
            unit_number=params.get("unit_number") or None,
            role_slug=params.get("role") or None,
        )
        http_status = status.HTTP_200_OK
        if result.error == "property_not_found":
            http_status = status.HTTP_404_NOT_FOUND
        elif result.error == "property_out_of_scope":
            http_status = status.HTTP_403_FORBIDDEN
        return Response(_resolution_payload(result), status=http_status)
