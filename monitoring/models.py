"""
Monitoring & admin-dashboard models (Step 15).

Three concerns live here:

* :class:`SubscriptionEvent`, an append-only audit log of subscription state
  transitions. The Celery Beat *subscription sync* monitor writes a row every
  time a tenant's status/plan changes (driven from Stripe, or detected locally).
* :class:`UsageAlert`, AI daily-quota threshold alerts. The *AI usage* monitor
  raises an alert when a tenant crosses **80%**, **95%**, or **100%** of its
  per-plan daily cap, and notifies the org admins.
* :class:`SystemHealthSnapshot`, periodic point-in-time health probes (database,
  cache/Redis, Celery, storage) recorded by the *system health* monitor.

Plus :class:`Feedback`, the user review/feedback record surfaced in the admin
dashboard's Feedback Review pipeline (and, once approved, on the splash page).

Everything is tenant-scoped + soft-deletable via ``core.TenantScopedModel`` so
the dashboard's Trash/Restore view works uniformly.
"""
from __future__ import annotations

from django.db import models
from django.utils import timezone

from core.models import TenantScopedModel, TimeStampedModel


class SubscriptionEvent(TenantScopedModel):
    """A single subscription state transition (audit + analytics)."""

    class Source(models.TextChoices):
        STRIPE_SYNC = "stripe_sync", "Stripe sync"
        WEBHOOK = "webhook", "Stripe webhook"
        MANUAL = "manual", "Manual / admin"
        SIGNUP = "signup", "Signup"

    old_status = models.CharField(max_length=32, blank=True)
    new_status = models.CharField(max_length=32, blank=True, db_index=True)
    old_plan = models.CharField(max_length=64, blank=True)
    new_plan = models.CharField(max_length=64, blank=True)

    source = models.CharField(
        max_length=20, choices=Source.choices, default=Source.STRIPE_SYNC
    )
    stripe_event_id = models.CharField(max_length=255, blank=True)
    stripe_subscription_id = models.CharField(max_length=255, blank=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Subscription event"
        verbose_name_plural = "Subscription events"
        indexes = [
            models.Index(fields=["organization", "created_at"]),
            models.Index(fields=["new_status", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.organization} {self.old_status or '∅'} → {self.new_status}"

    @property
    def is_churn(self) -> bool:
        """A downgrade/cancellation from an active state."""
        active = {"active", "trialing"}
        gone = {"canceled", "unpaid", "past_due", "paused", "none"}
        return self.old_status in active and self.new_status in gone


class UsageAlert(TenantScopedModel):
    """An AI daily-quota threshold alert raised by the usage monitor."""

    class AlertType(models.TextChoices):
        THRESHOLD_80 = "threshold_80", "80% of daily limit"
        THRESHOLD_95 = "threshold_95", "95% of daily limit"
        LIMIT_REACHED = "limit_reached", "Daily limit reached"

    # The day (local) the alert applies to, used for idempotency so the beat
    # task never spams the same alert twice in a day.
    alert_date = models.DateField(default=timezone.localdate, db_index=True)
    alert_type = models.CharField(
        max_length=20, choices=AlertType.choices, db_index=True
    )

    plan_tier = models.CharField(max_length=20, blank=True)
    used = models.PositiveIntegerField(default=0)
    limit = models.PositiveIntegerField(default=0)
    percent = models.PositiveIntegerField(default=0)
    message = models.CharField(max_length=255, blank=True)

    acknowledged = models.BooleanField(default=False, db_index=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="acknowledged_usage_alerts",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Usage alert"
        verbose_name_plural = "Usage alerts"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "alert_date", "alert_type"],
                condition=models.Q(deleted_at__isnull=True),
                name="uniq_usage_alert_per_org_day_type",
            )
        ]

    def __str__(self) -> str:
        return f"{self.organization}, {self.get_alert_type_display()} ({self.alert_date})"

    def acknowledge(self, user=None) -> None:
        self.acknowledged = True
        self.acknowledged_at = timezone.now()
        self.acknowledged_by = user
        self.save(update_fields=["acknowledged", "acknowledged_at", "acknowledged_by", "updated_at"])


class SystemHealthSnapshot(TimeStampedModel):
    """A point-in-time system-health probe written by the health monitor.

    Not tenant-scoped (platform-wide) and intentionally a plain
    ``TimeStampedModel``, these are operational telemetry, not user data.
    """

    class Status(models.TextChoices):
        OK = "ok", "Healthy"
        WARN = "warn", "Degraded"
        DOWN = "down", "Down"

    overall_status = models.CharField(
        max_length=8, choices=Status.choices, default=Status.OK, db_index=True
    )
    # Per-component results: {"database": {"status": "ok", "latency_ms": 2}, ...}
    components = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "System health snapshot"
        verbose_name_plural = "System health snapshots"

    def __str__(self) -> str:
        return f"{self.get_overall_status_display()} @ {self.created_at:%Y-%m-%d %H:%M}"


class Feedback(TenantScopedModel):
    """A user review/feedback submission with an admin moderation pipeline.

    The table starts **empty** and is never seeded, every displayed review is a
    real user submission that passed admin review.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="feedback_submissions",
    )
    rating = models.PositiveSmallIntegerField(default=5)  # 1..5
    title = models.CharField(max_length=100)
    body = models.TextField(max_length=2000)
    display_name = models.CharField(max_length=120, blank=True)

    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    admin_notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_feedback",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    is_featured = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Feedback"
        verbose_name_plural = "Feedback"
        indexes = [
            models.Index(fields=["status", "is_featured"]),
        ]

    def __str__(self) -> str:
        return f"{self.display_name or (self.user.email if self.user_id else 'Anonymous')}, {self.rating}★"

    def review(self, *, status: str, reviewer=None, notes: str = "") -> None:
        self.status = status
        self.reviewed_by = reviewer
        self.reviewed_at = timezone.now()
        if notes:
            self.admin_notes = notes
        self.save(
            update_fields=[
                "status",
                "reviewed_by",
                "reviewed_at",
                "admin_notes",
                "updated_at",
            ]
        )
