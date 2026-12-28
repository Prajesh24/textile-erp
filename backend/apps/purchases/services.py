"""Purchase business logic: PO -> GRN (stock) -> invoice (payable) -> payment.

Books: a goods receipt debits Inventory - Raw Material and credits GRNI (goods received not
invoiced). The invoice then debits GRNI (plus expense lines and VAT input) and credits Accounts
Payable, so GRNI clears exactly. A payment debits Accounts Payable and credits cash/bank.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounting import services as acc
from apps.accounting.integration import movements_for, post_stock_journal
from apps.accounting.models import Account, VoucherType
from apps.core import services as core
from apps.core.models import AppSetting
from apps.core.money import ZERO, D, q2, q3, q4, vat_split
from apps.inventory import services as stock
from apps.inventory.models import MovementType

from .models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PaymentAllocation,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    PurchaseOrder,
    PurchaseOrderLine,
    SupplierPayment,
)

# ------------------------------------------------------------------ helpers


def _need_lines(lines: list[dict]) -> None:
    if not lines:
        raise ValidationError("Add at least one line.")


def _calc(qty, rate, vat_rate) -> dict[str, Decimal]:
    taxable = q2(D(qty) * D(rate))
    vat, total = vat_split(taxable, vat_rate)
    return {"taxable": taxable, "vat": vat, "amount": total}


def _sum_totals(doc, lines) -> None:
    doc.taxable_amount = sum((ln.taxable for ln in lines), ZERO)
    doc.vat_amount = sum((ln.vat for ln in lines), ZERO)
    doc.total = doc.taxable_amount + doc.vat_amount
    doc.save(update_fields=["taxable_amount", "vat_amount", "total", "updated_at"])


def _order_totals(order: PurchaseOrder, objs) -> None:
    """Order totals. An import from India adds the border tax (a % of the goods value) and the
    transport cost; VAT is charged on the goods plus the border tax, not on the transport."""
    goods = sum((ln.taxable for ln in objs), ZERO)
    vat = sum((ln.vat for ln in objs), ZERO)
    border = transport = ZERO
    if order.origin == PurchaseOrder.Origin.INDIA:
        border = q2(goods * D(order.border_tax_rate) / 100)
        vat += vat_split(border, default_vat_rate())[0]
        transport = q2(order.transport_cost)
    else:
        order.border_tax_rate, order.transport_cost = Decimal("1.00"), ZERO
    order.border_tax_amount = border
    order.taxable_amount = goods + border
    order.vat_amount = vat
    order.total = order.taxable_amount + vat + transport
    order.save(
        update_fields=["border_tax_rate", "transport_cost", "border_tax_amount", "taxable_amount",
                       "vat_amount", "total", "updated_at"]
    )  # fmt: skip


def _check_active(supplier, materials=()) -> None:
    if not supplier.is_active:
        raise ValidationError(f"Supplier {supplier.name} is inactive.")
    for m in materials:
        if not m.is_active:
            raise ValidationError(f"{m.name} is inactive.")


def default_vat_rate() -> Decimal:
    s = AppSetting.load()
    return s.vat_rate if s.vat_registered else ZERO


# ------------------------------------------------------------------ purchase orders


PAYMENT_TERM_DAYS = 90  # an import from India is paid in full about 3 months after the order


def _default_payment_due(order: PurchaseOrder) -> None:
    if order.origin == PurchaseOrder.Origin.INDIA and order.payment_due_date is None:
        order.payment_due_date = order.date + dt.timedelta(days=PAYMENT_TERM_DAYS)
        order.save(update_fields=["payment_due_date"])


SHIPMENT_FIELDS = ("bbni_no", "bbni_date", "border_arrival_date", "border_tax_paid_date",
                   "border_tax_method", "delivered_date", "payment_due_date")  # fmt: skip


def border_tax_vat(order: PurchaseOrder) -> Decimal:
    return vat_split(order.border_tax_amount, default_vat_rate())[0]


def _sync_border_tax(order: PurchaseOrder, user) -> None:
    """Paying the border tax at the border books it: the tax and its VAT leave cash / bank. The
    tax is part of the yarn's cost (it clears the goods-received account when the yarn arrives);
    the VAT is claimed back as input VAT. Clearing the paid date reverses the entry."""
    if order.border_tax_paid_date and not order.border_tax_posted:
        if order.border_tax_method not in ("cash", "bank"):
            raise ValidationError("Choose how the border tax was paid: cash or bank.")
        tax, vat = order.border_tax_amount, border_tax_vat(order)
        if tax > 0:
            acc.post_journal(
                date=order.border_tax_paid_date, voucher_type=VoucherType.PAYMENT,
                lines=[acc.line("GRNI", debit=tax, description="Border tax"),
                       acc.line("VAT_INPUT", debit=vat),
                       acc.line(order.border_tax_method.upper(), credit=tax + vat)],
                narration=f"Border tax paid on {order.number}",
                ref_type="po_border_tax", ref_id=order.pk, ref_no=order.number, user=user,
            )  # fmt: skip
        order.border_tax_posted = True
        order.save(update_fields=["border_tax_posted", "updated_at"])
    elif not order.border_tax_paid_date and order.border_tax_posted:
        acc.reverse_for_ref("po_border_tax", order.pk, user=user)
        order.border_tax_posted = False
        order.save(update_fields=["border_tax_posted", "updated_at"])


def _landed_shares(receipt: GoodsReceipt, lines: list) -> list[Decimal]:
    """This receipt's share of the order's transport + border tax, spread over its lines by
    value. The receipt that completes the order takes whatever is left."""
    order = receipt.order
    if order is None or order.origin != PurchaseOrder.Origin.INDIA:
        return [ZERO for _ in lines]
    extras = q2(order.border_tax_amount + order.transport_cost)
    goods = sum((q2(ln.qty * ln.rate) for ln in order.lines.all()), ZERO)
    values = [q2(ln.qty * ln.rate) for ln in lines]
    if extras <= 0 or goods <= 0:
        return [ZERO for _ in lines]
    done = (
        GoodsReceiptLine.objects.filter(
            receipt__order=order, receipt__status=GoodsReceipt.Status.POSTED
        )
        .exclude(receipt=receipt)
        .aggregate(t=Sum("landed_cost"))["t"]
        or ZERO
    )
    completes = all(
        pol.received_qty + sum((ln.qty for ln in lines if ln.po_line_id == pol.pk), ZERO) >= pol.qty
        for pol in order.lines.all()
    )
    share = (
        max(extras - done, ZERO)
        if completes
        else min(max(extras - done, ZERO), q2(extras * sum(values, ZERO) / goods))
    )
    total_v = sum(values, ZERO)
    if total_v <= 0:
        return [ZERO for _ in lines]
    out = [q2(share * v / total_v) for v in values]
    out[-1] += share - sum(out, ZERO)  # rounding stays inside the total
    return out


def _receive_on_delivery(order: PurchaseOrder, user) -> list[dict[str, Any]]:
    """Marking an order delivered puts what is still outstanding on it into stock: a goods
    receipt is made and posted for the remaining quantity of every line."""
    if order.status == PurchaseOrder.Status.DRAFT:
        confirm_order(order, user=user)
        order.refresh_from_db()
    lines = [ln for ln in order.lines.select_related("raw_material") if ln.qty > ln.received_qty]
    if not lines:
        return []
    receipt = create_receipt(
        header={
            "supplier": order.supplier,
            "order": order,
            "date": order.delivered_date,
            "supplier_ref": f"Delivered {order.number}",
        },  # fmt: skip
        lines=[
            {
                "raw_material": ln.raw_material,
                "qty": ln.qty - ln.received_qty,
                "rate": ln.rate,
                "po_line": ln,
            }
            for ln in lines
        ],  # fmt: skip
        user=user,
    )
    receipt = post_receipt(receipt, user=user)
    order.delivery_receipt = receipt
    order.save(update_fields=["delivery_receipt", "updated_at"])
    return [{"name": ln.raw_material.name, "qty": ln.qty - ln.received_qty,
             "unit": ln.raw_material.unit.code} for ln in lines]  # fmt: skip


@transaction.atomic
def update_shipment(order: PurchaseOrder, *, data: dict[str, Any], user=None) -> PurchaseOrder:
    """Record the stages of an import from India as they happen. Marking it delivered adds the
    yarn to stock; clearing that date takes it out again (if it has not been used or billed)."""
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.origin != PurchaseOrder.Origin.INDIA:
        raise ValidationError("Shipment stages are only for orders bought from India.")
    if order.status == PurchaseOrder.Status.CANCELLED:
        raise ValidationError("This order is cancelled.")
    had_delivery = order.delivered_date
    for k in SHIPMENT_FIELDS:
        if k in data:
            setattr(order, k, data[k] if data[k] not in ("",) else None)
    if order.delivered_date and order.delivered_date > dt.date.today():
        raise ValidationError("The delivery date cannot be in the future.")
    order.save(update_fields=[*SHIPMENT_FIELDS, "updated_at"])
    _sync_border_tax(order, user)
    order.stock_added = []
    pending_receipt = order.delivered_date and not order.delivery_receipt_id
    if order.delivered_date and (
        not had_delivery or ("delivered_date" in data and pending_receipt)
    ):
        # newly delivered, or marked delivered earlier without its yarn ever reaching stock
        order.stock_added = _receive_on_delivery(order, user)
    elif had_delivery and not order.delivered_date and order.delivery_receipt_id:
        cancel_receipt(order.delivery_receipt, user=user)  # refused if invoiced or already used
        order.delivery_receipt = None
        order.save(update_fields=["delivery_receipt", "updated_at"])
    return order


def order_payment(order: PurchaseOrder) -> dict[str, Decimal]:
    """What has been billed and paid on an order (through the invoices of its receipts)."""
    inv = PurchaseInvoice.objects.filter(receipt__order=order).exclude(
        status=PurchaseInvoice.Status.CANCELLED
    )
    agg = inv.aggregate(billed=Sum("total"), paid=Sum("paid_amount"))
    return {"billed": agg["billed"] or ZERO, "paid": agg["paid"] or ZERO}


def _check_import_costs(header: dict[str, Any]) -> None:
    if D(header.get("transport_cost", 0)) < 0:
        raise ValidationError("Transport cost cannot be negative.")
    rate = D(header.get("border_tax_rate", 1))
    if not 0 <= rate <= 100:
        raise ValidationError("Border tax must be between 0 and 100 %.")


def _write_order_lines(order: PurchaseOrder, lines: list[dict]) -> None:
    order.lines.all().delete()
    objs = []
    for ln in lines:
        if D(ln["qty"]) <= 0:
            raise ValidationError("Quantity must be greater than zero.")
        if D(ln["rate"]) < 0:
            raise ValidationError("Rate cannot be negative.")
        vat_rate = ln.get("vat_rate", default_vat_rate())
        objs.append(
            PurchaseOrderLine(
                order=order, raw_material=ln["raw_material"], qty=q3(ln["qty"]),
                rate=q4(ln["rate"]), vat_rate=vat_rate, **_calc(ln["qty"], ln["rate"], vat_rate),
            )
        )  # fmt: skip
    PurchaseOrderLine.objects.bulk_create(objs)
    _order_totals(order, objs)


@transaction.atomic
def create_order(*, header: dict[str, Any], lines: list[dict], user=None) -> PurchaseOrder:
    _need_lines(lines)
    _check_active(header["supplier"], [ln["raw_material"] for ln in lines])
    _check_import_costs(header)
    order = PurchaseOrder.objects.create(
        number=core.next_document_number("purchase_order", header["date"]),
        created_by=user,
        **header,
    )
    _default_payment_due(order)
    _write_order_lines(order, lines)
    return order


@transaction.atomic
def update_order(order: PurchaseOrder, *, header: dict[str, Any], lines: list[dict], user=None):
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != PurchaseOrder.Status.DRAFT:
        raise ValidationError("Only draft purchase orders can be edited.")
    _need_lines(lines)
    _check_active(header.get("supplier", order.supplier), [ln["raw_material"] for ln in lines])
    _check_import_costs(header)
    for k, v in header.items():
        setattr(order, k, v)
    _default_payment_due(order)
    order.save()
    _write_order_lines(order, lines)
    return order


@transaction.atomic
def confirm_order(order: PurchaseOrder, *, user=None) -> PurchaseOrder:
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != PurchaseOrder.Status.DRAFT:
        raise ValidationError("Only draft purchase orders can be confirmed.")
    order.status = PurchaseOrder.Status.CONFIRMED
    order.save(update_fields=["status", "updated_at"])
    return order


@transaction.atomic
def cancel_order(order: PurchaseOrder, *, user=None) -> PurchaseOrder:
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.status == PurchaseOrder.Status.CANCELLED:
        raise ValidationError("This purchase order is already cancelled.")
    if order.receipts.filter(status=GoodsReceipt.Status.POSTED).exists():
        raise ValidationError(
            "Goods have been received against this order; cancel the receipts first."
        )
    order.status = PurchaseOrder.Status.CANCELLED
    order.cancelled_by, order.cancelled_at = user, timezone.now()
    order.save()
    return order


def _refresh_order_status(order: PurchaseOrder) -> None:
    lines = list(order.lines.all())
    got = [ln.received_qty for ln in lines]
    if all(g >= ln.qty for g, ln in zip(got, lines, strict=True)):
        order.status = PurchaseOrder.Status.RECEIVED
    elif any(g > 0 for g in got):
        order.status = PurchaseOrder.Status.PARTIAL
    else:
        order.status = PurchaseOrder.Status.CONFIRMED
    order.save(update_fields=["status", "updated_at"])


# ------------------------------------------------------------------ goods receipts


def _prepare_receipt_lines(header: dict[str, Any], lines: list[dict]) -> list[dict]:
    order: PurchaseOrder | None = header.get("order")
    out = []
    for ln in lines:
        if D(ln["qty"]) <= 0:
            raise ValidationError("Quantity must be greater than zero.")
        po_line = ln.get("po_line")
        rate = ln.get("rate")
        if order is not None:
            if order.status not in (PurchaseOrder.Status.CONFIRMED, PurchaseOrder.Status.PARTIAL):
                raise ValidationError(
                    f"Order {order.number} is {order.status}; it cannot be received."
                )
            if order.supplier_id != header["supplier"].pk:
                raise ValidationError("The receipt supplier must match the purchase order.")
            if po_line is None:
                po_line = order.lines.filter(raw_material=ln["raw_material"]).first()
            if po_line is None or po_line.order_id != order.pk:
                raise ValidationError(f"{ln['raw_material'].name} is not on {order.number}.")
            if rate is None:
                rate = po_line.rate
        if rate is None:
            raise ValidationError("A rate is required for every receipt line.")
        if D(rate) < 0:
            raise ValidationError("Rate cannot be negative.")
        out.append({"raw_material": ln["raw_material"], "qty": q3(ln["qty"]), "rate": q4(rate),
                    "po_line": po_line})  # fmt: skip
    return out


def _write_receipt_lines(receipt: GoodsReceipt, lines: list[dict]) -> None:
    receipt.lines.all().delete()
    GoodsReceiptLine.objects.bulk_create([GoodsReceiptLine(receipt=receipt, **ln) for ln in lines])
    receipt.total_value = sum((q2(ln["qty"] * ln["rate"]) for ln in lines), ZERO)
    receipt.save(update_fields=["total_value", "updated_at"])


@transaction.atomic
def create_receipt(*, header: dict[str, Any], lines: list[dict], user=None) -> GoodsReceipt:
    _need_lines(lines)
    _check_active(header["supplier"], [ln["raw_material"] for ln in lines])
    prepared = _prepare_receipt_lines(header, lines)
    header = {**header, "warehouse": header.get("warehouse") or stock.default_warehouse()}
    receipt = GoodsReceipt.objects.create(
        number=core.next_document_number("grn", header["date"]), created_by=user, **header
    )
    _write_receipt_lines(receipt, prepared)
    return receipt


@transaction.atomic
def update_receipt(receipt: GoodsReceipt, *, header: dict[str, Any], lines: list[dict], user=None):
    receipt = GoodsReceipt.objects.select_for_update().get(pk=receipt.pk)
    if receipt.status != GoodsReceipt.Status.DRAFT:
        raise ValidationError("Only draft receipts can be edited.")
    _need_lines(lines)
    merged = {"supplier": receipt.supplier, "order": receipt.order, **header}
    prepared = _prepare_receipt_lines(merged, lines)
    for k, v in header.items():
        setattr(receipt, k, v)
    receipt.save()
    _write_receipt_lines(receipt, prepared)
    return receipt


@transaction.atomic
def post_receipt(receipt: GoodsReceipt, *, user=None) -> GoodsReceipt:
    receipt = GoodsReceipt.objects.select_for_update().get(pk=receipt.pk)
    if receipt.status != GoodsReceipt.Status.DRAFT:
        raise ValidationError("Only draft receipts can be posted.")
    ref = {
        "ref_type": "goods_receipt",
        "ref_id": receipt.pk,
        "ref_no": receipt.number,
        "user": user,
    }
    orders: dict[int, PurchaseOrder] = {}
    if receipt.order_id:
        order = PurchaseOrder.objects.select_for_update().get(pk=receipt.order_id)
        if order.status not in (PurchaseOrder.Status.CONFIRMED, PurchaseOrder.Status.PARTIAL):
            raise ValidationError(f"Order {order.number} is {order.status}; it cannot be received.")
        orders[order.pk] = order
    receipt_lines = list(receipt.lines.select_related("raw_material", "po_line"))
    for ln, extra in zip(receipt_lines, _landed_shares(receipt, receipt_lines), strict=True):
        if extra != ln.landed_cost:
            ln.landed_cost = extra
            ln.save(update_fields=["landed_cost"])
        stock.post_movement(
            date=receipt.date, warehouse=receipt.warehouse, movement_type=MovementType.PURCHASE_RECEIPT,
            raw_material=ln.raw_material, qty_in=ln.qty,
            rate=q4((q2(ln.qty * ln.rate) + ln.landed_cost) / ln.qty), **ref,
        )  # fmt: skip
        if ln.po_line_id:
            pol = PurchaseOrderLine.objects.select_for_update().get(pk=ln.po_line_id)
            if pol.received_qty + ln.qty > pol.qty:
                raise ValidationError(
                    f"{ln.raw_material.name}: receiving {ln.qty} would exceed the ordered "
                    f"{pol.qty} (already received {pol.received_qty})."
                )
            pol.received_qty += ln.qty
            pol.save(update_fields=["received_qty"])
    for order in orders.values():
        _refresh_order_status(order)
    receipt.status = GoodsReceipt.Status.POSTED
    receipt.save(update_fields=["status", "updated_at"])
    post_stock_journal(
        movements_for("goods_receipt", receipt.pk), date=receipt.date, offset_key="GRNI",
        ref_type="goods_receipt", ref_id=receipt.pk, ref_no=receipt.number,
        narration=f"Goods received {receipt.number} from {receipt.supplier.name}", user=user,
    )  # fmt: skip
    return receipt


@transaction.atomic
def cancel_receipt(receipt: GoodsReceipt, *, user=None) -> GoodsReceipt:
    receipt = GoodsReceipt.objects.select_for_update().get(pk=receipt.pk)
    if receipt.status == GoodsReceipt.Status.CANCELLED:
        raise ValidationError("This receipt is already cancelled.")
    if receipt.status == GoodsReceipt.Status.POSTED:
        active = receipt.invoices.exclude(status=PurchaseInvoice.Status.CANCELLED).first()
        if active:
            raise ValidationError(
                f"Invoice {active.number} exists for this receipt; cancel it first."
            )
        today = dt.date.today()
        for mv in movements_for("goods_receipt", receipt.pk).order_by("-id"):
            stock.reverse_movement(mv, date=today, user=user)
        for ln in receipt.lines.filter(po_line__isnull=False):
            pol = PurchaseOrderLine.objects.select_for_update().get(pk=ln.po_line_id)
            pol.received_qty -= ln.qty
            pol.save(update_fields=["received_qty"])
        if receipt.order_id:
            _refresh_order_status(PurchaseOrder.objects.get(pk=receipt.order_id))
        post_stock_journal(
            movements_for("goods_receipt", receipt.pk, reversal=True), date=today, offset_key="GRNI",
            ref_type="goods_receipt", ref_id=receipt.pk, ref_no=receipt.number,
            narration=f"Cancelled receipt {receipt.number}", user=user,
        )  # fmt: skip
    receipt.status = GoodsReceipt.Status.CANCELLED
    receipt.cancelled_by, receipt.cancelled_at = user, timezone.now()
    receipt.save()
    return receipt


# ------------------------------------------------------------------ purchase invoices


def _invoice_lines_from_receipt(receipt: GoodsReceipt, vat_rate) -> list[dict]:
    out = []
    for ln in receipt.lines.select_related("raw_material", "po_line"):
        rate = vat_rate if vat_rate is not None else (
            ln.po_line.vat_rate if ln.po_line_id else default_vat_rate()
        )  # fmt: skip
        out.append({"raw_material": ln.raw_material, "account": None, "description": "",
                    "qty": ln.qty, "rate": ln.rate, "vat_rate": rate})  # fmt: skip
    return out + _import_extra_lines(receipt)


BORDER_TAX_DESC = "Border tax"
TRANSPORT_DESC = "Transportation"


def _import_extra_lines(receipt: GoodsReceipt) -> list[dict]:
    """Imports from India: bill this receipt's share of the order's border tax (with VAT) and
    transportation. Shares follow the value received; the last receipt takes what is left."""
    order = receipt.order
    if order is None or order.origin != PurchaseOrder.Origin.INDIA:
        return []
    goods = sum((ln.taxable for ln in order.lines.all()), ZERO)
    if goods <= 0:
        return []
    value = sum((q2(ln.qty * ln.rate) for ln in receipt.lines.all()), ZERO)
    billed = PurchaseInvoiceLine.objects.filter(
        invoice__receipt__order=order, description__in=[BORDER_TAX_DESC, TRANSPORT_DESC]
    ).exclude(invoice__status=PurchaseInvoice.Status.CANCELLED)
    done = {
        d: sum((ln.taxable for ln in billed if ln.description == d), ZERO)
        for d in (BORDER_TAX_DESC, TRANSPORT_DESC)
    }
    all_received = all(ln.received_qty >= ln.qty for ln in order.lines.all())
    out = []
    # The border tax is paid at the border (see _sync_border_tax); only transport is billed here.
    for desc, total, code, vat in ((TRANSPORT_DESC, order.transport_cost, "5600", ZERO),):
        left = total - done[desc]
        share = left if all_received else min(left, q2(total * value / goods))
        if share > 0:
            out.append({"raw_material": None, "account": Account.objects.get(code=code),
                        "description": desc, "qty": 1, "rate": share, "vat_rate": vat})  # fmt: skip
    return out


def _validate_standalone_lines(lines: list[dict]) -> list[dict]:
    """Lines of an invoice without a goods receipt: an expense (account) or stock bought
    directly (raw material, e.g. yarn) which is received into stock when the invoice is posted."""
    _need_lines(lines)
    out = []
    for ln in lines:
        acct: Account | None = ln.get("account")
        mat = ln.get("raw_material")
        if (acct is None) == (mat is None):
            raise ValidationError(
                "Each invoice line needs either an expense account or a yarn / material."
            )
        if mat is not None:
            if not mat.is_active:
                raise ValidationError(f"{mat.name} is inactive.")
        elif acct.type != Account.Type.EXPENSE or acct.is_group or not acct.is_active:
            raise ValidationError(f"{acct.name} is not a usable expense account.")
        if D(ln.get("qty", 1)) <= 0 or D(ln["rate"]) < 0:
            raise ValidationError("Quantity must be positive and rate cannot be negative.")
        out.append({"raw_material": mat, "account": acct, "description": ln.get("description", ""),
                    "qty": ln.get("qty", 1), "rate": ln["rate"],
                    "vat_rate": ln.get("vat_rate", default_vat_rate())})  # fmt: skip
    return out


def _write_invoice_lines(invoice: PurchaseInvoice, lines: list[dict]) -> None:
    invoice.lines.all().delete()
    objs = [
        PurchaseInvoiceLine(
            invoice=invoice, raw_material=ln["raw_material"], account=ln["account"],
            description=ln["description"], qty=q3(ln["qty"]), rate=q4(ln["rate"]),
            vat_rate=ln["vat_rate"], **_calc(ln["qty"], ln["rate"], ln["vat_rate"]),
        )
        for ln in lines
    ]  # fmt: skip
    PurchaseInvoiceLine.objects.bulk_create(objs)
    _sum_totals(invoice, objs)


@transaction.atomic
def create_invoice(
    *, header: dict[str, Any], lines: list[dict] | None = None, vat_rate=None, user=None
) -> PurchaseInvoice:
    receipt: GoodsReceipt | None = header.get("receipt")
    _check_active(header["supplier"])
    if receipt is not None:
        if receipt.status != GoodsReceipt.Status.POSTED:
            raise ValidationError("Only a posted goods receipt can be invoiced.")
        if receipt.supplier_id != header["supplier"].pk:
            raise ValidationError("The invoice supplier must match the goods receipt.")
        if receipt.invoices.exclude(status=PurchaseInvoice.Status.CANCELLED).exists():
            raise ValidationError(f"{receipt.number} has already been invoiced.")
        prepared = _invoice_lines_from_receipt(receipt, vat_rate)
    else:
        prepared = _validate_standalone_lines(lines or [])
    header = dict(header)
    header.setdefault("due_date", None)
    if header["due_date"] is None:
        header["due_date"] = header["date"] + dt.timedelta(days=header["supplier"].credit_days)
    invoice = PurchaseInvoice.objects.create(
        number=core.next_document_number("purchase_invoice", header["date"]),
        created_by=user,
        **header,
    )
    _write_invoice_lines(invoice, prepared)
    return invoice


@transaction.atomic
def update_invoice(
    invoice: PurchaseInvoice, *, header: dict[str, Any], lines: list[dict] | None = None, user=None
):
    invoice = PurchaseInvoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status != PurchaseInvoice.Status.DRAFT:
        raise ValidationError("Only draft invoices can be edited.")
    header = {k: v for k, v in header.items() if k not in ("receipt", "supplier")}
    for k, v in header.items():
        setattr(invoice, k, v)
    invoice.save()
    if invoice.receipt_id is None and lines is not None:
        _write_invoice_lines(invoice, _validate_standalone_lines(lines))
    return invoice


@transaction.atomic
def post_invoice(invoice: PurchaseInvoice, *, user=None) -> PurchaseInvoice:
    invoice = PurchaseInvoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status != PurchaseInvoice.Status.DRAFT:
        raise ValidationError("Only draft invoices can be posted.")
    lines = list(invoice.lines.select_related("raw_material", "account"))
    if not lines:
        raise ValidationError("The invoice has no lines.")
    jl: list[dict] = []
    stock_total = ZERO
    direct = [ln for ln in lines if ln.raw_material_id and invoice.receipt_id is None]
    if direct:  # stock bought straight on the invoice is received now
        wh = stock.default_warehouse()
        for ln in direct:
            stock.post_movement(
                date=invoice.date, warehouse=wh, movement_type=MovementType.PURCHASE_RECEIPT,
                raw_material=ln.raw_material, qty_in=ln.qty, rate=ln.rate,
                ref_type="purchase_invoice", ref_id=invoice.pk, ref_no=invoice.number, user=user,
            )  # fmt: skip
        post_stock_journal(
            movements_for("purchase_invoice", invoice.pk), date=invoice.date, offset_key="GRNI",
            ref_type="purchase_invoice_stock", ref_id=invoice.pk, ref_no=invoice.number,
            narration=f"Stock received on invoice {invoice.number}", user=user,
        )  # fmt: skip
    landed = invoice.receipt_id is not None and (
        invoice.receipt.order_id is not None
        and invoice.receipt.order.origin == PurchaseOrder.Origin.INDIA
    )
    for ln in lines:
        if ln.raw_material_id or (landed and ln.description == TRANSPORT_DESC):
            stock_total += ln.taxable  # transport is part of the yarn's cost (see post_receipt)
        else:
            jl.append(acc.line(ln.account, debit=ln.taxable, description=ln.description))
    if stock_total > 0:
        jl.append(acc.line("GRNI", debit=stock_total))
    if invoice.vat_amount > 0:
        jl.append(acc.line("VAT_INPUT", debit=invoice.vat_amount))
    jl.append(acc.line("AP", credit=invoice.total, party=invoice.supplier))
    acc.post_journal(
        date=invoice.date, voucher_type=VoucherType.PURCHASE, lines=jl,
        narration=f"Purchase invoice {invoice.number} from {invoice.supplier.name}",
        ref_type="purchase_invoice", ref_id=invoice.pk, ref_no=invoice.number, user=user,
    )  # fmt: skip
    invoice.status = PurchaseInvoice.Status.POSTED
    invoice.save(update_fields=["status", "updated_at"])
    return invoice


@transaction.atomic
def cancel_invoice(invoice: PurchaseInvoice, *, user=None) -> PurchaseInvoice:
    invoice = PurchaseInvoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status == PurchaseInvoice.Status.CANCELLED:
        raise ValidationError("This invoice is already cancelled.")
    if invoice.status == PurchaseInvoice.Status.POSTED:
        if invoice.paid_amount > 0:
            raise ValidationError("Payments are allocated to this invoice; cancel them first.")
        today = dt.date.today()
        received = movements_for("purchase_invoice", invoice.pk)
        if received.exists():  # stock bought on the invoice leaves again
            for mv in received.order_by("-id"):
                stock.reverse_movement(mv, date=today, user=user)
            post_stock_journal(
                movements_for("purchase_invoice", invoice.pk, reversal=True), date=today,
                offset_key="GRNI", ref_type="purchase_invoice_stock", ref_id=invoice.pk,
                ref_no=invoice.number, narration=f"Cancelled invoice {invoice.number}", user=user,
            )  # fmt: skip
        acc.reverse_for_ref("purchase_invoice", invoice.pk, user=user)
    invoice.status = PurchaseInvoice.Status.CANCELLED
    invoice.cancelled_by, invoice.cancelled_at = user, timezone.now()
    invoice.save()
    return invoice


# ------------------------------------------------------------------ supplier payments


@transaction.atomic
def create_payment(
    *, header: dict[str, Any], allocations: list[dict] | None = None, user=None
) -> SupplierPayment:
    allocations = allocations or []
    supplier = header["supplier"]
    amount = q2(header["amount"])
    if amount <= 0:
        raise ValidationError("Payment amount must be greater than zero.")
    account = header.get("account") or acc.account_by_key(
        "CASH" if header["method"] == "cash" else "BANK"
    )
    if not account.is_cash_bank or account.is_group:
        raise ValidationError(f"{account.name} is not a cash or bank account.")
    _check_active(supplier)

    seen: set[int] = set()
    total_alloc = ZERO
    locked = []
    for a in sorted(allocations, key=lambda x: x["invoice"].pk):
        inv = PurchaseInvoice.objects.select_for_update().get(pk=a["invoice"].pk)
        if inv.pk in seen:
            raise ValidationError(f"Invoice {inv.number} appears twice.")
        seen.add(inv.pk)
        if inv.supplier_id != supplier.pk or inv.status != PurchaseInvoice.Status.POSTED:
            raise ValidationError(f"Invoice {inv.number} is not a posted invoice of this supplier.")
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
        raise ValidationError(f"Allocated {total_alloc} exceeds the payment amount {amount}.")

    header = {**header, "amount": amount, "account": account}
    payment = SupplierPayment.objects.create(
        number=core.next_document_number("payment", header["date"]),
        created_by=user, status=SupplierPayment.Status.POSTED, **header,
    )  # fmt: skip
    for inv, amt in locked:
        PaymentAllocation.objects.create(payment=payment, invoice=inv, amount=amt)
        inv.paid_amount += amt
        inv.save(update_fields=["paid_amount", "updated_at"])
    acc.post_journal(
        date=payment.date, voucher_type=VoucherType.PAYMENT,
        lines=[acc.line("AP", debit=amount, party=supplier), acc.line(account, credit=amount)],
        narration=f"Payment {payment.number} to {supplier.name}",
        ref_type="supplier_payment", ref_id=payment.pk, ref_no=payment.number, user=user,
    )  # fmt: skip
    return payment


@transaction.atomic
def cancel_payment(payment: SupplierPayment, *, user=None) -> SupplierPayment:
    payment = SupplierPayment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == SupplierPayment.Status.CANCELLED:
        raise ValidationError("This payment is already cancelled.")
    acc.reverse_for_ref("supplier_payment", payment.pk, user=user)
    for a in payment.allocations.select_related("invoice"):
        inv = PurchaseInvoice.objects.select_for_update().get(pk=a.invoice_id)
        inv.paid_amount -= a.amount
        inv.save(update_fields=["paid_amount", "updated_at"])
    payment.status = SupplierPayment.Status.CANCELLED
    payment.cancelled_by, payment.cancelled_at = user, timezone.now()
    payment.save()
    return payment


# ------------------------------------------------------------------ balances


def supplier_outstanding(supplier) -> Decimal:
    """What we owe the supplier: opening balance + unpaid invoices - unallocated advances."""
    inv = PurchaseInvoice.objects.filter(
        supplier=supplier, status=PurchaseInvoice.Status.POSTED
    ).aggregate(t=Sum("total"), p=Sum("paid_amount"))
    owed = (inv["t"] or ZERO) - (inv["p"] or ZERO)
    paid = SupplierPayment.objects.filter(supplier=supplier, status=SupplierPayment.Status.POSTED)
    advances = (paid.aggregate(t=Sum("amount"))["t"] or ZERO) - (
        PaymentAllocation.objects.filter(payment__in=paid).aggregate(t=Sum("amount"))["t"] or ZERO
    )
    return supplier.opening_balance + owed - advances
