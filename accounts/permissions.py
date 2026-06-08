"""
RBAC + tenant DRF permission classes for Groundskeeper™.

Permissions are resolved at request time against the user's dynamic role and
the editable `reference.Permission` table, never against hard-coded slugs in
business logic. `HasRolePermission` is parameterised per-view via
`required_permission` (or `required_permissions` for "any of").
"""
from __future__ import annotations

from rest_framework import permissions


class IsActiveOrgMember(permissions.BasePermission):
    """Authenticated, email-confirmed, and belonging to an active tenant."""

    message = "An active organization membership is required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.email_confirmed
            and user.has_active_organization
        )


class IsOrgAdmin(permissions.BasePermission):
    """Organization administrators (superuser/staff or manage-organization)."""

    message = "Organization administrator privileges are required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.is_org_admin)


class HasRolePermission(permissions.BasePermission):
    """
    Check the view's declared RBAC permission slug(s) against the user's role.

    Configure on the view with either::

        required_permission = "manage-work-orders"
        # or any-of:
        required_permissions = ["view-work-orders", "manage-work-orders"]

    Safe (read) methods may instead be gated by ``required_read_permission``.
    Superusers always pass.
    """

    message = "You do not have permission to perform this action."

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if user.is_superuser:
            return True

        slugs = self._required_slugs(request, view)
        if not slugs:
            return True
        return any(user.has_role_permission(slug) for slug in slugs)

    @staticmethod
    def _required_slugs(request, view) -> list[str]:
        if request.method in permissions.SAFE_METHODS:
            read = getattr(view, "required_read_permission", None)
            if read:
                return [read]
        single = getattr(view, "required_permission", None)
        if single:
            return [single]
        return list(getattr(view, "required_permissions", []) or [])


class IsSameOrganization(permissions.BasePermission):
    """Object-level guard: the object's tenant must match the request tenant."""

    message = "This resource belongs to a different organization."

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if user and user.is_superuser:
            return True
        obj_org_id = getattr(obj, "organization_id", None)
        return obj_org_id is not None and obj_org_id == getattr(
            user, "organization_id", None
        )
