"""HTML landing pages reached from auth emails (`/auth/`)."""
from __future__ import annotations

from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.LoginPage.as_view(), name="login"),
    path(
        "activate/<str:uidb64>/<str:token>/",
        views.AccountActivatePage.as_view(),
        name="activate-page",
    ),
    path(
        "reset/<str:uidb64>/<str:token>/",
        views.PasswordResetPage.as_view(),
        name="reset-page",
    ),
]
