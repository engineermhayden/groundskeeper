"""Admin registrations for messaging + notifications (Step 12)."""
from __future__ import annotations

from django.contrib import admin

from .models import (
    Conversation,
    ConversationParticipant,
    Message,
    MessageAttachment,
    MessageMention,
    MessageReceipt,
    Notification,
)


class ParticipantInline(admin.TabularInline):
    model = ConversationParticipant
    extra = 0
    autocomplete_fields = ("user",)


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "display_title", "scope", "organization", "last_message_at")
    list_filter = ("scope", "is_broadcast")
    search_fields = ("title", "topic")
    inlines = [ParticipantInline]


class AttachmentInline(admin.TabularInline):
    model = MessageAttachment
    extra = 0


class MentionInline(admin.TabularInline):
    model = MessageMention
    extra = 0
    autocomplete_fields = ("user",)


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation", "sender", "kind", "created_at")
    list_filter = ("kind",)
    search_fields = ("body",)
    inlines = [AttachmentInline, MentionInline]


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "recipient",
        "category",
        "level",
        "title",
        "is_read",
        "created_at",
    )
    list_filter = ("category", "level", "is_read")
    search_fields = ("title", "body")


admin.site.register(MessageReceipt)
