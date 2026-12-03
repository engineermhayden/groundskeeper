"""DRF serializers for the work-order domain (Step 8)."""
from __future__ import annotations

from rest_framework import serializers

from properties.resolution import PropertyAutoMatchMixin

from .models import (
    LaborLine,
    MaterialLine,
    RecurringMaintenanceSchedule,
    WorkOrder,
    WorkOrderComment,
    WorkOrderMedia,
)

_AUDIT = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")


def _current_org(context):
    request = context.get("request")
    if request is None:
        return None
    return getattr(request, "organization", None) or getattr(
        getattr(request, "user", None), "organization", None
    )


def _user_label(user):
    if user is None:
        return None
    name = (user.get_full_name() or "").strip()
    return name or user.get_username()


class LaborLineSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    line_total_cents = serializers.IntegerField(read_only=True)
    worker_name = serializers.SerializerMethodField()

    class Meta:
        model = LaborLine
        fields = (
            "id",
            "work_order",
            "worker",
            "worker_name",
            "description",
            "hours",
            "rate_cents",
            "line_total_cents",
            "performed_on",
            *_AUDIT[1:],
        )
        read_only_fields = _AUDIT

    def get_worker_name(self, obj):
        return _user_label(obj.worker)

    def validate_work_order(self, value):
        org = _current_org(self.context)
        if org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown work order.")
        return value


class MaterialLineSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    line_total_cents = serializers.IntegerField(read_only=True)

    class Meta:
        model = MaterialLine
        fields = (
            "id",
            "work_order",
            "description",
            "quantity",
            "unit_cost_cents",
            "line_total_cents",
            "supplier",
            *_AUDIT[1:],
        )
        read_only_fields = _AUDIT

    def validate_work_order(self, value):
        org = _current_org(self.context)
        if org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown work order.")
        return value


class WorkOrderCommentSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = WorkOrderComment
        fields = (
            "id",
            "work_order",
            "author",
            "author_name",
            "body",
            "is_system",
            *_AUDIT[1:],
        )
        read_only_fields = (*_AUDIT, "author", "is_system")

    def get_author_name(self, obj):
        return _user_label(obj.author)

    def validate_work_order(self, value):
        org = _current_org(self.context)
        if org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown work order.")
        return value

    def validate_body(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("A comment cannot be empty.")
        return value


class WorkOrderMediaSerializer(serializers.ModelSerializer):
    file = serializers.FileField(write_only=True, required=False)
    is_deleted = serializers.BooleanField(read_only=True)
    url = serializers.CharField(read_only=True)
    uploaded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = WorkOrderMedia
        fields = (
            "id",
            "work_order",
            "uploaded_by",
            "uploaded_by_name",
            "phase",
            "kind",
            "file",
            "external_url",
            "caption",
            "url",
            *_AUDIT[1:],
        )
        read_only_fields = (*_AUDIT, "uploaded_by")

    def get_uploaded_by_name(self, obj):
        return _user_label(obj.uploaded_by)

    def validate_work_order(self, value):
        org = _current_org(self.context)
        if org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown work order.")
        return value

    def validate(self, attrs):
        has_file = bool(attrs.get("file") or getattr(self.instance, "file", None))
        has_url = bool(
            attrs.get("external_url")
            or getattr(self.instance, "external_url", "")
        )
        if not has_file and not has_url:
            raise serializers.ValidationError(
                "Provide either a file upload or an external URL."
            )
        return attrs


class WorkOrderSerializer(PropertyAutoMatchMixin, serializers.ModelSerializer):
    """
    Full work-order serializer with Step-7 property auto-matching.

    The client may omit ``property`` (auto-matched from the user's assignments)
    or supply ``property_number`` for type-a-number instant resolve. Status /
    priority / category / approval all reference the dynamic ``reference``
    tables. Defaults are pulled from the reference tables when omitted.
    """

    property_field = "property"
    unit_field = "unit"
    property_number = serializers.CharField(write_only=True, required=False)

    is_deleted = serializers.BooleanField(read_only=True)
    property_label = serializers.SerializerMethodField()
    unit_label = serializers.SerializerMethodField()
    status_detail = serializers.SerializerMethodField()
    priority_detail = serializers.SerializerMethodField()
    category_detail = serializers.SerializerMethodField()
    approval_detail = serializers.SerializerMethodField()
    requested_by_name = serializers.SerializerMethodField()
    assignee_name = serializers.SerializerMethodField()
    vendor_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()
    labor_total_cents = serializers.IntegerField(read_only=True)
    material_total_cents = serializers.IntegerField(read_only=True)
    total_cost_cents = serializers.IntegerField(read_only=True)
    comment_count = serializers.SerializerMethodField()

    class Meta:
        model = WorkOrder
        fields = (
            "id",
            "number",
            "title",
            "description",
            "property",
            "property_number",
            "property_label",
            "unit",
            "unit_label",
            "status",
            "status_detail",
            "priority",
            "priority_detail",
            "category",
            "category_detail",
            "requested_by",
            "requested_by_name",
            "assignee",
            "assignee_name",
            "vendor",
            "vendor_name",
            "approval_status",
            "approval_detail",
            "approved_by",
            "approved_by_name",
            "approved_at",
            "source",
            "recurring_schedule",
            "scheduled_for",
            "due_at",
            "started_at",
            "completed_at",
            "estimated_cost_cents",
            "labor_total_cents",
            "material_total_cents",
            "total_cost_cents",
            "comment_count",
            "notes",
            *_AUDIT[1:],
        )
        read_only_fields = (
            *_AUDIT,
            "number",
            "approved_by",
            "approved_at",
        )
        extra_kwargs = {
            "status": {"required": False},
            "priority": {"required": False},
            "property": {"required": False},
        }

    # -- representation helpers --------------------------------------------
    @staticmethod
    def _ref(obj):
        if obj is None:
            return None
        return {
            "id": obj.id,
            "slug": obj.slug,
            "name": obj.name,
            "color": getattr(obj, "color", "") or None,
        }

    def get_property_label(self, obj):
        if obj.property_id is None:
            return None
        return f"#{obj.property.property_number}, {obj.property.name}"

    def get_unit_label(self, obj):
        return obj.unit.unit_number if obj.unit_id else None

    def get_status_detail(self, obj):
        return self._ref(obj.status)

    def get_priority_detail(self, obj):
        return self._ref(obj.priority)

    def get_category_detail(self, obj):
        return self._ref(obj.category)

    def get_approval_detail(self, obj):
        ref = self._ref(obj.approval_status)
        if ref is not None and obj.approval_status is not None:
            ref["is_approved"] = obj.approval_status.is_approved
            ref["is_terminal"] = obj.approval_status.is_terminal
        return ref

    def get_requested_by_name(self, obj):
        return _user_label(obj.requested_by)

    def get_assignee_name(self, obj):
        return _user_label(obj.assignee)

    def get_vendor_name(self, obj):
        return _user_label(obj.vendor)

    def get_approved_by_name(self, obj):
        return _user_label(obj.approved_by)

    def get_comment_count(self, obj):
        return obj.comments(manager="all_objects").filter(
            deleted_at__isnull=True
        ).count()

    # -- validation / defaults ---------------------------------------------
    def _default_status(self):
        from reference.models import WorkOrderStatus

        return (
            WorkOrderStatus.objects.filter(is_default=True, is_active=True).first()
            or WorkOrderStatus.objects.filter(is_active=True).first()
        )

    def _default_priority(self):
        from reference.models import WorkOrderPriority

        return (
            WorkOrderPriority.objects.filter(is_default=True, is_active=True).first()
            or WorkOrderPriority.objects.filter(is_active=True).first()
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance is None:
            if not attrs.get("status"):
                status = self._default_status()
                if status is None:
                    raise serializers.ValidationError(
                        {"status": "No work-order statuses are configured."}
                    )
                attrs["status"] = status
            if not attrs.get("priority"):
                priority = self._default_priority()
                if priority is None:
                    raise serializers.ValidationError(
                        {"priority": "No work-order priorities are configured."}
                    )
                attrs["priority"] = priority
        # Unit must belong to the resolved property.
        prop = attrs.get("property") or getattr(self.instance, "property", None)
        unit = attrs.get("unit") if "unit" in attrs else getattr(
            self.instance, "unit", None
        )
        if unit is not None and prop is not None and unit.property_id != prop.id:
            raise serializers.ValidationError(
                {"unit": "Unit does not belong to the selected property."}
            )
        return attrs


class RecurringMaintenanceScheduleSerializer(
    PropertyAutoMatchMixin, serializers.ModelSerializer
):
    """Locally scheduled recurring schedule that auto-generates work orders."""

    property_field = "property"
    unit_field = "unit"
    property_number = serializers.CharField(write_only=True, required=False)

    is_deleted = serializers.BooleanField(read_only=True)
    property_label = serializers.SerializerMethodField()
    category_detail = serializers.SerializerMethodField()
    priority_detail = serializers.SerializerMethodField()

    class Meta:
        model = RecurringMaintenanceSchedule
        fields = (
            "id",
            "name",
            "description",
            "property",
            "property_number",
            "property_label",
            "unit",
            "category",
            "category_detail",
            "priority",
            "priority_detail",
            "default_assignee",
            "default_vendor",
            "frequency",
            "interval",
            "lead_time_days",
            "is_active",
            "start_on",
            "next_run_at",
            "last_run_at",
            "generated_count",
            *_AUDIT[1:],
        )
        read_only_fields = (*_AUDIT, "last_run_at", "generated_count")
        extra_kwargs = {
            "property": {"required": False},
            "next_run_at": {"required": False},
        }

    @staticmethod
    def _ref(obj):
        if obj is None:
            return None
        return {"id": obj.id, "slug": obj.slug, "name": obj.name}

    def get_property_label(self, obj):
        if obj.property_id is None:
            return None
        return f"#{obj.property.property_number}, {obj.property.name}"

    def get_category_detail(self, obj):
        return self._ref(obj.category)

    def get_priority_detail(self, obj):
        return self._ref(obj.priority)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # Default the first run to the start date when omitted.
        if self.instance is None and not attrs.get("next_run_at"):
            from datetime import datetime, time

            from django.utils import timezone

            start = attrs.get("start_on")
            if start is not None:
                naive = datetime.combine(start, time.min)
                attrs["next_run_at"] = timezone.make_aware(
                    naive, timezone.get_current_timezone()
                )
            else:
                attrs["next_run_at"] = timezone.now()
        return attrs
