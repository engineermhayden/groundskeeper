"""Template context processors for Groundskeeper™ shared UI chrome (Step 16)."""
from __future__ import annotations

from django.conf import settings

from .ui_access import NAV_PERMISSIONS


def ui_settings(request):
    """Expose PWA / support-widget configuration to every template."""
    return {
        "ROCKETCHAT_LIVECHAT_URL": getattr(settings, "ROCKETCHAT_LIVECHAT_URL", ""),
        "SUPPORT_EMAIL": getattr(settings, "SUPPORT_EMAIL", "support@groundskeeper.app"),
        "REALTIME_OFFLINE_GRACE_SECONDS": getattr(
            settings, "REALTIME_OFFLINE_GRACE_SECONDS", 10
        ),
    }


# Nav section -> the RBAC permission slugs that grant access to it. A user may
# see a section if they hold *any* of its slugs. Superusers see everything.
# The slug map lives in ``core.ui_access`` so the menu and the page-level
# enforcement share one source of truth.
def nav_permissions(request):
    """Expose per-area nav visibility flags based on the user's role.

    Returns a ``nav_can`` dict consumed by ``base.html`` so navigation links
    are only rendered for sections the current role can access. ``Today``,
    ``Messages``, and account links are available to every authenticated
    member and are intentionally omitted here.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}

    if getattr(user, "is_superuser", False):
        return {"nav_can": {key: True for key in NAV_PERMISSIONS}}

    slugs = (
        user.get_permission_slugs()
        if hasattr(user, "get_permission_slugs")
        else set()
    )
    nav_can = {
        key: any(slug in slugs for slug in perms)
        for key, perms in NAV_PERMISSIONS.items()
    }
    return {"nav_can": nav_can}
