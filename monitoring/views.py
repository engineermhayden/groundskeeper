"""
Admin monitoring dashboard API (Step 15).

All endpoints require :class:`~monitoring.permissions.IsDashboardAdmin`. Platform
staff (superuser/``is_staff``) see **every** tenant; an org admin is transparently
scoped to their own organization. Read-heavy analytics power the Chart.js views;
a handful of mutating actions (acknowledge alert, review feedback, toggle user,
mark waitlist contacted, restore trashed row) drive the management tabs.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import timedelta

from django.apps import apps
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Organization, User
from billing.models import PaymentWaitlistEntry, Plan, Subscription

from . import metrics
from .models import Feedback, SubscriptionEvent, SystemHealthSnapshot, UsageAlert
from .permissions import IsDashboardAdmin, is_platform_admin
from .serializers import (
    FeedbackReviewSerializer,
    FeedbackSerializer,
    SubscriptionEventSerializer,
    SystemHealthSnapshotSerializer,
    UsageAlertSerializer,
    UserAdminSerializer,
)


def visible_orgs(user):
    """Organizations the requesting admin may see (all, or just their own)."""
    qs = Organization.all_objects.filter(deleted_at__isnull=True)
    if is_platform_admin(user):
        return qs
    org_id = getattr(user, "organization_id", None)
    return qs.filter(pk=org_id) if org_id else qs.none()


def _scope_qs(qs, user):
    """Scope a tenant-owned queryset to the admin's visible orgs."""
    if is_platform_admin(user):
        return qs
    org_id = getattr(user, "organization_id", None)
    return qs.filter(organization_id=org_id) if org_id else qs.none()


# ---------------------------------------------------------------------------
# Dashboard summary (KPIs)
# ---------------------------------------------------------------------------
class DashboardSummaryView(APIView):
    permission_classes = [IsDashboardAdmin]

    def get(self, request):
        user = request.user
        orgs = visible_orgs(user)
        org_ids = list(orgs.values_list("id", flat=True))

        users_qs = User.objects.all()
        if not is_platform_admin(user):
            users_qs = users_qs.filter(organization_id__in=org_ids)

        subs = Subscription.objects.filter(organization_id__in=org_ids)
        active_subs = subs.filter(
            status__in=[Subscription.Status.ACTIVE, Subscription.Status.TRIALING]
        ).count()

        # 30-day usage roll-up.
        usage = metrics.ai_usage_by_tenant(days=30)
        if not is_platform_admin(user):
            usage = [u for u in usage if u.organization_id in org_ids]
        total_requests = sum(u.requests for u in usage)
        total_cost_cents = sum(u.cost_cents for u in usage)

        pending_feedback = _scope_qs(
            Feedback.objects.filter(status=Feedback.Status.PENDING), user
        ).count()
        open_alerts = _scope_qs(
            UsageAlert.objects.filter(acknowledged=False), user
        ).count()
        waitlist_open = PaymentWaitlistEntry.objects.filter(contacted=False)
        if not is_platform_admin(user):
            waitlist_open = waitlist_open.filter(organization_id__in=org_ids)

        latest_health = SystemHealthSnapshot.objects.first()

        return Response(
            {
                "tenants": orgs.count(),
                "users": users_qs.count(),
                "active_users": users_qs.filter(is_active=True).count(),
                "active_subscriptions": active_subs,
                "mrr_cents": _mrr_cents(subs),
                "ai_requests_30d": total_requests,
                "ai_cost_cents_30d": total_cost_cents,
                "pending_feedback": pending_feedback,
                "open_usage_alerts": open_alerts,
                "waitlist_open": waitlist_open.count(),
                "platform_admin": is_platform_admin(user),
                "health": {
                    "overall_status": latest_health.overall_status if latest_health else "unknown",
                    "checked_at": latest_health.created_at if latest_health else None,
                },
            }
        )


def _mrr_cents(subscriptions) -> int:
    """Monthly recurring revenue from active subscriptions (annual ÷ 12)."""
    total = 0
    for sub in subscriptions.select_related("plan").filter(
        status__in=[Subscription.Status.ACTIVE, Subscription.Status.TRIALING]
    ):
        if not sub.plan_id:
            continue
        price = sub.plan.monthly_price_cents or 0
        if sub.billing_interval == Subscription.Interval.YEAR:
            # Annual plans are still summarized as a monthly figure.
            price = int(round(price))
        total += price
    return total


