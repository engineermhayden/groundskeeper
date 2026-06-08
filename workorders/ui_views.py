"""Server-rendered shells for the work-order UI (list + realtime detail)."""
from __future__ import annotations

from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView

from core.ui_access import RolePermissionRequiredMixin

from .models import WorkOrder


class _AuthedView(RolePermissionRequiredMixin, TemplateView):
    nav_permission_key = "work_orders"

    def _can_manage(self):
        user = self.request.user
        return bool(
            getattr(user, "is_superuser", False)
            or (
                hasattr(user, "has_role_permission")
                and user.has_role_permission("manage-work-orders")
            )
        )

    def _can_create(self):
        user = self.request.user
        return bool(
            self._can_manage()
            or (
                hasattr(user, "has_role_permission")
                and user.has_role_permission("create-work-orders")
            )
        )

    def _can_approve(self):
        user = self.request.user
        return bool(
            getattr(user, "is_superuser", False)
            or (
                hasattr(user, "has_role_permission")
                and user.has_role_permission("approve-work-orders")
            )
        )


class WorkOrderListView(_AuthedView):
    template_name = "workorders/list.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["can_manage"] = self._can_manage()
        ctx["can_create"] = self._can_create()
        ctx["current_user_id"] = getattr(self.request.user, "id", None)
        return ctx


class WorkOrderDetailView(_AuthedView):
    template_name = "workorders/detail.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        org_id = getattr(user, "organization_id", None)
        qs = WorkOrder.all_objects.filter(deleted_at__isnull=True)
        if not getattr(user, "is_superuser", False) and org_id is not None:
            qs = qs.filter(organization_id=org_id)
        work_order = get_object_or_404(qs, pk=kwargs["pk"])
        ctx["work_order_id"] = work_order.pk
        ctx["work_order_number"] = work_order.number
        ctx["can_manage"] = self._can_manage()
        ctx["can_approve"] = self._can_approve()
        return ctx
