"""
Dynamic reference-data models for Groundskeeper™.

Every value that the v1 prototype hard-coded as a Python enum / `TextChoices`
(roles, permissions, work-order status/priority/category, expense category,
invoice status, media kind/tag, approval status) is modelled here as a real
DB table so administrators can manage them at runtime via the CRUD API.

All models inherit `SoftDeleteModel` (soft delete + restore) and carry an
`is_system` flag. System rows are seeded by `seed_reference_data` and are
protected from deletion; business logic must look these values up by `slug`
rather than referencing a hard-coded constant.
"""
from __future__ import annotations

from django.db import models

from core.models import SoftDeleteModel


class ReferenceItem(SoftDeleteModel):
    """
    Abstract base for a managed reference-data lookup row.

    ``slug``      stable machine key used by business logic (unique per table)
    ``name``      human label shown in the UI
    ``is_system`` seeded launch value; protected from deletion
    ``is_active`` toggles availability without deleting history
    ``sort_order`` controls UI ordering
    """

    slug = models.SlugField(max_length=120, unique=True)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    is_system = models.BooleanField(default=False, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        abstract = True
        ordering = ["sort_order", "name"]

    def __str__(self) -> str:
        return self.name


class Role(ReferenceItem):
    """A user role (CFO, Owner, GM, Property Manager, ...) for RBAC."""

    permissions = models.ManyToManyField(
        "reference.Permission", related_name="roles", blank=True
    )

    class Meta(ReferenceItem.Meta):
        verbose_name = "Role"
        verbose_name_plural = "Roles"


class Permission(ReferenceItem):
    """A granular RBAC permission that can be attached to roles."""

    category = models.CharField(max_length=80, blank=True)

    class Meta(ReferenceItem.Meta):
        verbose_name = "Permission"
        verbose_name_plural = "Permissions"


class WorkOrderStatus(ReferenceItem):
    """Lifecycle status for a work order (open, in progress, closed, ...)."""

    color = models.CharField(max_length=20, blank=True)
    is_default = models.BooleanField(default=False)
    is_terminal = models.BooleanField(default=False)

    class Meta(ReferenceItem.Meta):
        verbose_name = "Work order status"
        verbose_name_plural = "Work order statuses"


class WorkOrderPriority(ReferenceItem):
    """Priority level for a work order (low, normal, high, urgent)."""

    color = models.CharField(max_length=20, blank=True)
    level = models.IntegerField(default=0)
    is_default = models.BooleanField(default=False)

    class Meta(ReferenceItem.Meta):
        verbose_name = "Work order priority"
        verbose_name_plural = "Work order priorities"


class WorkOrderCategory(ReferenceItem):
    """Category/trade for a work order (plumbing, electrical, ...)."""

    color = models.CharField(max_length=20, blank=True)

    class Meta(ReferenceItem.Meta):
        verbose_name = "Work order category"
        verbose_name_plural = "Work order categories"


class ExpenseCategory(ReferenceItem):
    """Category for an expense / receipt (materials, supplies, fuel, ...)."""

    class Meta(ReferenceItem.Meta):
        verbose_name = "Expense category"
        verbose_name_plural = "Expense categories"


class InvoiceStatus(ReferenceItem):
    """Lifecycle status for an invoice (draft, sent, paid, overdue, void)."""

    color = models.CharField(max_length=20, blank=True)
    is_default = models.BooleanField(default=False)
    is_paid = models.BooleanField(default=False)

    class Meta(ReferenceItem.Meta):
        verbose_name = "Invoice status"
        verbose_name_plural = "Invoice statuses"


class MediaKind(ReferenceItem):
    """Kind of media asset (photo, video, document, audio)."""

    class Meta(ReferenceItem.Meta):
        verbose_name = "Media kind"
        verbose_name_plural = "Media kinds"


class MediaTag(ReferenceItem):
    """Tag applied to media (before, after, damage, receipt, move-out, ...)."""

    color = models.CharField(max_length=20, blank=True)

    class Meta(ReferenceItem.Meta):
        verbose_name = "Media tag"
        verbose_name_plural = "Media tags"


class ApprovalStatus(ReferenceItem):
    """Status of an approval workflow (pending, approved, rejected)."""

    color = models.CharField(max_length=20, blank=True)
    is_default = models.BooleanField(default=False)
    is_approved = models.BooleanField(default=False)
    is_terminal = models.BooleanField(default=False)

    class Meta(ReferenceItem.Meta):
        verbose_name = "Approval status"
        verbose_name_plural = "Approval statuses"


class MileageRate(ReferenceItem):
    """
    Reimbursement rate per mile (Step 11).

    ``rate_cents_per_mile`` is stored as a decimal number of **cents per mile**
    (e.g. ``70.00`` = $0.70/mile) so mileage logs can compute a payable amount
    from this editable reference value rather than a hard-coded constant.
    """

    rate_cents_per_mile = models.DecimalField(
        max_digits=8, decimal_places=2, default=0
    )
    is_default = models.BooleanField(default=False)
    effective_on = models.DateField(null=True, blank=True)

    class Meta(ReferenceItem.Meta):
        verbose_name = "Mileage rate"
        verbose_name_plural = "Mileage rates"
