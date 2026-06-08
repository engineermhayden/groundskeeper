"""URL routing for the work-order API (`/api/`)."""
from __future__ import annotations

from rest_framework.routers import DefaultRouter

from . import views

app_name = "workorders"

router = DefaultRouter()
router.register("work-orders", views.WorkOrderViewSet, basename="workorder")
router.register("labor-lines", views.LaborLineViewSet, basename="laborline")
router.register("material-lines", views.MaterialLineViewSet, basename="materialline")
router.register(
    "work-order-comments",
    views.WorkOrderCommentViewSet,
    basename="workordercomment",
)
router.register(
    "work-order-media", views.WorkOrderMediaViewSet, basename="workordermedia"
)
router.register(
    "maintenance-schedules",
    views.RecurringMaintenanceScheduleViewSet,
    basename="maintenanceschedule",
)

urlpatterns = router.urls
