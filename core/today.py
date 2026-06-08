"""
Role-specific "Today" dashboard (Step 16).

A single tenant-scoped endpoint that assembles a personalised at-a-glance
summary for whoever is signed in. The shape of the payload adapts to the
viewer's role/permissions, a Property Manager sees pending approvals and the
day's work orders, a maintenance tech sees their assigned jobs and open shift,
a CFO/Owner sees portfolio + billing health, etc.

Everything is best-effort and defensive: a missing app, table, or field never
500s the dashboard, the affected card simply degrades to empty.
"""
from __future__ import annotations

from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsActiveOrgMember


def _has(user, *slugs) -> bool:
    """True if the user is a superuser or holds any of the given permissions."""
    if getattr(user, "is_superuser", False):
        return True
    check = getattr(user, "has_role_permission", None)
    if not callable(check):
        return False
    return any(check(s) for s in slugs)


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # pragma: no cover - defensive against boot/migration races
        return default


def _greeting(now) -> str:
    h = timezone.localtime(now).hour
    if h < 12:
        return "Good morning"
    if h < 18:
        return "Good afternoon"
    return "Good evening"


def _my_work_orders(user):
    """Open work orders assigned to (or vendored to) the viewer."""
    from workorders.models import WorkOrder

    qs = (
        WorkOrder.objects.select_related("status", "priority", "property")
        .filter(status__is_terminal=False)
        .order_by("due_at", "-created_at")
    )
    # Managers see the whole tenant; everyone else sees only their own jobs.
    if not _has(user, "manage-work-orders", "approve-work-orders"):
        from django.db.models import Q

        qs = qs.filter(Q(assignee=user) | Q(vendor=user) | Q(requester=user))
    return qs


def _serialize_wo(wo, now):
    due = getattr(wo, "due_at", None)
    return {
        "id": wo.id,
        "number": getattr(wo, "number", "") or f"WO-{wo.id}",
        "title": wo.title,
        "status": getattr(getattr(wo, "status", None), "name", "") or "",
        "status_color": getattr(getattr(wo, "status", None), "color", "") or "",
        "priority": getattr(getattr(wo, "priority", None), "name", "") or "",
        "property": getattr(getattr(wo, "property", None), "property_number", "") or "",
        "due_at": due.isoformat() if due else None,
        "overdue": bool(due and due < now),
        "url": f"/app/work-orders/{wo.id}/",
    }


