"""
AI key storage for Groundskeeper™ (Step 13).

``AIKey`` holds a bring-your-own-key (BYOK) provider API key, encrypted at rest
with Fernet. Keys are tenant-scoped and may be either:

* **User-scoped** (``scope=user``, ``user`` set), a personal key that earns the
  BYO-AI-key monthly Stripe discount and routes that user's AI requests.
* **Organization-scoped** (``scope=organization``, ``user`` null), a tenant-wide
  key. For **Enterprise** tenants a *valid org-level key is mandatory*: Enterprise
  AI stays disabled until one exists, and there is **no platform-key fallback**.

The raw key is never returned by the API; only a masked hint (``••••abcd``) is
ever exposed. A validation ping records whether the key actually works.
"""
from __future__ import annotations

from django.db import models
from django.utils import timezone

from core.models import TenantScopedModel

from . import crypto


class AIKey(TenantScopedModel):
    """An encrypted provider API key, scoped to a user or the whole tenant."""

    class Provider(models.TextChoices):
        GEMINI = "gemini", "Google Gemini"

    class Scope(models.TextChoices):
        USER = "user", "Personal (user)"
        ORGANIZATION = "organization", "Organization"

    class ValidationState(models.TextChoices):
        UNVALIDATED = "unvalidated", "Not validated"
        VALID = "valid", "Valid"
        INVALID = "invalid", "Invalid"

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="ai_keys",
        help_text="Owner of a personal key; null for an organization-level key.",
    )
    provider = models.CharField(
        max_length=32, choices=Provider.choices, default=Provider.GEMINI
    )
    scope = models.CharField(
        max_length=16, choices=Scope.choices, default=Scope.USER, db_index=True
    )
    label = models.CharField(max_length=120, blank=True)

    # Encrypted secret + a safe-to-display masked hint (never the raw key).
    encrypted_key = models.TextField()
    key_hint = models.CharField(max_length=32, blank=True)

    validation_state = models.CharField(
        max_length=16,
        choices=ValidationState.choices,
        default=ValidationState.UNVALIDATED,
        db_index=True,
    )
    last_validated_at = models.DateTimeField(null=True, blank=True)
    validation_error = models.CharField(max_length=255, blank=True)

    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "AI key"
        verbose_name_plural = "AI keys"
        indexes = [
            models.Index(fields=["organization", "scope", "is_active"]),
        ]

    def __str__(self) -> str:
        who = self.user.email if self.user_id else self.organization.name
        return f"{self.get_provider_display()} key ({self.get_scope_display()}), {who}"

    # -- Secret handling ----------------------------------------------------
    def set_key(self, raw_key: str) -> None:
        """Encrypt + store ``raw_key`` and recompute the masked hint."""
        raw_key = (raw_key or "").strip()
        self.encrypted_key = crypto.encrypt(raw_key)
        self.key_hint = self._mask(raw_key)
        # Any new secret invalidates the previous validation result.
        self.validation_state = self.ValidationState.UNVALIDATED
        self.last_validated_at = None
        self.validation_error = ""

    def get_key(self) -> str:
        """Decrypt and return the raw key (server-side use only)."""
        return crypto.decrypt(self.encrypted_key)

    @staticmethod
    def _mask(raw_key: str) -> str:
        raw_key = raw_key or ""
        tail = raw_key[-4:] if len(raw_key) >= 4 else raw_key
        return f"••••{tail}" if tail else "••••"

    @property
    def masked_display(self) -> str:
        return self.key_hint or "••••"

    # -- Validity -----------------------------------------------------------
    @property
    def is_valid(self) -> bool:
        return (
            self.is_active
            and self.deleted_at is None
            and self.validation_state == self.ValidationState.VALID
        )

    def mark_valid(self) -> None:
        self.validation_state = self.ValidationState.VALID
        self.last_validated_at = timezone.now()
        self.validation_error = ""

    def mark_invalid(self, error: str = "") -> None:
        self.validation_state = self.ValidationState.INVALID
        self.last_validated_at = timezone.now()
        self.validation_error = (error or "")[:255]


class AIResponse(TenantScopedModel):
    """
    A persisted record of a single AI interaction (Step 14).

    Every proxied Gemini call, generic assistant chat, receipt/invoice OCR
    auto-extract, and the move-out summarizer, is stored here so the UI can
    render the **AI History** chat bubbles, the quota engine can count daily
    usage, and Step 15 monitoring can report per-tenant AI cost/usage.

    There is a strict **zero-fallback** policy: on provider failure we still
    persist the attempt with ``status=error`` and the error message, but never
    any synthesized/canned content. Only ``status=ok`` rows count toward quota.
    """

    class Feature(models.TextChoices):
        ASSISTANT = "assistant", "AI assistant"
        WORK_ORDER = "work_order", "Work-order assistant"
        RECEIPT_OCR = "receipt_ocr", "Receipt OCR"
        INVOICE_OCR = "invoice_ocr", "Invoice OCR"
        MOVEOUT_SUMMARY = "moveout_summary", "Move-out summary"

    class Status(models.TextChoices):
        OK = "ok", "Success"
        ERROR = "error", "Error"

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ai_responses",
    )
    feature = models.CharField(
        max_length=32, choices=Feature.choices, default=Feature.ASSISTANT, db_index=True
    )
    status = models.CharField(
        max_length=8, choices=Status.choices, default=Status.OK, db_index=True
    )

    prompt = models.TextField(blank=True)
    response_text = models.TextField(blank=True)
    # Structured payload for OCR auto-extract (vendor/total/line items, …).
    response_json = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=512, blank=True)

    # Provenance / cost accounting.
    model_name = models.CharField(max_length=120, blank=True)
    key_source = models.CharField(max_length=24, blank=True)
    prompt_tokens = models.PositiveIntegerField(default=0)
    response_tokens = models.PositiveIntegerField(default=0)
    total_tokens = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    had_image = models.BooleanField(default=False)

    # Loose reference to a related record (work order, expense, move-out, …).
    subject_type = models.CharField(max_length=64, blank=True)
    subject_id = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "AI response"
        verbose_name_plural = "AI responses"
        indexes = [
            models.Index(fields=["organization", "created_at"]),
            models.Index(fields=["organization", "feature", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_feature_display()} ({self.status}), {self.created_at:%Y-%m-%d %H:%M}"
