"""Server-rendered shell for the admin monitoring dashboard (Step 15)."""
from __future__ import annotations

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.views.generic import TemplateView

from .permissions import is_dashboard_admin, is_platform_admin


class AdminDashboardView(TemplateView):
    """Admin-only dashboard. Non-admins are redirected to login or get a 403."""

    template_name = "monitoring/dashboard.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not is_dashboard_admin(request.user):
            raise PermissionDenied("Administrator access is required.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["is_platform_admin"] = is_platform_admin(self.request.user)
        return ctx
