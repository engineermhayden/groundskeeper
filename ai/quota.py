"""
Per-plan daily AI quota engine (Step 14).

Daily caps are driven by the CRUD-managed ``billing.Plan`` records (no hard-coded
numbers in business logic) and resolved by the tenant's ``plan_tier``:

* **Free** → ``ai_daily_quota = 0``  (AI not included)
* **Pro** → ``25``
* **Premium** → ``75``
* **Enterprise** → ``null`` (unlimited)

A request "counts" only when it actually produced content, we count today's
successful :class:`~ai.models.AIResponse` rows for the tenant. The cap is
**per-organization, per local day**. When usage has reached the cap the proxy
endpoints return **HTTP 429**.

This layers on top of :mod:`ai.enforcement` (which decides whether AI is enabled
at all and which key serves the request). Enterprise is unlimited *but still*
requires a valid org key via the enforcement layer.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from django.utils import timezone


@dataclass
class QuotaStatus:
    """Resolved daily-quota snapshot for a tenant."""

    plan_tier: str
    limit: Optional[int]          # None = unlimited
    used: int
    unlimited: bool
    allowed: bool                 # True when a new request is permitted now

    @property
    def remaining(self) -> Optional[int]:
        if self.unlimited or self.limit is None:
            return None
        return max(self.limit - self.used, 0)

    @property
    def percent_used(self) -> int:
        if self.unlimited or not self.limit:
            return 0
        return min(int(round((self.used / self.limit) * 100)), 100)

    def to_dict(self) -> dict:
        return {
            "plan_tier": self.plan_tier,
            "limit": self.limit,
            "used": self.used,
            "remaining": self.remaining,
            "unlimited": self.unlimited,
            "allowed": self.allowed,
            "percent_used": self.percent_used,
        }


def daily_quota_for(org) -> Optional[int]:
    """
    Return the plan's daily AI quota for ``org``: an int cap, or ``None`` for
    unlimited. Resolved from the matching ``billing.Plan`` (by slug == plan_tier);
    falls back to ``0`` (no AI) when no plan row matches.
    """
    if org is None:
        return 0
    from billing.models import Plan

    plan = Plan.objects.filter(slug=getattr(org, "plan_tier", "")).first()
    if plan is None:
        # Unknown tier → safest default is "no AI".
        return 0
    return plan.ai_daily_quota  # int, or None for unlimited


def usage_today(org) -> int:
    """Count today's successful AI responses for the tenant (local day)."""
    if org is None:
        return 0
    from .models import AIResponse

    today = timezone.localdate()
    return (
        AIResponse.global_objects.filter(
            organization=org,
            status=AIResponse.Status.OK,
            created_at__date=today,
        ).count()
    )


def get_quota_status(org) -> QuotaStatus:
    """Resolve the full :class:`QuotaStatus` for ``org`` right now."""
    tier = getattr(org, "plan_tier", "free") or "free"
    limit = daily_quota_for(org)
    unlimited = limit is None
    used = usage_today(org)
    if unlimited:
        allowed = True
    else:
        allowed = used < limit
    return QuotaStatus(
        plan_tier=tier,
        limit=limit,
        used=used,
        unlimited=unlimited,
        allowed=allowed,
    )


def check_quota(org) -> QuotaStatus:
    """Alias for :func:`get_quota_status` (read-only check before a call)."""
    return get_quota_status(org)
