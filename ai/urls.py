"""URL routing for the AI keys + AI features API (`/api/`)."""
from __future__ import annotations

from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

app_name = "ai"

router = DefaultRouter()
router.register("ai-keys", views.AIKeyViewSet, basename="ai-key")
router.register("ai-history", views.AIResponseViewSet, basename="ai-history")

urlpatterns = [
    path("ai/assist/", views.AIAssistView.as_view(), name="ai-assist"),
    path("ai/extract/", views.AIExtractDocumentView.as_view(), name="ai-extract"),
    path(
        "ai/moveout-summary/",
        views.AIMoveOutSummaryView.as_view(),
        name="ai-moveout-summary",
    ),
    path("ai/quota/", views.AIQuotaView.as_view(), name="ai-quota"),
    path("ai/prompts/", views.AIPromptsView.as_view(), name="ai-prompts"),
] + router.urls
