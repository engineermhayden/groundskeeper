"""
Accounting & Move-Out digital-backup models for Groundskeeper™ (Step 10).

This module covers two halves of the property-management ledger plus the
digital backup of the paper move-out file:

* **Expense**, the accounts-payable side. A receipt / invoice / PDF captured
  against the central **property number** (auto-matched in Step 7), categorised
  with the dynamic ``reference.ExpenseCategory`` table, routed through an
  approval workflow, and optionally linked to the work order it paid for.
* **Invoice** + **InvoiceLineItem**, the accounts-receivable side. A billable
  document with line items, a dynamic ``reference.InvoiceStatus`` lifecycle,
  payment tracking, and an attached PDF.
* **MoveOutAccounting** + **DepositDispositionLine**, the new record that lets
  a manager **scan the paper move-out file into permanent storage**, capture the
  security-deposit disposition (deductions vs. refund) line by line, and archive
  the whole thing **searchably outside the paper file**.

Every document can carry receipt / invoice / scanned-file media via the generic
``medialib.MediaAsset`` association (``parent_type``/``parent_id``) and, for the
single primary document, a direct ``primary_document`` FK for convenience.

All models are tenant-owned (``TenantScopedModel``) and soft-deletable. No
status / category enums are hard-coded, they live in the editable ``reference``
tables. Export helpers to QuickBooks / Xero live in ``accounting.exports``.
"""
from __future__ import annotations

import builtins

from django.db import models

from core.models import TenantScopedModel


class _DocumentBase(TenantScopedModel):
    """Shared scaffolding for tenant-sequential accounting documents."""

    #: Subclasses set the human-facing prefix, e.g. ``"EXP"`` or ``"INV"``.
    number_prefix = "DOC"

    number = models.CharField(max_length=30, blank=True, db_index=True)

    class Meta:
        abstract = True

    def assign_number(self) -> None:
        """Stamp a tenant-sequential document number if one is missing."""
        if self.number:
            return
        prefix = f"{self.number_prefix}-"
        last = (
            type(self)
            .all_objects.filter(organization_id=self.organization_id)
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


class Expense(_DocumentBase):
    """An accounts-payable expense / receipt filed against a property."""

    number_prefix = "EXP"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        PAID = "paid", "Paid"

    class PaymentMethod(models.TextChoices):
        UNSPECIFIED = "", "Unspecified"
        CARD = "card", "Card"
        CASH = "cash", "Cash"
        CHECK = "check", "Check"
        ACH = "ach", "ACH / Transfer"
        OTHER = "other", "Other"

    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="expenses",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="expenses",
    )
    work_order = models.ForeignKey(
        "workorders.WorkOrder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="expenses",
    )

    # Dynamic reference data, never a hard-coded enum.
    category = models.ForeignKey(
        "reference.ExpenseCategory",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="expenses",
    )

    vendor_name = models.CharField(max_length=255, blank=True)
    vendor = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vendor_expenses",
    )

    amount_cents = models.PositiveIntegerField(default=0)
    tax_cents = models.PositiveIntegerField(default=0)
    currency = models.CharField(max_length=3, default="USD")
    incurred_on = models.DateField(db_index=True)

    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    payment_method = models.CharField(
        max_length=10, choices=PaymentMethod.choices, blank=True
    )
    paid_on = models.DateField(null=True, blank=True)
    payment_reference = models.CharField(max_length=120, blank=True)

    submitted_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_expenses",
    )
    approved_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_expenses",
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    # Primary receipt / invoice / PDF (additional files via generic MediaAsset).
    primary_document = models.ForeignKey(
        "medialib.MediaAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="expense_documents",
    )

    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-incurred_on", "-created_at"]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "property"]),
            models.Index(fields=["organization", "incurred_on"]),
        ]

    def __str__(self) -> str:
        return f"{self.number or 'EXP'}, {self.title}"

    @builtins.property
    def total_cents(self) -> int:
        return (self.amount_cents or 0) + (self.tax_cents or 0)


class Invoice(_DocumentBase):
    """An accounts-receivable invoice with line items and payment tracking."""

    number_prefix = "INV"

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoices",
    )
    tenancy = models.ForeignKey(
        "properties.Tenancy",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoices",
    )

    # Dynamic reference lifecycle status (draft/sent/paid/overdue/void).
    status = models.ForeignKey(
        "reference.InvoiceStatus",
        on_delete=models.PROTECT,
        related_name="invoices",
    )

    bill_to_name = models.CharField(max_length=255, blank=True)
    bill_to_email = models.EmailField(blank=True)
    bill_to_address = models.TextField(blank=True)

    issue_date = models.DateField(db_index=True)
    due_date = models.DateField(null=True, blank=True)

    currency = models.CharField(max_length=3, default="USD")
    tax_cents = models.PositiveIntegerField(default=0)
    amount_paid_cents = models.PositiveIntegerField(default=0)
    paid_on = models.DateField(null=True, blank=True)

    memo = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    primary_document = models.ForeignKey(
        "medialib.MediaAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoice_documents",
    )

    class Meta:
        ordering = ["-issue_date", "-created_at"]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "property"]),
            models.Index(fields=["organization", "issue_date"]),
        ]

    def __str__(self) -> str:
        return f"{self.number or 'INV'}, {self.bill_to_name or 'Invoice'}"

    @builtins.property
    def subtotal_cents(self) -> int:
        total = 0
        for line in self.line_items(manager="all_objects").filter(
            deleted_at__isnull=True
        ):
            total += line.line_total_cents
        return total

    @builtins.property
    def total_cents(self) -> int:
        return self.subtotal_cents + (self.tax_cents or 0)

    @builtins.property
    def balance_due_cents(self) -> int:
        return max(self.total_cents - (self.amount_paid_cents or 0), 0)


