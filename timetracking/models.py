"""
Time, Mileage & Reimbursement models for Groundskeeper™ (Step 11).

Three tenant-owned domains, each soft-deletable and auto-filed against the
central **property number** (Step 7 auto-matching):

* **TimeEntry**, a worker's clock-in / clock-out shift with PostGIS capture
  points for where they clocked in and out, an optional break, an optional
  hourly rate, and a draft → submitted → approved/rejected → paid approval
  workflow.
* **MileageLog**, a reimbursable trip with PostGIS start/end points and an
  optional PostGIS ``route`` LineString. The **rate-per-mile comes from the
  editable ``reference.MileageRate`` table** (snapshotted onto the log so
  historical amounts stay correct), and the payable amount is computed from
  distance × rate. Same approval workflow.
* **ReimbursementRequest** + **ReimbursementLineItem**, the new payable bundle
  that gathers **approved expenses** (``accounting.Expense``), **mileage logs**,
  and **out-of-pocket receipts** (line items with attached media) into a single
  request routed to an **approver** and carrying a **payout reference** once
  paid.

No status enums live in business logic that belong in reference data; the
mileage rate in particular is always read from ``reference.MileageRate``.
"""
from __future__ import annotations

import builtins
from decimal import Decimal

from django.contrib.gis.db import models as gis_models
from django.db import models

from core.models import TenantScopedModel


class ApprovalWorkflow(models.TextChoices):
    """Shared draft → paid approval lifecycle for payable records."""

    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    PAID = "paid", "Paid"


class TimeEntry(TenantScopedModel):
    """A worker's clock-in/clock-out shift with PostGIS capture points."""

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="time_entries",
    )
    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="time_entries",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="time_entries",
    )
    work_order = models.ForeignKey(
        "workorders.WorkOrder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="time_entries",
    )

    clock_in_at = models.DateTimeField()
    clock_out_at = models.DateTimeField(null=True, blank=True)

    # PostGIS clock-in/out capture points (lng/lat).
    clock_in_location = gis_models.PointField(
        geography=True, null=True, blank=True
    )
    clock_out_location = gis_models.PointField(
        geography=True, null=True, blank=True
    )

    break_minutes = models.PositiveIntegerField(default=0)
    hourly_rate_cents = models.PositiveIntegerField(default=0)

    status = models.CharField(
        max_length=12,
        choices=ApprovalWorkflow.choices,
        default=ApprovalWorkflow.DRAFT,
        db_index=True,
    )

    notes = models.TextField(blank=True)

    submitted_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_time_entries",
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_time_entries",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-clock_in_at", "-created_at"]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "user"]),
            models.Index(fields=["organization", "property"]),
            models.Index(fields=["organization", "clock_in_at"]),
        ]

    def __str__(self) -> str:
        return f"Time {self.user_id} @ {self.property_id} ({self.status})"

    @builtins.property
    def duration_minutes(self) -> int:
        """Worked minutes between clock-in and clock-out, minus breaks."""
        if not self.clock_out_at or not self.clock_in_at:
            return 0
        delta = (self.clock_out_at - self.clock_in_at).total_seconds() / 60.0
        worked = int(round(delta)) - (self.break_minutes or 0)
        return max(worked, 0)

    @builtins.property
    def is_open(self) -> bool:
        return self.clock_out_at is None

    @builtins.property
    def amount_cents(self) -> int:
        """Payable labor amount = worked hours × hourly rate."""
        if not self.hourly_rate_cents:
            return 0
        return int(round(self.duration_minutes / 60.0 * self.hourly_rate_cents))


