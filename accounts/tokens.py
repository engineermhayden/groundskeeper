"""
Signed, time-limited token generator for email-confirmed signup.

Reuses Django's `PasswordResetTokenGenerator` machinery (HMAC + timeout) but
hashes in the account's email-confirmation state so a token is invalidated the
moment the email is confirmed. Password-reset flows continue to use Django's
stock `default_token_generator`.
"""
from __future__ import annotations

from django.contrib.auth.tokens import PasswordResetTokenGenerator


class AccountActivationTokenGenerator(PasswordResetTokenGenerator):
    def _make_hash_value(self, user, timestamp) -> str:
        confirmed = user.email_confirmed
        confirmed_at = user.email_confirmed_at or ""
        return f"{user.pk}{user.password}{timestamp}{confirmed}{confirmed_at}"


account_activation_token = AccountActivationTokenGenerator()
