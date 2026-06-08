"""DRF viewsets for dynamic reference data (admin write, all-roles read)."""
from __future__ import annotations

from core.viewsets import ReferenceDataViewSet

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
from .serializers import (
    ApprovalStatusSerializer,
    ExpenseCategorySerializer,
    InvoiceStatusSerializer,
    MediaKindSerializer,
    MediaTagSerializer,
    MileageRateSerializer,
    PermissionSerializer,
    RoleSerializer,
    WorkOrderCategorySerializer,
    WorkOrderPrioritySerializer,
    WorkOrderStatusSerializer,
)

_COMMON_SEARCH = ("slug", "name", "description")
_COMMON_FILTERS = ("is_active", "is_system")
_COMMON_ORDERING = ("sort_order", "name", "created_at")


class RoleViewSet(ReferenceDataViewSet):
    queryset = Role.objects.all()
    serializer_class = RoleSerializer
    filterset_fields = _COMMON_FILTERS
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class PermissionViewSet(ReferenceDataViewSet):
    queryset = Permission.objects.all()
    serializer_class = PermissionSerializer
    filterset_fields = _COMMON_FILTERS + ("category",)
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class WorkOrderStatusViewSet(ReferenceDataViewSet):
    queryset = WorkOrderStatus.objects.all()
    serializer_class = WorkOrderStatusSerializer
    filterset_fields = _COMMON_FILTERS + ("is_default", "is_terminal")
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class WorkOrderPriorityViewSet(ReferenceDataViewSet):
    queryset = WorkOrderPriority.objects.all()
    serializer_class = WorkOrderPrioritySerializer
    filterset_fields = _COMMON_FILTERS + ("is_default",)
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING + ("level",)


class WorkOrderCategoryViewSet(ReferenceDataViewSet):
    queryset = WorkOrderCategory.objects.all()
    serializer_class = WorkOrderCategorySerializer
    filterset_fields = _COMMON_FILTERS
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class ExpenseCategoryViewSet(ReferenceDataViewSet):
    queryset = ExpenseCategory.objects.all()
    serializer_class = ExpenseCategorySerializer
    filterset_fields = _COMMON_FILTERS
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class InvoiceStatusViewSet(ReferenceDataViewSet):
    queryset = InvoiceStatus.objects.all()
    serializer_class = InvoiceStatusSerializer
    filterset_fields = _COMMON_FILTERS + ("is_default", "is_paid")
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class MediaKindViewSet(ReferenceDataViewSet):
    queryset = MediaKind.objects.all()
    serializer_class = MediaKindSerializer
    filterset_fields = _COMMON_FILTERS
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class MediaTagViewSet(ReferenceDataViewSet):
    queryset = MediaTag.objects.all()
    serializer_class = MediaTagSerializer
    filterset_fields = _COMMON_FILTERS
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class ApprovalStatusViewSet(ReferenceDataViewSet):
    queryset = ApprovalStatus.objects.all()
    serializer_class = ApprovalStatusSerializer
    filterset_fields = _COMMON_FILTERS + ("is_default", "is_approved", "is_terminal")
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING


class MileageRateViewSet(ReferenceDataViewSet):
    queryset = MileageRate.objects.all()
    serializer_class = MileageRateSerializer
    filterset_fields = _COMMON_FILTERS + ("is_default",)
    search_fields = _COMMON_SEARCH
    ordering_fields = _COMMON_ORDERING + ("rate_cents_per_mile", "effective_on")
