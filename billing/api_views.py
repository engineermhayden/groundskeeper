"""
Billing API endpoints (`/api/billing/`).

Server-side Stripe orchestration: subscription status, Checkout + Customer
Portal session creation, the Stripe webhook receiver, the payment waitlist
(used when Stripe is unconfigured), and the BYO-AI-key discount toggle.

All money movement happens server-side; the browser only ever receives a
redirect URL to Stripe-hosted pages.
"""
from __future__ import annotations

import logging

from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsActiveOrgMember, IsOrgAdmin

from . import stripe_service
from .models import (
    PaymentWaitlistEntry,
    Plan,
    StripeWebhookEvent,
    Subscription,
)
from .serializers import (
    ByokDiscountToggleSerializer,
    CheckoutSessionRequestSerializer,
    SubscriptionSerializer,
    WaitlistEntrySerializer,
)

logger = logging.getLogger(__name__)


class BillingConfigView(APIView):
    """Expose whether Stripe is configured + the publishable key (read-only)."""

    permission_classes = [IsActiveOrgMember]

    def get(self, request):
        from django.conf import settings

        return Response(
            {
                "stripe_configured": stripe_service.stripe_configured(),
                "publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
            }
        )


class SubscriptionStatusView(APIView):
    """Return the current tenant's subscription state."""

    permission_classes = [IsActiveOrgMember]

    def get(self, request):
        org = request.organization
        sub, _ = Subscription.objects.get_or_create(organization=org)
        return Response(SubscriptionSerializer(sub).data)


