"""URL routing for the time / mileage / reimbursement API (`/api/`)."""
from __future__ import annotations

from rest_framework.routers import DefaultRouter

from . import views

app_name = "timetracking"

router = DefaultRouter()
router.register("time-entries", views.TimeEntryViewSet, basename="timeentry")
router.register("mileage-logs", views.MileageLogViewSet, basename="mileagelog")
router.register(
    "reimbursements", views.ReimbursementRequestViewSet, basename="reimbursement"
)
router.register(
    "reimbursement-line-items",
    views.ReimbursementLineItemViewSet,
    basename="reimbursementlineitem",
)

urlpatterns = router.urls
