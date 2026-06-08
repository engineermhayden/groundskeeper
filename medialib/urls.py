"""URL routing for the media library API (`/api/media/`)."""
from __future__ import annotations

from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

app_name = "medialib"

router = DefaultRouter()
router.register("assets", views.MediaAssetViewSet, basename="mediaasset")

urlpatterns = [
    path("uploads/initiate/", views.InitiateUploadView.as_view(), name="upload-initiate"),
    path("uploads/sign-part/", views.SignPartView.as_view(), name="upload-sign-part"),
    path("uploads/complete/", views.CompleteUploadView.as_view(), name="upload-complete"),
    path("uploads/abort/", views.AbortUploadView.as_view(), name="upload-abort"),
    path("uploads/direct/", views.DirectUploadView.as_view(), name="upload-direct"),
    *router.urls,
]
