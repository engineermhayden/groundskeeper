"""Shared role-based access control for the server-rendered app pages.

`NAV_PERMISSIONS` is the single source of truth for which RBAC permission
slugs grant access to each app area. It drives both the hamburger menu
visibility (`core.context_processors.nav_permissions`) and the page-level
enforcement (`RolePermissionRequiredMixin`) so the menu and the pages can
never disagree.
"""
from __future__ import annotations

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

# Nav/area key -> the RBAC permission slugs that grant access. A user may
# enter an area if they hold *any* of its slugs. These mirror the read/use
# permissions enforced by each area's API endpoints.
NAV_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "properties": ("view-properties", "manage-properties"),
    "work_orders": ("view-work-orders", "create-work-orders", "manage-work-orders"),
    "media": ("upload-media",),
    "accounting": ("view-accounting", "manage-accounting"),
    "time": (
        "view-time",
        "log-time",
        "log-mileage",
        "view-reimbursements",
        "manage-reimbursements",
        "approve-time",
        "approve-reimbursements",
    ),
    "ai": ("use-ai",),
    "team": ("manage-users",),
}


def user_can_access(user, perms) -> bool:
    """Whether ``user`` holds any of the given permission slugs.

    Superusers bypass RBAC. Anonymous users never pass.
    """
    if user is None or not user.is_authenticated:
        return False
    if getattr(user, "is_superuser", False):
        return True
    if not hasattr(user, "get_permission_slugs"):
        return False
    slugs = user.get_permission_slugs()
    return any(perm in slugs for perm in perms)


class RolePermissionRequiredMixin:
    """Gate a server-rendered page on the viewer's role permissions.

    Anonymous users are redirected to the login page (preserving ``?next=``).
    Authenticated users lacking the required permission get a 403. Set either
    ``nav_permission_key`` (resolved against ``NAV_PERMISSIONS``) or an explicit
    ``required_any_permissions`` tuple on the view.
    """

    nav_permission_key: str | None = None
    required_any_permissions: tuple[str, ...] = ()

    def get_required_permissions(self) -> tuple[str, ...]:
        if self.nav_permission_key:
            return NAV_PERMISSIONS.get(self.nav_permission_key, ())
        return tuple(self.required_any_permissions or ())

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        perms = self.get_required_permissions()
        if perms and not user_can_access(request.user, perms):
            raise PermissionDenied("You do not have access to this area.")
        return super().dispatch(request, *args, **kwargs)
