"""
Core abstract models shared across every Groundskeeper™ app.

`SoftDeleteModel` provides the platform-wide soft-delete contract required by
the PRD: a `deleted_at` timestamp, a default manager that hides deleted rows,
an `all_objects` manager that includes them, and `soft_delete()`/`restore()`.
"""
from __future__ import annotations

from django.db import models
from django.utils import timezone


class TimeStampedModel(models.Model):
    """Adds self-managed created/updated timestamps."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SoftDeleteQuerySet(models.QuerySet):
    """QuerySet supporting bulk soft delete / restore."""

    def delete(self):
        return self.update(deleted_at=timezone.now())

    def hard_delete(self):
        return super().delete()

    def restore(self):
        return self.update(deleted_at=None)

    def alive(self):
        return self.filter(deleted_at__isnull=True)

    def dead(self):
        return self.filter(deleted_at__isnull=False)


class SoftDeleteManager(models.Manager):
    """Default manager that hides soft-deleted rows."""

    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db).filter(
            deleted_at__isnull=True
        )


class AllObjectsManager(models.Manager):
    """Manager that returns every row, including soft-deleted ones."""

    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db)


class SoftDeleteModel(TimeStampedModel):
    """
    Abstract base for every user-data model.

    `objects`     -> only live rows (default)
    `all_objects` -> live + soft-deleted rows (admin Trash / restore)
    """

    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    objects = SoftDeleteManager()
    all_objects = AllObjectsManager()

    class Meta:
        abstract = True

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    def delete(self, using=None, keep_parents=False):
        """Soft delete by default."""
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at", "updated_at"])

    def hard_delete(self, using=None, keep_parents=False):
        """Permanently remove the row."""
        super().delete(using=using, keep_parents=keep_parents)

    def soft_delete(self):
        self.delete()

    def restore(self):
        self.deleted_at = None
        self.save(update_fields=["deleted_at", "updated_at"])


class TenantManager(models.Manager):
    """
    Default manager for tenant-owned models.

    Returns only live rows belonging to the request's active organization (as
    set by ``CurrentTenantMiddleware``). When no tenant is bound, management
    commands, scheduled jobs, the admin Trash view, it falls back to all live
    rows so server-side jobs are not silently empty.
    """

    def get_queryset(self):
        from core.tenancy import get_current_organization

        qs = SoftDeleteQuerySet(self.model, using=self._db).filter(
            deleted_at__isnull=True
        )
        organization = get_current_organization()
        if organization is not None:
            qs = qs.filter(organization=organization)
        return qs


class TenantScopedModel(SoftDeleteModel):
    """
    Abstract base for every model owned by a single tenant (Organization).

    ``objects``        -> live rows scoped to the current tenant (default)
    ``global_objects`` -> live rows across all tenants (server-side jobs)
    ``all_objects``    -> every row, all tenants, including soft-deleted
    """

    organization = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="%(app_label)s_%(class)s_set",
        db_index=True,
    )

    objects = TenantManager()
    global_objects = SoftDeleteManager()
    all_objects = AllObjectsManager()

    class Meta:
        abstract = True


class ScheduledCheck(models.Model):
    """Next invocation of one of the three workstation maintenance jobs."""
    name = models.CharField(max_length=200, primary_key=True)
    task = models.CharField(max_length=100)
    interval = models.DurationField()
    next_run = models.DateTimeField()
    enabled = models.BooleanField(default=True)
    one_off = models.BooleanField(default=False)
    expires = models.DateTimeField(null=True)
