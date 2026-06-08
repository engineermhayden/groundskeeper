"""
Server-side Stripe integration for Groundskeeper™.

Everything that talks to Stripe lives here: configuration detection, Checkout
session creation, Customer Portal sessions, webhook verification, subscription
sync, and the BYO-AI-key monthly-discount hook (coupon applied/removed on the
live subscription when a valid key toggles on/off).

Plans are driven entirely by the CRUD-managed ``billing.Plan`` records, the
Stripe price ids live on each ``Plan`` row, so adding/retiring a tier never
requires a code change.

When Stripe is not configured (no secret key), ``stripe_configured()`` returns
False and callers fall back to the ``/payments/coming-soon/`` placeholder +
``PaymentWaitlistEntry`` instead of hitting the API.
"""
from __future__ import annotations

from datetime import datetime, timezone as dt_timezone
from typing import Optional

from django.conf import settings
from django.utils import timezone

try:  # pragma: no cover - import guard for environments without the SDK
    import stripe
except Exception:  # pragma: no cover
    stripe = None  # type: ignore[assignment]


class StripeNotConfigured(RuntimeError):
    """Raised when a Stripe operation is attempted without configuration."""


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
def stripe_configured() -> bool:
    """True only when the SDK is importable and a secret key is present."""
    return bool(stripe is not None and settings.STRIPE_SECRET_KEY)


def webhook_configured() -> bool:
    return bool(stripe_configured() and settings.STRIPE_WEBHOOK_SECRET)


def _client():
    if not stripe_configured():
        raise StripeNotConfigured("Stripe is not configured.")
    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe


def _abs_url(path: str) -> str:
    base = (settings.FRONTEND_BASE_URL or "").rstrip("/")
    if not base:
        base = "http://localhost:8080"
    return f"{base}{path}"


def _ts_to_dt(value: Optional[int]) -> Optional[datetime]:
    if not value:
        return None
    return datetime.fromtimestamp(value, tz=dt_timezone.utc)


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------
def ensure_customer(organization, *, email: str = "") -> str:
    """Return the org's Stripe customer id, creating the customer if needed."""
    client = _client()
    if organization.stripe_customer_id:
        return organization.stripe_customer_id

    customer = client.Customer.create(
        email=email or None,
        name=organization.name,
        metadata={"organization_id": str(organization.pk), "slug": organization.slug},
    )
    organization.stripe_customer_id = customer["id"]
    organization.save(update_fields=["stripe_customer_id"])
    return customer["id"]


# ---------------------------------------------------------------------------
# Checkout + Portal
# ---------------------------------------------------------------------------
def create_checkout_session(
    *, organization, plan, user_email: str = "", interval: str = "month"
):
    """
    Create a Stripe Checkout session for a subscription to ``plan``.

    Raises ``StripeNotConfigured`` or ``ValueError`` (missing price id) so the
    caller can route to the coming-soon placeholder or surface an error.
    """
    client = _client()
    price_id = plan.stripe_price_id(interval)
    if not price_id:
        raise ValueError(
            f"Plan '{plan.slug}' has no Stripe price id for interval '{interval}'."
        )

    customer_id = ensure_customer(organization, email=user_email)

    session = client.checkout.Session.create(
        mode="subscription",
        customer=customer_id,
        line_items=[{"price": price_id, "quantity": 1}],
        success_url=_abs_url(
            "/payments/success/?session_id={CHECKOUT_SESSION_ID}"
        ),
        cancel_url=_abs_url("/payments/cancel/"),
        allow_promotion_codes=True,
        client_reference_id=str(organization.pk),
        metadata={
            "organization_id": str(organization.pk),
            "plan_slug": plan.slug,
            "interval": interval,
        },
        subscription_data={
            "metadata": {
                "organization_id": str(organization.pk),
                "plan_slug": plan.slug,
            }
        },
    )
    return session


def create_portal_session(*, organization):
    """Create a Customer Portal session so a tenant can self-manage billing."""
    client = _client()
    if not organization.stripe_customer_id:
        raise ValueError("Organization has no Stripe customer to manage.")
    session = client.billing_portal.Session.create(
        customer=organization.stripe_customer_id,
        return_url=_abs_url("/payments/"),
    )
    return session


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------
def verify_webhook(payload: bytes, sig_header: str):
    """Verify + parse a webhook payload. Raises on invalid signature."""
    client = _client()
    return client.Webhook.construct_event(
        payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
    )


def retrieve_subscription(subscription_id: str):
    client = _client()
    return client.Subscription.retrieve(subscription_id)


# ---------------------------------------------------------------------------
# Sync, translate a Stripe subscription object into our local model
# ---------------------------------------------------------------------------
_STATUS_MAP = {
    "incomplete": "incomplete",
    "incomplete_expired": "canceled",
    "trialing": "trialing",
    "active": "active",
    "past_due": "past_due",
    "canceled": "canceled",
    "unpaid": "unpaid",
    "paused": "paused",
}

# Stripe subscription status -> Organization.PlanTier-driving plan resolution is
# handled via the price id on the subscription item, matched back to a Plan.


def _plan_from_subscription(stripe_sub) -> Optional[object]:
    from .models import Plan

    try:
        items = stripe_sub["items"]["data"]
    except (KeyError, TypeError):
        items = []
    price_ids = [it["price"]["id"] for it in items if it.get("price")]
    if not price_ids:
        return None
    for plan in Plan.all_objects.all():
        if plan.stripe_monthly_price_id in price_ids:
            return plan
        if plan.stripe_annual_price_id in price_ids:
            return plan
    # Fall back to plan slug stored in metadata.
    slug = (stripe_sub.get("metadata") or {}).get("plan_slug")
    if slug:
        return Plan.all_objects.filter(slug=slug).first()
    return None


