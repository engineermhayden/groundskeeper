"""Admin registration for billing plans."""
from __future__ import annotations

from django.contrib import admin

from .models import (
    PaymentWaitlistEntry,
    Plan,
    StripeWebhookEvent,
    Subscription,
)


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = (
        "name", "slug", "monthly_price_cents", "ai_daily_quota",
        "is_public", "is_active", "is_system", "sort_order",
    )
    list_filter = ("is_active", "is_public", "is_system")
    search_fields = ("name", "slug", "description")
    ordering = ("sort_order", "monthly_price_cents")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        "organization", "plan", "status", "billing_interval",
        "byok_discount_active", "cancel_at_period_end", "current_period_end",
    )
    list_filter = ("status", "billing_interval", "byok_discount_active")
    search_fields = (
        "organization__name", "stripe_customer_id", "stripe_subscription_id",
    )
    autocomplete_fields = ("organization", "plan")
    readonly_fields = ("created_at", "updated_at")


@admin.register(PaymentWaitlistEntry)
class PaymentWaitlistEntryAdmin(admin.ModelAdmin):
    list_display = (
        "email", "requested_plan_slug", "billing_interval",
        "organization", "contacted", "created_at",
    )
    list_filter = ("contacted", "billing_interval")
    search_fields = ("email", "requested_plan_slug", "organization__name")
    list_editable = ("contacted",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(StripeWebhookEvent)
class StripeWebhookEventAdmin(admin.ModelAdmin):
    list_display = ("event_type", "stripe_event_id", "processed", "created_at")
    list_filter = ("processed", "event_type")
    search_fields = ("stripe_event_id", "event_type")
    readonly_fields = ("created_at", "updated_at", "payload")

