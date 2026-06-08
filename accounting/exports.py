"""
QuickBooks / Xero export **stubs** for the accounting domain (Step 10).

These are deliberately lightweight, dependency-free serialisers that shape an
``Expense`` or ``Invoice`` into the JSON envelope each accounting platform's
API expects. They are *stubs*: no network calls are made and no OAuth is wired
up yet. They give the rest of the platform (and a future integration) a stable,
tested boundary, the API surface returns exactly the payload that would be
POSTed to QuickBooks Online or Xero.

Amounts are stored on our models in integer cents; both platforms expect major
units (dollars), so we convert here.
"""
from __future__ import annotations

from decimal import Decimal

SUPPORTED_TARGETS = ("quickbooks", "xero")


def _dollars(cents) -> str:
    return str((Decimal(cents or 0) / Decimal(100)).quantize(Decimal("0.01")))


def _iso(value):
    return value.isoformat() if value else None


# --------------------------------------------------------------------------- #
# Expense (accounts payable)
# --------------------------------------------------------------------------- #
def expense_to_quickbooks(expense) -> dict:
    """Shape an ``Expense`` as a QuickBooks Online ``Purchase`` object."""
    return {
        "_target": "quickbooks",
        "_object": "Purchase",
        "PaymentType": (expense.payment_method or "Cash").title() or "Cash",
        "TxnDate": _iso(expense.incurred_on),
        "DocNumber": expense.number,
        "PrivateNote": expense.notes or expense.description,
        "EntityRef": {"name": expense.vendor_name} if expense.vendor_name else None,
        "Line": [
            {
                "Amount": _dollars(expense.total_cents),
                "DetailType": "AccountBasedExpenseLineDetail",
                "Description": expense.title,
                "AccountBasedExpenseLineDetail": {
                    "AccountRef": {
                        "name": expense.category.name if expense.category_id else "Uncategorized"
                    },
                    "TaxAmount": _dollars(expense.tax_cents),
                },
            }
        ],
        "TotalAmt": _dollars(expense.total_cents),
        "CurrencyRef": {"value": expense.currency or "USD"},
    }


def expense_to_xero(expense) -> dict:
    """Shape an ``Expense`` as a Xero ``Bill`` (ACCPAY invoice)."""
    return {
        "_target": "xero",
        "_object": "Invoice",
        "Type": "ACCPAY",
        "InvoiceNumber": expense.number,
        "Date": _iso(expense.incurred_on),
        "Reference": expense.payment_reference or expense.title,
        "CurrencyCode": expense.currency or "USD",
        "Status": "AUTHORISED" if expense.status == expense.Status.APPROVED else "DRAFT",
        "Contact": {"Name": expense.vendor_name or "Unknown vendor"},
        "LineItems": [
            {
                "Description": expense.title,
                "Quantity": "1",
                "UnitAmount": _dollars(expense.amount_cents),
                "TaxAmount": _dollars(expense.tax_cents),
                "AccountCode": expense.category.slug if expense.category_id else "400",
            }
        ],
    }


# --------------------------------------------------------------------------- #
# Invoice (accounts receivable)
# --------------------------------------------------------------------------- #
def invoice_to_quickbooks(invoice) -> dict:
    """Shape an ``Invoice`` as a QuickBooks Online ``Invoice`` object."""
    return {
        "_target": "quickbooks",
        "_object": "Invoice",
        "DocNumber": invoice.number,
        "TxnDate": _iso(invoice.issue_date),
        "DueDate": _iso(invoice.due_date),
        "CustomerRef": {"name": invoice.bill_to_name or "Customer"},
        "BillEmail": {"Address": invoice.bill_to_email} if invoice.bill_to_email else None,
        "CurrencyRef": {"value": invoice.currency or "USD"},
        "Line": [
            {
                "Amount": _dollars(line.line_total_cents),
                "DetailType": "SalesItemLineDetail",
                "Description": line.description,
                "SalesItemLineDetail": {
                    "Qty": str(line.quantity),
                    "UnitPrice": _dollars(line.unit_price_cents),
                },
            }
            for line in invoice.line_items(manager="all_objects").filter(
                deleted_at__isnull=True
            )
        ],
        "TotalAmt": _dollars(invoice.total_cents),
        "Balance": _dollars(invoice.balance_due_cents),
    }


def invoice_to_xero(invoice) -> dict:
    """Shape an ``Invoice`` as a Xero ``Invoice`` (ACCREC) object."""
    return {
        "_target": "xero",
        "_object": "Invoice",
        "Type": "ACCREC",
        "InvoiceNumber": invoice.number,
        "Date": _iso(invoice.issue_date),
        "DueDate": _iso(invoice.due_date),
        "CurrencyCode": invoice.currency or "USD",
        "Status": (invoice.status.slug.upper() if invoice.status_id else "DRAFT"),
        "Contact": {"Name": invoice.bill_to_name or "Customer"},
        "LineItems": [
            {
                "Description": line.description,
                "Quantity": str(line.quantity),
                "UnitAmount": _dollars(line.unit_price_cents),
            }
            for line in invoice.line_items(manager="all_objects").filter(
                deleted_at__isnull=True
            )
        ],
        "AmountDue": _dollars(invoice.balance_due_cents),
        "AmountPaid": _dollars(invoice.amount_paid_cents),
    }


# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #
_EXPENSE = {"quickbooks": expense_to_quickbooks, "xero": expense_to_xero}
_INVOICE = {"quickbooks": invoice_to_quickbooks, "xero": invoice_to_xero}


def export_expense(expense, target: str) -> dict:
    target = (target or "").lower()
    if target not in _EXPENSE:
        raise ValueError(f"Unsupported export target: {target!r}")
    return _EXPENSE[target](expense)


def export_invoice(invoice, target: str) -> dict:
    target = (target or "").lower()
    if target not in _INVOICE:
        raise ValueError(f"Unsupported export target: {target!r}")
    return _INVOICE[target](invoice)
