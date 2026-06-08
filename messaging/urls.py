"""URL routing for the messaging + notifications API (`/api/`)."""
from __future__ import annotations

from rest_framework.routers import DefaultRouter

from . import views

app_name = "messaging"

router = DefaultRouter()
router.register("conversations", views.ConversationViewSet, basename="conversation")
router.register("messages", views.MessageViewSet, basename="message")
router.register("notifications", views.NotificationViewSet, basename="notification")

urlpatterns = router.urls
