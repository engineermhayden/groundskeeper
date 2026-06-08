"""Django admin registrations for the accounting domain (Step 10)."""
from __future__ import annotations

from django.contrib import admin

from .models import (
    DepositDispositionLine,
    Expense,
    Invoice,
    InvoiceLineItem,
    MoveOutAccounting,
)


class InvoiceLineItemInline(admin.TabularInline):
    model = InvoiceLineItem
    extra = 0


class DepositDispositionLineInline(admin.TabularInline):
    model = DepositDispositionLine
    extra = 0


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "title",
        "property",
        "category",
        "amount_cents",
        "status",
        "incurred_on",
        "organization",
    )
    list_filter = ("status", "category", "organization")
    search_fields = ("number", "title", "vendor_name", "payment_reference")
    raw_id_fields = ("property", "unit", "work_order", "vendor", "primary_document")


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "bill_to_name",
        "property",
        "status",
        "issue_date",
        "due_date",
        "organization",
    )
    list_filter = ("status", "organization")
    search_fields = ("number", "bill_to_name", "bill_to_email", "memo")
    raw_id_fields = ("property", "unit", "tenancy", "primary_document")
    inlines = [InvoiceLineItemInline]


@admin.register(MoveOutAccounting)
class MoveOutAccountingAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "tenant_name",
        "property",
        "unit",
        "status",
        "move_out_date",
        "organization",
    )
    list_filter = ("status", "organization")
    search_fields = ("number", "tenant_name", "summary", "forwarding_address")
    raw_id_fields = ("property", "unit", "tenancy", "primary_document")
    inlines = [DepositDispositionLineInline]
