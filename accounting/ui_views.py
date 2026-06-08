"""Server-rendered shell for the accounting UI (Step 10)."""
from __future__ import annotations

from django.views.generic import TemplateView

from core.ui_access import RolePermissionRequiredMixin


class AccountingAppView(RolePermissionRequiredMixin, TemplateView):
    template_name = "accounting/app.html"
    nav_permission_key = "accounting"

    def _can(self, slug):
        user = self.request.user
        return bool(
            getattr(user, "is_superuser", False)
            or (
                hasattr(user, "has_role_permission")
                and user.has_role_permission(slug)
            )
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["can_manage"] = self._can("manage-accounting")
        ctx["can_approve"] = self._can("manage-accounting") or self._can(
            "approve-reimbursements"
        )
        return ctx
