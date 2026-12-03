from __future__ import annotations

import logging

from django.utils import timezone

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 1. Subscription sync monitor
# ---------------------------------------------------------------------------
def _record_subscription_event(org, *, old_status, new_status, old_plan, new_plan,
                               source, stripe_subscription_id="", note=""):
    from .models import SubscriptionEvent

    return SubscriptionEvent.objects.create(
        organization=org,
        old_status=old_status or "",
        new_status=new_status or "",
        old_plan=old_plan or "",
        new_plan=new_plan or "",
        source=source,
        stripe_subscription_id=stripe_subscription_id or "",
        note=note,
    )


def _notify_org_admins(org, *, category, title, body, level="info"):
    """Best-effort: notify every org admin/owner about a monitoring event."""
    try:
        from messaging.notifications import notify

        admins = [u for u in org.users.filter(is_active=True) if getattr(u, "is_org_admin", False)]
        for admin in admins:
            notify(
                recipient=admin,
                category=category,
                title=title,
                body=body,
                level=level,
                organization=org,
                email=False,
            )
    except Exception:  # pragma: no cover - best effort
        logger.debug("Admin notify failed for org %s", getattr(org, "pk", "?"), exc_info=True)


def sync_subscriptions():
    """Reconcile every tenant's subscription state and log transitions."""
    from accounts.models import Organization
    from billing import stripe_service
    from billing.models import Subscription

    configured = stripe_service.stripe_configured()
    processed = 0
    transitions = 0

    for org in Organization.all_objects.filter(deleted_at__isnull=True):
        sub, _ = Subscription.objects.get_or_create(organization=org)
        old_status = sub.status
        old_plan = sub.plan.slug if sub.plan_id else ""

        # When Stripe is live and we have a subscription id, pull the source of
        # truth and let the billing service re-sync the local row + plan_tier.
        if configured and sub.stripe_subscription_id:
            try:
                stripe_sub = stripe_service.retrieve_subscription(
                    sub.stripe_subscription_id
                )
                stripe_service.sync_subscription_from_stripe(stripe_sub)
                sub.refresh_from_db()
            except Exception:  # pragma: no cover - network/credential issues
                logger.debug(
                    "Stripe sync failed for org %s", org.pk, exc_info=True
                )

        new_status = sub.status
        new_plan = sub.plan.slug if sub.plan_id else ""

        if new_status != old_status or new_plan != old_plan:
            _record_subscription_event(
                org,
                old_status=old_status,
                new_status=new_status,
                old_plan=old_plan,
                new_plan=new_plan,
                source="stripe_sync",
                stripe_subscription_id=sub.stripe_subscription_id,
            )
            transitions += 1

        # Lock out lapsed tenants: drop to Free on a terminal status.
        if new_status in {"canceled", "unpaid"} and org.plan_tier != Organization.PlanTier.FREE:
            org.plan_tier = Organization.PlanTier.FREE
            org.save(update_fields=["plan_tier"])
            _notify_org_admins(
                org,
                category="system",
                title="Subscription lapsed, downgraded to Free",
                body=f"Your subscription is now '{new_status}'. Paid "
                     "features are limited until billing is restored.",
                level="warning",
            )
        processed += 1

    return {"processed": processed, "transitions": transitions, "stripe": configured}


def run_system_health_check():
    """Probe core infrastructure and persist a health snapshot."""
    from .metrics import system_health
    from .models import SystemHealthSnapshot

    result = system_health()
    SystemHealthSnapshot.objects.create(
        overall_status=result["overall_status"],
        components=result["components"],
    )
    # Trim history to the last 500 snapshots to bound table growth.
    try:
        ids = list(
            SystemHealthSnapshot.objects.order_by("-created_at").values_list(
                "id", flat=True
            )[500:501]
        )
        if ids:
            SystemHealthSnapshot.objects.filter(created_at__lt=SystemHealthSnapshot.objects.get(pk=ids[0]).created_at).delete()
    except Exception:  # pragma: no cover
        pass
    return result
