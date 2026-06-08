"""
DRF viewsets for the time / mileage / reimbursement domain (Step 11).

Tenant-scoped, soft-delete aware, RBAC-gated. Workers (``log-time`` /
``log-mileage``) create and manage their **own** time entries and mileage logs;
approvers (``approve-time`` / ``approve-reimbursements``) can see and act on the
whole tenant. Reimbursement requests bundle approved expenses, mileage, and
out-of-pocket receipts and are routed through submit → approve/reject → paid.
"""
from __future__ import annotations

from django.utils import timezone
from rest_framework import status as http_status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from core.viewsets import TenantModelViewSet

from .models import (
    ApprovalWorkflow,
    MileageLog,
    ReimbursementLineItem,
    ReimbursementRequest,
    TimeEntry,
)
from .serializers import (
    MileageLogSerializer,
    ReimbursementLineItemSerializer,
    ReimbursementRequestSerializer,
    TimeEntrySerializer,
)


def _has_perm(user, *slugs):
    if getattr(user, "is_superuser", False):
        return True
    if not hasattr(user, "has_role_permission"):
        return False
    return any(user.has_role_permission(s) for s in slugs)


def _user_label(user):
    if user is None:
        return ""
    name = (user.get_full_name() or "").strip()
    return name or user.get_username()


class _ApprovalViewSetMixin:
    """
    Shared own-vs-all scoping + submit/approve/reject actions for payable rows.

    Subclasses set ``approve_permissions`` (the slugs allowed to approve) and
    rely on ``approved_by``/``approved_at``/``submitted_*`` fields existing.
    """

    approve_permissions = ("approve-time",)

    def _can_approve(self, user):
        return _has_perm(user, *self.approve_permissions)

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        # Approvers see the whole tenant; everyone else sees only their own.
        if not self._can_approve(user) and not getattr(user, "is_superuser", False):
            qs = qs.filter(user=user)
        return qs

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        serializer.save(organization=org, user=self.request.user)

    @action(detail=True, methods=["post"], url_path="submit")
    def submit(self, request, *args, **kwargs):
        obj = self.get_object()
        if obj.status not in (ApprovalWorkflow.DRAFT, ApprovalWorkflow.REJECTED):
            raise ValidationError({"status": "Only draft records can be submitted."})
        obj.status = ApprovalWorkflow.SUBMITTED
        obj.submitted_by = request.user
        obj.submitted_at = timezone.now()
        obj.rejection_reason = ""
        obj.save(
            update_fields=[
                "status",
                "submitted_by",
                "submitted_at",
                "rejection_reason",
                "updated_at",
            ]
        )
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"], url_path="approve")
    def approve(self, request, *args, **kwargs):
        if not self._can_approve(request.user):
            raise PermissionDenied("You may not approve these records.")
        obj = self.get_object()
        obj.status = ApprovalWorkflow.APPROVED
        obj.approved_by = request.user
        obj.approved_at = timezone.now()
        obj.rejection_reason = ""
        obj.save(
            update_fields=[
                "status",
                "approved_by",
                "approved_at",
                "rejection_reason",
                "updated_at",
            ]
        )
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"], url_path="reject")
    def reject(self, request, *args, **kwargs):
        if not self._can_approve(request.user):
            raise PermissionDenied("You may not reject these records.")
        obj = self.get_object()
        obj.status = ApprovalWorkflow.REJECTED
        obj.approved_by = request.user
        obj.approved_at = timezone.now()
        obj.rejection_reason = (request.data.get("reason") or "")[:500]
        obj.save(
            update_fields=[
                "status",
                "approved_by",
                "approved_at",
                "rejection_reason",
                "updated_at",
            ]
        )
        return Response(self.get_serializer(obj).data)


