"""DRF serializers for the accounting domain (Step 10)."""
from __future__ import annotations

from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers

from properties.models import Property, Tenancy, Unit
from properties.resolution import PropertyAutoMatchMixin
from reference.models import ExpenseCategory, InvoiceStatus
from workorders.models import WorkOrder

from .models import (
    DepositDispositionLine,
    Expense,
    Invoice,
    InvoiceLineItem,
    MoveOutAccounting,
)

_AUDIT = ("id", "created_at", "updated_at", "deleted_at", "is_deleted")


def _current_org(context):
    request = context.get("request")
    if request is None:
        return None
    return getattr(request, "organization", None) or getattr(
        getattr(request, "user", None), "organization", None
    )


def _user_label(user):
    if user is None:
        return None
    name = (user.get_full_name() or "").strip()
    return name or user.get_username()


def _validate_same_org(value, context, label="record"):
    org = _current_org(context)
    if value is not None and org is not None and value.organization_id != org.id:
        raise serializers.ValidationError(f"Unknown {label}.")
    return value


def _attachments_for(instance, context):
    """List generic ``MediaAsset`` attachments for an accounting document."""
    from medialib.models import MediaAsset
    from medialib.serializers import MediaAssetSerializer

    ct = ContentType.objects.get_for_model(type(instance))
    qs = (
        MediaAsset.all_objects.filter(
            content_type=ct, object_id=instance.pk, deleted_at__isnull=True
        )
        .select_related("property", "unit", "kind", "uploaded_by")
        .order_by("-created_at")
    )
    return MediaAssetSerializer(qs, many=True, context=context).data


def _document_payload(asset, context):
    if asset is None:
        return None
    from medialib.serializers import MediaAssetSerializer

    return MediaAssetSerializer(asset, context=context).data


# --------------------------------------------------------------------------- #
# Expense
# --------------------------------------------------------------------------- #
class ExpenseSerializer(PropertyAutoMatchMixin, serializers.ModelSerializer):
    property_field = "property"
    unit_field = "unit"

    is_deleted = serializers.BooleanField(read_only=True)
    total_cents = serializers.IntegerField(read_only=True)
    # Auto-match by typing a property number (Step 7); omit property to use the
    # acting user's assignment.
    property = serializers.PrimaryKeyRelatedField(
        queryset=Property.all_objects.all(), required=False, allow_null=True
    )
    property_number = serializers.CharField(write_only=True, required=False)
    property_label = serializers.SerializerMethodField()
    unit_number = serializers.SerializerMethodField()
    category_name = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    vendor_label = serializers.SerializerMethodField()
    submitted_by_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()
    primary_document_detail = serializers.SerializerMethodField()
    attachments = serializers.SerializerMethodField()

    class Meta:
        model = Expense
        fields = (
            "id",
            "number",
            "title",
            "description",
            "property",
            "property_number",
            "property_label",
            "unit",
            "unit_number",
            "work_order",
            "category",
            "category_name",
            "vendor",
            "vendor_name",
            "vendor_label",
            "amount_cents",
            "tax_cents",
            "total_cents",
            "currency",
            "incurred_on",
            "status",
            "status_display",
            "payment_method",
            "paid_on",
            "payment_reference",
            "submitted_by",
            "submitted_by_name",
            "approved_by",
            "approved_by_name",
            "approved_at",
            "primary_document",
            "primary_document_detail",
            "attachments",
            "notes",
            *_AUDIT[1:],
        )
        read_only_fields = (
            *_AUDIT,
            "number",
            "submitted_by",
            "approved_by",
            "approved_at",
        )

    def get_property_label(self, obj):
        return obj.property.property_number if obj.property_id else None

    def get_unit_number(self, obj):
        return obj.unit.unit_number if obj.unit_id else None

    def get_category_name(self, obj):
        return obj.category.name if obj.category_id else None

    def get_vendor_label(self, obj):
        if obj.vendor_id:
            return _user_label(obj.vendor)
        return obj.vendor_name or None

    def get_submitted_by_name(self, obj):
        return _user_label(obj.submitted_by)

    def get_approved_by_name(self, obj):
        return _user_label(obj.approved_by)

    def get_primary_document_detail(self, obj):
        return _document_payload(obj.primary_document, self.context)

    def get_attachments(self, obj):
        return _attachments_for(obj, self.context)

    def validate_unit(self, value):
        return _validate_same_org(value, self.context, "unit")

    def validate_work_order(self, value):
        return _validate_same_org(value, self.context, "work order")

    def validate_amount_cents(self, value):
        if value < 0:
            raise serializers.ValidationError("Amount cannot be negative.")
        return value


