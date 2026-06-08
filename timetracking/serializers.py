"""DRF serializers for the time / mileage / reimbursement domain (Step 11)."""
from __future__ import annotations

from django.contrib.gis.geos import LineString, Point
from rest_framework import serializers

from accounting.models import Expense
from properties.models import Property
from properties.resolution import PropertyAutoMatchMixin
from reference.models import MileageRate

from .models import (
    MileageLog,
    ReimbursementLineItem,
    ReimbursementRequest,
    TimeEntry,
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


def _validate_same_org(value, context, label="record"):
    org = _current_org(context)
    if value is not None and org is not None and value.organization_id != org.id:
        raise serializers.ValidationError(f"Unknown {label}.")
    return value


def _point(value):
    """Build a PostGIS point from a {latitude, longitude} mapping."""
    if not value:
        return None
    lat = value.get("latitude")
    lng = value.get("longitude")
    if lat is None or lng is None:
        return None
    return Point(float(lng), float(lat))


def _point_repr(point):
    if point is None:
        return None
    return {"latitude": point.y, "longitude": point.x}


# --------------------------------------------------------------------------- #
# TimeEntry
# --------------------------------------------------------------------------- #
class TimeEntrySerializer(PropertyAutoMatchMixin, serializers.ModelSerializer):
    property_field = "property"
    unit_field = "unit"

    is_deleted = serializers.BooleanField(read_only=True)
    property = serializers.PrimaryKeyRelatedField(
        queryset=Property.all_objects.all(), required=False, allow_null=True
    )
    property_number = serializers.CharField(write_only=True, required=False)
    property_label = serializers.SerializerMethodField()
    unit_number = serializers.SerializerMethodField()
    user_label = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    duration_minutes = serializers.IntegerField(read_only=True)
    amount_cents = serializers.IntegerField(read_only=True)
    is_open = serializers.BooleanField(read_only=True)
    approved_by_name = serializers.SerializerMethodField()

    clock_in_location = serializers.DictField(
        required=False, allow_null=True, write_only=True
    )
    clock_out_location = serializers.DictField(
        required=False, allow_null=True, write_only=True
    )

    class Meta:
        model = TimeEntry
        fields = (
            "id",
            "user",
            "user_label",
            "property",
            "property_number",
            "property_label",
            "unit",
            "unit_number",
            "work_order",
            "clock_in_at",
            "clock_out_at",
            "clock_in_location",
            "clock_out_location",
            "break_minutes",
            "hourly_rate_cents",
            "duration_minutes",
            "amount_cents",
            "is_open",
            "status",
            "status_display",
            "notes",
            "submitted_at",
            "approved_by",
            "approved_by_name",
            "approved_at",
            "rejection_reason",
            *_AUDIT[1:],
        )
        read_only_fields = (
            *_AUDIT,
            "user",
            "status",
            "submitted_at",
            "approved_by",
            "approved_at",
            "rejection_reason",
        )

    def get_property_label(self, obj):
        return obj.property.property_number if obj.property_id else None

    def get_unit_number(self, obj):
        return obj.unit.unit_number if obj.unit_id else None

    def get_user_label(self, obj):
        return _user_label(obj.user)

    def get_approved_by_name(self, obj):
        return _user_label(obj.approved_by)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["clock_in_location"] = _point_repr(instance.clock_in_location)
        data["clock_out_location"] = _point_repr(instance.clock_out_location)
        return data

    def validate_unit(self, value):
        return _validate_same_org(value, self.context, "unit")

    def validate_work_order(self, value):
        return _validate_same_org(value, self.context, "work order")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        ci = attrs.get("clock_in_at", getattr(self.instance, "clock_in_at", None))
        co = attrs.get("clock_out_at", getattr(self.instance, "clock_out_at", None))
        if ci and co and co < ci:
            raise serializers.ValidationError(
                {"clock_out_at": "Clock-out must be after clock-in."}
            )
        if "clock_in_location" in attrs:
            attrs["clock_in_location"] = _point(attrs["clock_in_location"])
        if "clock_out_location" in attrs:
            attrs["clock_out_location"] = _point(attrs["clock_out_location"])
        return attrs


# --------------------------------------------------------------------------- #
# MileageLog
# --------------------------------------------------------------------------- #
class MileageLogSerializer(PropertyAutoMatchMixin, serializers.ModelSerializer):
    property_field = "property"
    unit_field = "unit"

    is_deleted = serializers.BooleanField(read_only=True)
    property = serializers.PrimaryKeyRelatedField(
        queryset=Property.all_objects.all(), required=False, allow_null=True
    )
    property_number = serializers.CharField(write_only=True, required=False)
    property_label = serializers.SerializerMethodField()
    unit_number = serializers.SerializerMethodField()
    user_label = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    amount_cents = serializers.IntegerField(read_only=True)
    rate_detail = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()

    start_location = serializers.DictField(
        required=False, allow_null=True, write_only=True
    )
    end_location = serializers.DictField(
        required=False, allow_null=True, write_only=True
    )
    # Route as a list of [longitude, latitude] coordinate pairs.
    route = serializers.ListField(
        child=serializers.ListField(
            child=serializers.FloatField(), min_length=2, max_length=2
        ),
        required=False,
        allow_null=True,
        write_only=True,
    )

    class Meta:
        model = MileageLog
        fields = (
            "id",
            "user",
            "user_label",
            "property",
            "property_number",
            "property_label",
            "unit",
            "unit_number",
            "work_order",
            "trip_date",
            "purpose",
            "start_location",
            "end_location",
            "route",
            "start_address",
            "end_address",
            "distance_miles",
            "rate",
            "rate_detail",
            "rate_cents_per_mile",
            "amount_cents",
            "status",
            "status_display",
            "notes",
            "reimbursement_request",
            "submitted_at",
            "approved_by",
            "approved_by_name",
            "approved_at",
            "rejection_reason",
            *_AUDIT[1:],
        )
        read_only_fields = (
            *_AUDIT,
            "user",
            "status",
            "rate_cents_per_mile",
            "submitted_at",
            "approved_by",
            "approved_at",
            "rejection_reason",
            "reimbursement_request",
        )

    def get_property_label(self, obj):
        return obj.property.property_number if obj.property_id else None

    def get_unit_number(self, obj):
        return obj.unit.unit_number if obj.unit_id else None

    def get_user_label(self, obj):
        return _user_label(obj.user)

    def get_approved_by_name(self, obj):
        return _user_label(obj.approved_by)

    def get_rate_detail(self, obj):
        if not obj.rate_id:
            return None
        return {
            "id": obj.rate_id,
            "slug": obj.rate.slug,
            "name": obj.rate.name,
            "rate_cents_per_mile": str(obj.rate.rate_cents_per_mile),
        }

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["start_location"] = _point_repr(instance.start_location)
        data["end_location"] = _point_repr(instance.end_location)
        data["route"] = (
            [list(c) for c in instance.route.coords] if instance.route else None
        )
        return data

    def validate_unit(self, value):
        return _validate_same_org(value, self.context, "unit")

    def validate_work_order(self, value):
        return _validate_same_org(value, self.context, "work order")

    def validate_distance_miles(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("Distance cannot be negative.")
        return value

    def _resolve_rate(self):
        """Default to the active reference rate when none is supplied."""
        return (
            MileageRate.objects.filter(is_default=True, is_active=True).first()
            or MileageRate.objects.filter(is_active=True)
            .order_by("sort_order")
            .first()
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if "start_location" in attrs:
            attrs["start_location"] = _point(attrs["start_location"])
        if "end_location" in attrs:
            attrs["end_location"] = _point(attrs["end_location"])
        if "route" in attrs:
            coords = attrs.get("route")
            if coords and len(coords) >= 2:
                attrs["route"] = LineString([tuple(c) for c in coords], srid=4326)
            else:
                attrs["route"] = None

        # Snapshot the rate-per-mile from the editable reference table.
        rate = attrs.get("rate")
        if rate is None and self.instance is None:
            rate = self._resolve_rate()
            attrs["rate"] = rate
        if rate is not None:
            attrs["rate_cents_per_mile"] = rate.rate_cents_per_mile
        elif self.instance is not None and self.instance.rate_id:
            attrs["rate_cents_per_mile"] = self.instance.rate.rate_cents_per_mile
        return attrs


# --------------------------------------------------------------------------- #
# Reimbursement request + line items
# --------------------------------------------------------------------------- #
class ReimbursementLineItemSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    category_name = serializers.SerializerMethodField()

    class Meta:
        model = ReimbursementLineItem
        fields = (
            "id",
            "request",
            "description",
            "category",
            "category_name",
            "amount_cents",
            "incurred_on",
            "receipt",
            "sort_order",
            *_AUDIT[1:],
        )
        read_only_fields = (*_AUDIT, "request")

    def get_category_name(self, obj):
        return obj.category.name if obj.category_id else None


class _NestedLineItemSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = ReimbursementLineItem
        fields = (
            "id",
            "description",
            "category",
            "amount_cents",
            "incurred_on",
            "receipt",
            "sort_order",
        )


class ReimbursementRequestSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    user_label = serializers.SerializerMethodField()
    approver_name = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    expenses_total_cents = serializers.IntegerField(read_only=True)
    mileage_total_cents = serializers.IntegerField(read_only=True)
    out_of_pocket_total_cents = serializers.IntegerField(read_only=True)
    total_cents = serializers.IntegerField(read_only=True)
    line_items = _NestedLineItemSerializer(many=True, required=False)
    expense_ids = serializers.PrimaryKeyRelatedField(
        source="expenses",
        queryset=Expense.all_objects.all(),
        many=True,
        required=False,
    )
    expenses_detail = serializers.SerializerMethodField()
    mileage_logs_detail = serializers.SerializerMethodField()

    class Meta:
        model = ReimbursementRequest
        fields = (
            "id",
            "number",
            "user",
            "user_label",
            "title",
            "description",
            "status",
            "status_display",
            "expense_ids",
            "expenses_detail",
            "mileage_logs_detail",
            "line_items",
            "expenses_total_cents",
            "mileage_total_cents",
            "out_of_pocket_total_cents",
            "total_cents",
            "submitted_at",
            "approver",
            "approver_name",
            "approved_at",
            "rejection_reason",
            "payout_reference",
            "payout_method",
            "paid_at",
            "notes",
            *_AUDIT[1:],
        )
        read_only_fields = (
            *_AUDIT,
            "number",
            "user",
            "status",
            "submitted_at",
            "approver",
            "approved_at",
            "rejection_reason",
            "payout_reference",
            "payout_method",
            "paid_at",
        )

    def get_user_label(self, obj):
        return _user_label(obj.user)

    def get_approver_name(self, obj):
        return _user_label(obj.approver)

    def get_expenses_detail(self, obj):
        return [
            {
                "id": e.id,
                "number": e.number,
                "title": e.title,
                "total_cents": e.total_cents,
                "status": e.status,
            }
            for e in obj.expenses.all()
        ]

    def get_mileage_logs_detail(self, obj):
        logs = obj.mileage_logs(manager="all_objects").filter(deleted_at__isnull=True)
        return [
            {
                "id": m.id,
                "trip_date": m.trip_date,
                "distance_miles": str(m.distance_miles),
                "amount_cents": m.amount_cents,
                "status": m.status,
            }
            for m in logs
        ]

    def validate_expense_ids(self, value):
        org = _current_org(self.context)
        for exp in value:
            if org is not None and exp.organization_id != org.id:
                raise serializers.ValidationError("Unknown expense.")
        return value

    def _sync_line_items(self, request, items_data):
        org_id = request.organization_id
        keep_ids = []
        for idx, item in enumerate(items_data):
            item_id = item.get("id")
            payload = {
                "description": item.get("description", ""),
                "category": item.get("category"),
                "amount_cents": item.get("amount_cents", 0) or 0,
                "incurred_on": item.get("incurred_on"),
                "receipt": item.get("receipt"),
                "sort_order": item.get("sort_order", idx),
            }
            if item_id:
                line = ReimbursementLineItem.all_objects.filter(
                    pk=item_id, request=request
                ).first()
                if line:
                    for field, val in payload.items():
                        setattr(line, field, val)
                    line.deleted_at = None
                    line.save()
                    keep_ids.append(line.id)
                    continue
            line = ReimbursementLineItem.objects.create(
                organization_id=org_id, request=request, **payload
            )
            keep_ids.append(line.id)
        ReimbursementLineItem.objects.filter(request=request).exclude(
            pk__in=keep_ids
        ).delete()

    def create(self, validated_data):
        items_data = validated_data.pop("line_items", None)
        expenses = validated_data.pop("expenses", None)
        request = super().create(validated_data)
        if expenses is not None:
            request.expenses.set(expenses)
        if items_data is not None:
            self._sync_line_items(request, items_data)
        return request

    def update(self, instance, validated_data):
        items_data = validated_data.pop("line_items", None)
        expenses = validated_data.pop("expenses", None)
        request = super().update(instance, validated_data)
        if expenses is not None:
            request.expenses.set(expenses)
        if items_data is not None:
            self._sync_line_items(request, items_data)
        return request
