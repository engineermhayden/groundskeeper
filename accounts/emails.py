"""
Transactional email helpers for the auth flows.

Builds absolute activation / password-reset links (preferring
``settings.FRONTEND_BASE_URL``, falling back to the request origin) and sends
plain-text mail via the configured backend (local files on the workstation).
"""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .tokens import account_activation_token


def _base_url(request) -> str:
    base = (settings.FRONTEND_BASE_URL or "").rstrip("/")
    if base:
        return base
    if request is not None:
        return f"{request.scheme}://{request.get_host()}"
    return ""


def _uid(user) -> str:
    return urlsafe_base64_encode(force_bytes(user.pk))


def send_activation_email(user, request=None) -> str:
    """Email the user an account-activation link. Returns the link."""
    token = account_activation_token.make_token(user)
    link = f"{_base_url(request)}/auth/activate/{_uid(user)}/{token}/"
    send_mail(
        subject="Activate your Groundskeeper™ account",
        message=(
            f"Welcome to Groundskeeper™!\n\n"
            f"Please confirm your email address to activate your account:\n\n"
            f"{link}\n\n"
            f"If you did not create this account, you can ignore this email."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )
    return link


def send_password_reset_email(user, request=None) -> str:
    """Email the user a password-reset link. Returns the link."""
    token = default_token_generator.make_token(user)
    link = f"{_base_url(request)}/auth/reset/{_uid(user)}/{token}/"
    send_mail(
        subject="Reset your Groundskeeper™ password",
        message=(
            f"We received a request to reset your Groundskeeper™ password.\n\n"
            f"Use the link below to choose a new password:\n\n"
            f"{link}\n\n"
            f"If you did not request this, you can safely ignore this email."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )
    return link