class MileageLog(TenantScopedModel):
    """A reimbursable trip with a PostGIS route and a reference rate-per-mile."""

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="mileage_logs",
    )
    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="mileage_logs",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mileage_logs",
    )
    work_order = models.ForeignKey(
        "workorders.WorkOrder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mileage_logs",
    )

    trip_date = models.DateField(db_index=True)
    purpose = models.CharField(max_length=255, blank=True)

    # PostGIS start/end points + optional driven route.
    start_location = gis_models.PointField(geography=True, null=True, blank=True)
    end_location = gis_models.PointField(geography=True, null=True, blank=True)
    route = gis_models.LineStringField(geography=True, null=True, blank=True)

    start_address = models.CharField(max_length=255, blank=True)
    end_address = models.CharField(max_length=255, blank=True)

    distance_miles = models.DecimalField(
        max_digits=8, decimal_places=2, default=0
    )

    # Rate-per-mile comes from the editable reference table; a snapshot of the
    # rate at log time is stored so historical totals never drift.
    rate = models.ForeignKey(
        "reference.MileageRate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mileage_logs",
    )
    rate_cents_per_mile = models.DecimalField(
        max_digits=8, decimal_places=2, default=0
    )

    status = models.CharField(
        max_length=12,
        choices=ApprovalWorkflow.choices,
        default=ApprovalWorkflow.DRAFT,
        db_index=True,
    )
    notes = models.TextField(blank=True)

    submitted_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_mileage_logs",
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_mileage_logs",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)

    reimbursement_request = models.ForeignKey(
        "timetracking.ReimbursementRequest",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mileage_logs",
    )

    class Meta:
        ordering = ["-trip_date", "-created_at"]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "user"]),
            models.Index(fields=["organization", "property"]),
            models.Index(fields=["organization", "trip_date"]),
        ]

    def __str__(self) -> str:
        return f"Mileage {self.user_id} {self.distance_miles}mi ({self.status})"

    @builtins.property
    def amount_cents(self) -> int:
        """Payable mileage = distance × rate-per-mile (cents/mile)."""
        rate = self.rate_cents_per_mile or Decimal("0")
        miles = self.distance_miles or Decimal("0")
        return int((Decimal(miles) * Decimal(rate)).quantize(Decimal("1")))


class ReimbursementRequest(TenantScopedModel):
    """
    A payable bundle of approved expenses, mileage, and out-of-pocket receipts.

    Bundles ``accounting.Expense`` rows (M2M ``expenses``), ``MileageLog`` rows
    (reverse FK ``mileage_logs``), and standalone out-of-pocket receipt
    ``ReimbursementLineItem`` rows into one request routed to an **approver**
    and stamped with a **payout reference** when paid.
    """

    number_prefix = "REIM"

    number = models.CharField(max_length=30, blank=True, db_index=True)

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="reimbursement_requests",
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)

    status = models.CharField(
        max_length=12,
        choices=ApprovalWorkflow.choices,
        default=ApprovalWorkflow.DRAFT,
        db_index=True,
    )

    # Bundled approved expenses (AP side, from Step 10).
    expenses = models.ManyToManyField(
        "accounting.Expense",
        related_name="reimbursement_requests",
        blank=True,
    )

    submitted_at = models.DateTimeField(null=True, blank=True)
    approver = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_reimbursements",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)

    # Payout tracking once the request is paid.
    payout_reference = models.CharField(max_length=120, blank=True)
    payout_method = models.CharField(max_length=40, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "user"]),
        ]

    def __str__(self) -> str:
        return f"{self.number or 'REIM'}, {self.title}"

    def assign_number(self) -> None:
        if self.number:
            return
        prefix = f"{self.number_prefix}-"
        last = (
            ReimbursementRequest.all_objects.filter(
                organization_id=self.organization_id
            )
            .exclude(pk=self.pk)
            .order_by("-id")
            .first()
        )
        seq = 1
        if last and last.number and last.number.startswith(prefix):
            try:
                seq = int(last.number.split("-")[-1]) + 1
            except (ValueError, IndexError):
                seq = (last.id or 0) + 1
        elif last:
            seq = (last.id or 0) + 1
        self.number = f"{prefix}{seq:05d}"

    @builtins.property
    def expenses_total_cents(self) -> int:
        return sum(e.total_cents for e in self.expenses.all())

    @builtins.property
    def mileage_total_cents(self) -> int:
        return sum(
            m.amount_cents
            for m in self.mileage_logs(manager="all_objects").filter(
                deleted_at__isnull=True
            )
        )

    @builtins.property
    def out_of_pocket_total_cents(self) -> int:
        return sum(
            li.amount_cents or 0
            for li in self.line_items(manager="all_objects").filter(
                deleted_at__isnull=True
            )
        )

    @builtins.property
    def total_cents(self) -> int:
        return (
            self.expenses_total_cents
            + self.mileage_total_cents
            + self.out_of_pocket_total_cents
        )


class ReimbursementLineItem(TenantScopedModel):
    """An out-of-pocket receipt line on a reimbursement request."""

    request = models.ForeignKey(
        ReimbursementRequest,
        on_delete=models.CASCADE,
        related_name="line_items",
    )
    description = models.CharField(max_length=500)
    category = models.ForeignKey(
        "reference.ExpenseCategory",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reimbursement_line_items",
    )
    amount_cents = models.PositiveIntegerField(default=0)
    incurred_on = models.DateField(null=True, blank=True)

    # The scanned out-of-pocket receipt (additional files via generic MediaAsset).
    receipt = models.ForeignKey(
        "medialib.MediaAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reimbursement_receipts",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return self.description
