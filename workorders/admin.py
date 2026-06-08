"""Django admin registrations for the work-order domain."""
from __future__ import annotations

from django.contrib import admin

from .models import (
    LaborLine,
    MaterialLine,
    RecurringMaintenanceSchedule,
    WorkOrder,
    WorkOrderComment,
    WorkOrderMedia,
)


class LaborLineInline(admin.TabularInline):
    model = LaborLine
    extra = 0


class MaterialLineInline(admin.TabularInline):
    model = MaterialLine
    extra = 0


class WorkOrderMediaInline(admin.TabularInline):
    model = WorkOrderMedia
    extra = 0


class WorkOrderCommentInline(admin.TabularInline):
    model = WorkOrderComment
    extra = 0


@admin.register(WorkOrder)
class WorkOrderAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "title",
        "organization",
        "property",
        "status",
        "priority",
        "assignee",
        "created_at",
    )
    list_filter = ("status", "priority", "category", "source", "organization")
    search_fields = ("number", "title", "property__property_number")
    autocomplete_fields = ()
    inlines = [
        LaborLineInline,
        MaterialLineInline,
        WorkOrderMediaInline,
        WorkOrderCommentInline,
    ]


@admin.register(RecurringMaintenanceSchedule)
class RecurringMaintenanceScheduleAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "organization",
        "property",
        "frequency",
        "interval",
        "next_run_at",
        "is_active",
        "generated_count",
    )
    list_filter = ("frequency", "is_active", "organization")
    search_fields = ("name", "property__property_number")


@admin.register(WorkOrderComment)
class WorkOrderCommentAdmin(admin.ModelAdmin):
    list_display = ("work_order", "author", "is_system", "created_at")
    list_filter = ("is_system",)
    search_fields = ("body",)


admin.site.register(LaborLine)
admin.site.register(MaterialLine)
admin.site.register(WorkOrderMedia)