class CreateCheckoutSessionView(APIView):
    """Create a Stripe Checkout session and return its redirect URL."""

    permission_classes = [IsActiveOrgMember, IsOrgAdmin]

    def post(self, request):
        serializer = CheckoutSessionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan_slug = serializer.validated_data["plan"]
        interval = serializer.validated_data["interval"]

        plan = Plan.objects.filter(slug=plan_slug, is_active=True).first()
        if plan is None:
            return Response(
                {"detail": "Unknown plan."}, status=status.HTTP_404_NOT_FOUND
            )

        if not stripe_service.stripe_configured():
            return Response(
                {
                    "detail": "Billing is not yet available.",
                    "code": "stripe_unconfigured",
                    "redirect_url": "/payments/coming-soon/?plan=" + plan.slug,
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        try:
            session = stripe_service.create_checkout_session(
                organization=request.organization,
                plan=plan,
                user_email=request.user.email,
                interval=interval,
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        except stripe_service.StripeNotConfigured:
            return Response(
                {"detail": "Billing is not yet available."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception:  # pragma: no cover - Stripe runtime error
            logger.exception("Stripe checkout session creation failed")
            return Response(
                {"detail": "Unable to start checkout. Please try again."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response({"redirect_url": session["url"], "id": session["id"]})


class CreatePortalSessionView(APIView):
    """Create a Stripe Customer Portal session for subscription self-service."""

    permission_classes = [IsActiveOrgMember, IsOrgAdmin]

    def post(self, request):
        org = request.organization
        if not stripe_service.stripe_configured():
            return Response(
                {
                    "detail": "Billing is not yet available.",
                    "code": "stripe_unconfigured",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if not org.stripe_customer_id:
            return Response(
                {"detail": "No billing account exists yet. Choose a plan first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            session = stripe_service.create_portal_session(organization=org)
        except Exception:  # pragma: no cover
            logger.exception("Stripe portal session creation failed")
            return Response(
                {"detail": "Unable to open the billing portal."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({"redirect_url": session["url"]})


class WaitlistJoinView(APIView):
    """
    Register interest while Stripe is unconfigured.

    Open to anyone (prospects on the public coming-soon page) but records the
    tenant when the requester is signed in.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        data = request.data.copy() if hasattr(request.data, "copy") else dict(request.data)
        serializer = WaitlistEntrySerializer(data=data)
        serializer.is_valid(raise_exception=True)

        org = getattr(request, "organization", None)
        plan_slug = serializer.validated_data.get("requested_plan_slug", "")
        plan = Plan.objects.filter(slug=plan_slug).first() if plan_slug else None

        PaymentWaitlistEntry.objects.create(
            email=serializer.validated_data["email"],
            organization=org,
            requested_plan=plan,
            requested_plan_slug=plan_slug,
            billing_interval=serializer.validated_data.get("billing_interval", "month"),
            note=serializer.validated_data.get("note", ""),
        )
        return Response(
            {"detail": "You're on the list, we'll reach out when billing is live."},
            status=status.HTTP_201_CREATED,
        )


class ByokDiscountToggleView(APIView):
    """
    Toggle the BYO-AI-key monthly discount on the tenant's subscription.

    This is the explicit billing hook for Step 13's key flow; it applies or
    removes the Stripe coupon and persists the local flag.
    """

    permission_classes = [IsActiveOrgMember, IsOrgAdmin]

    def post(self, request):
        serializer = ByokDiscountToggleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        active = stripe_service.set_byok_discount(
            request.organization, serializer.validated_data["active"]
        )
        sub, _ = Subscription.objects.get_or_create(organization=request.organization)
        return Response(
            {"byok_discount_active": active, "subscription": SubscriptionSerializer(sub).data}
        )


class StripeWebhookView(APIView):
    """
    Receive + verify Stripe webhook events (server-side, unauthenticated).

    Signature verification is mandatory; events are recorded for idempotency
    and the relevant subscription rows are synced.
    """

    permission_classes = [AllowAny]
    authentication_classes: list = []

    def post(self, request):
        if not stripe_service.webhook_configured():
            return Response(
                {"detail": "Webhooks are not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        payload = request.body
        sig_header = request.META.get("HTTP_STRIPE_SIGNATURE", "")
        try:
            event = stripe_service.verify_webhook(payload, sig_header)
        except Exception:
            logger.warning("Stripe webhook signature verification failed")
            return Response(status=status.HTTP_400_BAD_REQUEST)

        event_id = event.get("id", "")
        event_type = event.get("type", "")

        record, created = StripeWebhookEvent.objects.get_or_create(
            stripe_event_id=event_id,
            defaults={"event_type": event_type, "payload": _safe_payload(event)},
        )
        if not created and record.processed:
            # Duplicate delivery, already handled.
            return Response({"received": True, "duplicate": True})

        try:
            self._handle(event_type, event)
        except Exception:  # pragma: no cover - defensive
            logger.exception("Error handling Stripe webhook %s", event_type)
            return Response(status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        record.processed = True
        record.event_type = event_type
        record.save(update_fields=["processed", "event_type", "updated_at"])
        return Response({"received": True})

    # -- handlers -----------------------------------------------------------
    def _handle(self, event_type: str, event) -> None:
        obj = (event.get("data") or {}).get("object") or {}

        if event_type in {
            "customer.subscription.created",
            "customer.subscription.updated",
            "customer.subscription.deleted",
        }:
            stripe_service.sync_subscription_from_stripe(obj)

        elif event_type == "checkout.session.completed":
            sub_id = obj.get("subscription")
            if sub_id and stripe_service.stripe_configured():
                stripe_sub = stripe_service.retrieve_subscription(sub_id)
                stripe_service.sync_subscription_from_stripe(stripe_sub)

        elif event_type in {"invoice.payment_failed", "invoice.payment_succeeded"}:
            sub_id = obj.get("subscription")
            if sub_id and stripe_service.stripe_configured():
                stripe_sub = stripe_service.retrieve_subscription(sub_id)
                stripe_service.sync_subscription_from_stripe(stripe_sub)


def _safe_payload(event) -> dict:
    """Trim the stored payload to avoid persisting large/sensitive blobs."""
    return {
        "id": event.get("id"),
        "type": event.get("type"),
        "created": event.get("created"),
        "received_at": timezone.now().isoformat(),
    }
