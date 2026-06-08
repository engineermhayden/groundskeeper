"""
Celery Beat monitoring microservices (Step 15).

Three periodic background tasks, all best-effort and self-contained so a failure
in one never cascades:

* :func:`sync_subscriptions`, reconciles each tenant's subscription with Stripe
  (when configured) and records a :class:`~monitoring.models.SubscriptionEvent`
  on every status/plan transition. Downgrades a lapsed tenant to Free.
* :func:`monitor_ai_usage`, evaluates every tenant's AI daily-quota status and
  raises an :class:`~monitoring.models.UsageAlert` (+ notifies org admins) at the
  **80%**, **95%**, and **100%** thresholds, idempotently per day.
* :func:`run_system_health_check`, probes database / Redis / Celery / storage
  and records a :class:`~monitoring.models.SystemHealthSnapshot`.
"""
from __future__ import annotations

import logging

from celery import shared_task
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


@shared_task(name="monitoring.sync_subscriptions", ignore_result=True)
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
                    body=f"Your subscription is now '{new_status}'. AI and paid "
                         "features are limited until billing is restored.",
                    level="warning",
                )
        processed += 1

    return {"processed": processed, "transitions": transitions, "stripe": configured}


# ---------------------------------------------------------------------------
# 2. AI usage monitor (80% / 95% / 100% alerts)
# ---------------------------------------------------------------------------
_THRESHOLDS = [
    (100, "limit_reached", "Daily AI limit reached"),
    (95, "threshold_95", "AI usage at 95% of the daily limit"),
    (80, "threshold_80", "AI usage at 80% of the daily limit"),
]


@shared_task(name="monitoring.monitor_ai_usage", ignore_result=True)
def monitor_ai_usage():
    """Raise quota threshold alerts for tenants crossing 80/95/100%."""
    from accounts.models import Organization
    from ai import quota

    from .models import UsageAlert

    today = timezone.localdate()
    raised = 0

    for org in Organization.all_objects.filter(deleted_at__isnull=True):
        status = quota.get_quota_status(org)
        # Unlimited (Enterprise) or no-AI (limit 0) tiers have nothing to alert.
        if status.unlimited or not status.limit:
            continue
        pct = status.percent_used
        # Pick the single highest threshold currently crossed.
        match = next((t for t in _THRESHOLDS if pct >= t[0]), None)
        if match is None:
            continue
        _, alert_type, label = match

        # Idempotent per org/day/type.
        existing = UsageAlert.all_objects.filter(
            organization=org,
            alert_date=today,
            alert_type=alert_type,
            deleted_at__isnull=True,
        ).exists()
        if existing:
            continue

        alert = UsageAlert.objects.create(
            organization=org,
            alert_date=today,
            alert_type=alert_type,
            plan_tier=status.plan_tier,
            used=status.used,
            limit=status.limit or 0,
            percent=pct,
            message=f"{label}: {status.used}/{status.limit} requests used today.",
        )
        raised += 1

        level = "warning" if alert_type != "limit_reached" else "error"
        _notify_org_admins(
            org,
            category="quota_warning",
            title=label,
            body=alert.message,
            level=level,
        )

    return {"alerts_raised": raised, "date": today.isoformat()}


# ---------------------------------------------------------------------------
# 3. System health monitor
# ---------------------------------------------------------------------------
@shared_task(name="monitoring.run_system_health_check", ignore_result=True)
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
