"""
DRF viewsets for messaging + notifications (Step 12).

* ``ConversationViewSet``, scoped chat rooms (work order / property / unit /
  direct / broadcast). Listing is limited to rooms the caller participates in
  (plus org-wide broadcast channels). Provides message history, sending,
  read-receipt acknowledgement, and participant management.
* ``MessageViewSet``, edit / soft-delete an individual message.
* ``NotificationViewSet``, the caller's personal notification feed with
  mark-read / mark-all-read and an unread count.

All endpoints are tenant-scoped and soft-delete aware.
"""
from __future__ import annotations

from django.db.models import Q
from django.utils import timezone
from rest_framework import status as http_status
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from accounts.permissions import IsActiveOrgMember
from core.viewsets import TenantModelViewSet

from . import realtime, services
from .models import (
    Conversation,
    ConversationParticipant,
    Message,
    Notification,
)
from .notifications import serialize_notification, unread_count
from .serializers import (
    ConversationSerializer,
    MessageSerializer,
    NotificationSerializer,
)


class ConversationViewSet(TenantModelViewSet):
    queryset = Conversation.all_objects.select_related(
        "work_order", "property", "unit", "created_by"
    ).prefetch_related("participants__user").all()
    serializer_class = ConversationSerializer
    filterset_fields = ("scope", "work_order", "property", "unit", "is_broadcast")
    search_fields = ("title", "topic")
    ordering_fields = ("last_message_at", "created_at")

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_superuser:
            return qs
        # Only rooms the user participates in, or org-wide broadcasts.
        return qs.filter(
            Q(participants__user=user) | Q(is_broadcast=True)
        ).distinct()

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        scope = serializer.validated_data.get("scope", Conversation.Scope.DIRECT)
        is_broadcast = scope == Conversation.Scope.BROADCAST
        participant_ids = serializer.validated_data.pop("participant_ids", [])
        conversation = serializer.save(
            organization=org,
            created_by=self.request.user,
            is_broadcast=is_broadcast,
        )
        # Creator is always a participant + admin.
        services.ensure_participant(conversation, self.request.user, is_admin=True)
        if not is_broadcast:
            from accounts.models import User

            members = User.objects.filter(
                organization=org, id__in=participant_ids, is_active=True
            )
            for member in members:
                services.ensure_participant(conversation, member)

    @action(detail=True, methods=["get"], url_path="messages")
    def messages(self, request, *args, **kwargs):
        conversation = self.get_object()
        qs = conversation.messages.select_related("sender", "reply_to").prefetch_related(
            "mentions", "attachments"
        )
        page = self.paginate_queryset(qs)
        serializer = MessageSerializer(
            page if page is not None else qs, many=True, context={"request": request}
        )
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="send")
    def send(self, request, *args, **kwargs):
        conversation = self.get_object()
        # Broadcast channels are write-restricted to org admins.
        if conversation.is_broadcast and not request.user.is_org_admin:
            raise PermissionDenied(
                "Only organization administrators can post to a broadcast channel."
            )
        serializer = MessageSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        reply_to = serializer.validated_data.get("reply_to")
        message = services.create_message(
            conversation=conversation,
            sender=request.user,
            body=serializer.validated_data.get("body", ""),
            reply_to=reply_to,
            attachments=request.data.get("attachments_data") or [],
            organization=conversation.organization,
        )
        out = MessageSerializer(message, context={"request": request})
        return Response(out.data, status=http_status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="read")
    def read(self, request, *args, **kwargs):
        conversation = self.get_object()
        count = services.mark_conversation_read(conversation.id, request.user)
        return Response({"acknowledged": count})

    @action(detail=True, methods=["post"], url_path="add-participant")
    def add_participant(self, request, *args, **kwargs):
        conversation = self.get_object()
        user_id = request.data.get("user")
        from accounts.models import User

        org = conversation.organization
        member = User.objects.filter(
            organization=org, id=user_id, is_active=True
        ).first()
        if member is None:
            return Response(
                {"detail": "User not found in this organization."},
                status=http_status.HTTP_404_NOT_FOUND,
            )
        services.ensure_participant(conversation, member)
        services.create_message(
            conversation=conversation,
            sender=None,
            body=f"{member.get_full_name() or member.email} was added to the conversation.",
            kind=Message.Kind.SYSTEM,
        )
        return Response(
            ConversationSerializer(conversation, context={"request": request}).data
        )

    @action(detail=True, methods=["post"], url_path="leave")
    def leave(self, request, *args, **kwargs):
        conversation = self.get_object()
        ConversationParticipant.objects.filter(
            conversation=conversation, user=request.user
        ).delete()
        return Response({"left": True})

    @action(detail=True, methods=["post"], url_path="mute")
    def mute(self, request, *args, **kwargs):
        conversation = self.get_object()
        muted = bool(request.data.get("is_muted", True))
        ConversationParticipant.objects.filter(
            conversation=conversation, user=request.user
        ).update(is_muted=muted)
        return Response({"is_muted": muted})


