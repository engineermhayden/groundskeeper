"""
AI access enforcement, key routing, and the BYOK Stripe-discount recompute
(Step 13).

This module is the single source of truth other features (Step 14's quota engine
and proxy endpoints) consult to answer two questions:

1. **Is AI allowed for this user right now?**, :func:`ai_access`.
2. **Which key should serve the request?**, the ``key_source`` /
   ``resolved_key`` on the returned :class:`AIAccess`.

Key routing order (Enterprise → BYOK → platform):

* **Enterprise** tenants: a **valid organization-level key is mandatory**. If one
  exists it is used; if not, AI is **disabled**, there is deliberately **no
  platform-key fallback** for Enterprise.
* **Non-Enterprise** tenants: a valid personal (user) key wins (and earns the
  monthly discount), then a valid org-level key, then the platform key (if the
  deployment configured ``GEMINI_API_KEY``).

:func:`recompute_byok_discount` keeps the Stripe coupon in lockstep with whether
the tenant currently has any valid BYO key.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from django.conf import settings

from .crypto import DecryptionError
from .models import AIKey


# Key-source identifiers returned to callers / the quota engine.
SOURCE_USER_BYOK = "user_byok"
SOURCE_ORG_BYOK = "org_byok"
SOURCE_PLATFORM = "platform"
SOURCE_NONE = "none"


@dataclass
class AIAccess:
    """Resolved AI access decision for a user."""

    enabled: bool
    key_source: str
    reason: str = ""
    requires_org_key: bool = False
    resolved_key: Optional[str] = None  # raw secret, server-side use only

    @property
    def uses_byok(self) -> bool:
        return self.key_source in (SOURCE_USER_BYOK, SOURCE_ORG_BYOK)


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------
def _valid_keys(org):
    """All valid (active, validated, live) AI keys for an organization."""
    return AIKey.objects.filter(
        organization=org,
        is_active=True,
        validation_state=AIKey.ValidationState.VALID,
    )


def valid_org_key(org):
    """Return a valid organization-scoped key for ``org``, or ``None``."""
    if org is None:
        return None
    return (
        _valid_keys(org).filter(scope=AIKey.Scope.ORGANIZATION).order_by("-created_at").first()
    )


def valid_user_key(user):
    """Return a valid personal key for ``user``, or ``None``."""
    org = getattr(user, "organization", None)
    if org is None or not getattr(user, "pk", None):
        return None
    return (
        _valid_keys(org)
        .filter(scope=AIKey.Scope.USER, user=user)
        .order_by("-created_at")
        .first()
    )


def organization_has_valid_byok(org) -> bool:
    """True when the tenant has at least one valid BYO key (user or org)."""
    if org is None:
        return False
    return _valid_keys(org).exists()


def _is_enterprise(org) -> bool:
    from accounts.models import Organization
    return bool(org is not None and org.plan_tier == Organization.PlanTier.ENTERPRISE)


def _platform_key_configured() -> bool:
    return bool(getattr(settings, "GEMINI_API_KEY", ""))


def _resolve_key(key) -> Optional[str]:
    """Decrypt ``key`` and return the raw secret, or ``None`` if unusable.

    If the stored ciphertext can no longer be decrypted (e.g. ``FERNET_KEY`` was
    rotated after the secret was saved), the key is auto-marked invalid so the
    UI prompts a re-entry, and the request degrades to the next routing option
    instead of raising a 500.
    """
    if key is None:
        return None
    try:
        return key.get_key()
    except DecryptionError:
        key.mark_invalid("Secret could not be decrypted; please re-enter the key.")
        key.save(
            update_fields=[
                "validation_state",
                "last_validated_at",
                "validation_error",
            ]
        )
        return None


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------
def ai_access(user) -> AIAccess:
    """
    Resolve whether AI is enabled for ``user`` and which key serves requests.

    This enforces Enterprise key-required policy and the BYOK → platform routing
    order. It does **not** evaluate per-plan daily quotas, that is the Step 14
    quota engine, which layers on top of this decision.
    """
    org = getattr(user, "organization", None)
    if org is None:
        return AIAccess(False, SOURCE_NONE, reason="No active organization.")

    enterprise = _is_enterprise(org)

    if enterprise:
        org_key = valid_org_key(org)
        resolved = _resolve_key(org_key)
        if resolved is not None:
            return AIAccess(
                True,
                SOURCE_ORG_BYOK,
                requires_org_key=True,
                resolved_key=resolved,
            )
        # Enterprise: no valid org key => disabled, NO platform fallback.
        return AIAccess(
            False,
            SOURCE_NONE,
            reason=(
                "Enterprise AI is disabled until your organization adds a valid "
                "organization-level AI key. No platform key is used for Enterprise."
            ),
            requires_org_key=True,
        )

    # Non-Enterprise: personal BYOK > org BYOK > platform.
    user_key = valid_user_key(user)
    resolved = _resolve_key(user_key)
    if resolved is not None:
        return AIAccess(True, SOURCE_USER_BYOK, resolved_key=resolved)

    org_key = valid_org_key(org)
    resolved = _resolve_key(org_key)
    if resolved is not None:
        return AIAccess(True, SOURCE_ORG_BYOK, resolved_key=resolved)

    if _platform_key_configured():
        return AIAccess(
            True, SOURCE_PLATFORM, resolved_key=settings.GEMINI_API_KEY
        )

    return AIAccess(
        False,
        SOURCE_NONE,
        reason="No AI key is available. Add your own key in AI settings.",
    )


# ---------------------------------------------------------------------------
# BYOK Stripe discount recompute
# ---------------------------------------------------------------------------
def recompute_byok_discount(org) -> bool:
    """
    Toggle the BYO-AI-key monthly Stripe discount to match reality.

    Applies the coupon when the tenant has any valid BYO key, removes it
    otherwise. Safe to call after any key add/validate/remove; it is a no-op
    when Stripe/coupon are unconfigured (the local flag still tracks intent).
    Returns the resulting ``byok_discount_active`` state.
    """
    if org is None:
        return False
    from billing.stripe_service import set_byok_discount

    active = organization_has_valid_byok(org)
    return set_byok_discount(org, active)