# --------------------------------------------------------------------------- #
# Invoice + line items
# --------------------------------------------------------------------------- #
class InvoiceLineItemSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    line_total_cents = serializers.IntegerField(read_only=True)

    class Meta:
        model = InvoiceLineItem
        fields = (
            "id",
            "invoice",
            "description",
            "quantity",
            "unit_price_cents",
            "line_total_cents",
            "sort_order",
            *_AUDIT[1:],
        )
        read_only_fields = (*_AUDIT, "invoice")


class _NestedLineItemSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = InvoiceLineItem
        fields = ("id", "description", "quantity", "unit_price_cents", "sort_order")


class InvoiceSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    subtotal_cents = serializers.IntegerField(read_only=True)
    total_cents = serializers.IntegerField(read_only=True)
    balance_due_cents = serializers.IntegerField(read_only=True)
    property_number = serializers.SerializerMethodField()
    unit_number = serializers.SerializerMethodField()
    status_detail = serializers.SerializerMethodField()
    line_items = _NestedLineItemSerializer(many=True, required=False)
    primary_document_detail = serializers.SerializerMethodField()
    attachments = serializers.SerializerMethodField()

    status = serializers.PrimaryKeyRelatedField(
        queryset=InvoiceStatus.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = Invoice
        fields = (
            "id",
            "number",
            "property",
            "property_number",
            "unit",
            "unit_number",
            "tenancy",
            "status",
            "status_detail",
            "bill_to_name",
            "bill_to_email",
            "bill_to_address",
            "issue_date",
            "due_date",
            "currency",
            "tax_cents",
            "amount_paid_cents",
            "paid_on",
            "subtotal_cents",
            "total_cents",
            "balance_due_cents",
            "memo",
            "notes",
            "line_items",
            "primary_document",
            "primary_document_detail",
            "attachments",
            *_AUDIT[1:],
        )
        read_only_fields = (*_AUDIT, "number")

    def get_property_number(self, obj):
        return obj.property.property_number if obj.property_id else None

    def get_unit_number(self, obj):
        return obj.unit.unit_number if obj.unit_id else None

    def get_status_detail(self, obj):
        if not obj.status_id:
            return None
        return {
            "id": obj.status_id,
            "slug": obj.status.slug,
            "name": obj.status.name,
            "color": getattr(obj.status, "color", "") or None,
            "is_paid": getattr(obj.status, "is_paid", False),
        }

    def get_primary_document_detail(self, obj):
        return _document_payload(obj.primary_document, self.context)

    def get_attachments(self, obj):
        return _attachments_for(obj, self.context)

    def validate_unit(self, value):
        return _validate_same_org(value, self.context, "unit")

    def validate_tenancy(self, value):
        return _validate_same_org(value, self.context, "tenancy")

    def _default_status(self):
        return (
            InvoiceStatus.objects.filter(is_default=True, is_active=True).first()
            or InvoiceStatus.objects.filter(is_active=True).order_by("sort_order").first()
        )

    def _sync_line_items(self, invoice, items_data):
        org_id = invoice.organization_id
        keep_ids = []
        for idx, item in enumerate(items_data):
            item_id = item.get("id")
            payload = {
                "description": item.get("description", ""),
                "quantity": item.get("quantity", 1),
                "unit_price_cents": item.get("unit_price_cents", 0),
                "sort_order": item.get("sort_order", idx),
            }
            if item_id:
                line = InvoiceLineItem.all_objects.filter(
                    pk=item_id, invoice=invoice
                ).first()
                if line:
                    for field, val in payload.items():
                        setattr(line, field, val)
                    line.deleted_at = None
                    line.save()
                    keep_ids.append(line.id)
                    continue
            line = InvoiceLineItem.objects.create(
                organization_id=org_id, invoice=invoice, **payload
            )
            keep_ids.append(line.id)
        # Soft-delete any existing lines the client dropped.
        InvoiceLineItem.objects.filter(invoice=invoice).exclude(
            pk__in=keep_ids
        ).delete()

    def create(self, validated_data):
        items_data = validated_data.pop("line_items", None)
        if not validated_data.get("status"):
            validated_data["status"] = self._default_status()
        invoice = super().create(validated_data)
        if items_data is not None:
            self._sync_line_items(invoice, items_data)
        return invoice

    def update(self, instance, validated_data):
        items_data = validated_data.pop("line_items", None)
        invoice = super().update(instance, validated_data)
        if items_data is not None:
            self._sync_line_items(invoice, items_data)
        return invoice


# --------------------------------------------------------------------------- #
# Move-out accounting + disposition lines
# --------------------------------------------------------------------------- #
class DepositDispositionLineSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    category_name = serializers.SerializerMethodField()

    class Meta:
        model = DepositDispositionLine
        fields = (
            "id",
            "move_out",
            "description",
            "kind",
            "category",
            "category_name",
            "amount_cents",
            "work_order",
            "sort_order",
            *_AUDIT[1:],
        )
        read_only_fields = (*_AUDIT, "move_out")

    def get_category_name(self, obj):
        return obj.category.name if obj.category_id else None


class _NestedDispositionSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = DepositDispositionLine
        fields = (
            "id",
            "description",
            "kind",
            "category",
            "amount_cents",
            "work_order",
            "sort_order",
        )


class MoveOutAccountingSerializer(serializers.ModelSerializer):
    is_deleted = serializers.BooleanField(read_only=True)
    property_number = serializers.SerializerMethodField()
    unit_number = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    total_deductions_cents = serializers.IntegerField(read_only=True)
    total_additional_charges_cents = serializers.IntegerField(read_only=True)
    amount_refunded_cents = serializers.IntegerField(read_only=True)
    amount_owed_by_tenant_cents = serializers.IntegerField(read_only=True)
    finalized_by_name = serializers.SerializerMethodField()
    disposition_lines = _NestedDispositionSerializer(many=True, required=False)
    primary_document_detail = serializers.SerializerMethodField()
    attachments = serializers.SerializerMethodField()

    class Meta:
        model = MoveOutAccounting
        fields = (
            "id",
            "number",
            "property",
            "property_number",
            "unit",
            "unit_number",
            "tenancy",
            "tenant_name",
            "forwarding_address",
            "forwarding_email",
            "forwarding_phone",
            "move_in_date",
            "move_out_date",
            "inspection_date",
            "deposit_held_cents",
            "status",
            "status_display",
            "summary",
            "notes",
            "total_deductions_cents",
            "total_additional_charges_cents",
            "amount_refunded_cents",
            "amount_owed_by_tenant_cents",
            "finalized_by",
            "finalized_by_name",
            "finalized_at",
            "disposition_lines",
            "primary_document",
            "primary_document_detail",
            "attachments",
            *_AUDIT[1:],
        )
        read_only_fields = (
            *_AUDIT,
            "number",
            "finalized_by",
            "finalized_at",
        )

    def get_property_number(self, obj):
        return obj.property.property_number if obj.property_id else None

    def get_unit_number(self, obj):
        return obj.unit.unit_number if obj.unit_id else None

    def get_finalized_by_name(self, obj):
        return _user_label(obj.finalized_by)

    def get_primary_document_detail(self, obj):
        return _document_payload(obj.primary_document, self.context)

    def get_attachments(self, obj):
        return _attachments_for(obj, self.context)

    def validate_property(self, value):
        return _validate_same_org(value, self.context, "property")

    def validate_unit(self, value):
        return _validate_same_org(value, self.context, "unit")

    def validate_tenancy(self, value):
        return _validate_same_org(value, self.context, "tenancy")

    def _sync_lines(self, move_out, lines_data):
        org_id = move_out.organization_id
        keep_ids = []
        for idx, item in enumerate(lines_data):
            item_id = item.get("id")
            payload = {
                "description": item.get("description", ""),
                "kind": item.get("kind", DepositDispositionLine.Kind.DEDUCTION),
                "category": item.get("category"),
                "amount_cents": item.get("amount_cents", 0),
                "work_order": item.get("work_order"),
                "sort_order": item.get("sort_order", idx),
            }
            if item_id:
                line = DepositDispositionLine.all_objects.filter(
                    pk=item_id, move_out=move_out
                ).first()
                if line:
                    for field, val in payload.items():
                        setattr(line, field, val)
                    line.deleted_at = None
                    line.save()
                    keep_ids.append(line.id)
                    continue
            line = DepositDispositionLine.objects.create(
                organization_id=org_id, move_out=move_out, **payload
            )
            keep_ids.append(line.id)
        DepositDispositionLine.objects.filter(move_out=move_out).exclude(
            pk__in=keep_ids
        ).delete()

    def create(self, validated_data):
        lines_data = validated_data.pop("disposition_lines", None)
        move_out = super().create(validated_data)
        if lines_data is not None:
            self._sync_lines(move_out, lines_data)
        return move_out

    def update(self, instance, validated_data):
        lines_data = validated_data.pop("disposition_lines", None)
        move_out = super().update(instance, validated_data)
        if lines_data is not None:
            self._sync_lines(move_out, lines_data)
        return move_out
