"""
Realtime messaging & personal notifications for Groundskeeper™ (Step 12).

Two cooperating domains live here:

* **Conversations**, scoped chat rooms (work order / property / unit / direct /
  broadcast) carrying ``Message`` rows with mentions, attachments, typing,
  presence, and per-participant read receipts, all delivered live over Django
  Channels.
* **Notifications**, personal, per-user notification feed (approvals, quota
  warnings, new assignments, mentions, new messages) delivered in-app over a
  private Channels group, plus optional email and Twilio SMS fan-out.

Every record is tenant-owned (``TenantScopedModel``) and soft-deletable.
"""
from __future__ import annotations

import builtins

from django.db import models
from django.utils import timezone

from core.models import SoftDeleteModel, TenantScopedModel, TimeStampedModel


class Conversation(TenantScopedModel):
    """A chat room. Its ``scope`` determines what it is attached to."""

    class Scope(models.TextChoices):
        WORK_ORDER = "work_order", "Work order"
        PROPERTY = "property", "Property"
        UNIT = "unit", "Unit"
        DIRECT = "direct", "Direct message"
        BROADCAST = "broadcast", "Broadcast"

    scope = models.CharField(
        max_length=20, choices=Scope.choices, default=Scope.DIRECT, db_index=True
    )
    title = models.CharField(max_length=200, blank=True)
    topic = models.CharField(max_length=255, blank=True)

    # Optional scope anchors. Exactly which is set depends on ``scope``.
    work_order = models.ForeignKey(
        "workorders.WorkOrder",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="conversations",
    )
    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="conversations",
    )
    unit = models.ForeignKey(
        "properties.Unit",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="conversations",
    )

    created_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations_created",
    )
    is_broadcast = models.BooleanField(
        default=False,
        help_text="Org-wide announcement channel; everyone is a participant.",
    )
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-last_message_at", "-created_at"]
        indexes = [
            models.Index(fields=["organization", "scope"]),
            models.Index(fields=["organization", "work_order"]),
            models.Index(fields=["organization", "property"]),
            models.Index(fields=["organization", "unit"]),
        ]

    def __str__(self) -> str:
        return self.display_title

    @builtins.property
    def display_title(self) -> str:
        if self.title:
            return self.title
        if self.scope == self.Scope.WORK_ORDER and self.work_order_id:
            return f"Work order {getattr(self.work_order, 'number', self.work_order_id)}"
        if self.scope == self.Scope.PROPERTY and self.property_id:
            return f"Property {getattr(self.property, 'property_number', self.property_id)}"
        if self.scope == self.Scope.UNIT and self.unit_id:
            return f"Unit {getattr(self.unit, 'unit_number', self.unit_id)}"
        if self.scope == self.Scope.BROADCAST:
            return "Announcements"
        return "Direct message"

    def touch(self) -> None:
        """Bump ``last_message_at`` to now."""
        self.last_message_at = timezone.now()
        self.save(update_fields=["last_message_at", "updated_at"])


class ConversationParticipant(TimeStampedModel):
    """Membership of a user in a conversation, tracking read state + mute."""

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="participants"
    )
    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="conversation_memberships"
    )
    is_admin = models.BooleanField(default=False)
    is_muted = models.BooleanField(default=False)
    last_read_at = models.DateTimeField(null=True, blank=True)
    last_read_message = models.ForeignKey(
        "messaging.Message",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        unique_together = ("conversation", "user")
        ordering = ["conversation_id", "user_id"]

    def __str__(self) -> str:
        return f"{self.user} in {self.conversation_id}"


class Message(TenantScopedModel):
    """A single message in a conversation."""

    class Kind(models.TextChoices):
        TEXT = "text", "Text"
        SYSTEM = "system", "System"

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    sender = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="messages_sent",
    )
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.TEXT)
    body = models.TextField(blank=True)
    reply_to = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="replies",
    )
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["organization", "conversation"]),
        ]

    def __str__(self) -> str:
        preview = (self.body or "")[:40]
        return f"#{self.id} {preview}"


class MessageMention(TimeStampedModel):
    """An @-mention of a user inside a message."""

    message = models.ForeignKey(
        Message, on_delete=models.CASCADE, related_name="mentions"
    )
    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="message_mentions"
    )

    class Meta:
        unique_together = ("message", "user")

    def __str__(self) -> str:
        return f"@{self.user_id} in {self.message_id}"


class MessageAttachment(TimeStampedModel):
    """A file attached to a message (media-library asset, upload, or URL)."""

    message = models.ForeignKey(
        Message, on_delete=models.CASCADE, related_name="attachments"
    )
    media_asset = models.ForeignKey(
        "medialib.MediaAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_attachments",
    )
    file = models.FileField(upload_to="messaging/attachments/%Y/%m/", blank=True)
    external_url = models.URLField(blank=True)
    name = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=120, blank=True)
    size = models.PositiveBigIntegerField(null=True, blank=True)

    def __str__(self) -> str:
        return self.name or f"attachment {self.id}"

    @builtins.property
    def url(self) -> str:
        if self.external_url:
            return self.external_url
        if self.file:
            try:
                return self.file.url
            except Exception:  # pragma: no cover
                return ""
        return ""


class MessageReceipt(TimeStampedModel):
    """A read receipt: ``user`` read ``message`` at ``read_at``."""

    message = models.ForeignKey(
        Message, on_delete=models.CASCADE, related_name="receipts"
    )
    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="message_receipts"
    )
    read_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ("message", "user")

    def __str__(self) -> str:
        return f"{self.user_id} read {self.message_id}"


class Notification(TenantScopedModel):
    """
    A personal notification delivered to a single user.

    Created by the platform (work-order assignment, approval requests/decisions,
    AI-quota warnings, new messages/mentions) and pushed live over the user's
    private Channels notification group, with optional email + SMS fan-out.
    """

    class Category(models.TextChoices):
        APPROVAL = "approval", "Approval"
        QUOTA_WARNING = "quota_warning", "Quota warning"
        ASSIGNMENT = "assignment", "New assignment"
        MENTION = "mention", "Mention"
        MESSAGE = "message", "New message"
        SYSTEM = "system", "System"

    class Level(models.TextChoices):
        INFO = "info", "Info"
        SUCCESS = "success", "Success"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"

    recipient = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="notifications"
    )
    actor = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications_sent",
    )
    category = models.CharField(
        max_length=20, choices=Category.choices, default=Category.SYSTEM, db_index=True
    )
    level = models.CharField(max_length=10, choices=Level.choices, default=Level.INFO)
    title = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    link_url = models.CharField(max_length=500, blank=True)

    # Loose reference to the subject record (work order, expense, message…).
    subject_type = models.CharField(max_length=120, blank=True)
    subject_id = models.CharField(max_length=64, blank=True)

    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    # Delivery bookkeeping.
    emailed_at = models.DateTimeField(null=True, blank=True)
    sms_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["recipient", "is_read"]),
            models.Index(fields=["organization", "category"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_category_display()} → {self.recipient_id}: {self.title}"

    def mark_read(self) -> None:
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=["is_read", "read_at", "updated_at"])