class InvoiceLineItem(TenantScopedModel):
    """A single billable line on an invoice."""

    invoice = models.ForeignKey(
        Invoice, on_delete=models.CASCADE, related_name="line_items"
    )
    description = models.CharField(max_length=500)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    unit_price_cents = models.IntegerField(default=0)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return self.description

    @builtins.property
    def line_total_cents(self) -> int:
        return int(round(float(self.quantity) * (self.unit_price_cents or 0)))


class MoveOutAccounting(_DocumentBase):
    """
    Permanent, searchable digital backup of the paper move-out file.

    The manager scans the paper move-out packet into permanent object storage
    (``primary_document`` + generic ``MediaAsset`` attachments), captures the
    security-deposit disposition line by line (``DepositDispositionLine``), and
    archives the record so it can be searched outside the physical paper file.
    """

    number_prefix = "MO"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_REVIEW = "in_review", "In review"
        FINALIZED = "finalized", "Finalized"
        REFUNDED = "refunded", "Refunded"

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.PROTECT,
        related_name="move_outs",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="move_outs",
    )
    tenancy = models.ForeignKey(
        "properties.Tenancy",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="move_outs",
    )

    tenant_name = models.CharField(max_length=255)
    forwarding_address = models.TextField(blank=True)
    forwarding_email = models.EmailField(blank=True)
    forwarding_phone = models.CharField(max_length=40, blank=True)

    move_in_date = models.DateField(null=True, blank=True)
    move_out_date = models.DateField(db_index=True)
    inspection_date = models.DateField(null=True, blank=True)

    deposit_held_cents = models.PositiveIntegerField(default=0)

    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True
    )

    # Searchable archive fields (kept outside the paper file).
    summary = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    finalized_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="finalized_move_outs",
    )
    finalized_at = models.DateTimeField(null=True, blank=True)

    # The permanent scan of the paper move-out packet.
    primary_document = models.ForeignKey(
        "medialib.MediaAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="move_out_documents",
    )

    class Meta:
        ordering = ["-move_out_date", "-created_at"]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "property"]),
            models.Index(fields=["organization", "move_out_date"]),
        ]

    def __str__(self) -> str:
        return f"{self.number or 'MO'}, {self.tenant_name}"

    @builtins.property
    def total_deductions_cents(self) -> int:
        total = 0
        for line in self.disposition_lines(manager="all_objects").filter(
            deleted_at__isnull=True, kind=DepositDispositionLine.Kind.DEDUCTION
        ):
            total += line.amount_cents or 0
        return total

    @builtins.property
    def total_additional_charges_cents(self) -> int:
        total = 0
        for line in self.disposition_lines(manager="all_objects").filter(
            deleted_at__isnull=True, kind=DepositDispositionLine.Kind.CHARGE
        ):
            total += line.amount_cents or 0
        return total

    @builtins.property
    def amount_refunded_cents(self) -> int:
        """Deposit returned to the tenant after deductions (never below 0)."""
        net = (
            (self.deposit_held_cents or 0)
            - self.total_deductions_cents
            - self.total_additional_charges_cents
        )
        return max(net, 0)

    @builtins.property
    def amount_owed_by_tenant_cents(self) -> int:
        """Balance the tenant still owes when deductions exceed the deposit."""
        net = (
            self.total_deductions_cents
            + self.total_additional_charges_cents
            - (self.deposit_held_cents or 0)
        )
        return max(net, 0)


class DepositDispositionLine(TenantScopedModel):
    """A single security-deposit disposition line on a move-out file."""

    class Kind(models.TextChoices):
        DEDUCTION = "deduction", "Deposit deduction"
        CHARGE = "charge", "Additional charge"

    move_out = models.ForeignKey(
        MoveOutAccounting,
        on_delete=models.CASCADE,
        related_name="disposition_lines",
    )
    description = models.CharField(max_length=500)
    kind = models.CharField(
        max_length=12, choices=Kind.choices, default=Kind.DEDUCTION
    )
    category = models.ForeignKey(
        "reference.ExpenseCategory",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="disposition_lines",
    )
    amount_cents = models.PositiveIntegerField(default=0)
    work_order = models.ForeignKey(
        "workorders.WorkOrder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="disposition_lines",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.description}"
