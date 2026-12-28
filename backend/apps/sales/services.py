"""Sales business logic.

Flow: Quotation -> Sales order -> Delivery note (reserves rolls) -> Invoice (issues rolls,
books revenue and COGS) -> Receipt. Returns (credit notes) put rolls back at their original cost.

Books on an invoice:   Dr Accounts Receivable / Cr Sales + Cr VAT Output
                       Dr Cost of Goods Sold / Cr Inventory - Finished Goods (at roll cost)
Books on a return:     Dr Sales Returns + Dr VAT Output / Cr Accounts Receivable
                       Dr Inventory - Finished Goods / Cr Cost of Goods Sold
Books on a receipt:    Dr Cash/Bank / Cr Accounts Receivable
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounting import services as acc
from apps.accounting.integration import movements_for, post_stock_journal
from apps.accounting.models import VoucherType
from apps.core import services as core
from apps.core.models import AppSetting
from apps.core.money import ZERO, D, q2, vat_split
from apps.inventory import services as stock
from apps.inventory.models import FabricRoll, MovementType

from .models import (
    CustomerReceipt,
    DeliveryNote,
    DeliveryRoll,
    InvoiceRoll,
    Quotation,
    QuotationLine,
    ReceiptAllocation,
    SalesInvoice,
    SalesInvoiceLine,
    SalesOrder,
    SalesOrderLine,
    SalesReturn,
    SalesReturnLine,
)

# ------------------------------------------------------------------ helpers


def default_vat_rate() -> Decimal:
    s = AppSetting.load()
    return s.vat_rate if s.vat_registered else ZERO


def price_line(qty, rate, discount_pct, vat_rate) -> dict[str, Decimal]:
    """gross = qty x rate; discount is a % of gross; VAT is charged on the discounted amount."""
    pct = D(discount_pct or 0)
    if not (0 <= pct <= 100):
        raise ValidationError("Discount must be between 0 and 100 percent.")
    gross = q2(D(qty) * D(rate))
    disc = q2(gross * pct / Decimal("100"))
    taxable = gross - disc
    vat, total = vat_split(taxable, vat_rate)
    return {"discount_amount": disc, "taxable": taxable, "vat": vat, "amount": total}


def _need(lines, what="line") -> None:
    if not lines:
        raise ValidationError(f"Add at least one {what}.")


def _check_customer(customer) -> None:
    if not customer.is_active:
        raise ValidationError(f"Customer {customer.name} is inactive.")


def _totals(doc, lines) -> None:
    doc.taxable_amount = sum((ln.taxable for ln in lines), ZERO)
    doc.vat_amount = sum((ln.vat for ln in lines), ZERO)
    doc.total = doc.taxable_amount + doc.vat_amount
    doc.save(update_fields=["taxable_amount", "vat_amount", "total", "updated_at"])


def _spread(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split `total` by weight; the last share absorbs the rounding remainder."""
    whole = sum(weights, ZERO)
    out, used = [], ZERO
    for i, w in enumerate(weights):
        v = total - used if i == len(weights) - 1 else q2(total * w / whole)
        out.append(v)
        used += v
    return out


# ------------------------------------------------------------------ balances and credit


def customer_outstanding(customer) -> Decimal:
    """What the customer owes: opening balance + unpaid invoices - unallocated advances."""
    inv = SalesInvoice.objects.filter(
        customer=customer, status=SalesInvoice.Status.POSTED
    ).aggregate(t=Sum("total"), p=Sum("paid_amount"), r=Sum("returned_amount"))
    owed = (inv["t"] or ZERO) - (inv["p"] or ZERO) - (inv["r"] or ZERO)
    rec = CustomerReceipt.objects.filter(customer=customer, status=CustomerReceipt.Status.POSTED)
    advances = (rec.aggregate(t=Sum("amount"))["t"] or ZERO) - (
        ReceiptAllocation.objects.filter(receipt__in=rec).aggregate(t=Sum("amount"))["t"] or ZERO
    )
    return customer.opening_balance + owed - advances


def credit_check(customer, extra: Decimal) -> list[str]:
    """Warnings (or a ValidationError when the rule is 'block') for exceeding the credit limit.

    A limit of 0 means no limit has been set for the customer.
    """
    limit = customer.credit_limit
    if limit <= 0:
        return []
    before = customer_outstanding(customer)
    after = before + extra
    if after <= limit:
        return []
    msg = (
        f"Credit limit exceeded for {customer.name}: limit {limit}, outstanding {before} "
        f"+ this invoice {extra} = {after}."
    )
    if AppSetting.load().credit_limit_rule == AppSetting.CreditLimitRule.BLOCK:
        raise ValidationError(msg)
    return [msg]