def _interval_from_subscription(stripe_sub) -> str:
    try:
        items = stripe_sub["items"]["data"]
        interval = items[0]["price"]["recurring"]["interval"]
        return "year" if interval == "year" else "month"
    except (KeyError, TypeError, IndexError):
        return "month"


def sync_subscription_from_stripe(stripe_sub) -> Optional[object]:
    """
    Upsert the local ``Subscription`` row from a Stripe subscription object and
    keep the owning ``Organization.plan_tier`` / Stripe ids in lockstep.

    Returns the local ``Subscription`` (or ``None`` if the org can't be found).
    """
    from accounts.models import Organization

    from .models import Subscription

    org_id = (stripe_sub.get("metadata") or {}).get("organization_id")
    org = None
    if org_id:
        org = Organization.all_objects.filter(pk=org_id).first()
    if org is None:
        customer = stripe_sub.get("customer")
        if customer:
            org = Organization.all_objects.filter(
                stripe_customer_id=customer
            ).first()
    if org is None:
        return None

    plan = _plan_from_subscription(stripe_sub)
    status = _STATUS_MAP.get(stripe_sub.get("status", ""), "none")
    interval = _interval_from_subscription(stripe_sub)

    sub, _ = Subscription.objects.get_or_create(organization=org)
    sub.plan = plan
    sub.status = status
    sub.billing_interval = interval
    sub.stripe_subscription_id = stripe_sub.get("id", "") or ""
    sub.stripe_customer_id = stripe_sub.get("customer", "") or sub.stripe_customer_id
    sub.current_period_end = _ts_to_dt(stripe_sub.get("current_period_end"))
    sub.cancel_at_period_end = bool(stripe_sub.get("cancel_at_period_end"))
    sub.canceled_at = _ts_to_dt(stripe_sub.get("canceled_at"))
    sub.byok_discount_active = _subscription_has_byok_coupon(stripe_sub)
    sub.save()

    # Mirror onto the Organization for fast feature-gating reads.
    org.stripe_subscription_id = sub.stripe_subscription_id
    if sub.stripe_customer_id:
        org.stripe_customer_id = sub.stripe_customer_id
    if plan is not None and status in {"active", "trialing"}:
        org.plan_tier = _plan_tier_for(plan.slug)
    elif status in {"canceled", "unpaid", "incomplete"}:
        org.plan_tier = Organization.PlanTier.FREE
    org.save(
        update_fields=["stripe_subscription_id", "stripe_customer_id", "plan_tier"]
    )
    return sub


def _plan_tier_for(slug: str) -> str:
    from accounts.models import Organization

    mapping = {
        "free": Organization.PlanTier.FREE,
        "pro": Organization.PlanTier.PRO,
        "premium": Organization.PlanTier.PREMIUM,
        "enterprise": Organization.PlanTier.ENTERPRISE,
    }
    return mapping.get(slug, Organization.PlanTier.FREE)


# ---------------------------------------------------------------------------
# BYO-AI-key monthly discount hook
# ---------------------------------------------------------------------------
def _byok_coupon_id() -> str:
    return getattr(settings, "STRIPE_BYOK_COUPON_ID", "") or ""


def _subscription_has_byok_coupon(stripe_sub) -> bool:
    coupon_id = _byok_coupon_id()
    if not coupon_id:
        return False
    discounts = stripe_sub.get("discounts") or []
    for d in discounts:
        # discounts may be ids or expanded objects
        if isinstance(d, str):
            continue
        coupon = (d or {}).get("coupon") or {}
        if coupon.get("id") == coupon_id:
            return True
    # Legacy single-discount field.
    legacy = stripe_sub.get("discount") or {}
    coupon = legacy.get("coupon") or {}
    return coupon.get("id") == coupon_id


def set_byok_discount(organization, active: bool) -> bool:
    """
    Apply or remove the BYO-AI-key monthly discount on the org's live Stripe
    subscription, then persist the flag locally.

    This is the billing hook Step 13 calls when a valid AI key is added or
    removed. It is a no-op (returns the requested state) when Stripe or the
    coupon is unconfigured, or when the org has no active subscription, so the
    rest of the platform can call it unconditionally.

    Returns the resulting ``byok_discount_active`` state.
    """
    from .models import Subscription

    sub = getattr(organization, "subscription", None)
    if sub is None:
        sub, _ = Subscription.objects.get_or_create(organization=organization)

    coupon_id = _byok_coupon_id()

    # Persist intent locally regardless of Stripe availability.
    sub.byok_discount_active = bool(active)
    sub.save(update_fields=["byok_discount_active", "updated_at"])

    if not stripe_configured() or not coupon_id or not sub.stripe_subscription_id:
        return bool(active)

    client = _client()
    try:
        if active:
            client.Subscription.modify(
                sub.stripe_subscription_id, coupon=coupon_id
            )
        else:
            client.Subscription.delete_discount(sub.stripe_subscription_id)
    except Exception:  # pragma: no cover - Stripe API/runtime errors
        # Local flag stays as the source of truth; a later webhook reconciles.
        return bool(active)
    return bool(active)


def _now() -> datetime:
    return timezone.now()
