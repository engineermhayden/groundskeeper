"""
Billing models for Groundskeeper™.

`Plan` is the CRUD-managed subscription tier table that drives the pricing
matrix, feature gating, and the per-plan AI daily quota engine. Stripe wiring
(Checkout / Portal / webhooks) lands in Step 5; the AI quota engine consumes
`ai_daily_quota` in Step 14. Plans are dynamic reference data: soft-deletable,
`is_system`-protected, and seeded idempotently by `seed_reference_data`.
"""
from __future__ import annotations

from django.db import models

from core.models import SoftDeleteModel, TimeStampedModel


class Plan(SoftDeleteModel):
    """A subscription plan / pricing tier."""

    slug = models.SlugField(max_length=120, unique=True)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)

    # Pricing (USD). Cents avoids float rounding; display layer formats.
    monthly_price_cents = models.PositiveIntegerField(default=0)
    annual_price_cents = models.PositiveIntegerField(default=0)
    currency = models.CharField(max_length=3, default="usd")

    # Per-plan daily AI quota consumed by the Step 14 quota engine.
    # 0 = no AI; null = unlimited (Enterprise).
    ai_daily_quota = models.IntegerField(
        null=True,
        blank=True,
        default=0,
        help_text="Daily AI request cap. 0 = none, null = unlimited.",
    )

    # Stripe linkage (populated in Step 5).
    stripe_product_id = models.CharField(max_length=255, blank=True)
    stripe_monthly_price_id = models.CharField(max_length=255, blank=True)
    stripe_annual_price_id = models.CharField(max_length=255, blank=True)

    # Free-form feature flags / limits surfaced in the pricing matrix.
    features = models.JSONField(default=dict, blank=True)

    is_public = models.BooleanField(
        default=True, help_text="Shown on the public pricing matrix."
    )
    is_system = models.BooleanField(default=False, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "monthly_price_cents"]
        verbose_name = "Plan"
        verbose_name_plural = "Plans"

    def __str__(self) -> str:
        return self.name

    # -- Stripe helpers -----------------------------------------------------
    @property
    def is_free(self) -> bool:
        return self.monthly_price_cents == 0 and self.slug == "free"

    @property
    def is_enterprise(self) -> bool:
        return self.slug == "enterprise"

    def stripe_price_id(self, interval: str = "month") -> str:
        """Return the Stripe price id for the requested billing interval."""
        if interval == "year":
            return self.stripe_annual_price_id
        return self.stripe_monthly_price_id


class Subscription(TimeStampedModel):
    """
    Per-tenant subscription state mirrored from Stripe.

    A single row per `Organization`. Updated authoritatively by the Stripe
    webhook handler (and by checkout/portal return flows as a best-effort
    optimistic update). Drives feature gating and the management UI.
    """

    class Status(models.TextChoices):
        NONE = "none", "No subscription"
        INCOMPLETE = "incomplete", "Incomplete"
        TRIALING = "trialing", "Trialing"
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past due"
        CANCELED = "canceled", "Canceled"
        UNPAID = "unpaid", "Unpaid"
        PAUSED = "paused", "Paused"

    class Interval(models.TextChoices):
        MONTH = "month", "Monthly"
        YEAR = "year", "Annual"

    organization = models.OneToOneField(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="subscription",
    )
    plan = models.ForeignKey(
        Plan,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="subscriptions",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.NONE, db_index=True
    )
    billing_interval = models.CharField(
        max_length=10, choices=Interval.choices, default=Interval.MONTH
    )

    stripe_customer_id = models.CharField(max_length=255, blank=True)
    stripe_subscription_id = models.CharField(max_length=255, blank=True)

    current_period_end = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    canceled_at = models.DateTimeField(null=True, blank=True)

    # BYO-AI-key monthly discount: True when a valid org/user key is active and
    # the Stripe coupon has been applied to the live subscription.
    byok_discount_active = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Subscription"
        verbose_name_plural = "Subscriptions"

    def __str__(self) -> str:
        return f"{self.organization}, {self.get_status_display()}"

    @property
    def is_active(self) -> bool:
        return self.status in {self.Status.ACTIVE, self.Status.TRIALING}


class PaymentWaitlistEntry(TimeStampedModel):
    """
    Captures interest while Stripe is not yet configured.

    The `/payments/coming-soon/` placeholder lets prospects (or signed-in
    tenants) register the plan they want; admins review the waitlist from the
    Step 15 dashboard and reach out when billing goes live.
    """

    email = models.EmailField()
    organization = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payment_waitlist_entries",
    )
    requested_plan = models.ForeignKey(
        Plan,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="waitlist_entries",
    )
    requested_plan_slug = models.CharField(max_length=120, blank=True)
    billing_interval = models.CharField(max_length=10, default="month")
    note = models.TextField(blank=True)
    contacted = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Payment waitlist entry"
        verbose_name_plural = "Payment waitlist entries"

    def __str__(self) -> str:
        return f"{self.email} → {self.requested_plan_slug or 'any'}"


class StripeWebhookEvent(TimeStampedModel):
    """
    Idempotency + audit log for incoming Stripe webhook events.

    Stripe may deliver the same event more than once; recording the event id
    lets the handler skip duplicates. Also serves as a lightweight audit trail
    (the richer `SubscriptionEvent` analytics record lands in Step 15).
    """

    stripe_event_id = models.CharField(max_length=255, unique=True)
    event_type = models.CharField(max_length=120, db_index=True)
    processed = models.BooleanField(default=False)
    payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Stripe webhook event"
        verbose_name_plural = "Stripe webhook events"

    def __str__(self) -> str:
        return f"{self.event_type} ({self.stripe_event_id})"
