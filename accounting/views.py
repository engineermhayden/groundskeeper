"""
DRF viewsets for the accounting domain (Step 10).

Tenant-scoped, RBAC-gated (``view-accounting`` to read, ``manage-accounting``
to write), soft-delete aware. Provides full CRUD for ``Expense`` and ``Invoice``
(AR/AP) plus the ``MoveOutAccounting`` digital-backup record, an approval
action for expenses, a finalize action for move-out files, a media-attach
helper, and QuickBooks / Xero export stubs.
"""
from __future__ import annotations

from django.utils import timezone
from rest_framework import status as http_status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from core.viewsets import TenantModelViewSet

from . import exports
from .models import (
    DepositDispositionLine,
    Expense,
    Invoice,
    InvoiceLineItem,
    MoveOutAccounting,
)
from .serializers import (
    DepositDispositionLineSerializer,
    ExpenseSerializer,
    InvoiceLineItemSerializer,
    InvoiceSerializer,
    MoveOutAccountingSerializer,
)


def _can_approve(user):
    return bool(
        getattr(user, "is_superuser", False)
        or (
            hasattr(user, "has_role_permission")
            and (
                user.has_role_permission("manage-accounting")
                or user.has_role_permission("approve-reimbursements")
            )
        )
    )


def _attach_media(request, instance):
    """Point one or more existing ``MediaAsset`` rows at this document."""
    from django.contrib.contenttypes.models import ContentType

    from medialib.models import MediaAsset
    from medialib.serializers import MediaAssetSerializer

    media_ids = request.data.get("media_ids") or request.data.get("media_id")
    if media_ids is None:
        raise ValidationError({"media_ids": "Provide media_ids to attach."})
    if not isinstance(media_ids, (list, tuple)):
        media_ids = [media_ids]

    org = getattr(request, "organization", None) or getattr(
        request.user, "organization", None
    )
    ct = ContentType.objects.get_for_model(type(instance))
    attached = []
    for mid in media_ids:
        asset = MediaAsset.all_objects.filter(pk=mid, deleted_at__isnull=True).first()
        if asset is None:
            continue
        if org is not None and asset.organization_id != org.id:
            continue
        asset.content_type = ct
        asset.object_id = instance.pk
        asset.save(update_fields=["content_type", "object_id", "updated_at"])
        attached.append(asset)
    # Make the first attachment the primary document if none is set yet.
    if attached and getattr(instance, "primary_document_id", None) is None:
        instance.primary_document = attached[0]
        instance.save(update_fields=["primary_document", "updated_at"])
    return MediaAssetSerializer(
        attached, many=True, context={"request": request}
    ).data


class ExpenseViewSet(TenantModelViewSet):
    queryset = Expense.all_objects.select_related(
        "property",
        "unit",
        "work_order",
        "category",
        "vendor",
        "submitted_by",
        "approved_by",
        "primary_document",
    ).all()
    serializer_class = ExpenseSerializer
    required_read_permission = "view-accounting"
    required_permission = "manage-accounting"
    filterset_fields = ("status", "category", "property", "unit", "work_order", "vendor")
    search_fields = (
        "number",
        "title",
        "description",
        "vendor_name",
        "payment_reference",
        "property__property_number",
    )
    ordering_fields = ("incurred_on", "created_at", "amount_cents", "number", "status")

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        instance = serializer.save(
            organization=org, submitted_by=self.request.user
        )
        instance.assign_number()
        instance.save(update_fields=["number"])

    @action(detail=True, methods=["post"], url_path="approve")
    def approve(self, request, *args, **kwargs):
        return self._set_approval(request, approved=True)

    @action(detail=True, methods=["post"], url_path="reject")
    def reject(self, request, *args, **kwargs):
        return self._set_approval(request, approved=False)

    def _set_approval(self, request, *, approved):
        if not _can_approve(request.user):
            raise PermissionDenied("You may not approve expenses.")
        expense = self.get_object()
        expense.status = (
            Expense.Status.APPROVED if approved else Expense.Status.REJECTED
        )
        expense.approved_by = request.user
        expense.approved_at = timezone.now()
        expense.save(
            update_fields=["status", "approved_by", "approved_at", "updated_at"]
        )
        return Response(self.get_serializer(expense).data)

    @action(detail=True, methods=["post"], url_path="attach-media")
    def attach_media(self, request, *args, **kwargs):
        instance = self.get_object()
        data = _attach_media(request, instance)
        return Response(
            {"attached": data}, status=http_status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["get"], url_path="export")
    def export(self, request, *args, **kwargs):
        target = request.query_params.get("target", "quickbooks")
        try:
            payload = exports.export_expense(self.get_object(), target)
        except ValueError as exc:
            raise ValidationError({"target": str(exc)})
        return Response(payload)


