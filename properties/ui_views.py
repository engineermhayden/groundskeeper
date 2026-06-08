"""Server-rendered shell for the Properties & Units single-page UI.

The page itself is a thin Tailwind shell; all data flows through the DRF
`/api/properties/` endpoints via vanilla JS (`static/js/properties.js`).
"""
from __future__ import annotations

from django.views.generic import TemplateView

from core.ui_access import RolePermissionRequiredMixin


class PropertiesAppView(RolePermissionRequiredMixin, TemplateView):
    template_name = "properties/app.html"
    nav_permission_key = "properties"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        ctx["can_manage"] = bool(
            getattr(user, "is_superuser", False)
            or (
                hasattr(user, "has_role_permission")
                and user.has_role_permission("manage-properties")
            )
        )
        return ctx