class MessageViewSet(TenantModelViewSet):
    queryset = Message.all_objects.select_related(
        "sender", "conversation", "reply_to"
    ).prefetch_related("mentions", "attachments").all()
    serializer_class = MessageSerializer
    filterset_fields = ("conversation", "kind", "sender")
    search_fields = ("body",)
    ordering_fields = ("created_at",)

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_superuser:
            return qs
        return qs.filter(
            Q(conversation__participants__user=user)
            | Q(conversation__is_broadcast=True)
        ).distinct()

    @action(detail=True, methods=["get"], url_path=r"attachments/(?P<attachment_id>[0-9]+)")
    def attachment(self, request, attachment_id, **kwargs):
        from django.shortcuts import get_object_or_404
        from core.private_files import private_file
        attachment = get_object_or_404(self.get_object().attachments, pk=attachment_id)
        return private_file(attachment.file.name, attachment.name)

    def perform_update(self, serializer):
        message = self.get_object()
        if message.sender_id != self.request.user.id and not self.request.user.is_superuser:
            raise PermissionDenied("You can only edit your own messages.")
        instance = serializer.save(edited_at=timezone.now())
        realtime.broadcast_message_update(
            instance.conversation_id, services.serialize_message(instance)
        )

    def perform_destroy(self, instance):
        if instance.sender_id != self.request.user.id and not (
            self.request.user.is_superuser or self.request.user.is_org_admin
        ):
            raise PermissionDenied("You can only delete your own messages.")
        instance.delete()  # soft delete
        realtime.broadcast_message_update(
            instance.conversation_id,
            {"id": instance.id, "deleted": True, "conversation": instance.conversation_id},
        )


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    """The caller's personal notification feed."""

    serializer_class = NotificationSerializer
    permission_classes = [IsActiveOrgMember]
    filterset_fields = ("category", "level", "is_read")
    ordering_fields = ("created_at",)

    def get_queryset(self):
        qs = Notification.all_objects.filter(
            recipient=self.request.user, deleted_at__isnull=True
        ).select_related("actor")
        return qs

    @action(detail=False, methods=["get"], url_path="unread-count")
    def unread_count_action(self, request, *args, **kwargs):
        return Response({"unread": unread_count(request.user)})

    @action(detail=True, methods=["post"], url_path="read")
    def mark_read(self, request, *args, **kwargs):
        notification = self.get_queryset().filter(pk=kwargs["pk"]).first()
        if notification is None:
            return Response(status=http_status.HTTP_404_NOT_FOUND)
        notification.mark_read()
        realtime.push_unread_count(request.user.id, unread_count(request.user))
        return Response(serialize_notification(notification))

    @action(detail=False, methods=["post"], url_path="read-all")
    def mark_all_read(self, request, *args, **kwargs):
        now = timezone.now()
        updated = self.get_queryset().filter(is_read=False).update(
            is_read=True, read_at=now
        )
        realtime.push_unread_count(request.user.id, unread_count(request.user))
        return Response({"updated": updated})

    @action(detail=True, methods=["post"], url_path="dismiss")
    def dismiss(self, request, *args, **kwargs):
        notification = self.get_queryset().filter(pk=kwargs["pk"]).first()
        if notification is None:
            return Response(status=http_status.HTTP_404_NOT_FOUND)
        notification.delete()  # soft delete
        realtime.push_unread_count(request.user.id, unread_count(request.user))
        return Response(status=http_status.HTTP_204_NO_CONTENT)
