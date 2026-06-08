"""Serializers for billing plans."""
from __future__ import annotations

from rest_framework import serializers

from .models import PaymentWaitlistEntry, Plan, Subscription


class PlanSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)

    class Meta:
        model = Plan
        fields = (
            "id", "slug", "name", "description",
            "monthly_price_cents", "annual_price_cents", "currency",
            "ai_daily_quota",
            "stripe_product_id", "stripe_monthly_price_id", "stripe_annual_price_id",
            "features", "is_public",
            "is_system", "is_active", "is_deleted", "sort_order",
            "created_at", "updated_at", "deleted_at",
        )
        read_only_fields = ("id", "is_system", "created_at", "updated_at", "deleted_at")


class SubscriptionSerializer(serializers.ModelSerializer):
    """Read-only view of a tenant's subscription state."""

    plan = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    plan_name = serializers.CharField(source="plan.name", read_only=True, default="")
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = Subscription
        fields = (
            "id", "plan", "plan_name", "status", "status_display",
            "billing_interval", "current_period_end", "cancel_at_period_end",
            "canceled_at", "byok_discount_active", "is_active",
            "stripe_customer_id", "stripe_subscription_id",
            "created_at", "updated_at",
        )
        read_only_fields = fields


class CheckoutSessionRequestSerializer(serializers.Serializer):
    plan = serializers.SlugField()
    interval = serializers.ChoiceField(
        choices=("month", "year"), required=False, default="month"
    )


class WaitlistEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentWaitlistEntry
        fields = (
            "id", "email", "requested_plan_slug", "billing_interval",
            "note", "contacted", "created_at",
        )
        read_only_fields = ("id", "contacted", "created_at")


class ByokDiscountToggleSerializer(serializers.Serializer):
    active = serializers.BooleanField()

