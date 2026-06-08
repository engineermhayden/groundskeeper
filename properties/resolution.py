"""
Property-number ↔ employee auto-resolution engine (Step 7).

The **property number** is the central organizing key of Groundskeeper™. When a
field worker creates a work order, uploads media, clocks time, or logs mileage,
they should almost never have to hunt for a property, the platform infers it
from their `PropertyAssignment` records:

* **single-assignment auto-select**, exactly one assigned property → use it.
* **scoped multi-select**, several assignments → offer just those candidates.
* **type-a-number instant resolve**, a typed property number resolves directly
  (validated against the worker's scope).
* **vendor scoping**, vendors (and any non-manager) are *strictly* limited to
  their explicit assignments; they get no organization-wide fallback.

Managers/admins (holders of ``manage-properties``) are *not* assignment-scoped:
they may resolve any property in their tenant, while their assignments still
drive the convenient auto-select default.

Consuming apps (work orders, media, time, mileage) use either
:func:`resolve_property` directly or the :class:`PropertyAutoMatchMixin`
serializer mixin so the correct property/unit is matched automatically.
"""
from __future__ import annotations

import builtins
from dataclasses import dataclass, field
from typing import Optional

from .models import Property, PropertyAssignment, Unit

# Resolution modes returned to the client so the UI can render the right widget.
MODE_AUTO = "auto"        # single assignment auto-selected
MODE_SELECT = "select"    # multiple candidates, user must choose
MODE_TYPED = "typed"      # resolved from a typed property number / id
MODE_NONE = "none"        # nothing resolvable in the user's scope

# The permission that lifts assignment scoping (managers see the whole tenant).
BROAD_PROPERTY_PERMISSION = "manage-properties"

# Roles that are *always* assignment-scoped regardless of any granted perms.
ALWAYS_SCOPED_ROLE_SLUGS = {"vendor"}


@dataclass
class ResolutionResult:
    """Outcome of an auto-match attempt."""

    mode: str
    scoped: bool
    property: Optional[Property] = None
    unit: Optional[Unit] = None
    candidates: list = field(default_factory=list)
    error: Optional[str] = None

    @builtins.property
    def resolved(self) -> bool:
        return self.property is not None


def _user_org(user):
    return getattr(user, "organization", None)


def is_assignment_scoped(user) -> bool:
    """
    True when the user must be limited to their explicit assignments.

    Vendors are always scoped. Superusers and holders of ``manage-properties``
    are not scoped (they manage the whole tenant). Everyone else is scoped.
    """
    if getattr(user, "is_superuser", False):
        return False
    role_slug = getattr(getattr(user, "role", None), "slug", None)
    if role_slug in ALWAYS_SCOPED_ROLE_SLUGS:
        return True
    has_perm = getattr(user, "has_role_permission", None)
    if callable(has_perm) and has_perm(BROAD_PROPERTY_PERMISSION):
        return False
    return True


def active_assignments(user):
    """Live, active ``PropertyAssignment`` rows for the user in their tenant."""
    org = _user_org(user)
    qs = (
        PropertyAssignment.all_objects.filter(
            user=user,
            is_active=True,
            deleted_at__isnull=True,
            property__deleted_at__isnull=True,
        )
        .select_related("property", "role")
        .order_by("-is_primary", "property__property_number")
    )
    if org is not None:
        qs = qs.filter(organization=org)
    return qs


def assigned_properties(user):
    """The distinct live properties the user is assigned to."""
    ids = list(active_assignments(user).values_list("property_id", flat=True))
    if not ids:
        return Property.all_objects.none()
    return Property.all_objects.filter(
        pk__in=ids, deleted_at__isnull=True
    ).order_by("property_number")


def candidate_properties(user, role_slug: Optional[str] = None):
    """
    The set of properties a user may pick from.

    * Scoped users → only their assigned properties.
    * Broad users  → every live property in their tenant.

    ``role_slug`` optionally narrows scoped candidates to assignments held under
    a particular role (scoped multi-select by role context).
    """
    org = _user_org(user)
    if is_assignment_scoped(user):
        assignments = active_assignments(user)
        if role_slug:
            assignments = assignments.filter(role__slug=role_slug)
        ids = list(assignments.values_list("property_id", flat=True))
        if not ids:
            return Property.all_objects.none()
        return Property.all_objects.filter(
            pk__in=ids, deleted_at__isnull=True
        ).order_by("property_number")
    qs = Property.all_objects.filter(deleted_at__isnull=True)
    if org is not None:
        qs = qs.filter(organization=org)
    return qs.order_by("property_number")


def _lookup_property(user, *, property_id=None, property_number=None):
    """Find a single property by id or number within the tenant (any scope)."""
    org = _user_org(user)
    qs = Property.all_objects.filter(deleted_at__isnull=True)
    if org is not None:
        qs = qs.filter(organization=org)
    if property_id is not None:
        return qs.filter(pk=property_id).first()
    if property_number is not None:
        number = str(property_number).strip()
        if not number:
            return None
        return qs.filter(property_number__iexact=number).first()
    return None


