"""
Idempotently seed dynamic reference data (Step 2).

Seeds the v1 launch values for every managed reference table, roles,
permissions, work-order status/priority/category, expense category, invoice
status, media kind/tag, approval status, and billing plans, as ``is_system``
rows. Re-running updates labels/metadata in place (keyed on ``slug``) without
creating duplicates and without clobbering any non-system rows an admin added.

This command is invoked by ``entrypoint.sh`` on every container boot.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from billing.models import Plan
from reference.models import (
    ApprovalStatus,
    ExpenseCategory,
    InvoiceStatus,
    MediaKind,
    MediaTag,
    MileageRate,
    Permission,
    Role,
    WorkOrderCategory,
    WorkOrderPriority,
    WorkOrderStatus,
)

# --------------------------------------------------------------------------
# Launch data (v1 values)
# --------------------------------------------------------------------------
ROLES = [
    ("cfo", "CFO"),
    ("owner", "Owner"),
    ("general-manager", "General Manager"),
    ("property-manager", "Property Manager"),
    ("maintenance-staff", "Maintenance Staff"),
    ("caretaker", "Caretaker"),
    ("vendor", "Vendor"),
]

PERMISSIONS = [
    # (slug, name, category)
    ("manage-organization", "Manage organization", "admin"),
    ("manage-users", "Manage users", "admin"),
    ("manage-reference-data", "Manage reference data", "admin"),
    ("view-billing", "View billing", "billing"),
    ("manage-billing", "Manage billing", "billing"),
    ("view-properties", "View properties", "properties"),
    ("manage-properties", "Manage properties", "properties"),
    ("view-work-orders", "View work orders", "work_orders"),
    ("create-work-orders", "Create work orders", "work_orders"),
    ("manage-work-orders", "Manage work orders", "work_orders"),
    ("approve-work-orders", "Approve work orders", "work_orders"),
    ("view-accounting", "View accounting", "accounting"),
    ("manage-accounting", "Manage accounting", "accounting"),
    ("approve-reimbursements", "Approve reimbursements", "accounting"),
    ("view-reimbursements", "View reimbursements", "accounting"),
    ("manage-reimbursements", "Manage reimbursements", "accounting"),
    ("view-time", "View time & mileage", "time"),
    ("approve-time", "Approve time & mileage", "time"),
    ("log-time", "Log time", "time"),
    ("log-mileage", "Log mileage", "time"),
    ("upload-media", "Upload media", "media"),
    ("use-ai", "Use AI features", "ai"),
]

# Default permission grants per role (slug -> [permission slug, ...]).
# "*" grants every permission. These are seed defaults only; admins may edit
# role/permission assignments at runtime via the CRUD API.
_ALL_PERMS = [slug for slug, _name, _cat in PERMISSIONS]
ROLE_PERMISSIONS = {
    "cfo": "*",
    "owner": "*",
    "general-manager": [
        "manage-users", "view-billing", "view-properties", "manage-properties",
        "view-work-orders", "manage-work-orders", "approve-work-orders",
        "view-accounting", "manage-accounting", "approve-reimbursements",
        "view-reimbursements", "manage-reimbursements", "view-time",
        "approve-time", "log-time", "log-mileage", "upload-media", "use-ai",
    ],
    "property-manager": [
        "view-properties", "manage-properties", "view-work-orders",
        "manage-work-orders", "approve-work-orders", "view-accounting",
        "manage-accounting", "approve-reimbursements", "view-reimbursements",
        "manage-reimbursements", "view-time", "approve-time", "log-time",
        "log-mileage", "upload-media", "use-ai",
    ],
    "maintenance-staff": [
        "view-properties", "view-work-orders", "manage-work-orders",
        "view-reimbursements", "manage-reimbursements",
        "log-time", "log-mileage", "upload-media", "use-ai",
    ],
    "caretaker": [
        "view-properties", "view-work-orders", "create-work-orders",
        "view-reimbursements", "manage-reimbursements",
        "log-time", "log-mileage", "upload-media",
    ],
    "vendor": [
        "view-work-orders", "create-work-orders", "upload-media",
        "view-reimbursements", "manage-reimbursements",
    ],
}

WORK_ORDER_STATUSES = [
    # (slug, name, color, is_default, is_terminal)
    ("open", "Open", "#3b82f6", True, False),
    ("assigned", "Assigned", "#6366f1", False, False),
    ("in-progress", "In Progress", "#f59e0b", False, False),
    ("on-hold", "On Hold", "#9ca3af", False, False),
    ("completed", "Completed", "#10b981", False, False),
    ("closed", "Closed", "#374151", False, True),
    ("cancelled", "Cancelled", "#ef4444", False, True),
]

WORK_ORDER_PRIORITIES = [
    # (slug, name, color, level, is_default)
    ("low", "Low", "#10b981", 10, False),
    ("normal", "Normal", "#3b82f6", 20, True),
    ("high", "High", "#f59e0b", 30, False),
    ("urgent", "Urgent", "#ef4444", 40, False),
    ("emergency", "Emergency", "#b91c1c", 50, False),
]

WORK_ORDER_CATEGORIES = [
    ("plumbing", "Plumbing"),
    ("electrical", "Electrical"),
    ("hvac", "HVAC"),
    ("appliance", "Appliance"),
    ("general-maintenance", "General Maintenance"),
    ("landscaping", "Landscaping / Grounds"),
    ("painting", "Painting"),
    ("flooring", "Flooring"),
    ("roofing", "Roofing"),
    ("pest-control", "Pest Control"),
    ("cleaning", "Cleaning"),
    ("move-out-turnover", "Move-Out / Turnover"),
    ("inspection", "Inspection"),
    ("other", "Other"),
]

EXPENSE_CATEGORIES = [
    ("materials", "Materials"),
    ("supplies", "Supplies"),
    ("equipment", "Equipment"),
    ("fuel", "Fuel"),
    ("contractor-labor", "Contractor Labor"),
    ("utilities", "Utilities"),
    ("permits-fees", "Permits & Fees"),
    ("travel", "Travel"),
    ("office", "Office"),
    ("other", "Other"),
]

INVOICE_STATUSES = [
    # (slug, name, color, is_default, is_paid)
    ("draft", "Draft", "#9ca3af", True, False),
    ("sent", "Sent", "#3b82f6", False, False),
    ("partial", "Partially Paid", "#f59e0b", False, False),
    ("paid", "Paid", "#10b981", False, True),
    ("overdue", "Overdue", "#ef4444", False, False),
    ("void", "Void", "#374151", False, False),
]

MEDIA_KINDS = [
    ("photo", "Photo"),
    ("video", "Video"),
    ("document", "Document"),
    ("audio", "Audio"),
]

MEDIA_TAGS = [
    # (slug, name, color)
    ("before", "Before", "#f59e0b"),
    ("after", "After", "#10b981"),
    ("damage", "Damage", "#ef4444"),
    ("receipt", "Receipt", "#3b82f6"),
    ("invoice", "Invoice", "#6366f1"),
    ("move-in", "Move-In", "#14b8a6"),
    ("move-out", "Move-Out", "#8b5cf6"),
    ("inspection", "Inspection", "#0ea5e9"),
    ("appliance", "Appliance", "#64748b"),
    ("unit", "Unit", "#475569"),
]

APPROVAL_STATUSES = [
    # (slug, name, color, is_default, is_approved, is_terminal)
    ("pending", "Pending", "#f59e0b", True, False, False),
    ("approved", "Approved", "#10b981", False, True, True),
    ("rejected", "Rejected", "#ef4444", False, False, True),
    ("cancelled", "Cancelled", "#9ca3af", False, False, True),
]

MILEAGE_RATES = [
    # (slug, name, rate_cents_per_mile, is_default)
    ("irs-standard", "IRS Standard Mileage Rate", "70.00", True),
    ("reduced", "Reduced / Local Rate", "45.00", False),
]

# (slug, name, monthly_cents, annual_cents, ai_daily_quota, is_public, features)
PLANS = [
    (
        "free", "Free", 0, 0, 0, True,
        {"properties": 1, "users": 2, "ai": False},
    ),
    (
        "pro", "Pro", 4900, 49000, 25, True,
        {"properties": 10, "users": 10, "ai": True},
    ),
    (
        "premium", "Premium", 9900, 99000, 75, True,
        {"properties": 50, "users": 50, "ai": True},
    ),
    (
        "enterprise", "Enterprise", 0, 0, None, True,
        {"properties": "unlimited", "users": "unlimited", "ai": True, "byok_required": True},
    ),
]


class Command(BaseCommand):
    help = "Idempotently seed dynamic reference data (roles, statuses, plans, ...)."

    @transaction.atomic
    def handle(self, *args, **options):
        created, updated = 0, 0

        def upsert(model, slug, defaults):
            nonlocal created, updated
            defaults = {**defaults, "is_system": True}
            obj, was_created = model.all_objects.update_or_create(
                slug=slug, defaults=defaults
            )
            # Revive any system row that was previously soft-deleted.
            if obj.deleted_at is not None:
                obj.restore()
            created += int(was_created)
            updated += int(not was_created)
            return obj

        for i, (slug, name) in enumerate(ROLES):
            upsert(Role, slug, {"name": name, "sort_order": i})

        for i, (slug, name, category) in enumerate(PERMISSIONS):
            upsert(Permission, slug, {"name": name, "category": category, "sort_order": i})

        for i, (slug, name, color, is_default, is_terminal) in enumerate(WORK_ORDER_STATUSES):
            upsert(WorkOrderStatus, slug, {
                "name": name, "color": color, "is_default": is_default,
                "is_terminal": is_terminal, "sort_order": i,
            })

        for i, (slug, name, color, level, is_default) in enumerate(WORK_ORDER_PRIORITIES):
            upsert(WorkOrderPriority, slug, {
                "name": name, "color": color, "level": level,
                "is_default": is_default, "sort_order": i,
            })

        for i, (slug, name) in enumerate(WORK_ORDER_CATEGORIES):
            upsert(WorkOrderCategory, slug, {"name": name, "sort_order": i})

        for i, (slug, name) in enumerate(EXPENSE_CATEGORIES):
            upsert(ExpenseCategory, slug, {"name": name, "sort_order": i})

        for i, (slug, name, color, is_default, is_paid) in enumerate(INVOICE_STATUSES):
            upsert(InvoiceStatus, slug, {
                "name": name, "color": color, "is_default": is_default,
                "is_paid": is_paid, "sort_order": i,
            })

        for i, (slug, name) in enumerate(MEDIA_KINDS):
            upsert(MediaKind, slug, {"name": name, "sort_order": i})

        for i, (slug, name, color) in enumerate(MEDIA_TAGS):
            upsert(MediaTag, slug, {"name": name, "color": color, "sort_order": i})

        for i, (slug, name, color, is_default, is_approved, is_terminal) in enumerate(APPROVAL_STATUSES):
            upsert(ApprovalStatus, slug, {
                "name": name, "color": color, "is_default": is_default,
                "is_approved": is_approved, "is_terminal": is_terminal,
                "sort_order": i,
            })

        for i, (slug, name, rate, is_default) in enumerate(MILEAGE_RATES):
            upsert(MileageRate, slug, {
                "name": name, "rate_cents_per_mile": rate,
                "is_default": is_default, "sort_order": i,
            })

        for i, (slug, name, monthly, annual, quota, is_public, features) in enumerate(PLANS):
            upsert(Plan, slug, {
                "name": name, "monthly_price_cents": monthly,
                "annual_price_cents": annual, "ai_daily_quota": quota,
                "is_public": is_public, "features": features, "sort_order": i,
            })

        # Wire default role -> permission grants (additive; never clobbers
        # permissions an admin added beyond the seeded defaults).
        perm_by_slug = {p.slug: p for p in Permission.all_objects.all()}
        for role_slug, grant in ROLE_PERMISSIONS.items():
            role = Role.all_objects.filter(slug=role_slug).first()
            if role is None:
                continue
            wanted = _ALL_PERMS if grant == "*" else grant
            perms = [perm_by_slug[s] for s in wanted if s in perm_by_slug]
            existing = set(role.permissions.values_list("slug", flat=True))
            missing = [p for p in perms if p.slug not in existing]
            if missing:
                role.permissions.add(*missing)

        self.stdout.write(
            self.style.SUCCESS(
                f"seed_reference_data: done ({created} created, {updated} updated)."
            )
        )