# ------------------------------------------------------------------ quotations


def _write_priced_lines(model, fk: str, parent, lines: list[dict]) -> None:
    parent.lines.all().delete()
    objs = []
    for ln in lines:
        if D(ln["qty_m"]) <= 0:
            raise ValidationError("Quantity must be greater than zero.")
        if D(ln["rate"]) < 0:
            raise ValidationError("Rate cannot be negative.")
        vat_rate = ln.get("vat_rate", default_vat_rate())
        calc = price_line(ln["qty_m"], ln["rate"], ln.get("discount_pct", 0), vat_rate)
        objs.append(
            model(**{fk: parent}, variant=ln["variant"], qty_m=q2(ln["qty_m"]), rate=q2(ln["rate"]),
                  discount_pct=ln.get("discount_pct", 0), vat_rate=vat_rate, **calc)
        )  # fmt: skip
    model.objects.bulk_create(objs)
    _totals(parent, objs)


@transaction.atomic
def create_quotation(*, header: dict[str, Any], lines: list[dict], user=None) -> Quotation:
    _need(lines)
    _check_customer(header["customer"])
    q = Quotation.objects.create(
        number=core.next_document_number("quotation", header["date"]), created_by=user, **header
    )
    _write_priced_lines(QuotationLine, "quotation", q, lines)
    return q


@transaction.atomic
def update_quotation(q: Quotation, *, header: dict[str, Any], lines: list[dict], user=None):
    q = Quotation.objects.select_for_update().get(pk=q.pk)
    if q.status != Quotation.Status.DRAFT:
        raise ValidationError("Only draft quotations can be edited.")
    _need(lines)
    for k, v in header.items():
        setattr(q, k, v)
    q.save()
    _write_priced_lines(QuotationLine, "quotation", q, lines)
    return q


def _quote_step(q: Quotation, allowed: tuple[str, ...], to: str) -> Quotation:
    q = Quotation.objects.select_for_update().get(pk=q.pk)
    if q.status not in allowed:
        raise ValidationError(f"A {q.status} quotation cannot move to {to}.")
    q.status = to
    q.save(update_fields=["status", "updated_at"])
    return q


@transaction.atomic
def send_quotation(q, *, user=None):
    return _quote_step(q, ("draft",), Quotation.Status.SENT)


@transaction.atomic
def accept_quotation(q, *, user=None):
    return _quote_step(q, ("sent", "draft"), Quotation.Status.ACCEPTED)


@transaction.atomic
def reject_quotation(q, *, user=None):
    return _quote_step(q, ("sent", "draft"), Quotation.Status.REJECTED)


@transaction.atomic
def convert_quotation(q: Quotation, *, user=None) -> SalesOrder:
    """Create a draft sales order from a quotation (sent or accepted)."""
    q = Quotation.objects.select_for_update().get(pk=q.pk)
    if q.status not in (Quotation.Status.SENT, Quotation.Status.ACCEPTED, Quotation.Status.DRAFT):
        raise ValidationError(f"A {q.status} quotation cannot be converted.")
    order = create_order(
        header={"customer": q.customer, "date": dt.date.today(), "quotation": q, "notes": q.notes},
        lines=[{"variant": ln.variant, "qty_m": ln.qty_m, "rate": ln.rate,
                "discount_pct": ln.discount_pct, "vat_rate": ln.vat_rate} for ln in q.lines.all()],
        user=user,
    )  # fmt: skip
    q.status = Quotation.Status.CONVERTED
    q.save(update_fields=["status", "updated_at"])
    return order


# ------------------------------------------------------------------ sales orders


@transaction.atomic
def create_order(*, header: dict[str, Any], lines: list[dict], user=None) -> SalesOrder:
    _need(lines)
    _check_customer(header["customer"])
    o = SalesOrder.objects.create(
        number=core.next_document_number("sales_order", header["date"]), created_by=user, **header
    )
    _write_priced_lines(SalesOrderLine, "order", o, lines)
    return o


@transaction.atomic
def update_order(o: SalesOrder, *, header: dict[str, Any], lines: list[dict], user=None):
    o = SalesOrder.objects.select_for_update().get(pk=o.pk)
    if o.status != SalesOrder.Status.DRAFT:
        raise ValidationError("Only draft sales orders can be edited.")
    _need(lines)
    for k, v in header.items():
        setattr(o, k, v)
    o.save()
    _write_priced_lines(SalesOrderLine, "order", o, lines)
    return o