class InvoiceViewSet(TenantModelViewSet):
    queryset = Invoice.all_objects.select_related(
        "property", "unit", "tenancy", "status", "primary_document"
    ).all()
    serializer_class = InvoiceSerializer
    required_read_permission = "view-accounting"
    required_permission = "manage-accounting"
    filterset_fields = ("status", "property", "unit", "tenancy")
    search_fields = (
        "number",
        "bill_to_name",
        "bill_to_email",
        "memo",
        "property__property_number",
    )
    ordering_fields = ("issue_date", "due_date", "created_at", "number")

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        instance = serializer.save(organization=org)
        instance.assign_number()
        instance.save(update_fields=["number"])

    @action(detail=True, methods=["post"], url_path="record-payment")
    def record_payment(self, request, *args, **kwargs):
        if not _can_approve(request.user):
            raise PermissionDenied("You may not record payments.")
        invoice = self.get_object()
        try:
            amount = int(request.data.get("amount_cents"))
        except (TypeError, ValueError):
            raise ValidationError({"amount_cents": "A whole-cent amount is required."})
        if amount < 0:
            raise ValidationError({"amount_cents": "Amount cannot be negative."})
        invoice.amount_paid_cents = (invoice.amount_paid_cents or 0) + amount
        invoice.paid_on = request.data.get("paid_on") or timezone.localdate()
        fields = ["amount_paid_cents", "paid_on", "updated_at"]
        # Flip to a paid status when fully settled, if one is configured.
        if invoice.balance_due_cents == 0:
            from reference.models import InvoiceStatus

            paid_status = InvoiceStatus.objects.filter(
                is_paid=True, is_active=True
            ).first()
            if paid_status:
                invoice.status = paid_status
                fields.append("status")
        invoice.save(update_fields=fields)
        return Response(self.get_serializer(invoice).data)

    @action(detail=True, methods=["post"], url_path="attach-media")
    def attach_media(self, request, *args, **kwargs):
        instance = self.get_object()
        data = _attach_media(request, instance)
        return Response(
            {"attached": data}, status=http_status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["get"], url_path="export")
    def export(self, request, *args, **kwargs):
        target = request.query_params.get("target", "quickbooks")
        try:
            payload = exports.export_invoice(self.get_object(), target)
        except ValueError as exc:
            raise ValidationError({"target": str(exc)})
        return Response(payload)


class InvoiceLineItemViewSet(TenantModelViewSet):
    queryset = InvoiceLineItem.all_objects.select_related("invoice").all()
    serializer_class = InvoiceLineItemSerializer
    required_read_permission = "view-accounting"
    required_permission = "manage-accounting"
    filterset_fields = ("invoice",)
    ordering_fields = ("sort_order", "created_at")


class MoveOutAccountingViewSet(TenantModelViewSet):
    queryset = MoveOutAccounting.all_objects.select_related(
        "property", "unit", "tenancy", "finalized_by", "primary_document"
    ).all()
    serializer_class = MoveOutAccountingSerializer
    required_read_permission = "view-accounting"
    required_permission = "manage-accounting"
    filterset_fields = ("status", "property", "unit", "tenancy")
    search_fields = (
        "number",
        "tenant_name",
        "summary",
        "notes",
        "forwarding_address",
        "forwarding_email",
        "property__property_number",
    )
    ordering_fields = ("move_out_date", "created_at", "number", "status")

    def perform_create(self, serializer):
        org = getattr(self.request, "organization", None) or getattr(
            self.request.user, "organization", None
        )
        instance = serializer.save(organization=org)
        instance.assign_number()
        instance.save(update_fields=["number"])

    @action(detail=True, methods=["post"], url_path="finalize")
    def finalize(self, request, *args, **kwargs):
        if not _can_approve(request.user):
            raise PermissionDenied("You may not finalize move-out files.")
        move_out = self.get_object()
        move_out.status = MoveOutAccounting.Status.FINALIZED
        move_out.finalized_by = request.user
        move_out.finalized_at = timezone.now()
        move_out.save(
            update_fields=["status", "finalized_by", "finalized_at", "updated_at"]
        )
        return Response(self.get_serializer(move_out).data)

    @action(detail=True, methods=["post"], url_path="attach-media")
    def attach_media(self, request, *args, **kwargs):
        instance = self.get_object()
        data = _attach_media(request, instance)
        return Response(
            {"attached": data}, status=http_status.HTTP_201_CREATED
        )


class DepositDispositionLineViewSet(TenantModelViewSet):
    queryset = DepositDispositionLine.all_objects.select_related(
        "move_out", "category", "work_order"
    ).all()
    serializer_class = DepositDispositionLineSerializer
    required_read_permission = "view-accounting"
    required_permission = "manage-accounting"
    filterset_fields = ("move_out", "kind", "category")
    ordering_fields = ("sort_order", "created_at")
