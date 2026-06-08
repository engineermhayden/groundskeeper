"""Server-rendered shell for the time/mileage/reimbursement UI (Step 11)."""
from __future__ import annotations

from django.views.generic import TemplateView

from core.ui_access import RolePermissionRequiredMixin


class TimeTrackingAppView(RolePermissionRequiredMixin, TemplateView):
    template_name = "timetracking/app.html"
    nav_permission_key = "time"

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
        ctx["can_log_time"] = self._can("log-time")
        ctx["can_log_mileage"] = self._can("log-mileage")
        ctx["can_manage_reimbursements"] = self._can("manage-reimbursements")
        ctx["can_approve"] = (
            self._can("approve-time")
            or self._can("approve-reimbursements")
            or self._can("manage-accounting")
        )
        return ctx