@transaction.atomic
def confirm_order(o: SalesOrder, *, user=None) -> SalesOrder:
    o = SalesOrder.objects.select_for_update().get(pk=o.pk)
    if o.status != SalesOrder.Status.DRAFT:
        raise ValidationError("Only draft sales orders can be confirmed.")
    o.status = SalesOrder.Status.CONFIRMED
    o.save(update_fields=["status", "updated_at"])
    return o


@transaction.atomic
def cancel_order(o: SalesOrder, *, user=None) -> SalesOrder:
    o = SalesOrder.objects.select_for_update().get(pk=o.pk)
    if o.status == SalesOrder.Status.CANCELLED:
        raise ValidationError("This sales order is already cancelled.")
    if o.invoices.filter(status=SalesInvoice.Status.POSTED).exists():
        raise ValidationError("Invoices have been posted against this order; cancel them first.")
    if o.deliveries.filter(status=DeliveryNote.Status.POSTED).exists():
        raise ValidationError("Deliveries are open against this order; cancel them first.")
    o.status = SalesOrder.Status.CANCELLED
    o.cancelled_by, o.cancelled_at = user, timezone.now()
    o.save()
    return o


def _apply_invoiced(order: SalesOrder, per_variant: dict[int, Decimal], sign: int) -> None:
    """Add (sign=+1) or remove (-1) invoiced meters on the order's lines; refresh its status."""
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    lines = list(order.lines.select_for_update().order_by("id"))
    for vid, meters in per_variant.items():
        matching = [ln for ln in lines if ln.variant_id == vid]
        if not matching:
            continue  # something sold that was not on the order: nothing to count against
        left = meters
        if sign > 0:
            for ln in matching:
                take = min(left, max(ln.qty_m - ln.invoiced_m, ZERO))
                ln.invoiced_m += take
                left -= take
            if left > 0:  # over-invoicing lands on the last matching line
                matching[-1].invoiced_m += left
        else:
            for ln in reversed(matching):
                take = min(left, ln.invoiced_m)
                ln.invoiced_m -= take
                left -= take
    for ln in lines:
        ln.save(update_fields=["invoiced_m"])
    if order.status in (SalesOrder.Status.CONFIRMED, SalesOrder.Status.COMPLETED):
        done = all(ln.invoiced_m >= ln.qty_m for ln in lines)
        order.status = SalesOrder.Status.COMPLETED if done else SalesOrder.Status.CONFIRMED
        order.save(update_fields=["status", "updated_at"])


# ------------------------------------------------------------------ delivery notes


def _check_free_rolls(rolls: list[FabricRoll], what: str = "delivered") -> None:
    if not rolls:
        raise ValidationError("Select at least one roll.")
    seen: set[int] = set()
    # read the live status: callers may hold stale objects
    live = dict(FabricRoll.objects.filter(pk__in=[r.pk for r in rolls]).values_list("pk", "status"))
    for r in rolls:
        if r.pk in seen:
            raise ValidationError(f"Roll {r.roll_no} is selected twice.")
        seen.add(r.pk)
        if live.get(r.pk) != FabricRoll.Status.IN_STOCK:
            raise ValidationError(f"Roll {r.roll_no} cannot be {what}: it is {live.get(r.pk)}.")


def _write_delivery_rolls(d: DeliveryNote, rolls: list[FabricRoll]) -> None:
    d.rolls.all().delete()
    DeliveryRoll.objects.bulk_create([DeliveryRoll(delivery=d, roll=r) for r in rolls])


@transaction.atomic
def create_delivery(*, header: dict[str, Any], rolls: list[FabricRoll], user=None) -> DeliveryNote:
    _check_customer(header["customer"])
    _check_free_rolls(rolls)
    order = header.get("order")
    if order is not None and order.customer_id != header["customer"].pk:
        raise ValidationError("The delivery customer must match the sales order.")
    if order is not None and order.status != SalesOrder.Status.CONFIRMED:
        raise ValidationError(f"Order {order.number} is {order.status}; it cannot be delivered.")
    d = DeliveryNote.objects.create(
        number=core.next_document_number("delivery", header["date"]), created_by=user, **header
    )
    _write_delivery_rolls(d, rolls)
    return d