class TimeEntryViewSet(_ApprovalViewSetMixin, TenantModelViewSet):
    queryset = TimeEntry.all_objects.select_related(
        "user", "property", "unit", "work_order", "approved_by"
    ).all()
    serializer_class = TimeEntrySerializer
    required_read_permission = "log-time"
    required_permission = "log-time"
    approve_permissions = ("approve-time", "approve-reimbursements")
    filterset_fields = ("status", "property", "unit", "work_order", "user")
    search_fields = ("notes", "property__property_number", "user__email")
    ordering_fields = ("clock_in_at", "clock_out_at", "created_at", "status")

    @action(detail=False, methods=["post"], url_path="clock-in")
    def clock_in(self, request, *args, **kwargs):
        """Start a shift: create a time entry clocked in now."""
        data = dict(request.data)
        data.setdefault("clock_in_at", timezone.now().isoformat())
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        org = getattr(request, "organization", None) or getattr(
            request.user, "organization", None
        )
        instance = serializer.save(organization=org, user=request.user)
        return Response(
            self.get_serializer(instance).data, status=http_status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["post"], url_path="clock-out")
    def clock_out(self, request, *args, **kwargs):
        """End an open shift, optionally capturing a clock-out location."""
        entry = self.get_object()
        if entry.clock_out_at is not None:
            raise ValidationError({"clock_out_at": "This shift is already closed."})
        partial = self.get_serializer(
            entry,
            data={
                "clock_out_at": request.data.get(
                    "clock_out_at", timezone.now().isoformat()
                ),
                "clock_out_location": request.data.get("clock_out_location"),
            },
            partial=True,
        )
        partial.is_valid(raise_exception=True)
        partial.save()
        return Response(self.get_serializer(entry).data)


class MileageLogViewSet(_ApprovalViewSetMixin, TenantModelViewSet):
    queryset = MileageLog.all_objects.select_related(
        "user", "property", "unit", "work_order", "rate", "approved_by"
    ).all()
    serializer_class = MileageLogSerializer
    required_read_permission = "log-mileage"
    required_permission = "log-mileage"
    approve_permissions = ("approve-time", "approve-reimbursements")
    filterset_fields = (
        "status",
        "property",
        "unit",
        "work_order",
        "user",
        "reimbursement_request",
    )
    search_fields = (
        "purpose",
        "notes",
        "start_address",
        "end_address",
        "property__property_number",
    )
    ordering_fields = ("trip_date", "distance_miles", "created_at", "status")


