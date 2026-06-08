"""URL routing for dynamic reference-data CRUD APIs."""
from __future__ import annotations

from rest_framework.routers import DefaultRouter

from . import views

app_name = "reference"

router = DefaultRouter()
router.register("roles", views.RoleViewSet, basename="role")
router.register("permissions", views.PermissionViewSet, basename="permission")
router.register(
    "work-order-statuses", views.WorkOrderStatusViewSet, basename="workorderstatus"
)
router.register(
    "work-order-priorities",
    views.WorkOrderPriorityViewSet,
    basename="workorderpriority",
)
router.register(
    "work-order-categories",
    views.WorkOrderCategoryViewSet,
    basename="workordercategory",
)
router.register(
    "expense-categories", views.ExpenseCategoryViewSet, basename="expensecategory"
)
router.register("invoice-statuses", views.InvoiceStatusViewSet, basename="invoicestatus")
router.register("media-kinds", views.MediaKindViewSet, basename="mediakind")
router.register("media-tags", views.MediaTagViewSet, basename="mediatag")
router.register(
    "approval-statuses", views.ApprovalStatusViewSet, basename="approvalstatus"
)
router.register("mileage-rates", views.MileageRateViewSet, basename="mileagerate")

urlpatterns = router.urls
