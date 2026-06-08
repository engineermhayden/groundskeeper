"""HTML routes for the billing/payment flows (`/payments/`)."""
from __future__ import annotations

from django.urls import path

from . import payments_views as views

app_name = "payments"

urlpatterns = [
    path("", views.PaymentsHomeView.as_view(), name="home"),
    path("checkout/", views.CheckoutView.as_view(), name="checkout"),
    path("coming-soon/", views.ComingSoonView.as_view(), name="coming-soon"),
    path("success/", views.CheckoutSuccessView.as_view(), name="success"),
    path("cancel/", views.CheckoutCancelView.as_view(), name="cancel"),
    path("portal/", views.PortalRedirectView.as_view(), name="portal"),
]