@transaction.atomic
def update_delivery(d: DeliveryNote, *, header: dict[str, Any], rolls: list[FabricRoll], user=None):
    d = DeliveryNote.objects.select_for_update().get(pk=d.pk)
    if d.status != DeliveryNote.Status.DRAFT:
        raise ValidationError("Only draft deliveries can be edited.")
    _check_free_rolls(rolls)
    for k, v in header.items():
        setattr(d, k, v)
    d.save()
    _write_delivery_rolls(d, rolls)
    return d


@transaction.atomic
def post_delivery(d: DeliveryNote, *, user=None) -> DeliveryNote:
    """Dispatch: reserve the rolls so nobody else can sell them. Stock is issued at invoice."""
    d = DeliveryNote.objects.select_for_update().get(pk=d.pk)
    if d.status != DeliveryNote.Status.DRAFT:
        raise ValidationError("Only draft deliveries can be posted.")
    rolls = [
        FabricRoll.objects.select_for_update().get(pk=dr.roll_id)
        for dr in d.rolls.order_by("roll_id")
    ]
    _check_free_rolls(rolls)
    FabricRoll.objects.filter(pk__in=[r.pk for r in rolls]).update(
        status=FabricRoll.Status.RESERVED
    )
    d.status = DeliveryNote.Status.POSTED
    d.save(update_fields=["status", "updated_at"])
    return d


@transaction.atomic
def cancel_delivery(d: DeliveryNote, *, user=None) -> DeliveryNote:
    d = DeliveryNote.objects.select_for_update().get(pk=d.pk)
    if d.status == DeliveryNote.Status.CANCELLED:
        raise ValidationError("This delivery is already cancelled.")
    if d.status == DeliveryNote.Status.INVOICED:
        raise ValidationError("This delivery has been invoiced; cancel the invoice first.")
    if d.status == DeliveryNote.Status.POSTED:
        FabricRoll.objects.filter(
            pk__in=d.rolls.values_list("roll_id", flat=True), status=FabricRoll.Status.RESERVED
        ).update(status=FabricRoll.Status.IN_STOCK)
    d.status = DeliveryNote.Status.CANCELLED
    d.cancelled_by, d.cancelled_at = user, timezone.now()
    d.save()
    return d


# ------------------------------------------------------------------ invoices


def _gather_rolls(header: dict[str, Any], rolls: list[FabricRoll] | None):
    delivery: DeliveryNote | None = header.get("delivery")
    if delivery is not None:
        if delivery.status != DeliveryNote.Status.POSTED:
            raise ValidationError(
                f"Delivery {delivery.number} is {delivery.status}; it cannot be invoiced."
            )
        if delivery.customer_id != header["customer"].pk:
            raise ValidationError("The invoice customer must match the delivery.")
        return [dr.roll for dr in delivery.rolls.select_related("roll__variant")]
    rolls = rolls or []
    _check_free_rolls(rolls, "invoiced")
    return rolls


def _build_invoice(
    invoice: SalesInvoice, rolls: list[FabricRoll], pricing: dict[int, dict]
) -> None:
    invoice.lines.all().delete()  # cascades to the invoice rolls
    by_variant: dict[int, list[FabricRoll]] = defaultdict(list)
    for r in rolls:
        by_variant[r.variant_id].append(r)
    lines = []
    for vid in sorted(by_variant, key=lambda v: by_variant[v][0].variant.sku):
        rs = by_variant[vid]
        variant = rs[0].variant
        p = pricing.get(vid, {})
        rate = p.get("rate")
        if rate is None:
            rate = variant.selling_price
        if D(rate) <= 0:
            raise ValidationError(f"Set a rate for {variant.sku}.")
        vat_rate = p.get("vat_rate", default_vat_rate())
        meters = sum((r.length_m for r in rs), ZERO)
        calc = price_line(meters, rate, p.get("discount_pct", 0), vat_rate)
        line = SalesInvoiceLine.objects.create(
            invoice=invoice, variant=variant, meters=meters, rolls_count=len(rs), rate=q2(rate),
            discount_pct=p.get("discount_pct", 0), vat_rate=vat_rate, **calc,
        )  # fmt: skip
        InvoiceRoll.objects.bulk_create(
            [InvoiceRoll(invoice=invoice, line=line, roll=r, length_m=r.length_m) for r in rs]
        )
        lines.append(line)
    invoice.discount_total = sum((ln.discount_amount for ln in lines), ZERO)
    invoice.save(update_fields=["discount_total"])
    _totals(invoice, lines)


