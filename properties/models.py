"""
Property portfolio models for Groundskeeper™.

The **property number** is the central organizing key of the whole platform:
media, work orders, time, mileage, and accounting are all auto-filed against
it (Step 7+). Every model here is tenant-owned and soft-deletable.

Hierarchy::

    Property (PostGIS location + unique property_number)
      └── Unit
            ├── Appliance
            └── Tenancy

Appliances may also attach directly to a Property (shared/common-area
equipment) by leaving ``unit`` null.
"""
from __future__ import annotations

from django.contrib.gis.db import models as gis_models
from django.db import models

from core.models import TenantScopedModel


class Property(TenantScopedModel):
    """A managed property, keyed by its tenant-unique property number."""

    class PropertyType(models.TextChoices):
        RESIDENTIAL = "residential", "Residential"
        COMMERCIAL = "commercial", "Commercial"
        MIXED_USE = "mixed_use", "Mixed use"
        INDUSTRIAL = "industrial", "Industrial"
        LAND = "land", "Land"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        ARCHIVED = "archived", "Archived"

    # The central organizing key, unique per tenant.
    property_number = models.CharField(max_length=50, db_index=True)
    name = models.CharField(max_length=255)
    property_type = models.CharField(
        max_length=20, choices=PropertyType.choices, default=PropertyType.RESIDENTIAL
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )

    # Address
    address_line1 = models.CharField(max_length=255, blank=True)
    address_line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=120, blank=True)
    state = models.CharField(max_length=120, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=2, default="US")

    # PostGIS geocoded location (lng/lat point).
    location = gis_models.PointField(geography=True, null=True, blank=True)

    year_built = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["property_number", "name"]
        verbose_name_plural = "properties"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "property_number"],
                condition=models.Q(deleted_at__isnull=True),
                name="uniq_property_number_per_org",
            )
        ]

    def __str__(self) -> str:
        return f"#{self.property_number}, {self.name}"

    @property
    def latitude(self):
        return self.location.y if self.location else None

    @property
    def longitude(self):
        return self.location.x if self.location else None

    @property
    def unit_count(self) -> int:
        return self.units(manager="all_objects").filter(deleted_at__isnull=True).count()


class Unit(TenantScopedModel):
    """A rentable unit within a property."""

    class Status(models.TextChoices):
        VACANT = "vacant", "Vacant"
        OCCUPIED = "occupied", "Occupied"
        MAINTENANCE = "maintenance", "Under maintenance"
        UNAVAILABLE = "unavailable", "Unavailable"

    property = models.ForeignKey(
        Property, on_delete=models.CASCADE, related_name="units"
    )
    unit_number = models.CharField(max_length=50, db_index=True)
    floor = models.CharField(max_length=20, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.VACANT, db_index=True
    )

    bedrooms = models.PositiveSmallIntegerField(null=True, blank=True)
    bathrooms = models.DecimalField(
        max_digits=4, decimal_places=1, null=True, blank=True
    )
    square_feet = models.PositiveIntegerField(null=True, blank=True)
    market_rent_cents = models.PositiveIntegerField(null=True, blank=True)

    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["property", "unit_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["property", "unit_number"],
                condition=models.Q(deleted_at__isnull=True),
                name="uniq_unit_number_per_property",
            )
        ]

    def __str__(self) -> str:
        return f"{self.property.property_number} / {self.unit_number}"


class Appliance(TenantScopedModel):
    """Tracked equipment in a unit or property common area."""

    property = models.ForeignKey(
        Property, on_delete=models.CASCADE, related_name="appliances"
    )
    unit = models.ForeignKey(
        Unit,
        on_delete=models.CASCADE,
        related_name="appliances",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=255)
    category = models.CharField(max_length=120, blank=True)
    make = models.CharField(max_length=120, blank=True)
    model_number = models.CharField(max_length=120, blank=True)
    serial_number = models.CharField(max_length=120, blank=True)

    installed_on = models.DateField(null=True, blank=True)
    warranty_expires_on = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["property", "name"]

    def __str__(self) -> str:
        return self.name


class PropertyAssignment(TenantScopedModel):
    """
    Links a user (employee or vendor) to a **property number**, scoped by role.

    This is the backbone of Step 7 auto-matching: when a field worker creates a
    work order, uploads media, clocks time, or logs mileage, the platform reads
    their active assignments to resolve the correct property/unit automatically
    (single-assignment auto-select, scoped multi-select, type-a-number instant
    resolve). Vendors are *strictly* limited to their assigned properties.
    """

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="property_assignments",
    )
    property = models.ForeignKey(
        Property, on_delete=models.CASCADE, related_name="assignments"
    )
    # The role the user holds *for this property* (may differ from their
    # global role, e.g. a caretaker on one site, vendor on another). Drives
    # scoped multi-select and reporting. Pulled from the dynamic Role table.
    role = models.ForeignKey(
        "reference.Role",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="property_assignments",
    )
    is_primary = models.BooleanField(
        default=False,
        help_text="Preferred property when a user has several assignments.",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-is_primary", "property__property_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user", "property"],
                condition=models.Q(deleted_at__isnull=True),
                name="uniq_assignment_user_property_per_org",
            )
        ]

    def __str__(self) -> str:
        return f"{self.user} → #{self.property.property_number}"


class Tenancy(TenantScopedModel):
    """A lease/occupancy record linking a tenant party to a unit."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        ENDED = "ended", "Ended"
        EVICTED = "evicted", "Evicted"

    unit = models.ForeignKey(
        Unit, on_delete=models.CASCADE, related_name="tenancies"
    )
    tenant_name = models.CharField(max_length=255)
    tenant_email = models.EmailField(blank=True)
    tenant_phone = models.CharField(max_length=32, blank=True)

    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    lease_start = models.DateField(null=True, blank=True)
    lease_end = models.DateField(null=True, blank=True)
    monthly_rent_cents = models.PositiveIntegerField(null=True, blank=True)
    deposit_cents = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-lease_start", "tenant_name"]
        verbose_name_plural = "tenancies"

    def __str__(self) -> str:
        return f"{self.tenant_name} @ {self.unit}"
