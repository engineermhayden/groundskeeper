"""Django admin registrations for the property portfolio."""
from __future__ import annotations

from django.contrib.gis import admin as gis_admin

from .models import Appliance, Property, PropertyAssignment, Tenancy, Unit


@gis_admin.register(Property)
class PropertyAdmin(gis_admin.GISModelAdmin):
    list_display = (
        "property_number",
        "name",
        "organization",
        "property_type",
        "status",
        "city",
        "state",
        "deleted_at",
    )
    list_filter = ("status", "property_type", "organization")
    search_fields = ("property_number", "name", "address_line1", "city")
    ordering = ("property_number",)


@gis_admin.register(Unit)
class UnitAdmin(gis_admin.ModelAdmin):
    list_display = ("unit_number", "property", "status", "bedrooms", "bathrooms", "deleted_at")
    list_filter = ("status", "organization")
    search_fields = ("unit_number", "property__property_number")


@gis_admin.register(Appliance)
class ApplianceAdmin(gis_admin.ModelAdmin):
    list_display = ("name", "property", "unit", "category", "make", "deleted_at")
    list_filter = ("category", "organization")
    search_fields = ("name", "make", "model_number", "serial_number")


@gis_admin.register(Tenancy)
class TenancyAdmin(gis_admin.ModelAdmin):
    list_display = ("tenant_name", "unit", "status", "lease_start", "lease_end", "deleted_at")
    list_filter = ("status", "organization")
    search_fields = ("tenant_name", "tenant_email", "tenant_phone")


@gis_admin.register(PropertyAssignment)
class PropertyAssignmentAdmin(gis_admin.ModelAdmin):
    list_display = (
        "user",
        "property",
        "role",
        "is_primary",
        "is_active",
        "deleted_at",
    )
    list_filter = ("is_active", "is_primary", "role", "organization")
    search_fields = (
        "user__email",
        "property__property_number",
        "property__name",
    )