@transaction.atomic
def create_invoice(
    *,
    header: dict[str, Any],
    rolls: list[FabricRoll] | None = None,
    pricing: dict[int, dict] | None = None,
    user=None,
) -> SalesInvoice:
    customer = header["customer"]
    _check_customer(customer)
    header = dict(header)
    delivery = header.get("delivery")
    if delivery is not None:
        if delivery.invoices.exclude(status=SalesInvoice.Status.CANCELLED).exists():
            raise ValidationError(f"{delivery.number} has already been invoiced.")
        header.setdefault("order", delivery.order)
        if header.get("order") is None:
            header["order"] = delivery.order
    gathered = _gather_rolls(header, rolls)
    if header.get("due_date") is None:
        days = 0 if header.get("payment_mode") == SalesInvoice.Mode.CASH else customer.credit_days
        header["due_date"] = header["date"] + dt.timedelta(days=days)
    invoice = SalesInvoice.objects.create(
        number=core.next_document_number("invoice", header["date"]),
        buyer_name=customer.name, buyer_pan=customer.pan_vat_no, buyer_address=customer.address,
        created_by=user, **header,
    )  # fmt: skip
    _build_invoice(invoice, gathered, pricing or {})
    return invoice


@transaction.atomic
def update_invoice(
    invoice: SalesInvoice,
    *,
    header: dict[str, Any],
    rolls: list[FabricRoll] | None = None,
    pricing: dict[int, dict] | None = None,
    user=None,
):
    invoice = SalesInvoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status != SalesInvoice.Status.DRAFT:
        raise ValidationError("Only draft invoices can be edited.")
    header = {k: v for k, v in header.items() if k not in ("customer", "delivery", "order")}
    for k, v in header.items():
        setattr(invoice, k, v)
    invoice.save()
    if invoice.delivery_id:
        gathered = [dr.roll for dr in invoice.delivery.rolls.select_related("roll__variant")]
    elif rolls is not None:
        _check_free_rolls(rolls, "invoiced")
        gathered = rolls
    else:
        gathered = [ir.roll for ir in invoice.rolls.select_related("roll__variant")]
    _build_invoice(invoice, gathered, pricing or _existing_pricing(invoice))
    return invoice


def _existing_pricing(invoice: SalesInvoice) -> dict[int, dict]:
    return {
        ln.variant_id: {"rate": ln.rate, "discount_pct": ln.discount_pct, "vat_rate": ln.vat_rate}
        for ln in invoice.lines.all()
    }


@transaction.atomic
def post_invoice(invoice: SalesInvoice, *, user=None) -> SalesInvoice:
    """Issue the rolls, book revenue + COGS, and (for cash sales) take the payment.

    Credit-limit warnings are left on `invoice.warnings` for the API to return.
    """
    invoice = SalesInvoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status != SalesInvoice.Status.DRAFT:
        raise ValidationError("Only draft invoices can be posted.")
    inv_rolls = list(invoice.rolls.select_related("roll", "line"))
    if not inv_rolls:
        raise ValidationError("The invoice has no rolls.")
    customer = invoice.customer
    _check_customer(customer)
    warnings: list[str] = []
    if invoice.payment_mode == SalesInvoice.Mode.CREDIT:
        warnings = credit_check(customer, invoice.total)

    reserved_ok: set[int] = set()
    if invoice.delivery_id:
        reserved_ok = set(invoice.delivery.rolls.values_list("roll_id", flat=True))
    ref = {
        "ref_type": "sales_invoice",
        "ref_id": invoice.pk,
        "ref_no": invoice.number,
        "user": user,
    }
    for ir in sorted(inv_rolls, key=lambda x: x.roll_id):
        allowed: tuple[str, ...] = (FabricRoll.Status.IN_STOCK,)
        if ir.roll_id in reserved_ok:
            allowed = (FabricRoll.Status.IN_STOCK, FabricRoll.Status.RESERVED)
        mv = stock.issue_roll(
            ir.roll, date=invoice.date, movement_type=MovementType.SALE_OUT,
            new_status=FabricRoll.Status.SOLD, allowed_statuses=allowed, **ref,
        )  # fmt: skip
        ir.cost_value = mv.value
        ir.save(update_fields=["cost_value"])

    lines = [acc.line("AR", debit=invoice.total, party=customer),
             acc.line("SALES", credit=invoice.taxable_amount)]  # fmt: skip
    if invoice.vat_amount > 0:
        lines.append(acc.line("VAT_OUTPUT", credit=invoice.vat_amount))
    acc.post_journal(
        date=invoice.date, voucher_type=VoucherType.SALES, lines=lines,
        narration=f"Sales invoice {invoice.number} to {customer.name}", **{k: v for k, v in ref.items()},
    )  # fmt: skip
    post_stock_journal(
        movements_for("sales_invoice", invoice.pk), date=invoice.date, offset_key="COGS",
        ref_type="sales_invoice", ref_id=invoice.pk, ref_no=invoice.number,
        narration=f"Cost of goods sold {invoice.number}", user=user,
    )  # fmt: skip

    invoice.status = SalesInvoice.Status.POSTED
    invoice.save(update_fields=["status", "updated_at"])
    if invoice.delivery_id:
        DeliveryNote.objects.filter(pk=invoice.delivery_id).update(
            status=DeliveryNote.Status.INVOICED
        )
    if invoice.order_id:
        per_variant: dict[int, Decimal] = defaultdict(lambda: ZERO)
        for ln in invoice.lines.all():
            per_variant[ln.variant_id] += ln.meters
        _apply_invoiced(invoice.order, per_variant, +1)
    if invoice.payment_mode == SalesInvoice.Mode.CASH:
        create_receipt(
            header={"customer": customer, "date": invoice.date, "amount": invoice.total,
                    "method": invoice.cash_method or "cash", "is_auto": True,
                    "notes": f"Cash sale {invoice.number}"},
            allocations=[{"invoice": invoice, "amount": invoice.total}],
            user=user,
        )  # fmt: skip
        invoice.refresh_from_db()
    invoice.warnings = warnings
    return invoice


