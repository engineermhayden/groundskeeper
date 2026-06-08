"""Permissions for the admin monitoring dashboard (Step 15)."""
from __future__ import annotations

from rest_framework.permissions import BasePermission


def is_platform_admin(user) -> bool:
    """Cross-tenant platform operator (Hayden-Fisher staff)."""
    return bool(
        user
        and user.is_authenticated
        and (user.is_superuser or user.is_staff)
    )


def is_dashboard_admin(user) -> bool:
    """May open the admin dashboard.

    The monitoring dashboard exposes platform-wide / system-level information
    (infrastructure health, cross-tenant analytics, subscriptions) that is only
    pertinent to Hayden-Fisher staff. It is therefore restricted to platform
    operators; no tenant user — regardless of org role — may access it.
    """
    return is_platform_admin(user)


class IsDashboardAdmin(BasePermission):
    """Allow only platform staff or org admins to reach monitoring endpoints."""

    message = "Administrator access is required."

    def has_permission(self, request, view) -> bool:
        return is_dashboard_admin(request.user)
