"""
HTML pages for the billing/payment flows (`/payments/`).

These are thin server-rendered pages (the API does the real work):

* ``/payments/``               , subscription status + management UI
* ``/payments/checkout/``      , starts Checkout (or routes to coming-soon)
* ``/payments/coming-soon/``   , placeholder shown when Stripe is unconfigured
* ``/payments/success/``       , post-checkout confirmation (syncs the sub)
* ``/payments/cancel/``        , checkout-cancelled page
* ``/payments/portal/``        , redirects into the Stripe Customer Portal

Anything that requires Stripe gracefully degrades to the coming-soon page when
Stripe is not configured.
"""
from __future__ import annotations

import logging

from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import TemplateView

from . import stripe_service
from .models import Plan, Subscription

logger = logging.getLogger(__name__)


def _public_plans():
    return list(
        Plan.objects.filter(is_active=True, is_public=True).order_by(
            "sort_order", "monthly_price_cents"
        )
    )


class _BaseBillingPage(TemplateView):
    """Shared context: Stripe configured flag + public plans."""

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["stripe_configured"] = stripe_service.stripe_configured()
        ctx["plans"] = _public_plans()
        return ctx


class PaymentsHomeView(_BaseBillingPage):
    """Subscription status + management UI (sign-in required)."""

    template_name = "payments/manage.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        sub = None
        if org is not None:
            sub, _ = Subscription.objects.get_or_create(organization=org)
        ctx["organization"] = org
        ctx["subscription"] = sub
        ctx["is_org_admin"] = getattr(self.request.user, "is_org_admin", False)
        ctx["current_plan_slug"] = sub.plan.slug if (sub and sub.plan) else (
            org.plan_tier if org else "free"
        )
        return ctx


class ComingSoonView(_BaseBillingPage):
    """Stripe-not-configured placeholder + waitlist capture."""

    template_name = "payments/coming_soon.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["requested_plan"] = self.request.GET.get("plan", "")
        prefill = ""
        if self.request.user.is_authenticated:
            prefill = self.request.user.email
        ctx["prefill_email"] = prefill
        return ctx


class CheckoutView(TemplateView):
    """
    Start a Checkout flow.

    * Stripe unconfigured  → redirect to ``/payments/coming-soon/``.
    * Not signed in        → bounce through login, returning here afterwards.
    * Signed in + Stripe   → create a session server-side and redirect to it.
    """

    def get(self, request, *args, **kwargs):
        plan_slug = request.GET.get("plan", "")
        interval = request.GET.get("interval", "month")

        if not stripe_service.stripe_configured():
            url = reverse("payments:coming-soon")
            if plan_slug:
                url += f"?plan={plan_slug}"
            return redirect(url)

        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())

        plan = Plan.objects.filter(slug=plan_slug, is_active=True).first()
        if plan is None or plan.is_free or plan.is_enterprise:
            # Free needs no checkout; Enterprise is sales-led.
            return redirect(reverse("payments:home"))

        org = getattr(request, "organization", None) or request.user.organization
        if org is None:
            return redirect(reverse("payments:home"))

        try:
            session = stripe_service.create_checkout_session(
                organization=org,
                plan=plan,
                user_email=request.user.email,
                interval=interval,
            )
        except Exception:
            logger.exception("Checkout redirect failed for plan=%s", plan_slug)
            return redirect(reverse("payments:coming-soon") + f"?plan={plan_slug}")
        return redirect(session["url"])


class CheckoutSuccessView(_BaseBillingPage):
    """Post-checkout confirmation; best-effort sync of the new subscription."""

    template_name = "payments/success.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        session_id = self.request.GET.get("session_id", "")
        ctx["confirmed"] = False
        if session_id and stripe_service.stripe_configured():
            try:
                client = stripe_service._client()
                session = client.checkout.Session.retrieve(session_id)
                ctx["confirmed"] = session.get("payment_status") in {"paid", "no_payment_required"}
                sub_id = session.get("subscription")
                if sub_id:
                    stripe_sub = stripe_service.retrieve_subscription(sub_id)
                    stripe_service.sync_subscription_from_stripe(stripe_sub)
            except Exception:  # pragma: no cover - best effort; webhook is source of truth
                logger.warning("Could not eagerly sync subscription on success page")
        return ctx


class CheckoutCancelView(_BaseBillingPage):
    """Checkout-cancelled page."""

    template_name = "payments/cancel.html"


class PortalRedirectView(TemplateView):
    """Redirect straight into the Stripe Customer Portal."""

    def get(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not stripe_service.stripe_configured():
            return redirect(reverse("payments:coming-soon"))
        org = getattr(request, "organization", None) or request.user.organization
        if org is None or not org.stripe_customer_id:
            return redirect(reverse("payments:home"))
        try:
            session = stripe_service.create_portal_session(organization=org)
        except Exception:
            logger.exception("Portal redirect failed")
            return redirect(reverse("payments:home"))
        return redirect(session["url"])