@transaction.atomic
def cancel_invoice(invoice: SalesInvoice, *, user=None) -> SalesInvoice:
    invoice = SalesInvoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status == SalesInvoice.Status.CANCELLED:
        raise ValidationError("This invoice is already cancelled.")
    if invoice.status == SalesInvoice.Status.POSTED:
        if invoice.returns.filter(status=SalesReturn.Status.POSTED).exists():
            raise ValidationError("Sales returns exist for this invoice; cancel them first.")
        # a cash sale's own receipt is cancelled together with it
        for rec in CustomerReceipt.objects.filter(
            allocations__invoice=invoice, is_auto=True, status=CustomerReceipt.Status.POSTED
        ).distinct():
            cancel_receipt(rec, user=user)
        invoice.refresh_from_db()
        if invoice.paid_amount > 0:
            raise ValidationError("Receipts are allocated to this invoice; cancel them first.")
        today = dt.date.today()
        acc.reverse_for_ref(
            "sales_invoice", invoice.pk, user=user, exclude_types=(VoucherType.STOCK,)
        )
        rolls = list(invoice.rolls.select_related("roll"))
        for mv in movements_for("sales_invoice", invoice.pk).order_by("-id"):
            stock.reverse_movement(mv, date=today, user=user)
        for ir in rolls:
            FabricRoll.objects.filter(pk=ir.roll_id).update(status=FabricRoll.Status.IN_STOCK)
        post_stock_journal(
            movements_for("sales_invoice", invoice.pk, reversal=True), date=today, offset_key="COGS",
            ref_type="sales_invoice", ref_id=invoice.pk, ref_no=invoice.number,
            narration=f"Cancelled invoice {invoice.number}", user=user,
        )  # fmt: skip
        if invoice.delivery_id:
            # rolls go back in stock; the delivery is reopened as a dispatched (reserved) note
            DeliveryNote.objects.filter(pk=invoice.delivery_id).update(
                status=DeliveryNote.Status.POSTED
            )
            FabricRoll.objects.filter(
                pk__in=invoice.delivery.rolls.values_list("roll_id", flat=True)
            ).update(status=FabricRoll.Status.RESERVED)
        if invoice.order_id:
            per_variant: dict[int, Decimal] = defaultdict(lambda: ZERO)
            for ln in invoice.lines.all():
                per_variant[ln.variant_id] += ln.meters
            _apply_invoiced(invoice.order, per_variant, -1)
    invoice.status = SalesInvoice.Status.CANCELLED
    invoice.cancelled_by, invoice.cancelled_at = user, timezone.now()
    invoice.save()
    return invoice


# ------------------------------------------------------------------ receipts


