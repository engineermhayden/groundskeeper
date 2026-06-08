"""URL routing for the admin monitoring dashboard API (Step 15)."""
from __future__ import annotations

from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

app_name = "monitoring"

router = DefaultRouter()
router.register("subscription-events", views.SubscriptionEventViewSet, basename="subscription-event")
router.register("usage-alerts", views.UsageAlertViewSet, basename="usage-alert")
router.register("users", views.UserAdminViewSet, basename="admin-user")
router.register("feedback", views.FeedbackViewSet, basename="feedback")
router.register("waitlist", views.WaitlistViewSet, basename="waitlist")

urlpatterns = [
    path("summary/", views.DashboardSummaryView.as_view(), name="summary"),
    path("ai-usage/", views.AIUsageView.as_view(), name="ai-usage"),
    path("subscriptions/", views.SubscriptionAnalyticsView.as_view(), name="subscription-analytics"),
    path("health/", views.SystemHealthView.as_view(), name="health"),
    path("trash/", views.TrashView.as_view(), name="trash"),
]

urlpatterns += router.urls
