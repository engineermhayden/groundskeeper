"""
Aggregation, AI-cost estimation, and system-health helpers (Step 15).

Pure functions consumed by both the Celery monitors and the dashboard API so
the two never drift. AI cost is estimated from token usage at a configurable
per-1K-token rate (``settings.AI_COST_PER_1K_TOKENS``); there is no live billing
call, Gemini cost is derived from the persisted ``ai.AIResponse`` token counts.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Optional

from django.conf import settings
from django.db.models import Count, Sum
from django.utils import timezone


# Default blended Gemini Flash rate (USD per 1K tokens). Overridable via env.
DEFAULT_AI_COST_PER_1K = "0.0004"


def ai_cost_per_1k() -> Decimal:
    raw = getattr(settings, "AI_COST_PER_1K_TOKENS", None) or DEFAULT_AI_COST_PER_1K
    try:
        return Decimal(str(raw))
    except Exception:  # pragma: no cover - defensive
        return Decimal(DEFAULT_AI_COST_PER_1K)


def estimate_cost_cents(total_tokens: int) -> int:
    """Estimate the cost (in integer cents) for ``total_tokens``."""
    if not total_tokens:
        return 0
    dollars = (Decimal(total_tokens) / Decimal(1000)) * ai_cost_per_1k()
    return int((dollars * 100).quantize(Decimal("1")))


# ---------------------------------------------------------------------------
# AI usage / cost aggregation
# ---------------------------------------------------------------------------
@dataclass
class TenantAIUsage:
    organization_id: int
    organization_name: str
    plan_tier: str
    requests: int
    tokens: int
    cost_cents: int
    errors: int


def ai_usage_by_tenant(days: int = 30):
    """Per-tenant AI usage + estimated cost over the trailing ``days`` window."""
    from ai.models import AIResponse
    from accounts.models import Organization

    since = timezone.now() - timedelta(days=days)
    rows = (
        AIResponse.all_objects.filter(created_at__gte=since, deleted_at__isnull=True)
        .values("organization_id")
        .annotate(
            requests=Count("id"),
            tokens=Sum("total_tokens"),
            errors=Count("id", filter=models_q_error()),
        )
    )
    org_names = {
        o.pk: (o.name, o.plan_tier)
        for o in Organization.all_objects.all()
    }
    out: list[TenantAIUsage] = []
    for r in rows:
        name, tier = org_names.get(r["organization_id"], ("(unknown)", ""))
        tokens = r["tokens"] or 0
        out.append(
            TenantAIUsage(
                organization_id=r["organization_id"],
                organization_name=name,
                plan_tier=tier,
                requests=r["requests"],
                tokens=tokens,
                cost_cents=estimate_cost_cents(tokens),
                errors=r["errors"],
            )
        )
    out.sort(key=lambda u: u.cost_cents, reverse=True)
    return out


def models_q_error():
    from django.db.models import Q

    from ai.models import AIResponse

    return Q(status=AIResponse.Status.ERROR)


def ai_usage_timeseries(days: int = 14, organization=None):
    """Daily request count + estimated cost for a stacked/line chart."""
    from ai.models import AIResponse

    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    qs = AIResponse.all_objects.filter(
        created_at__date__gte=start, deleted_at__isnull=True
    )
    if organization is not None:
        qs = qs.filter(organization=organization)
    buckets: dict[str, dict] = {}
    for i in range(days):
        d = start + timedelta(days=i)
        buckets[d.isoformat()] = {"date": d.isoformat(), "requests": 0, "tokens": 0}
    for row in (
        qs.values("created_at__date")
        .annotate(requests=Count("id"), tokens=Sum("total_tokens"))
        .order_by("created_at__date")
    ):
        key = row["created_at__date"].isoformat()
        if key in buckets:
            buckets[key]["requests"] = row["requests"]
            buckets[key]["tokens"] = row["tokens"] or 0
    series = list(buckets.values())
    for b in series:
        b["cost_cents"] = estimate_cost_cents(b["tokens"])
    return series


# ---------------------------------------------------------------------------
# System health
# ---------------------------------------------------------------------------
@dataclass
class ComponentHealth:
    name: str
    status: str          # ok | warn | down
    latency_ms: int
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "latency_ms": self.latency_ms,
            "detail": self.detail,
        }


def _check_database() -> ComponentHealth:
    from django.db import connection

    start = time.monotonic()
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("database", "ok", ms, "PostgreSQL reachable")
    except Exception as exc:  # pragma: no cover - failure path
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("database", "down", ms, str(exc)[:200])


def _check_cache_redis() -> ComponentHealth:
    """Probe the Channels/Celery Redis via the channel layer backend."""
    start = time.monotonic()
    try:
        import redis  # type: ignore

        url = getattr(settings, "CELERY_BROKER_URL", "") or "redis://redis:6379/1"
        client = redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("redis", "ok", ms, "Redis reachable")
    except Exception as exc:
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("redis", "down", ms, str(exc)[:200])


def _check_celery() -> ComponentHealth:
    start = time.monotonic()
    try:
        from groundskeeper.celery import app as celery_app

        replies = celery_app.control.ping(timeout=1.5)
        ms = int((time.monotonic() - start) * 1000)
        if replies:
            workers = ", ".join(sorted(k for r in replies for k in r.keys()))
            return ComponentHealth("celery", "ok", ms, f"Workers: {workers}")
        return ComponentHealth("celery", "warn", ms, "No workers responded to ping")
    except Exception as exc:
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("celery", "warn", ms, str(exc)[:200])


def _check_storage() -> ComponentHealth:
    start = time.monotonic()
    use_s3 = bool(getattr(settings, "USE_S3", False))
    if not use_s3:
        return ComponentHealth("storage", "ok", 0, "Local filesystem storage")
    try:
        from medialib import s3

        s3.ensure_bucket()
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("storage", "ok", ms, "Object storage reachable")
    except Exception as exc:
        ms = int((time.monotonic() - start) * 1000)
        return ComponentHealth("storage", "warn", ms, str(exc)[:200])


def system_health() -> dict:
    """Run all component probes and return a roll-up dict."""
    components = [
        _check_database(),
        _check_cache_redis(),
        _check_celery(),
        _check_storage(),
    ]
    statuses = {c.status for c in components}
    if "down" in statuses:
        overall = "down"
    elif "warn" in statuses:
        overall = "warn"
    else:
        overall = "ok"
    return {
        "overall_status": overall,
        "checked_at": timezone.now().isoformat(),
        "components": {c.name: c.to_dict() for c in components},
    }
