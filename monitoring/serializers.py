"""DRF serializers for the admin monitoring dashboard (Step 15)."""
from __future__ import annotations

from rest_framework import serializers

from .models import Feedback, SubscriptionEvent, SystemHealthSnapshot, UsageAlert


class SubscriptionEventSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    is_churn = serializers.BooleanField(read_only=True)

    class Meta:
        model = SubscriptionEvent
        fields = [
            "id",
            "organization",
            "organization_name",
            "old_status",
            "new_status",
            "old_plan",
            "new_plan",
            "source",
            "stripe_subscription_id",
            "note",
            "is_churn",
            "created_at",
        ]
        read_only_fields = fields


class UsageAlertSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    alert_type_display = serializers.CharField(
        source="get_alert_type_display", read_only=True
    )

    class Meta:
        model = UsageAlert
        fields = [
            "id",
            "organization",
            "organization_name",
            "alert_date",
            "alert_type",
            "alert_type_display",
            "plan_tier",
            "used",
            "limit",
            "percent",
            "message",
            "acknowledged",
            "acknowledged_at",
            "created_at",
        ]
        read_only_fields = fields


class SystemHealthSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemHealthSnapshot
        fields = ["id", "overall_status", "components", "created_at"]
        read_only_fields = fields


class FeedbackSerializer(serializers.ModelSerializer):
    """Read serializer used in the admin pipeline + public approved list."""

    organization_name = serializers.CharField(
        source="organization.name", read_only=True
    )
    user_email = serializers.CharField(source="user.email", read_only=True, default="")
    author = serializers.SerializerMethodField()

    class Meta:
        model = Feedback
        fields = [
            "id",
            "organization",
            "organization_name",
            "user",
            "user_email",
            "author",
            "rating",
            "title",
            "body",
            "display_name",
            "status",
            "admin_notes",
            "reviewed_at",
            "is_featured",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "organization",
            "organization_name",
            "user",
            "user_email",
            "author",
            "status",
            "admin_notes",
            "reviewed_at",
            "is_featured",
            "created_at",
        ]

    def get_author(self, obj) -> str:
        if obj.display_name:
            return obj.display_name
        if obj.user_id:
            full = (obj.user.get_full_name() or "").strip()
            return full or obj.user.email
        return "Anonymous"

    def validate_rating(self, value: int) -> int:
        if not 1 <= int(value) <= 5:
            raise serializers.ValidationError("Rating must be between 1 and 5.")
        return value


class FeedbackReviewSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Feedback.Status.choices)
    admin_notes = serializers.CharField(required=False, allow_blank=True, default="")
    is_featured = serializers.BooleanField(required=False)


class UserAdminSerializer(serializers.Serializer):
    """Lightweight user record for the dashboard's user-management table."""

    id = serializers.IntegerField(read_only=True)
    email = serializers.EmailField(read_only=True)
    full_name = serializers.SerializerMethodField()
    organization_id = serializers.IntegerField(read_only=True)
    organization_name = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    is_active = serializers.BooleanField()
    is_staff = serializers.BooleanField()
    email_confirmed = serializers.BooleanField(read_only=True)
    last_login = serializers.DateTimeField(read_only=True)
    date_joined = serializers.DateTimeField(read_only=True)

    def get_full_name(self, obj) -> str:
        return (obj.get_full_name() or "").strip()

    def get_organization_name(self, obj) -> str:
        return obj.organization.name if obj.organization_id else ""

    def get_role(self, obj) -> str:
        return obj.role.name if obj.role_id else ""
