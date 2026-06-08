"""Admin registrations for dynamic reference data."""
from __future__ import annotations

from django.contrib import admin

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


class ReferenceAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "is_system", "sort_order")
    list_filter = ("is_active", "is_system")
    search_fields = ("name", "slug", "description")
    ordering = ("sort_order", "name")


@admin.register(Role)
class RoleAdmin(ReferenceAdmin):
    filter_horizontal = ("permissions",)


@admin.register(Permission)
class PermissionAdmin(ReferenceAdmin):
    list_display = ("name", "slug", "category", "is_active", "is_system", "sort_order")
    list_filter = ("is_active", "is_system", "category")


admin.site.register(WorkOrderStatus, ReferenceAdmin)
admin.site.register(WorkOrderPriority, ReferenceAdmin)
admin.site.register(WorkOrderCategory, ReferenceAdmin)
admin.site.register(ExpenseCategory, ReferenceAdmin)
admin.site.register(InvoiceStatus, ReferenceAdmin)
admin.site.register(MediaKind, ReferenceAdmin)
admin.site.register(MediaTag, ReferenceAdmin)
admin.site.register(ApprovalStatus, ReferenceAdmin)
admin.site.register(MileageRate, ReferenceAdmin)
