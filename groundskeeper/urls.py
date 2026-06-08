"""Root URL configuration for Groundskeeper™."""
from django.contrib import admin
from django.urls import include, path

from accounting.ui_views import AccountingAppView
from accounts.views import OrgSettingsPage, ProfilePage, TeamPage
from ai.ui_views import AIAssistantView, AISettingsView
from core.views import (
    AcceptableUseView,
    CookiePolicyView,
    HealthView,
    HomeView,
    OfflineView,
    PrivacyPolicyView,
    ServiceWorkerView,
    TermsOfServiceView,
    TodayView,
)
from core.today import TodayDashboardView
from medialib.ui_views import MediaLibraryView
from messaging.ui_views import MessagesAppView
from monitoring.ui_views import AdminDashboardView
from properties.ui_views import PropertiesAppView
from timetracking.ui_views import TimeTrackingAppView
from workorders.ui_views import WorkOrderDetailView, WorkOrderListView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz/", HealthView.as_view(), name="healthz"),
    path("sw.js", ServiceWorkerView.as_view(), name="service-worker"),
    path("offline/", OfflineView.as_view(), name="offline"),
    path("api/today/", TodayDashboardView.as_view(), name="today-api"),
    path("api/auth/", include("accounts.api_urls")),
    path("api/reference/", include("reference.urls")),
    path("api/billing/", include("billing.urls")),
    path("api/", include("properties.urls")),
    path("api/", include("workorders.urls")),
    path("api/", include("accounting.urls")),
    path("api/", include("timetracking.urls")),
    path("api/", include("messaging.urls")),
    path("api/", include("ai.urls")),
    path("api/media/", include("medialib.urls")),
    path("api/monitoring/", include("monitoring.urls")),
    path("auth/", include("accounts.urls")),
    path("payments/", include("billing.payments_urls")),
    path("app/properties/", PropertiesAppView.as_view(), name="properties-app"),
    path("app/work-orders/", WorkOrderListView.as_view(), name="work-orders-app"),
    path(
        "app/work-orders/<int:pk>/",
        WorkOrderDetailView.as_view(),
        name="work-order-detail",
    ),
    path("app/media/", MediaLibraryView.as_view(), name="media-library"),
    path("app/accounting/", AccountingAppView.as_view(), name="accounting-app"),
    path("app/time/", TimeTrackingAppView.as_view(), name="timetracking-app"),
    path("app/messages/", MessagesAppView.as_view(), name="messages-app"),
    path("app/today/", TodayView.as_view(), name="today"),
    path("app/profile/", ProfilePage.as_view(), name="profile"),
    path("app/settings/", OrgSettingsPage.as_view(), name="org-settings"),
    path("app/team/", TeamPage.as_view(), name="team"),
    path("app/ai-settings/", AISettingsView.as_view(), name="ai-settings"),
    path("app/ai/", AIAssistantView.as_view(), name="ai-assistant"),
    path("app/admin/", AdminDashboardView.as_view(), name="admin-dashboard"),
    path("legal/privacy/", PrivacyPolicyView.as_view(), name="legal-privacy"),
    path("legal/terms/", TermsOfServiceView.as_view(), name="legal-terms"),
    path(
        "legal/acceptable-use/",
        AcceptableUseView.as_view(),
        name="legal-acceptable-use",
    ),
    path("legal/cookies/", CookiePolicyView.as_view(), name="legal-cookies"),
    path("", HomeView.as_view(), name="home"),
]