@transaction.atomic
def create_receipt(
    *, header: dict[str, Any], allocations: list[dict] | None = None, user=None
) -> CustomerReceipt:
    allocations = allocations or []
    customer = header["customer"]
    amount = q2(header["amount"])
    if amount <= 0:
        raise ValidationError("Receipt amount must be greater than zero.")
    account = header.get("account") or acc.account_by_key(
        "CASH" if header["method"] == "cash" else "BANK"
    )
    if not account.is_cash_bank or account.is_group:
        raise ValidationError(f"{account.name} is not a cash or bank account.")
    _check_customer(customer)

    seen: set[int] = set()
    total_alloc = ZERO
    locked = []
    for a in sorted(allocations, key=lambda x: x["invoice"].pk):
        inv = SalesInvoice.objects.select_for_update().get(pk=a["invoice"].pk)
        if inv.pk in seen:
            raise ValidationError(f"Invoice {inv.number} appears twice.")
        seen.add(inv.pk)
        if inv.customer_id != customer.pk or inv.status != SalesInvoice.Status.POSTED:
            raise ValidationError(f"Invoice {inv.number} is not a posted invoice of this customer.")
        amt = q2(a["amount"])
        if amt <= 0:
            raise ValidationError("Allocated amounts must be greater than zero.")
        if amt > inv.outstanding:
            raise ValidationError(
                f"Invoice {inv.number}: {amt} exceeds the outstanding {inv.outstanding}."
            )
        total_alloc += amt
        locked.append((inv, amt))
    if total_alloc > amount:
        raise ValidationError(f"Allocated {total_alloc} exceeds the receipt amount {amount}.")

    header = {**header, "amount": amount, "account": account}
    receipt = CustomerReceipt.objects.create(
        number=core.next_document_number("receipt", header["date"]), created_by=user,
        status=CustomerReceipt.Status.POSTED, **header,
    )  # fmt: skip
    for inv, amt in locked:
        ReceiptAllocation.objects.create(receipt=receipt, invoice=inv, amount=amt)
        inv.paid_amount += amt
        inv.save(update_fields=["paid_amount", "updated_at"])
    acc.post_journal(
        date=receipt.date, voucher_type=VoucherType.RECEIPT,
        lines=[acc.line(account, debit=amount), acc.line("AR", credit=amount, party=customer)],
        narration=f"Receipt {receipt.number} from {customer.name}",
        ref_type="customer_receipt", ref_id=receipt.pk, ref_no=receipt.number, user=user,
    )  # fmt: skip
    return receipt


@transaction.atomic
def cancel_receipt(receipt: CustomerReceipt, *, user=None) -> CustomerReceipt:
    receipt = CustomerReceipt.objects.select_for_update().get(pk=receipt.pk)
    if receipt.status == CustomerReceipt.Status.CANCELLED:
        raise ValidationError("This receipt is already cancelled.")
    acc.reverse_for_ref("customer_receipt", receipt.pk, user=user)
    for a in receipt.allocations.all():
        inv = SalesInvoice.objects.select_for_update().get(pk=a.invoice_id)
        inv.paid_amount -= a.amount
        inv.save(update_fields=["paid_amount", "updated_at"])
    receipt.status = CustomerReceipt.Status.CANCELLED
    receipt.cancelled_by, receipt.cancelled_at = user, timezone.now()
    receipt.save()
    return receipt


# ------------------------------------------------------------------ returns (credit notes)


