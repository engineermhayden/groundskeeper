"""DRF serializers for messaging + notifications (Step 12)."""
from __future__ import annotations

from rest_framework import serializers

from .models import (
    Conversation,
    ConversationParticipant,
    Message,
    MessageAttachment,
    Notification,
)


def _user_label(user):
    if user is None:
        return None
    name = (user.get_full_name() or "").strip()
    return name or user.get_username()


class MessageAttachmentSerializer(serializers.ModelSerializer):
    url = serializers.ReadOnlyField()

    class Meta:
        model = MessageAttachment
        fields = (
            "id",
            "media_asset",
            "external_url",
            "url",
            "name",
            "content_type",
            "size",
        )


class MessageSerializer(serializers.ModelSerializer):
    sender_name = serializers.SerializerMethodField()
    mentions = serializers.SerializerMethodField()
    attachments = MessageAttachmentSerializer(many=True, read_only=True)
    # Write-only payload for creating attachments inline.
    attachments_data = serializers.ListField(
        child=serializers.DictField(), write_only=True, required=False
    )

    class Meta:
        model = Message
        fields = (
            "id",
            "conversation",
            "sender",
            "sender_name",
            "kind",
            "body",
            "reply_to",
            "mentions",
            "attachments",
            "attachments_data",
            "edited_at",
            "created_at",
        )
        read_only_fields = ("sender", "kind", "edited_at", "created_at", "conversation")

    def get_sender_name(self, obj):
        return _user_label(obj.sender) if obj.sender_id else "System"

    def get_mentions(self, obj):
        return list(obj.mentions.values_list("user_id", flat=True))


class ConversationParticipantSerializer(serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()

    class Meta:
        model = ConversationParticipant
        fields = (
            "id",
            "user",
            "display_name",
            "email",
            "is_admin",
            "is_muted",
            "last_read_at",
            "last_read_message",
        )
        read_only_fields = ("last_read_at", "last_read_message")

    def get_display_name(self, obj):
        return _user_label(obj.user)

    def get_email(self, obj):
        return obj.user.email if obj.user_id else None


class ConversationSerializer(serializers.ModelSerializer):
    display_title = serializers.ReadOnlyField()
    participants = ConversationParticipantSerializer(many=True, read_only=True)
    participant_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False
    )
    last_message = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = (
            "id",
            "scope",
            "title",
            "display_title",
            "topic",
            "work_order",
            "property",
            "unit",
            "is_broadcast",
            "created_by",
            "created_by_name",
            "participants",
            "participant_ids",
            "last_message",
            "last_message_at",
            "unread_count",
            "created_at",
        )
        read_only_fields = (
            "created_by",
            "is_broadcast",
            "last_message_at",
            "created_at",
        )

    def get_created_by_name(self, obj):
        return _user_label(obj.created_by) if obj.created_by_id else None

    def get_last_message(self, obj):
        msg = obj.messages.order_by("-created_at", "-id").first()
        if msg is None:
            return None
        return {
            "id": msg.id,
            "body": (msg.body or "")[:160],
            "sender_name": _user_label(msg.sender) if msg.sender_id else "System",
            "created_at": msg.created_at.isoformat() if msg.created_at else None,
        }

    def get_unread_count(self, obj):
        user = self.context["request"].user
        participant = obj.participants.filter(user=user).first()
        qs = obj.messages.exclude(sender=user)
        if participant and participant.last_read_at:
            qs = qs.filter(created_at__gt=participant.last_read_at)
        elif participant is None and not obj.is_broadcast:
            return 0
        return qs.count()


class NotificationSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = (
            "id",
            "category",
            "level",
            "title",
            "body",
            "link_url",
            "subject_type",
            "subject_id",
            "actor",
            "actor_name",
            "is_read",
            "read_at",
            "created_at",
        )
        read_only_fields = fields

    def get_actor_name(self, obj):
        return _user_label(obj.actor) if obj.actor_id else None