class TodayDashboardView(APIView):
    """GET /api/today/, personalised, role-aware daily summary."""

    permission_classes = [IsAuthenticated, IsActiveOrgMember]

    def get(self, request):
        user = request.user
        now = timezone.now()
        today = timezone.localdate(now)

        org = getattr(user, "organization", None)
        role = getattr(getattr(user, "role", None), "name", "") or "Team member"

        cards = []
        stats = []
        actions = []

        # --- Work orders -------------------------------------------------
        wo_qs = _safe(lambda: list(_my_work_orders(user)[:40]), []) or []
        open_wos = [_serialize_wo(w, now) for w in wo_qs]
        overdue = [w for w in open_wos if w["overdue"]]
        due_today = [
            w for w in open_wos
            if w["due_at"] and w["due_at"][:10] == today.isoformat()
        ]
        if _has(user, "view-work-orders", "manage-work-orders"):
            stats.append({"label": "Open work orders", "value": len(open_wos), "icon": "🛠️"})
            if overdue:
                stats.append({"label": "Overdue", "value": len(overdue), "icon": "⏰", "tone": "warn"})
            cards.append({
                "key": "work_orders",
                "title": "Your work orders",
                "subtitle": "Open jobs assigned to you" if not _has(user, "manage-work-orders") else "Open jobs across the portfolio",
                "kind": "work_orders",
                "items": (overdue + due_today + open_wos)[:8],
                "empty": "No open work orders. Nice and quiet. ✅",
                "link": {"label": "All work orders", "href": "/app/work-orders/"},
            })

        # --- Pending approvals (managers) --------------------------------
        if _has(user, "approve-work-orders", "approve-reimbursements", "approve-time"):
            pending = _safe(lambda: WO_pending(user), {"work_orders": 0, "reimbursements": 0, "time": 0}) or {}
            total = sum(v for v in pending.values() if isinstance(v, int))
            stats.append({"label": "Awaiting your approval", "value": total, "icon": "✅", "tone": "warn" if total else None})
            cards.append({
                "key": "approvals",
                "title": "Pending approvals",
                "subtitle": "Items waiting on your sign-off",
                "kind": "approvals",
                "items": [
                    {"label": "Work orders", "value": pending.get("work_orders", 0), "href": "/app/work-orders/"},
                    {"label": "Reimbursements", "value": pending.get("reimbursements", 0), "href": "/app/time/"},
                    {"label": "Time entries", "value": pending.get("time", 0), "href": "/app/time/"},
                ],
                "empty": "Your approval queue is clear. 🎉",
                "link": None,
            })

        # --- My open shift / time ----------------------------------------
        if _has(user, "log-time", "approve-time"):
            open_shift = _safe(lambda: open_time_entry(user), None)
            cards.append({
                "key": "shift",
                "title": "Time & attendance",
                "subtitle": "Clock in/out and log mileage",
                "kind": "shift",
                "open_shift": open_shift,
                "items": [],
                "empty": "You're clocked out.",
                "link": {"label": "Time tracking", "href": "/app/time/"},
            })

        # --- Unread messages / notifications -----------------------------
        unread_notif = _safe(lambda: unread_notifications(user), 0) or 0
        stats.append({"label": "Unread alerts", "value": unread_notif, "icon": "🔔"})

        # --- Portfolio / billing (owners & finance) ----------------------
        if _has(user, "manage-properties", "view-accounting", "manage-billing") or getattr(user, "is_org_admin", False):
            portfolio = _safe(lambda: portfolio_snapshot(), {}) or {}
            for label, value, icon in [
                ("Properties", portfolio.get("properties", 0), "🏢"),
                ("Units", portfolio.get("units", 0), "🚪"),
                ("Active tenancies", portfolio.get("tenancies", 0), "🔑"),
            ]:
                stats.append({"label": label, "value": value, "icon": icon})
            cards.append({
                "key": "portfolio",
                "title": "Portfolio at a glance",
                "subtitle": "Your real estate footprint",
                "kind": "stat_grid",
                "items": [
                    {"label": "Properties", "value": portfolio.get("properties", 0), "href": "/app/properties/"},
                    {"label": "Units", "value": portfolio.get("units", 0), "href": "/app/properties/"},
                    {"label": "Active tenancies", "value": portfolio.get("tenancies", 0), "href": "/app/properties/"},
                    {"label": "Open work orders", "value": len(open_wos), "href": "/app/work-orders/"},
                ],
                "empty": "No properties yet, add your first property to get started.",
                "link": {"label": "Manage portfolio", "href": "/app/properties/"},
            })

        # --- Quick actions tailored to the role --------------------------
        action_map = [
            ("view-work-orders", "New work order", "/app/work-orders/", "🛠️"),
            ("upload-media", "Upload photos", "/app/media/", "📷"),
            ("log-time", "Clock in / mileage", "/app/time/", "📍"),
            ("view-accounting", "Add expense", "/app/accounting/", "🧾"),
            (None, "Open messages", "/app/messages/", "💬"),
            ("use-ai", "Ask the AI assistant", "/app/ai/", "🤖"),
        ]
        for perm, label, href, icon in action_map:
            if perm is None or _has(user, perm):
                actions.append({"label": label, "href": href, "icon": icon})

        return Response({
            "greeting": _greeting(now),
            "name": getattr(user, "display_name", None) or user.get_short_name() or user.email,
            "role": role,
            "organization": getattr(org, "name", "") if org else "",
            "date": today.isoformat(),
            "stats": stats,
            "cards": cards,
            "actions": actions,
        })


# ---------------------------------------------------------------------------
# Defensive data helpers (kept module-level so a failure is isolated per card)
# ---------------------------------------------------------------------------
def WO_pending(user):
    out = {"work_orders": 0, "reimbursements": 0, "time": 0}
    try:
        from workorders.models import WorkOrder

        out["work_orders"] = WorkOrder.objects.filter(
            approval_status__is_approved=False,
            approval_status__is_terminal=False,
        ).count()
    except Exception:
        pass
    try:
        from timetracking.models import ReimbursementRequest

        out["reimbursements"] = ReimbursementRequest.objects.filter(status="submitted").count()
    except Exception:
        pass
    try:
        from timetracking.models import TimeEntry

        out["time"] = TimeEntry.objects.filter(status="submitted").count()
    except Exception:
        pass
    return out


def open_time_entry(user):
    from timetracking.models import TimeEntry

    entry = (
        TimeEntry.objects.filter(user=user, clock_out_at__isnull=True)
        .order_by("-clock_in_at")
        .first()
    )
    if not entry:
        return None
    return {
        "id": entry.id,
        "clock_in_at": entry.clock_in_at.isoformat() if entry.clock_in_at else None,
        "property": getattr(getattr(entry, "property", None), "property_number", "") or "",
    }


def unread_notifications(user):
    from messaging.models import Notification

    return Notification.objects.filter(recipient=user, is_read=False).count()


def portfolio_snapshot():
    from properties.models import Property, Tenancy, Unit

    return {
        "properties": Property.objects.count(),
        "units": Unit.objects.count(),
        "tenancies": Tenancy.objects.filter(status="active").count(),
    }
