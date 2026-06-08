"""Server-rendered shell for the media library single-page UI (Step 9).

The page is a thin Tailwind shell; all data flows through the DRF
`/api/media/` endpoints via vanilla JS (`static/js/media.js`), which handles
presigned multipart uploads, camera capture, and soft-delete/restore.
"""
from __future__ import annotations

from django.views.generic import TemplateView

from core.ui_access import RolePermissionRequiredMixin


class MediaLibraryView(RolePermissionRequiredMixin, TemplateView):
    template_name = "medialib/library.html"
    nav_permission_key = "media"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        ctx["can_upload"] = bool(
            getattr(user, "is_superuser", False)
            or (
                hasattr(user, "has_role_permission")
                and user.has_role_permission("upload-media")
            )
        )
        return ctx
