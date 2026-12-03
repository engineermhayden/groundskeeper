"""JSON auth API routes (`/api/auth/`)."""
from __future__ import annotations

from django.urls import path

from . import views

app_name = "accounts_api"

urlpatterns = [
    path("organization/logo/", views.OrganizationLogoView.as_view(), name="org-logo"),
    path("signup/", views.SignupView.as_view(), name="signup"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("me/", views.MeView.as_view(), name="me"),
    path(
        "password-change/",
        views.PasswordChangeView.as_view(),
        name="password-change",
    ),
    path("org-users/", views.OrgUsersView.as_view(), name="org-users"),
    path("users/", views.OrgUserManagementView.as_view(), name="users"),
    path(
        "organization/",
        views.OrganizationSettingsView.as_view(),
        name="organization",
    ),
    path(
        "resend-activation/",
        views.ResendActivationView.as_view(),
        name="resend-activation",
    ),
    path(
        "activate/<str:uidb64>/<str:token>/",
        views.ActivateView.as_view(),
        name="activate",
    ),
    path(
        "password-reset/",
        views.PasswordResetRequestView.as_view(),
        name="password-reset",
    ),
    path(
        "password-reset/confirm/",
        views.PasswordResetConfirmView.as_view(),
        name="password-reset-confirm",
    ),
]
