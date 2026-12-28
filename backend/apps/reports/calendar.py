"""Dashboard calendar: dated things to act on or remember, limited to the user's modules."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError

from apps.accounts_users.roles import Module
from apps.core.money import ZERO
from apps.purchases.models import PurchaseInvoice, PurchaseOrder
from apps.sales.models import SalesInvoice

MAX_DAYS = 100


def _event(date, kind: str, title: str, detail: str = "", amount: Decimal | None = None,
           done: bool = False, href: str = "") -> dict[str, Any]:  # fmt: skip
    return {"date": date, "type": kind, "title": title, "detail": detail, "amount": amount,
            "done": done, "href": href}  # fmt: skip


def calendar_events(user, d_from: dt.date, d_to: dt.date) -> list[dict[str, Any]]:
    if d_to < d_from or (d_to - d_from).days > MAX_DAYS:
        raise ValidationError(f"Ask for at most {MAX_DAYS} days at a time.")
    events: list[dict[str, Any]] = []

    if user.has_module(Module.PURCHASES):
        orders = PurchaseOrder.objects.exclude(status="cancelled").select_related("supplier")
        for o in orders.filter(origin="india"):
            billed = PurchaseInvoice.objects.filter(receipt__order=o).exclude(status="cancelled")
            paid = sum((i.paid_amount for i in billed), ZERO)
            stages = (
                (o.bbni_date, "BBNI made, given to transport"),
                (o.border_arrival_date, "Yarn reached the border"),
                (o.border_tax_paid_date, "Border tax paid"),
                (o.delivered_date, "Yarn delivered to the mill"),
            )
            for day, label in stages:
                if day and d_from <= day <= d_to:
                    events.append(_event(day, "shipment", f"{label} · {o.number}", o.supplier.name,
                                         done=True, href="/purchases"))  # fmt: skip
            due = o.payment_due_date
            if due and d_from <= due <= d_to and paid < o.total:
                events.append(_event(due, "payment_due", f"Pay {o.supplier.name} · {o.number}",
                                     "Whole amount for the import", o.total - paid,
                                     href="/purchases"))  # fmt: skip
        for o in orders.filter(status__in=["confirmed", "partially_received"],
                               expected_date__gte=d_from, expected_date__lte=d_to):  # fmt: skip
            events.append(_event(o.expected_date, "expected", f"Delivery expected · {o.number}",
                                 o.supplier.name, href="/purchases"))  # fmt: skip
        invoices = PurchaseInvoice.objects.filter(
            status="posted", due_date__gte=d_from, due_date__lte=d_to
        ).select_related("supplier", "receipt__order")
        for i in invoices:
            if i.outstanding <= 0:
                continue
            if i.receipt and i.receipt.order and i.receipt.order.origin == "india":
                continue  # its payment date is shown on the import order
            events.append(_event(i.due_date, "payment_due", f"Pay {i.supplier.name} · {i.number}",
                                 "Supplier bill", i.outstanding, href="/purchases/invoices"))  # fmt: skip

    if user.has_module(Module.SALES):
        invoices = SalesInvoice.objects.filter(
            status="posted", due_date__gte=d_from, due_date__lte=d_to
        ).select_related("customer")
        for i in invoices:
            if i.outstanding > 0:
                events.append(_event(i.due_date, "collect", f"Collect from {i.customer.name} · {i.number}",
                                     "Customer invoice", i.outstanding, href="/sales"))  # fmt: skip

    return sorted(events, key=lambda e: (e["date"], e["type"]))
