"""Serializers for dynamic reference-data models."""
from __future__ import annotations

from rest_framework import serializers

from .models import (
    ApprovalStatus,
    ExpenseCategory,
    InvoiceStatus,
    MediaKind,
    MediaTag,
    MileageRate,
    Permission,
    Role,
    WorkOrderCategory,
    WorkOrderPriority,
    WorkOrderStatus,
)

_COMMON_READ_ONLY = ("id", "is_system", "created_at", "updated_at", "deleted_at")


class _ReferenceSerializer(serializers.ModelSerializer):
    """Base serializer exposing common reference fields + read-only metadata."""

    is_deleted = serializers.BooleanField(read_only=True)

    class Meta:
        read_only_fields = _COMMON_READ_ONLY


class RoleSerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = Role
        fields = (
            "id", "slug", "name", "description", "permissions",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class PermissionSerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = Permission
        fields = (
            "id", "slug", "name", "description", "category",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class WorkOrderStatusSerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = WorkOrderStatus
        fields = (
            "id", "slug", "name", "description", "color",
            "is_default", "is_terminal",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class WorkOrderPrioritySerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = WorkOrderPriority
        fields = (
            "id", "slug", "name", "description", "color", "level",
            "is_default",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class WorkOrderCategorySerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = WorkOrderCategory
        fields = (
            "id", "slug", "name", "description", "color",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class ExpenseCategorySerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = ExpenseCategory
        fields = (
            "id", "slug", "name", "description",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class InvoiceStatusSerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = InvoiceStatus
        fields = (
            "id", "slug", "name", "description", "color",
            "is_default", "is_paid",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class MediaKindSerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = MediaKind
        fields = (
            "id", "slug", "name", "description",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class MediaTagSerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = MediaTag
        fields = (
            "id", "slug", "name", "description", "color",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class ApprovalStatusSerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = ApprovalStatus
        fields = (
            "id", "slug", "name", "description", "color",
            "is_default", "is_approved", "is_terminal",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )


class MileageRateSerializer(_ReferenceSerializer):
    class Meta(_ReferenceSerializer.Meta):
        model = MileageRate
        fields = (
            "id", "slug", "name", "description",
            "rate_cents_per_mile", "is_default", "effective_on",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )
