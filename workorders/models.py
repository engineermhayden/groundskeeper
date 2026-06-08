"""
Work-order domain models for Groundskeeper™ (Step 8).

The work order is the operational heart of the platform. Every maintenance
job is filed against the central **property number** (auto-matched in Step 7),
carries dynamic status/priority/category pulled from the editable
``reference`` tables (never hard-coded enums), captures labor + material cost
lines, before/after media, a realtime comment thread, and an approval
workflow. ``RecurringMaintenanceSchedule`` lets Celery Beat generate work
orders on a cadence (weekly grounds, quarterly HVAC, etc.).

All models are tenant-owned (``TenantScopedModel``) and soft-deletable.
"""
from __future__ import annotations

import builtins

from django.db import models
from django.utils import timezone

from core.models import TenantScopedModel


class RecurringMaintenanceSchedule(TenantScopedModel):
    """
    A cadence that Celery Beat uses to auto-generate work orders.

    The generator (``workorders.tasks.generate_due_work_orders``) walks every
    active schedule whose ``next_run_at`` is due, spawns a fresh ``WorkOrder``
    from the template fields, then advances ``next_run_at`` by the configured
    frequency/interval.
    """

    class Frequency(models.TextChoices):
        DAILY = "daily", "Daily"
        WEEKLY = "weekly", "Weekly"
        MONTHLY = "monthly", "Monthly"
        QUARTERLY = "quarterly", "Quarterly"
        YEARLY = "yearly", "Yearly"

    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.CASCADE,
        related_name="maintenance_schedules",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="maintenance_schedules",
    )

    # Dynamic reference data, template values stamped onto generated orders.
    category = models.ForeignKey(
        "reference.WorkOrderCategory",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recurring_schedules",
    )
    priority = models.ForeignKey(
        "reference.WorkOrderPriority",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recurring_schedules",
    )

    default_assignee = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recurring_schedule_assignments",
    )
    default_vendor = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recurring_schedule_vendor_assignments",
    )

    frequency = models.CharField(
        max_length=20, choices=Frequency.choices, default=Frequency.MONTHLY
    )
    interval = models.PositiveSmallIntegerField(
        default=1, help_text="Repeat every N frequency units (e.g. every 2 weeks)."
    )
    lead_time_days = models.PositiveSmallIntegerField(
        default=0,
        help_text="Generate the work order this many days before it is due.",
    )

    is_active = models.BooleanField(default=True, db_index=True)
    start_on = models.DateField(default=timezone.localdate)
    next_run_at = models.DateTimeField(db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    generated_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["next_run_at", "name"]
        verbose_name = "recurring maintenance schedule"
        verbose_name_plural = "recurring maintenance schedules"

    def __str__(self) -> str:
        return f"{self.name} ({self.get_frequency_display()})"

    def compute_next_run(self, *, base=None):
        """Return the next run datetime after ``base`` (defaults to current)."""
        from datetime import timedelta

        anchor = base or self.next_run_at or timezone.now()
        n = max(self.interval, 1)
        if self.frequency == self.Frequency.DAILY:
            return anchor + timedelta(days=n)
        if self.frequency == self.Frequency.WEEKLY:
            return anchor + timedelta(weeks=n)
        if self.frequency == self.Frequency.MONTHLY:
            return anchor + timedelta(days=30 * n)
        if self.frequency == self.Frequency.QUARTERLY:
            return anchor + timedelta(days=91 * n)
        if self.frequency == self.Frequency.YEARLY:
            return anchor + timedelta(days=365 * n)
        return anchor + timedelta(days=30 * n)


class WorkOrder(TenantScopedModel):
    """A maintenance job filed against a property/unit."""

    class Source(models.TextChoices):
        MANUAL = "manual", "Manual"
        RECURRING = "recurring", "Recurring schedule"
        TENANT_REQUEST = "tenant_request", "Tenant request"
        INSPECTION = "inspection", "Inspection"

    number = models.CharField(max_length=30, blank=True, db_index=True)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="work_orders",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_orders",
    )

    # Dynamic reference data, no hard-coded enums in business logic.
    status = models.ForeignKey(
        "reference.WorkOrderStatus",
        on_delete=models.PROTECT,
        related_name="work_orders",
    )
    priority = models.ForeignKey(
        "reference.WorkOrderPriority",
        on_delete=models.PROTECT,
        related_name="work_orders",
    )
    category = models.ForeignKey(
        "reference.WorkOrderCategory",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_orders",
    )

    requested_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requested_work_orders",
    )
    assignee = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_work_orders",
    )
    vendor = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vendor_work_orders",
    )

    # Approval workflow (dynamic reference status).
    approval_status = models.ForeignKey(
        "reference.ApprovalStatus",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_orders",
    )
    approved_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_work_orders",
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    source = models.CharField(
        max_length=20, choices=Source.choices, default=Source.MANUAL
    )
    recurring_schedule = models.ForeignKey(
        RecurringMaintenanceSchedule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_orders",
    )

    scheduled_for = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    estimated_cost_cents = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "property"]),
        ]

    def __str__(self) -> str:
        return f"{self.number or 'WO'}, {self.title}"

    # -- Cost rollups -------------------------------------------------------
    @builtins.property
    def labor_total_cents(self) -> int:
        total = 0
        for line in self.labor_lines(manager="all_objects").filter(
            deleted_at__isnull=True
        ):
            total += line.line_total_cents
        return total

    @builtins.property
    def material_total_cents(self) -> int:
        total = 0
        for line in self.material_lines(manager="all_objects").filter(
            deleted_at__isnull=True
        ):
            total += line.line_total_cents
        return total

    @builtins.property
    def total_cost_cents(self) -> int:
        return self.labor_total_cents + self.material_total_cents

    def assign_number(self) -> None:
        """Stamp a tenant-sequential work-order number if one is missing."""
        if self.number:
            return
        last = (
            WorkOrder.all_objects.filter(organization_id=self.organization_id)
            .exclude(pk=self.pk)
            .order_by("-id")
            .first()
        )
        seq = 1
        if last and last.number and last.number.startswith("WO-"):
            try:
                seq = int(last.number.split("-")[-1]) + 1
            except (ValueError, IndexError):
                seq = (last.id or 0) + 1
        elif last:
            seq = (last.id or 0) + 1
        self.number = f"WO-{seq:05d}"


class LaborLine(TenantScopedModel):
    """A labor entry (hours × rate) against a work order."""

    work_order = models.ForeignKey(
        WorkOrder, on_delete=models.CASCADE, related_name="labor_lines"
    )
    worker = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="labor_lines",
    )
    description = models.CharField(max_length=255, blank=True)
    hours = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    rate_cents = models.PositiveIntegerField(
        default=0, help_text="Hourly rate in cents."
    )
    performed_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.description or 'Labor'} ({self.hours}h)"

    @property
    def line_total_cents(self) -> int:
        return int(round(float(self.hours) * self.rate_cents))


class MaterialLine(TenantScopedModel):
    """A material/parts entry (quantity × unit cost) against a work order."""

    work_order = models.ForeignKey(
        WorkOrder, on_delete=models.CASCADE, related_name="material_lines"
    )
    description = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=9, decimal_places=2, default=1)
    unit_cost_cents = models.PositiveIntegerField(default=0)
    supplier = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.description} (x{self.quantity})"

    @property
    def line_total_cents(self) -> int:
        return int(round(float(self.quantity) * self.unit_cost_cents))


class WorkOrderComment(TenantScopedModel):
    """A message in the work order's realtime thread.

    ``is_system`` rows are auto-generated audit entries (status changed,
    assignment changed, approved/rejected) that render distinctly in the UI.
    """

    work_order = models.ForeignKey(
        WorkOrder, on_delete=models.CASCADE, related_name="comments"
    )
    author = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_order_comments",
    )
    body = models.TextField()
    is_system = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"Comment on {self.work_order_id}"


class WorkOrderMedia(TenantScopedModel):
    """
    Before/after media attached to a work order.

    This is a lightweight attachment record so field staff can capture
    before/after evidence now; the full unlimited media library + presigned S3
    uploads land in Step 9 (``MediaAsset``). ``phase`` and ``tag`` pull from the
    dynamic reference tables where appropriate.
    """

    class Phase(models.TextChoices):
        BEFORE = "before", "Before"
        DURING = "during", "During"
        AFTER = "after", "After"

    work_order = models.ForeignKey(
        WorkOrder, on_delete=models.CASCADE, related_name="media"
    )
    uploaded_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_order_media",
    )
    phase = models.CharField(
        max_length=10, choices=Phase.choices, default=Phase.BEFORE, db_index=True
    )
    kind = models.ForeignKey(
        "reference.MediaKind",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_order_media",
    )
    file = models.FileField(upload_to="workorders/%Y/%m/", blank=True, null=True)
    external_url = models.URLField(blank=True)
    caption = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["phase", "created_at"]
        verbose_name = "work order media"
        verbose_name_plural = "work order media"

    def __str__(self) -> str:
        return f"{self.get_phase_display()} media on {self.work_order_id}"

    @property
    def url(self):
        if self.file:
            try:
                return self.file.url
            except ValueError:
                return ""
        return self.external_url