# ---------------------------------------------------------------------------
# AI usage + cost analytics
# ---------------------------------------------------------------------------
class AIUsageView(APIView):
    permission_classes = [IsDashboardAdmin]

    def get(self, request):
        user = request.user
        days = _int_param(request, "days", 30, lo=1, hi=365)
        org_ids = list(visible_orgs(user).values_list("id", flat=True))

        by_tenant = metrics.ai_usage_by_tenant(days=days)
        if not is_platform_admin(user):
            by_tenant = [u for u in by_tenant if u.organization_id in org_ids]

        org_filter = None
        if not is_platform_admin(user):
            org_filter = getattr(user, "organization", None)
        series = metrics.ai_usage_timeseries(days=min(days, 60), organization=org_filter)

        return Response(
            {
                "cost_per_1k_cents": int(metrics.ai_cost_per_1k() * 100),
                "by_tenant": [
                    {
                        "organization_id": u.organization_id,
                        "organization_name": u.organization_name,
                        "plan_tier": u.plan_tier,
                        "requests": u.requests,
                        "tokens": u.tokens,
                        "cost_cents": u.cost_cents,
                        "errors": u.errors,
                    }
                    for u in by_tenant
                ],
                "timeseries": series,
                "totals": {
                    "requests": sum(u.requests for u in by_tenant),
                    "tokens": sum(u.tokens for u in by_tenant),
                    "cost_cents": sum(u.cost_cents for u in by_tenant),
                },
            }
        )


# ---------------------------------------------------------------------------
# Subscription analytics
# ---------------------------------------------------------------------------
class SubscriptionAnalyticsView(APIView):
    permission_classes = [IsDashboardAdmin]

    def get(self, request):
        user = request.user
        org_ids = list(visible_orgs(user).values_list("id", flat=True))
        subs = Subscription.objects.filter(organization_id__in=org_ids)

        by_status = OrderedDict()
        for row in subs.values("status").annotate(n=Count("id")):
            by_status[row["status"]] = row["n"]

        by_tier = OrderedDict()
        for tier, _label in Organization.PlanTier.choices:
            by_tier[tier] = visible_orgs(user).filter(plan_tier=tier).count()

        # Churn over the trailing 12 weeks from recorded events.
        events = _scope_qs(SubscriptionEvent.objects.all(), user)
        weeks = 12
        start = timezone.localdate() - timedelta(weeks=weeks)
        churn_series = []
        for i in range(weeks):
            wk_start = start + timedelta(weeks=i)
            wk_end = wk_start + timedelta(weeks=1)
            wk_events = events.filter(
                created_at__date__gte=wk_start, created_at__date__lt=wk_end
            )
            churned = sum(1 for e in wk_events if e.is_churn)
            churn_series.append(
                {"week": wk_start.isoformat(), "churned": churned, "events": wk_events.count()}
            )

        recent = SubscriptionEventSerializer(
            events.order_by("-created_at")[:15], many=True
        ).data

        return Response(
            {
                "by_status": by_status,
                "by_tier": by_tier,
                "mrr_cents": _mrr_cents(subs),
                "active": subs.filter(
                    status__in=[Subscription.Status.ACTIVE, Subscription.Status.TRIALING]
                ).count(),
                "churn_series": churn_series,
                "recent_events": recent,
            }
        )


# ---------------------------------------------------------------------------
# System health
# ---------------------------------------------------------------------------
class SystemHealthView(APIView):
    permission_classes = [IsDashboardAdmin]

    def get(self, request):
        live = metrics.system_health()
        recent = SystemHealthSnapshotSerializer(
            SystemHealthSnapshot.objects.all()[:30], many=True
        ).data
        return Response({"live": live, "recent": recent})


# ---------------------------------------------------------------------------
# Subscription events (read-only list)
# ---------------------------------------------------------------------------
class SubscriptionEventViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsDashboardAdmin]
    serializer_class = SubscriptionEventSerializer

    def get_queryset(self):
        return _scope_qs(
            SubscriptionEvent.objects.select_related("organization"), self.request.user
        ).order_by("-created_at")


