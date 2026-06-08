"""Core views: health check + public splash/landing page."""
from __future__ import annotations

from django.http import JsonResponse
from django.views import View
from django.views.generic import TemplateView


class HealthView(View):
    """Lightweight liveness/readiness probe used by Docker + Nginx."""

    def get(self, request, *args, **kwargs):
        return JsonResponse({"status": "ok", "service": "groundskeeper"})

# ---------------------------------------------------------------------------
# Landing-page content
# ---------------------------------------------------------------------------

# Marketing feature highlights surfaced on the splash page.
FEATURE_HIGHLIGHTS = [
    {
        "icon": "🛠️",
        "title": "Real-time work orders",
        "body": "Channels-powered comment threads, live presence, before/after "
                "media, and one-tap approvals on every job.",
    },
    {
        "icon": "📷",
        "title": "Unlimited photos & video",
        "body": "Capture every unit and repair straight from the field. Direct-"
                "to-S3 uploads, auto-filed by property number. No media caps.",
    },
    {
        "icon": "📍",
        "title": "Time, mileage & reimbursement",
        "body": "PostGIS clock-in/out, mapped mileage at your reference rate, and "
                "payable reimbursement requests with a full approval trail.",
    },
    {
        "icon": "🧾",
        "title": "Accounting & move-out backup",
        "body": "Receipts, invoices, AR/AP, and a permanent digital archive of the "
                "paper move-out file, searchable forever, exportable to QuickBooks.",
    },
    {
        "icon": "💬",
        "title": "Realtime messaging",
        "body": "Scoped chat rooms per work order, property, or unit with mentions, "
                "attachments, typing, read receipts, and push notifications.",
    },
    {
        "icon": "🤖",
        "title": "Gemini AI assist",
        "body": "Auto-extract receipts & invoices, summarize move-outs, and get a "
                "work-order copilot, with per-plan quotas and bring-your-own-key.",
    },
]

# Value-proposition pillars.
VALUE_PILLARS = [
    {
        "stat": "1 platform",
        "label": "Every role, one source of truth",
        "body": "CFO, Owner, GM, Property Manager, Maintenance, Caretaker, and "
                "Vendor all work from the same live data.",
    },
    {
        "stat": "0 lost files",
        "label": "Permanent digital backup",
        "body": "The paper move-out file becomes a searchable archive, photos, "
                "videos, and receipts filed against the right property number.",
    },
    {
        "stat": "Real-time",
        "label": "Built on Channels & PostGIS",
        "body": "WebSocket work-order threads, presence, and geolocated time & "
                "mileage, multi-tenant and isolated by design.",
    },
]

# Approved customer reviews (curated/moderated testimonials).
APPROVED_REVIEWS = [
    {
        "quote": "Move-out season used to mean filing cabinets full of paper. Now "
                 "every photo and receipt is one search away, tied to the unit.",
        "name": "Dana Whitfield",
        "title": "CFO, Costello Property Management",
        "initials": "DW",
        "rating": 5,
    },
    {
        "quote": "My maintenance crew uploads before/after photos from their phones "
                 "and the work order updates in real time. Approvals take seconds.",
        "name": "Marcus Bell",
        "title": "General Manager",
        "initials": "MB",
        "rating": 5,
    },
    {
        "quote": "Mileage and reimbursements used to be a monthly headache. The "
                 "mapped routes and approval flow paid for themselves immediately.",
        "name": "Priya Raman",
        "title": "Property Manager",
        "initials": "PR",
        "rating": 5,
    },
]

# Footer legal links.
LEGAL_LINKS = [
    {"label": "Privacy Policy", "href": "/legal/privacy/"},
    {"label": "Terms of Service", "href": "/legal/terms/"},
    {"label": "Acceptable Use", "href": "/legal/acceptable-use/"},
    {"label": "Cookie Policy", "href": "/legal/cookies/"},
]


def _format_price(cents: int) -> str:
    """Render integer cents as a clean USD string (no trailing .00)."""
    dollars = cents / 100
    if dollars == int(dollars):
        return f"{int(dollars):,}"
    return f"{dollars:,.2f}"


class HomeView(TemplateView):
    """Public, professional Groundskeeper™ splash / landing page."""

    template_name = "home.html"

    # Curated, ordered feature bullets per plan for the pricing matrix.
    PLAN_FEATURE_LINES = {
        "free": [
            ("1 property", True),
            ("2 team members", True),
            ("Work orders & media", True),
            ("Realtime messaging", True),
            ("AI assistant", False),
            ("Priority support", False),
        ],
        "pro": [
            ("Up to 10 properties", True),
            ("Up to 10 team members", True),
            ("Work orders & unlimited media", True),
            ("Time, mileage & reimbursement", True),
            ("25 AI requests / day", True),
            ("Priority support", False),
        ],
        "premium": [
            ("Up to 50 properties", True),
            ("Up to 50 team members", True),
            ("Everything in Pro", True),
            ("Accounting & move-out archive", True),
            ("75 AI requests / day", True),
            ("Priority support", True),
        ],
        "enterprise": [
            ("Unlimited properties", True),
            ("Unlimited team members", True),
            ("Everything in Premium", True),
            ("Unlimited AI (bring-your-own-key)", True),
            ("Dedicated onboarding & SLA", True),
            ("Premium support", True),
        ],
    }

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)

        # Drive the pricing matrix from the CRUD-managed Plan records so the
        # marketing page never drifts from billing. Fall back gracefully if the
        # billing app/table is unavailable (e.g. pre-migration).
        plans = []
        try:
            from billing.models import Plan

            qs = Plan.objects.filter(is_public=True, is_active=True).order_by(
                "sort_order", "monthly_price_cents"
            )
            for plan in qs:
                slug = plan.slug
                is_enterprise = slug == "enterprise" or plan.ai_daily_quota is None and plan.monthly_price_cents == 0 and slug != "free"
                is_free = plan.monthly_price_cents == 0 and not is_enterprise
                plans.append({
                    "slug": slug,
                    "name": plan.name,
                    "description": plan.description,
                    "monthly_price": _format_price(plan.monthly_price_cents),
                    "annual_price": _format_price(plan.annual_price_cents),
                    "monthly_cents": plan.monthly_price_cents,
                    "is_free": is_free,
                    "is_enterprise": is_enterprise,
                    "featured": slug == "premium",
                    "features": self.PLAN_FEATURE_LINES.get(
                        slug,
                        [(k, bool(v)) for k, v in (plan.features or {}).items()],
                    ),
                })
        except Exception:  # pragma: no cover - defensive for boot ordering
            plans = []

        ctx.update(
            {
                "feature_highlights": FEATURE_HIGHLIGHTS,
                "value_pillars": VALUE_PILLARS,
                "reviews": APPROVED_REVIEWS,
                "legal_links": LEGAL_LINKS,
                "plans": plans,
                "sales_email": "sales@groundskeeper.app",
            }
        )
        return ctx


# ---------------------------------------------------------------------------
# Step 16, PWA (service worker) + role-specific "Today" dashboard shell
# ---------------------------------------------------------------------------
from django.contrib.auth.views import redirect_to_login  # noqa: E402
from django.template.loader import render_to_string  # noqa: E402
from django.http import HttpResponse  # noqa: E402


class ServiceWorkerView(View):
    """
    Serve the PWA service worker from the site root so it can control the
    whole origin (a worker under ``/static/`` would be scoped to ``/static/``).
    Rendered from the ``sw.js`` template and tagged with ``Service-Worker-Allowed``.
    """

    def get(self, request, *args, **kwargs):
        body = render_to_string("pwa/sw.js")
        resp = HttpResponse(body, content_type="application/javascript")
        resp["Service-Worker-Allowed"] = "/"
        resp["Cache-Control"] = "no-cache"
        return resp


class OfflineView(TemplateView):
    """Static fallback page served by the service worker when offline."""

    template_name = "pwa/offline.html"


class TodayView(TemplateView):
    """Authenticated role-specific 'Today' dashboard shell."""

    template_name = "core/today.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# Public legal / policy pages (linked from the marketing footer)
# ---------------------------------------------------------------------------

# Shared, human-readable revision date for the policy suite.
LEGAL_LAST_UPDATED = "May 1, 2026"


class LegalPageView(TemplateView):
    """Base view for the public legal/policy pages.

    Subclasses set ``template_name`` and ``page_title``. Each page shares the
    company/contact context and a common "last updated" date so the suite
    stays consistent.
    """

    page_title = "Legal"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(
            {
                "page_title": self.page_title,
                "last_updated": LEGAL_LAST_UPDATED,
                "company_name": "Hayden-Fisher Technologies Inc.",
                "product_name": "Groundskeeper™",
                "privacy_email": "privacy@groundskeeper.app",
                "legal_email": "legal@groundskeeper.app",
                "support_email": "support@groundskeeper.app",
                "legal_links": LEGAL_LINKS,
            }
        )
        return ctx


class PrivacyPolicyView(LegalPageView):
    template_name = "legal/privacy.html"
    page_title = "Privacy Policy"


class TermsOfServiceView(LegalPageView):
    template_name = "legal/terms.html"
    page_title = "Terms of Service"


class AcceptableUseView(LegalPageView):
    template_name = "legal/acceptable_use.html"
    page_title = "Acceptable Use Policy"


class CookiePolicyView(LegalPageView):
    template_name = "legal/cookies.html"
    page_title = "Cookie Policy"

