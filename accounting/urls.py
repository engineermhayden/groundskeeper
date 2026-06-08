"""URL routing for the accounting API (`/api/`)."""
from __future__ import annotations

from rest_framework.routers import DefaultRouter

from . import views

app_name = "accounting"

router = DefaultRouter()
router.register("expenses", views.ExpenseViewSet, basename="expense")
router.register("invoices", views.InvoiceViewSet, basename="invoice")
router.register(
    "invoice-line-items", views.InvoiceLineItemViewSet, basename="invoicelineitem"
)
router.register("move-outs", views.MoveOutAccountingViewSet, basename="moveout")
router.register(
    "deposit-disposition-lines",
    views.DepositDispositionLineViewSet,
    basename="depositdispositionline",
)

urlpatterns = router.urls
