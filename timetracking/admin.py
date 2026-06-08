"""Django admin registrations for the time/mileage/reimbursement domain (Step 11)."""
from __future__ import annotations

from django.contrib import admin

from .models import (
    MileageLog,
    ReimbursementLineItem,
    ReimbursementRequest,
    TimeEntry,
)


@admin.register(TimeEntry)
class TimeEntryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "property",
        "clock_in_at",
        "clock_out_at",
        "status",
        "organization",
    )
    list_filter = ("status", "organization")
    search_fields = ("user__email", "notes", "property__property_number")
    raw_id_fields = ("user", "property", "unit", "work_order", "approved_by")


@admin.register(MileageLog)
class MileageLogAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "property",
        "trip_date",
        "distance_miles",
        "rate_cents_per_mile",
        "status",
        "organization",
    )
    list_filter = ("status", "organization")
    search_fields = ("user__email", "purpose", "property__property_number")
    raw_id_fields = ("user", "property", "unit", "work_order", "rate", "approved_by")


class ReimbursementLineItemInline(admin.TabularInline):
    model = ReimbursementLineItem
    extra = 0
    raw_id_fields = ("category", "receipt")


@admin.register(ReimbursementRequest)
class ReimbursementRequestAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "user",
        "title",
        "status",
        "payout_reference",
        "paid_at",
        "organization",
    )
    list_filter = ("status", "organization")
    search_fields = ("number", "title", "user__email", "payout_reference")
    raw_id_fields = ("user", "approver")
    filter_horizontal = ("expenses",)
    inlines = [ReimbursementLineItemInline]


admin.site.register(ReimbursementLineItem)