class ReimbursementRequestViewSet(TenantModelViewSet):
    queryset = ReimbursementRequest.all_objects.select_related(
        "user", "approver"
    ).prefetch_related("expenses", "mileage_logs", "line_items").all()
    serializer_class = ReimbursementRequestSerializer
    required_read_permission = "view-reimbursements"
    required_permission = "manage-reimbursements"
    filterset_fields = ("status", "user")
    search_fields = ("number", "title", "description", "payout_reference")
    ordering_fields = ("created_at", "status", "number", "paid_at")

    def _can_approve(self, user):
        return _has_perm(user, "approve-reimbursements", "manage-accounting")

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not self._can_approve(user) and not getattr(user, "is_superuser", False):
            qs = qs.filter(user=user)
        return qs

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        instance = serializer.save(organization=org, user=self.request.user)
        instance.assign_number()
        instance.save(update_fields=["number"])

    @action(detail=True, methods=["post"], url_path="submit")
    def submit(self, request, *args, **kwargs):
        req = self.get_object()
        if req.status not in (ApprovalWorkflow.DRAFT, ApprovalWorkflow.REJECTED):
            raise ValidationError({"status": "Only draft requests can be submitted."})
        req.status = ApprovalWorkflow.SUBMITTED
        req.submitted_at = timezone.now()
        req.rejection_reason = ""
        req.save(
            update_fields=["status", "submitted_at", "rejection_reason", "updated_at"]
        )
        return Response(self.get_serializer(req).data)

    @action(detail=True, methods=["post"], url_path="approve")
    def approve(self, request, *args, **kwargs):
        if not self._can_approve(request.user):
            raise PermissionDenied("You may not approve reimbursements.")
        req = self.get_object()
        req.status = ApprovalWorkflow.APPROVED
        req.approver = request.user
        req.approved_at = timezone.now()
        req.rejection_reason = ""
        req.save(
            update_fields=[
                "status",
                "approver",
                "approved_at",
                "rejection_reason",
                "updated_at",
            ]
        )
        self._notify_decision(req, approved=True)
        return Response(self.get_serializer(req).data)

    @action(detail=True, methods=["post"], url_path="reject")
    def reject(self, request, *args, **kwargs):
        if not self._can_approve(request.user):
            raise PermissionDenied("You may not reject reimbursements.")
        req = self.get_object()
        req.status = ApprovalWorkflow.REJECTED
        req.approver = request.user
        req.approved_at = timezone.now()
        req.rejection_reason = (request.data.get("reason") or "")[:500]
        req.save(
            update_fields=[
                "status",
                "approver",
                "approved_at",
                "rejection_reason",
                "updated_at",
            ]
        )
        self._notify_decision(req, approved=False)
        return Response(self.get_serializer(req).data)

    def _notify_decision(self, req, *, approved):
        """Notify the requester when their reimbursement is approved/rejected."""
        if not req.user_id or req.user_id == self.request.user.id:
            return
        from messaging.notifications import notify

        verb = "approved" if approved else "rejected"
        extra = ""
        if not approved and req.rejection_reason:
            extra = f", {req.rejection_reason}"
        notify(
            recipient=req.user,
            category="approval",
            level="success" if approved else "warning",
            title=f"Reimbursement {req.number} {verb}",
            body=f"{req.title or 'Your reimbursement request'} was {verb}"
            f" by {_user_label(self.request.user)}{extra}.",
            link_url="/app/timetracking/",
            actor=self.request.user,
            subject=req,
            organization=req.organization,
            email=True,
        )
    def mark_paid(self, request, *args, **kwargs):
        """Record the payout reference and flip the request to paid."""
        if not self._can_approve(request.user):
            raise PermissionDenied("You may not pay reimbursements.")
        req = self.get_object()
        if req.status != ApprovalWorkflow.APPROVED:
            raise ValidationError(
                {"status": "Only approved requests can be marked paid."}
            )
        req.payout_reference = (request.data.get("payout_reference") or "")[:120]
        req.payout_method = (request.data.get("payout_method") or "")[:40]
        req.status = ApprovalWorkflow.PAID
        req.paid_at = timezone.now()
        req.save(
            update_fields=[
                "payout_reference",
                "payout_method",
                "status",
                "paid_at",
                "updated_at",
            ]
        )
        return Response(self.get_serializer(req).data)

    @action(detail=True, methods=["post"], url_path="add-mileage")
    def add_mileage(self, request, *args, **kwargs):
        """Attach one or more mileage logs to this request."""
        req = self.get_object()
        ids = request.data.get("mileage_log_ids") or request.data.get("mileage_log_id")
        if ids is None:
            raise ValidationError({"mileage_log_ids": "Provide mileage_log_ids."})
        if not isinstance(ids, (list, tuple)):
            ids = [ids]
        org_id = req.organization_id
        MileageLog.objects.filter(pk__in=ids, organization_id=org_id).update(
            reimbursement_request=req
        )
        return Response(self.get_serializer(req).data)

    @action(detail=True, methods=["post"], url_path="remove-mileage")
    def remove_mileage(self, request, *args, **kwargs):
        req = self.get_object()
        ids = request.data.get("mileage_log_ids") or request.data.get("mileage_log_id")
        if not isinstance(ids, (list, tuple)):
            ids = [ids] if ids is not None else []
        MileageLog.objects.filter(
            pk__in=ids, reimbursement_request=req
        ).update(reimbursement_request=None)
        return Response(self.get_serializer(req).data)


class ReimbursementLineItemViewSet(TenantModelViewSet):
    queryset = ReimbursementLineItem.all_objects.select_related(
        "request", "category", "receipt"
    ).all()
    serializer_class = ReimbursementLineItemSerializer
    required_read_permission = "view-reimbursements"
    required_permission = "manage-reimbursements"
    filterset_fields = ("request", "category")
    ordering_fields = ("sort_order", "created_at")
