"""
Shared DRF permission classes for Groundskeeper™.

`IsAdminOrReadOnly` implements the platform-wide reference-data contract:
every authenticated role may read, but only staff/admin may create, update,
or delete. Used by all dynamic reference-data viewsets.
"""
from __future__ import annotations

from rest_framework import permissions


class IsAdminOrReadOnly(permissions.BasePermission):
    """Read for any authenticated user; write for staff/admin only."""

    message = "Only administrators may modify reference data."

    def has_permission(self, request, view) -> bool:
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user.is_staff or request.user.is_superuser)