@transaction.atomic
def create_return(
    *, header: dict[str, Any], invoice_rolls: list[InvoiceRoll], user=None
) -> SalesReturn:
    invoice = SalesInvoice.objects.select_for_update().get(pk=header["invoice"].pk)
    if invoice.status != SalesInvoice.Status.POSTED:
        raise ValidationError("Only a posted invoice can be returned against.")
    if not invoice_rolls:
        raise ValidationError("Select at least one roll to return.")
    chosen: list[InvoiceRoll] = []
    for ir in invoice_rolls:
        ir = InvoiceRoll.objects.select_for_update().get(pk=ir.pk)
        if ir.invoice_id != invoice.pk:
            raise ValidationError(f"Roll {ir.roll.roll_no} is not on invoice {invoice.number}.")
        if ir.returned:
            raise ValidationError(f"Roll {ir.roll.roll_no} has already been returned.")
        if any(c.pk == ir.pk for c in chosen):
            raise ValidationError(f"Roll {ir.roll.roll_no} is selected twice.")
        chosen.append(ir)

    ret = SalesReturn.objects.create(
        number=core.next_document_number("credit_note", header["date"]),
        invoice=invoice, customer=invoice.customer, date=header["date"], reason=header["reason"],
        notes=header.get("notes", ""), created_by=user,
    )  # fmt: skip
    by_line: dict[int, list[InvoiceRoll]] = defaultdict(list)
    for ir in chosen:
        by_line[ir.line_id].append(ir)
    ref = {"ref_type": "sales_return", "ref_id": ret.pk, "ref_no": ret.number, "user": user}
    taxable_sum = vat_sum = ZERO
    for line_id, irs in by_line.items():
        line = SalesInvoiceLine.objects.select_for_update().get(pk=line_id)
        meters = sum((i.length_m for i in irs), ZERO)
        if line.returned_m + meters >= line.meters:  # last of the line: take the exact remainder
            taxable = line.taxable - line.returned_taxable
            vat = line.vat - line.returned_vat
        else:
            taxable = q2(line.taxable * meters / line.meters)
            vat, _ = vat_split(taxable, line.vat_rate)
        shares_t = _spread(taxable, [i.length_m for i in irs])
        shares_v = _spread(vat, [i.length_m for i in irs])
        for ir, t, v in zip(irs, shares_t, shares_v, strict=True):
            SalesReturnLine.objects.create(
                sales_return=ret, invoice_roll=ir, invoice_line=line, meters=ir.length_m,
                taxable=t, vat=v, cost_value=ir.cost_value,
            )  # fmt: skip
            stock.return_roll(ir.roll, value=ir.cost_value, date=header["date"], **ref)
            ir.returned = True
            ir.save(update_fields=["returned"])
        line.returned_m += meters
        line.returned_taxable += taxable
        line.returned_vat += vat
        line.save(update_fields=["returned_m", "returned_taxable", "returned_vat"])
        taxable_sum += taxable
        vat_sum += vat

    ret.taxable_amount, ret.vat_amount, ret.total = taxable_sum, vat_sum, taxable_sum + vat_sum
    ret.save(update_fields=["taxable_amount", "vat_amount", "total", "updated_at"])
    lines = [acc.line("SALES_RETURN", debit=taxable_sum)]
    if vat_sum > 0:
        lines.append(acc.line("VAT_OUTPUT", debit=vat_sum))
    lines.append(acc.line("AR", credit=ret.total, party=invoice.customer))
    acc.post_journal(
        date=ret.date, voucher_type=VoucherType.CREDIT_NOTE, lines=lines,
        narration=f"Credit note {ret.number} against {invoice.number}", **ref,
    )  # fmt: skip
    post_stock_journal(
        movements_for("sales_return", ret.pk), date=ret.date, offset_key="COGS",
        ref_type="sales_return", ref_id=ret.pk, ref_no=ret.number,
        narration=f"Stock returned {ret.number}", user=user,
    )  # fmt: skip
    invoice.returned_amount += ret.total
    invoice.save(update_fields=["returned_amount", "updated_at"])
    return ret


@transaction.atomic
def cancel_return(ret: SalesReturn, *, user=None) -> SalesReturn:
    ret = SalesReturn.objects.select_for_update().get(pk=ret.pk)
    if ret.status == SalesReturn.Status.CANCELLED:
        raise ValidationError("This credit note is already cancelled.")
    today = dt.date.today()
    lines = list(ret.lines.select_related("invoice_roll__roll", "invoice_line"))
    for ln in lines:
        roll = FabricRoll.objects.select_for_update().get(pk=ln.invoice_roll.roll_id)
        if roll.status != FabricRoll.Status.IN_STOCK:
            raise ValidationError(
                f"Roll {roll.roll_no} has been sold again; it cannot be un-returned."
            )
    acc.reverse_for_ref("sales_return", ret.pk, user=user, exclude_types=(VoucherType.STOCK,))
    for mv in movements_for("sales_return", ret.pk).order_by("-id"):
        stock.reverse_movement(mv, date=today, user=user)
    post_stock_journal(
        movements_for("sales_return", ret.pk, reversal=True), date=today, offset_key="COGS",
        ref_type="sales_return", ref_id=ret.pk, ref_no=ret.number,
        narration=f"Cancelled credit note {ret.number}", user=user,
    )  # fmt: skip
    for ln in lines:
        FabricRoll.objects.filter(pk=ln.invoice_roll.roll_id).update(status=FabricRoll.Status.SOLD)
        InvoiceRoll.objects.filter(pk=ln.invoice_roll_id).update(returned=False)
        il = ln.invoice_line
        il.returned_m -= ln.meters
        il.returned_taxable -= ln.taxable
        il.returned_vat -= ln.vat
        il.save(update_fields=["returned_m", "returned_taxable", "returned_vat"])
    inv = SalesInvoice.objects.select_for_update().get(pk=ret.invoice_id)
    inv.returned_amount -= ret.total
    inv.save(update_fields=["returned_amount", "updated_at"])
    ret.status = SalesReturn.Status.CANCELLED
    ret.cancelled_by, ret.cancelled_at = user, timezone.now()
    ret.save()
    return ret
