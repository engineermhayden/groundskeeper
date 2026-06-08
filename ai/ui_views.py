"""Server-rendered shell for AI key settings (Step 13)."""
from __future__ import annotations

from django.views.generic import TemplateView

from core.ui_access import RolePermissionRequiredMixin


class AISettingsView(RolePermissionRequiredMixin, TemplateView):
    template_name = "ai/settings.html"
    nav_permission_key = "ai"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        ctx["can_manage_org_key"] = bool(
            getattr(user, "is_superuser", False)
            or getattr(user, "is_org_admin", False)
        )
        return ctx


class AIAssistantView(RolePermissionRequiredMixin, TemplateView):
    """The AI Assistant console (Step 14), chat bubbles, history, OCR, voice."""

    template_name = "ai/assistant.html"
    nav_permission_key = "ai"

