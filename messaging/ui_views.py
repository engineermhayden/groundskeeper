"""Server-rendered shell for the messaging console (Step 12)."""
from __future__ import annotations

from django.contrib.auth.views import redirect_to_login
from django.views.generic import TemplateView


class MessagesAppView(TemplateView):
    template_name = "messaging/app.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        ctx["can_broadcast"] = bool(
            getattr(user, "is_superuser", False)
            or getattr(user, "is_org_admin", False)
        )
        return ctx
