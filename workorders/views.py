"""
DRF viewsets for the work-order domain (Step 8).

All endpoints are tenant-scoped, RBAC-gated (``view-work-orders`` to read,
``create-work-orders`` to raise + edit your own, ``manage-work-orders`` for
full control and assignment, ``approve-work-orders`` to approve/reject),
soft-delete aware, and broadcast realtime updates to the work-order Channels
group after each meaningful change.
"""
from __future__ import annotations

from django.utils import timezone
from rest_framework import status as http_status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from core.viewsets import TenantModelViewSet

from accounts.permissions import IsActiveOrgMember

from . import realtime
from .permissions import MANAGE as MANAGE_WORK_ORDERS, WorkOrderAccessPermission
from .models import (
    LaborLine,
    MaterialLine,
    RecurringMaintenanceSchedule,
    WorkOrder,
    WorkOrderComment,
    WorkOrderMedia,
)
from .serializers import (
    LaborLineSerializer,
    MaterialLineSerializer,
    RecurringMaintenanceScheduleSerializer,
    WorkOrderCommentSerializer,
    WorkOrderMediaSerializer,
    WorkOrderSerializer,
)


def _user_label(user):
    if user is None:
        return None
    name = (user.get_full_name() or "").strip()
    return name or user.get_username()


class WorkOrderViewSet(TenantModelViewSet):
    queryset = WorkOrder.all_objects.select_related(
        "property",
        "unit",
        "status",
        "priority",
        "category",
        "approval_status",
        "requested_by",
        "assignee",
        "vendor",
        "approved_by",
    ).all()
    serializer_class = WorkOrderSerializer
    permission_classes = [IsActiveOrgMember, WorkOrderAccessPermission]
    filterset_fields = (
        "status",
        "priority",
        "category",
        "property",
        "unit",
        "assignee",
        "vendor",
        "approval_status",
        "source",
    )
    search_fields = (
        "number",
        "title",
        "description",
        "property__property_number",
        "property__name",
    )
    ordering_fields = (
        "created_at",
        "due_at",
        "scheduled_for",
        "number",
        "completed_at",
    )

    def _can_manage(self, user) -> bool:
        return bool(
            getattr(user, "is_superuser", False)
            or (
                hasattr(user, "has_role_permission")
                and user.has_role_permission(MANAGE_WORK_ORDERS)
            )
        )

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        extra = {"organization": org, "requested_by": self.request.user}
        if not self._can_manage(self.request.user):
            # Assignment is management-only: creators raise unassigned work.
            extra["assignee"] = None
            extra["vendor"] = None
        instance = serializer.save(**extra)
        instance.assign_number()
        instance.save(update_fields=["number"])
        self._notify_assignment(instance, None)

    def perform_update(self, serializer):
        previous = self.get_object()
        prev_status_id = previous.status_id
        prev_assignee_id = previous.assignee_id
        if not self._can_manage(self.request.user):
            # Lock the assignment fields to their existing values so a creator
            # editing their own work order cannot (re)assign it.
            serializer.validated_data.pop("assignee", None)
            serializer.validated_data.pop("vendor", None)
        instance = serializer.save()

        if instance.status_id != prev_status_id:
            self._log_system(
                instance,
                f"Status changed to {instance.status.name}.",
            )
            self._sync_status_timestamps(instance, previous)
            realtime.broadcast_status(
                instance.id,
                {
                    "status": {
                        "id": instance.status_id,
                        "slug": instance.status.slug,
                        "name": instance.status.name,
                        "color": instance.status.color or None,
                    }
                },
            )
        if instance.assignee_id != prev_assignee_id:
            self._log_system(
                instance,
                f"Assigned to {_user_label(instance.assignee) or 'unassigned'}.",
            )
            self._notify_assignment(instance, prev_assignee_id)
        realtime.broadcast_updated(instance.id, {"id": instance.id})

    def _notify_assignment(self, work_order, prev_assignee_id):
        """Notify a newly-assigned user (assignee or vendor) of the work order."""
        from messaging.notifications import notify

        assignee = work_order.assignee
        if assignee is None or assignee.id == prev_assignee_id:
            return
        notify(
            recipient=assignee,
            category="assignment",
            level="info",
            title=f"New assignment: {work_order.number}",
            body=work_order.title,
            link_url=f"/app/work-orders/{work_order.id}/",
            actor=self.request.user,
            subject=work_order,
            organization=work_order.organization,
            email=True,
            sms_message=f"Groundskeeper: you were assigned {work_order.number}, {work_order.title}",
        )

    def _sync_status_timestamps(self, instance, previous):
        """Stamp started/completed timestamps off terminal/in-progress states."""
        fields = []
        if instance.status and instance.status.is_terminal and not instance.completed_at:
            instance.completed_at = timezone.now()
            fields.append("completed_at")
        if (
            instance.status
            and not instance.status.is_terminal
            and instance.started_at is None
            and instance.status.slug not in {"open", "assigned"}
        ):
            instance.started_at = timezone.now()
            fields.append("started_at")
        if fields:
            instance.save(update_fields=fields)

    def _log_system(self, work_order, body):
        comment = WorkOrderComment.objects.create(
            organization_id=work_order.organization_id,
            work_order=work_order,
            author=self.request.user,
            body=body,
            is_system=True,
        )
        realtime.broadcast_comment(
            work_order.id, self._comment_payload(comment)
        )

    @staticmethod
    def _comment_payload(comment):
        return {
            "id": comment.id,
            "work_order": comment.work_order_id,
            "author": comment.author_id,
            "author_name": _user_label(comment.author),
            "body": comment.body,
            "is_system": comment.is_system,
            "created_at": comment.created_at.isoformat(),
        }

    # -- Nested reads -------------------------------------------------------
    @action(detail=True, methods=["get"], url_path="comments")
    def comments(self, request, *args, **kwargs):
        wo = self.get_object()
        qs = wo.comments.all().select_related("author")
        serializer = WorkOrderCommentSerializer(
            qs, many=True, context=self.get_serializer_context()
        )
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="add-comment")
    def add_comment(self, request, *args, **kwargs):
        wo = self.get_object()
        serializer = WorkOrderCommentSerializer(
            data={**request.data, "work_order": wo.id},
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        comment = serializer.save(
            organization_id=wo.organization_id,
            work_order=wo,
            author=request.user,
            is_system=False,
        )
        payload = self._comment_payload(comment)
        realtime.broadcast_comment(wo.id, payload)
        return Response(
            WorkOrderCommentSerializer(
                comment, context=self.get_serializer_context()
            ).data,
            status=http_status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"], url_path="media")
    def media(self, request, *args, **kwargs):
        wo = self.get_object()
        serializer = WorkOrderMediaSerializer(
            wo.media.all(), many=True, context=self.get_serializer_context()
        )
        return Response(serializer.data)

    # -- Status + approval actions -----------------------------------------
    @action(detail=True, methods=["post"], url_path="set-status")
    def set_status(self, request, *args, **kwargs):
        from reference.models import WorkOrderStatus

        wo = self.get_object()
        status_id = request.data.get("status")
        slug = request.data.get("status_slug")
        target = None
        if status_id:
            target = WorkOrderStatus.objects.filter(pk=status_id).first()
        elif slug:
            target = WorkOrderStatus.objects.filter(slug=slug).first()
        if target is None:
            raise ValidationError({"status": "Unknown work-order status."})
        previous = WorkOrder.all_objects.get(pk=wo.pk)
        wo.status = target
        wo.save(update_fields=["status", "updated_at"])
        self._log_system(wo, f"Status changed to {target.name}.")
        self._sync_status_timestamps(wo, previous)
        realtime.broadcast_status(
            wo.id,
            {
                "status": {
                    "id": target.id,
                    "slug": target.slug,
                    "name": target.name,
                    "color": target.color or None,
                }
            },
        )
        return Response(
            self.get_serializer(wo).data, status=http_status.HTTP_200_OK
        )

    @action(detail=True, methods=["post"], url_path="approve")
    def approve(self, request, *args, **kwargs):
        return self._set_approval(request, approved=True)

    @action(detail=True, methods=["post"], url_path="reject")
    def reject(self, request, *args, **kwargs):
        return self._set_approval(request, approved=False)

    def _set_approval(self, request, *, approved):
        from reference.models import ApprovalStatus

        user = request.user
        if not (
            user.is_superuser
            or (
                hasattr(user, "has_role_permission")
                and user.has_role_permission("approve-work-orders")
            )
        ):
            raise PermissionDenied("You may not approve work orders.")

        wo = self.get_object()
        target = ApprovalStatus.objects.filter(
            is_approved=approved, is_terminal=True, is_active=True
        ).first()
        if target is None:
            # Fall back to slug lookup for rejected states.
            slug = "approved" if approved else "rejected"
            target = ApprovalStatus.objects.filter(slug=slug).first()
        if target is None:
            raise ValidationError(
                {"approval_status": "No approval statuses are configured."}
            )

        wo.approval_status = target
        wo.approved_by = user
        wo.approved_at = timezone.now()
        wo.save(update_fields=[
            "approval_status", "approved_by", "approved_at", "updated_at"
        ])
        verb = "approved" if approved else "rejected"
        self._log_system(wo, f"Work order {verb} by {_user_label(user)}.")
        if wo.requested_by_id and wo.requested_by_id != user.id:
            from messaging.notifications import notify

            notify(
                recipient=wo.requested_by,
                category="approval",
                level="success" if approved else "warning",
                title=f"{wo.number} was {verb}",
                body=f"{wo.title}, {verb} by {_user_label(user)}.",
                link_url=f"/app/work-orders/{wo.id}/",
                actor=user,
                subject=wo,
                organization=wo.organization,
                email=True,
            )
        realtime.broadcast_updated(
            wo.id,
            {
                "approval": {
                    "id": target.id,
                    "slug": target.slug,
                    "name": target.name,
                    "is_approved": target.is_approved,
                },
                "approved_by": _user_label(user),
            },
        )
        return Response(
            self.get_serializer(wo).data, status=http_status.HTTP_200_OK
        )


class _WorkOrderChildViewSet(TenantModelViewSet):
    """Base for labor/material lines that broadcasts a parent refresh."""

    required_read_permission = "view-work-orders"
    required_permission = "manage-work-orders"

    def _broadcast_parent(self, instance):
        if getattr(instance, "work_order_id", None):
            realtime.broadcast_updated(
                instance.work_order_id, {"id": instance.work_order_id}
            )

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._broadcast_parent(serializer.instance)

    def perform_update(self, serializer):
        super().perform_update(serializer)
        self._broadcast_parent(serializer.instance)

    def perform_destroy(self, instance):
        work_order_id = getattr(instance, "work_order_id", None)
        super().perform_destroy(instance)
        if work_order_id:
            realtime.broadcast_updated(work_order_id, {"id": work_order_id})


class LaborLineViewSet(_WorkOrderChildViewSet):
    queryset = LaborLine.all_objects.select_related("work_order", "worker").all()
    serializer_class = LaborLineSerializer
    filterset_fields = ("work_order", "worker")
    ordering_fields = ("created_at", "performed_on", "hours")


class MaterialLineViewSet(_WorkOrderChildViewSet):
    queryset = MaterialLine.all_objects.select_related("work_order").all()
    serializer_class = MaterialLineSerializer
    filterset_fields = ("work_order",)
    search_fields = ("description", "supplier")
    ordering_fields = ("created_at", "quantity", "unit_cost_cents")


class WorkOrderCommentViewSet(TenantModelViewSet):
    queryset = WorkOrderComment.all_objects.select_related(
        "work_order", "author"
    ).all()
    serializer_class = WorkOrderCommentSerializer
    required_read_permission = "view-work-orders"
    required_permission = "view-work-orders"  # any member may comment
    filterset_fields = ("work_order", "is_system")
    ordering_fields = ("created_at",)

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        instance = serializer.save(
            organization=org, author=self.request.user, is_system=False
        )
        realtime.broadcast_comment(
            instance.work_order_id,
            WorkOrderViewSet._comment_payload(instance),
        )


class WorkOrderMediaViewSet(_WorkOrderChildViewSet):
    queryset = WorkOrderMedia.all_objects.select_related(
        "work_order", "uploaded_by", "kind"
    ).all()
    serializer_class = WorkOrderMediaSerializer
    filterset_fields = ("work_order", "phase", "kind")
    ordering_fields = ("created_at", "phase")

    @action(detail=True, methods=["get"])
    def download(self, request, **kwargs):
        from core.private_files import private_file
        return private_file(self.get_object().file.name)

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        instance = serializer.save(
            organization=org, uploaded_by=self.request.user
        )
        realtime.broadcast_media(
            instance.work_order_id,
            {
                "id": instance.id,
                "phase": instance.phase,
                "caption": instance.caption,
                "url": instance.url,
            },
        )


class RecurringMaintenanceScheduleViewSet(TenantModelViewSet):
    queryset = RecurringMaintenanceSchedule.all_objects.select_related(
        "property", "unit", "category", "priority"
    ).all()
    serializer_class = RecurringMaintenanceScheduleSerializer
    required_read_permission = "view-work-orders"
    required_permission = "manage-work-orders"
    filterset_fields = ("property", "frequency", "is_active")
    search_fields = ("name", "description", "property__property_number")
    ordering_fields = ("next_run_at", "created_at", "name")

    @action(detail=True, methods=["post"], url_path="run-now")
    def run_now(self, request, *args, **kwargs):
        """Generate a work order from this schedule immediately."""
        from .tasks import generate_from_schedule

        schedule = self.get_object()
        work_order = generate_from_schedule(schedule, advance=False)
        return Response(
            {
                "generated": work_order is not None,
                "work_order": (
                    WorkOrderSerializer(
                        work_order, context=self.get_serializer_context()
                    ).data
                    if work_order is not None
                    else None
                ),
            },
            status=http_status.HTTP_201_CREATED
            if work_order is not None
            else http_status.HTTP_200_OK,
        )
