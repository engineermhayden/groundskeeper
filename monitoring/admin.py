"""Django admin registrations for monitoring models (Step 15)."""
from __future__ import annotations

from django.contrib import admin

from .models import Feedback, SubscriptionEvent, SystemHealthSnapshot, UsageAlert


@admin.register(SubscriptionEvent)
class SubscriptionEventAdmin(admin.ModelAdmin):
    list_display = ("organization", "old_status", "new_status", "source", "created_at")
    list_filter = ("source", "new_status")
    search_fields = ("organization__name", "stripe_subscription_id", "stripe_event_id")
    date_hierarchy = "created_at"


@admin.register(UsageAlert)
class UsageAlertAdmin(admin.ModelAdmin):
    list_display = ("organization", "alert_type", "alert_date", "percent", "acknowledged")
    list_filter = ("alert_type", "acknowledged", "plan_tier")
    search_fields = ("organization__name",)
    date_hierarchy = "alert_date"


@admin.register(SystemHealthSnapshot)
class SystemHealthSnapshotAdmin(admin.ModelAdmin):
    list_display = ("overall_status", "created_at")
    list_filter = ("overall_status",)
    date_hierarchy = "created_at"


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ("display_name", "organization", "rating", "status", "is_featured", "created_at")
    list_filter = ("status", "is_featured", "rating")
    search_fields = ("title", "body", "display_name", "organization__name")
    date_hierarchy = "created_at"
