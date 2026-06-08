"""URL routing for billing plan CRUD API."""
from __future__ import annotations

from django.urls import path
from rest_framework.routers import DefaultRouter

from . import api_views
from .views import PlanViewSet

app_name = "billing"

router = DefaultRouter()
router.register("plans", PlanViewSet, basename="plan")

urlpatterns = [
    path("config/", api_views.BillingConfigView.as_view(), name="config"),
    path(
        "subscription/",
        api_views.SubscriptionStatusView.as_view(),
        name="subscription",
    ),
    path(
        "checkout-session/",
        api_views.CreateCheckoutSessionView.as_view(),
        name="checkout-session",
    ),
    path(
        "portal-session/",
        api_views.CreatePortalSessionView.as_view(),
        name="portal-session",
    ),
    path("waitlist/", api_views.WaitlistJoinView.as_view(), name="waitlist"),
    path(
        "byok-discount/",
        api_views.ByokDiscountToggleView.as_view(),
        name="byok-discount",
    ),
    path("webhook/", api_views.StripeWebhookView.as_view(), name="webhook"),
] + router.urls