# ---------------------------------------------------------------------------
# Usage alerts (list + acknowledge)
# ---------------------------------------------------------------------------
class UsageAlertViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsDashboardAdmin]
    serializer_class = UsageAlertSerializer

    def get_queryset(self):
        qs = _scope_qs(
            UsageAlert.objects.select_related("organization"), self.request.user
        )
        if self.request.query_params.get("unacknowledged") == "true":
            qs = qs.filter(acknowledged=False)
        return qs.order_by("-created_at")

    @action(detail=True, methods=["post"], url_path="acknowledge")
    def acknowledge(self, request, pk=None):
        alert = self.get_object()
        alert.acknowledge(request.user)
        return Response(self.get_serializer(alert).data)


# ---------------------------------------------------------------------------
# User management
# ---------------------------------------------------------------------------
class UserAdminViewSet(viewsets.ViewSet):
    permission_classes = [IsDashboardAdmin]

    def _qs(self, request):
        qs = User.objects.select_related("organization", "role").order_by("email")
        if not is_platform_admin(request.user):
            qs = qs.filter(organization_id=getattr(request.user, "organization_id", None))
        return qs

    def list(self, request):
        qs = self._qs(request)
        search = request.query_params.get("q", "").strip()
        if search:
            qs = qs.filter(Q(email__icontains=search) | Q(first_name__icontains=search) | Q(last_name__icontains=search))
        return Response(UserAdminSerializer(qs[:500], many=True).data)

    def partial_update(self, request, pk=None):
        try:
            target = self._qs(request).get(pk=pk)
        except User.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)

        # Guard: don't let an admin disable their own account by accident.
        if "is_active" in request.data:
            new_active = bool(request.data["is_active"])
            if target.id == request.user.id and not new_active:
                return Response(
                    {"detail": "You cannot deactivate your own account."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            target.is_active = new_active

        if "role" in request.data and request.data["role"]:
            from reference.models import Role

            role = Role.objects.filter(pk=request.data["role"]).first()
            if role is not None:
                target.role = role

        # Only platform staff may toggle staff status or change tenant/tier.
        if is_platform_admin(request.user):
            if "is_staff" in request.data:
                target.is_staff = bool(request.data["is_staff"])
            if "plan_tier" in request.data and target.organization_id:
                tier = request.data["plan_tier"]
                if tier in dict(Organization.PlanTier.choices):
                    org = target.organization
                    org.plan_tier = tier
                    org.save(update_fields=["plan_tier"])

        target.save()
        return Response(UserAdminSerializer(target).data)


# ---------------------------------------------------------------------------
# Feedback pipeline
# ---------------------------------------------------------------------------
class FeedbackViewSet(viewsets.ModelViewSet):
    """Admin moderation + author submission for user reviews."""

    serializer_class = FeedbackSerializer

    def get_permissions(self):
        # Submitting / listing your own feedback only needs authentication;
        # everything else is admin-gated.
        from rest_framework.permissions import IsAuthenticated

        if self.action in {"create", "mine", "approved"}:
            return [IsAuthenticated()]
        return [IsDashboardAdmin()]

    def get_queryset(self):
        qs = Feedback.objects.select_related("organization", "user")
        if self.action in {"list", "retrieve"}:
            qs = _scope_qs(qs, self.request.user)
            status_f = self.request.query_params.get("status")
            if status_f:
                qs = qs.filter(status=status_f)
        return qs.order_by("-created_at")

    def perform_create(self, serializer):
        user = self.request.user
        serializer.save(
            organization=getattr(user, "organization", None),
            user=user,
            status=Feedback.Status.PENDING,
        )

    @action(detail=False, methods=["get"], url_path="mine")
    def mine(self, request):
        qs = Feedback.objects.filter(user=request.user).order_by("-created_at")
        return Response(self.get_serializer(qs, many=True).data)

    @action(detail=False, methods=["get"], url_path="approved")
    def approved(self, request):
        qs = (
            Feedback.objects.filter(status=Feedback.Status.APPROVED)
            .order_by("-is_featured", "-created_at")[:24]
        )
        return Response(self.get_serializer(qs, many=True).data)

    @action(detail=True, methods=["post"], url_path="review")
    def review(self, request, pk=None):
        obj = self.get_object()
        serializer = FeedbackReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        obj.review(
            status=data["status"],
            reviewer=request.user,
            notes=data.get("admin_notes", ""),
        )
        if "is_featured" in data:
            obj.is_featured = data["is_featured"]
            obj.save(update_fields=["is_featured", "updated_at"])
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"], url_path="feature")
    def feature(self, request, pk=None):
        obj = self.get_object()
        obj.is_featured = not obj.is_featured
        obj.save(update_fields=["is_featured", "updated_at"])
        return Response(self.get_serializer(obj).data)


# ---------------------------------------------------------------------------
# Payment waitlist
# ---------------------------------------------------------------------------
class WaitlistViewSet(viewsets.ViewSet):
    permission_classes = [IsDashboardAdmin]

    def _qs(self, request):
        qs = PaymentWaitlistEntry.objects.select_related(
            "organization", "requested_plan"
        ).order_by("-created_at")
        if not is_platform_admin(request.user):
            qs = qs.filter(organization_id=getattr(request.user, "organization_id", None))
        return qs

    def list(self, request):
        rows = self._qs(request)
        if request.query_params.get("open") == "true":
            rows = rows.filter(contacted=False)
        data = [
            {
                "id": e.id,
                "email": e.email,
                "organization_name": e.organization.name if e.organization_id else "",
                "requested_plan": e.requested_plan.name if e.requested_plan_id else e.requested_plan_slug,
                "billing_interval": e.billing_interval,
                "note": e.note,
                "contacted": e.contacted,
                "created_at": e.created_at,
            }
            for e in rows[:500]
        ]
        return Response(data)

    @action(detail=True, methods=["post"], url_path="contacted")
    def mark_contacted(self, request, pk=None):
        try:
            entry = self._qs(request).get(pk=pk)
        except PaymentWaitlistEntry.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        entry.contacted = bool(request.data.get("contacted", True))
        entry.save(update_fields=["contacted", "updated_at"])
        return Response({"id": entry.id, "contacted": entry.contacted})


# ---------------------------------------------------------------------------
# Trash / restore (cross-model soft-deleted rows)
# ---------------------------------------------------------------------------
# Models exposed in the dashboard trash, keyed by a stable slug.
TRASH_MODELS = {
    "properties.Property": "Property",
    "properties.Unit": "Unit",
    "workorders.WorkOrder": "Work order",
    "timetracking.TimeEntry": "Time entry",
    "accounting.Expense": "Expense",
    "medialib.MediaAsset": "Media asset",
    "monitoring.Feedback": "Feedback",
}


class TrashView(APIView):
    permission_classes = [IsDashboardAdmin]

    def get(self, request):
        user = request.user
        out = []
        for label, friendly in TRASH_MODELS.items():
            app_label, model_name = label.split(".")
            try:
                model = apps.get_model(app_label, model_name)
            except LookupError:
                continue
            manager = getattr(model, "all_objects", None)
            if manager is None:
                continue
            qs = manager.filter(deleted_at__isnull=False)
            if not is_platform_admin(user) and _has_org_field(model):
                qs = qs.filter(organization_id=getattr(user, "organization_id", None))
            for obj in qs.order_by("-deleted_at")[:50]:
                out.append(
                    {
                        "model": label,
                        "model_label": friendly,
                        "id": obj.pk,
                        "label": str(obj)[:120],
                        "deleted_at": getattr(obj, "deleted_at", None),
                    }
                )
        out.sort(key=lambda r: (r["deleted_at"] is None, r["deleted_at"]), reverse=True)
        return Response(out)

    def post(self, request):
        """Restore a single soft-deleted row: {model, id}."""
        label = request.data.get("model")
        pk = request.data.get("id")
        if label not in TRASH_MODELS or pk is None:
            return Response(
                {"detail": "Unknown model or id."}, status=status.HTTP_400_BAD_REQUEST
            )
        app_label, model_name = label.split(".")
        model = apps.get_model(app_label, model_name)
        obj = getattr(model, "all_objects").filter(pk=pk).first()
        if obj is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if (
            not is_platform_admin(request.user)
            and _has_org_field(model)
            and obj.organization_id != getattr(request.user, "organization_id", None)
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        if hasattr(obj, "restore"):
            obj.restore()
        return Response({"restored": True, "model": label, "id": pk})


def _has_org_field(model) -> bool:
    return any(f.name == "organization" for f in model._meta.get_fields() if hasattr(f, "name"))


def _int_param(request, name, default, *, lo=None, hi=None):
    try:
        val = int(request.query_params.get(name, default))
    except (TypeError, ValueError):
        return default
    if lo is not None:
        val = max(lo, val)
    if hi is not None:
        val = min(hi, val)
    return val