def _resolve_unit(user, prop, *, unit_id=None, unit_number=None):
    """Resolve a unit within a property; auto-select when it has exactly one."""
    if prop is None:
        return None
    units = Unit.all_objects.filter(property=prop, deleted_at__isnull=True)
    if unit_id is not None:
        return units.filter(pk=unit_id).first()
    if unit_number is not None:
        number = str(unit_number).strip()
        if number:
            return units.filter(unit_number__iexact=number).first()
    # Auto-select when the property has exactly one unit.
    if units.count() == 1:
        return units.first()
    return None


def resolve_property(
    user,
    *,
    property_id=None,
    property_number=None,
    unit_id=None,
    unit_number=None,
    role_slug: Optional[str] = None,
) -> ResolutionResult:
    """
    Resolve the property/unit for a user action (work order, media, time, ...).

    Resolution order:

    1. **Explicit** ``property_id`` / ``property_number`` (type-a-number instant
       resolve), validated against the user's scope.
    2. **Auto-select**, a single candidate is chosen automatically.
    3. **Scoped multi-select**, several candidates are offered for the UI.
    4. **None**, nothing resolvable in scope.
    """
    scoped = is_assignment_scoped(user)

    # 1. Explicit / typed resolution.
    if property_id is not None or (property_number not in (None, "")):
        prop = _lookup_property(
            user, property_id=property_id, property_number=property_number
        )
        if prop is None:
            return ResolutionResult(
                mode=MODE_NONE, scoped=scoped, error="property_not_found"
            )
        if scoped and not candidate_properties(user).filter(pk=prop.pk).exists():
            # In scope-restricted contexts a typed number outside the user's
            # assignments is forbidden (vendor scoping).
            return ResolutionResult(
                mode=MODE_NONE, scoped=scoped, error="property_out_of_scope"
            )
        unit = _resolve_unit(
            user, prop, unit_id=unit_id, unit_number=unit_number
        )
        return ResolutionResult(
            mode=MODE_TYPED, scoped=scoped, property=prop, unit=unit
        )

    # 2 & 3. Assignment-driven resolution.
    candidates = list(candidate_properties(user, role_slug=role_slug))

    # Prefer the primary assignment for auto-select when scoped.
    if scoped:
        primary = (
            active_assignments(user).filter(is_primary=True).first()
            if not role_slug
            else active_assignments(user)
            .filter(is_primary=True, role__slug=role_slug)
            .first()
        )
        if primary is not None:
            unit = _resolve_unit(
                user, primary.property, unit_id=unit_id, unit_number=unit_number
            )
            return ResolutionResult(
                mode=MODE_AUTO,
                scoped=scoped,
                property=primary.property,
                unit=unit,
                candidates=candidates,
            )

    if len(candidates) == 1:
        prop = candidates[0]
        unit = _resolve_unit(user, prop, unit_id=unit_id, unit_number=unit_number)
        return ResolutionResult(
            mode=MODE_AUTO,
            scoped=scoped,
            property=prop,
            unit=unit,
            candidates=candidates,
        )

    if len(candidates) > 1:
        return ResolutionResult(
            mode=MODE_SELECT, scoped=scoped, candidates=candidates
        )

    return ResolutionResult(mode=MODE_NONE, scoped=scoped, candidates=[])


class PropertyAutoMatchMixin:
    """
    Serializer mixin that auto-matches the property/unit for the acting user.

    Consuming serializers (work orders, media, time, mileage in Steps 8–11)
    declare which field holds the property FK and, optionally, the unit FK, then
    inherit automatic resolution: if the client omits the property, it is filled
    in from the user's assignments; a supplied ``property_number`` is resolved on
    the fly; and out-of-scope choices are rejected (vendor scoping).

    Usage::

        class WorkOrderSerializer(PropertyAutoMatchMixin, serializers.ModelSerializer):
            property_field = "property"
            unit_field = "unit"
            property_number = serializers.CharField(write_only=True, required=False)
    """

    property_field = "property"
    unit_field = "unit"

    def _automatch_user(self):
        request = self.context.get("request")
        return getattr(request, "user", None) if request else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        user = self._automatch_user()
        if user is None or not getattr(user, "is_authenticated", False):
            return attrs

        from rest_framework import serializers as drf_serializers

        prop = attrs.get(self.property_field)
        typed_number = attrs.pop("property_number", None)

        result = resolve_property(
            user,
            property_id=getattr(prop, "pk", None),
            property_number=typed_number,
            unit_id=getattr(attrs.get(self.unit_field), "pk", None)
            if self.unit_field in attrs
            else None,
        )

        if result.error == "property_out_of_scope":
            raise drf_serializers.ValidationError(
                {self.property_field: "This property is outside your assignments."}
            )
        if result.error == "property_not_found":
            raise drf_serializers.ValidationError(
                {self.property_field: "Unknown property."}
            )

        if result.property is not None:
            attrs[self.property_field] = result.property
            if (
                self.unit_field
                and not attrs.get(self.unit_field)
                and result.unit is not None
            ):
                attrs[self.unit_field] = result.unit
        elif prop is None and result.mode == MODE_NONE:
            raise drf_serializers.ValidationError(
                {
                    self.property_field: (
                        "No property could be matched. Select one explicitly."
                    )
                }
            )
        return attrs
