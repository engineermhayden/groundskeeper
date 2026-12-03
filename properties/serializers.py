"""DRF serializers for the property portfolio (Property/Unit/Appliance/Tenancy)."""
from __future__ import annotations

from core.coordinates import coordinate_pair
from rest_framework import serializers

from .models import Appliance, Property, Tenancy, Unit
from .models import PropertyAssignment

_AUDIT_FIELDS = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")


class PropertySerializer(serializers.ModelSerializer):
    """Property serializer with lat/lng convenience fields over the WGS84 point."""

    is_deleted = serializers.BooleanField(read_only=True)
    latitude = serializers.FloatField(
        required=False, allow_null=True, write_only=False
    )
    longitude = serializers.FloatField(
        required=False, allow_null=True, write_only=False
    )
    unit_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Property
        fields = (
            "id",
            "property_number",
            "name",
            "property_type",
            "status",
            "address_line1",
            "address_line2",
            "city",
            "state",
            "postal_code",
            "country",
            "latitude",
            "longitude",
            "year_built",
            "notes",
            "unit_count",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
        )
        read_only_fields = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["latitude"] = instance.latitude
        data["longitude"] = instance.longitude
        return data

    def validate_property_number(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("A property number is required.")
        org = self._current_org()
        qs = Property.all_objects.filter(
            organization=org, property_number=value, deleted_at__isnull=True
        )
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if org is not None and qs.exists():
            raise serializers.ValidationError(
                "A property with this number already exists."
            )
        return value

    def _current_org(self):
        request = self.context.get("request")
        if request is None:
            return None
        return getattr(request, "organization", None) or getattr(
            request.user, "organization", None
        )

    def _apply_location(self, validated_data):
        lat = validated_data.pop("latitude", serializers.empty)
        lng = validated_data.pop("longitude", serializers.empty)
        if lat is serializers.empty and lng is serializers.empty:
            return None  # untouched
        if lat in (None, "") or lng in (None, ""):
            return False  # explicitly cleared
        if serializers.empty in (lng, lat):
            raise serializers.ValidationError("Supply both latitude and longitude.")
        return coordinate_pair(lng, lat)

    def create(self, validated_data):
        point = self._apply_location(validated_data)
        instance = super().create(validated_data)
        if point not in (None,):  # set or cleared
            instance.location = point or None
            instance.save(update_fields=["location"])
        return instance

    def update(self, instance, validated_data):
        point = self._apply_location(validated_data)
        instance = super().update(instance, validated_data)
        if point is not None:  # touched (set or cleared)
            instance.location = point or None
            instance.save(update_fields=["location"])
        return instance


class UnitSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    property_number = serializers.CharField(
        source="property.property_number", read_only=True
    )

    class Meta:
        model = Unit
        fields = (
            "id",
            "property",
            "property_number",
            "unit_number",
            "floor",
            "status",
            "bedrooms",
            "bathrooms",
            "square_feet",
            "market_rent_cents",
            "notes",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
        )
        read_only_fields = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")

    def validate_property(self, value):
        org = _current_org(self.context)
        if org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown property.")
        return value


class ApplianceSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)

    class Meta:
        model = Appliance
        fields = (
            "id",
            "property",
            "unit",
            "name",
            "category",
            "make",
            "model_number",
            "serial_number",
            "installed_on",
            "warranty_expires_on",
            "notes",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
        )
        read_only_fields = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")

    def validate(self, attrs):
        org = _current_org(self.context)
        prop = attrs.get("property") or getattr(self.instance, "property", None)
        unit = attrs.get("unit") if "unit" in attrs else getattr(
            self.instance, "unit", None
        )
        if org is not None and prop is not None and prop.organization_id != org.id:
            raise serializers.ValidationError({"property": "Unknown property."})
        if unit is not None and prop is not None and unit.property_id != prop.id:
            raise serializers.ValidationError(
                {"unit": "Unit does not belong to the selected property."}
            )
        return attrs


class TenancySerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    property_number = serializers.CharField(
        source="unit.property.property_number", read_only=True
    )
    unit_number = serializers.CharField(source="unit.unit_number", read_only=True)

    class Meta:
        model = Tenancy
        fields = (
            "id",
            "unit",
            "property_number",
            "unit_number",
            "tenant_name",
            "tenant_email",
            "tenant_phone",
            "status",
            "lease_start",
            "lease_end",
            "monthly_rent_cents",
            "deposit_cents",
            "notes",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
        )
        read_only_fields = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")

    def validate_unit(self, value):
        org = _current_org(self.context)
        if org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown unit.")
        return value

    def validate(self, attrs):
        start = attrs.get("lease_start") or getattr(self.instance, "lease_start", None)
        end = attrs.get("lease_end") or getattr(self.instance, "lease_end", None)
        if start and end and end < start:
            raise serializers.ValidationError(
                {"lease_end": "Lease end cannot be before lease start."}
            )
        return attrs


def _current_org(context):
    request = context.get("request")
    if request is None:
        return None
    return getattr(request, "organization", None) or getattr(
        request.user, "organization", None
    )


class PropertyAssignmentSerializer(serializers.ModelSerializer):
    """User ↔ property-number assignment, scoped by role (Step 7)."""

    is_deleted = serializers.BooleanField(read_only=True)
    property_number = serializers.CharField(
        source="property.property_number", read_only=True
    )
    property_name = serializers.CharField(source="property.name", read_only=True)
    user_email = serializers.EmailField(source="user.email", read_only=True)
    user_name = serializers.SerializerMethodField()
    role_slug = serializers.SlugField(source="role.slug", read_only=True)
    role_name = serializers.CharField(source="role.name", read_only=True)

    class Meta:
        model = PropertyAssignment
        fields = (
            "id",
            "user",
            "user_email",
            "user_name",
            "property",
            "property_number",
            "property_name",
            "role",
            "role_slug",
            "role_name",
            "is_primary",
            "is_active",
            "notes",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
        )
        read_only_fields = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")

    def get_user_name(self, obj):
        if not obj.user_id:
            return ""
        return obj.user.get_full_name() or obj.user.email

    def validate_user(self, value):
        org = _current_org(self.context)
        if org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown user.")
        return value

    def validate_property(self, value):
        org = _current_org(self.context)
        if org is not None and value.organization_id != org.id:
            raise serializers.ValidationError("Unknown property.")
        return value

    def validate(self, attrs):
        org = _current_org(self.context)
        user = attrs.get("user") or getattr(self.instance, "user", None)
        prop = attrs.get("property") or getattr(self.instance, "property", None)
        if org is not None and user is not None and prop is not None:
            dupes = PropertyAssignment.all_objects.filter(
                organization=org, user=user, property=prop, deleted_at__isnull=True
            )
            if self.instance is not None:
                dupes = dupes.exclude(pk=self.instance.pk)
            if dupes.exists():
                raise serializers.ValidationError(
                    "This user is already assigned to that property."
                )
        return attrs


class ResolvePropertySerializer(serializers.Serializer):
    """
    Request payload for the auto-resolution endpoint.

    Every field is optional: with none supplied the engine auto-selects (single
    assignment) or offers scoped candidates; with ``property_number`` it performs
    a type-a-number instant resolve. Out-of-scope numbers are rejected.
    """

    property = serializers.IntegerField(required=False, allow_null=True)
    property_number = serializers.CharField(required=False, allow_blank=True)
    unit = serializers.IntegerField(required=False, allow_null=True)
    unit_number = serializers.CharField(required=False, allow_blank=True)
    role = serializers.SlugField(required=False, allow_blank=True)
    context = serializers.ChoiceField(
        required=False, choices=("work_order", "media", "time", "mileage")
    )
