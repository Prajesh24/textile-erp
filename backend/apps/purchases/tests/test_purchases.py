import datetime as dt
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum

from apps.accounting import services as acc
from apps.accounting.models import Account
from apps.inventory import services as stock
from apps.inventory.models import StockBalance, StockMovement
from apps.masters.tests.factories import RawMaterialFactory, SupplierFactory, WarehouseFactory
from apps.purchases import services as svc
from apps.purchases.models import GoodsReceipt, PurchaseInvoice, PurchaseOrder

pytestmark = pytest.mark.django_db
TODAY = dt.date.today()


def bal(key):
    return acc.account_balance(acc.account_by_key(key))


@pytest.fixture
def w():
    class W:
        sup = SupplierFactory(name="Nepal Spinning")
        ys = WarehouseFactory(code="YS")
        yarn = RawMaterialFactory(code="Y30")
        yarn2 = RawMaterialFactory(code="Y40")

    return W()


def order(w, confirm=True, qty=100, rate=50, **kw):
    o = svc.create_order(
        header={"supplier": w.sup, "date": TODAY, **kw},
        lines=[{"raw_material": w.yarn, "qty": qty, "rate": rate}],
    )
    return svc.confirm_order(o) if confirm else o


def receipt(w, o=None, qty=60, post=True, **kw):
    header = {"supplier": w.sup, "date": TODAY, "warehouse": w.ys, "order": o, **kw}
    r = svc.create_receipt(
        header=header, lines=[{"raw_material": w.yarn, "qty": qty, **({} if o else {"rate": 50})}]
    )
    return svc.post_receipt(r) if post else r


# ------------------------------------------------------------ purchase orders


def test_order_totals_and_numbering(w):
    o = order(w, confirm=False, qty=100, rate=50)
    assert o.number.startswith("PO-2083/84-") and o.status == "draft"
    assert (o.taxable_amount, o.vat_amount, o.total) == (D("5000.00"), D("650.00"), D("5650.00"))
    line = o.lines.get()
    assert (line.taxable, line.vat, line.amount, line.vat_rate) == (
        D("5000.00"),
        D("650.00"),
        D("5650.00"),
        D("13.00"),
    )


def test_zero_rated_line_and_mixed_vat(w):
    o = svc.create_order(
        header={"supplier": w.sup, "date": TODAY},
        lines=[{"raw_material": w.yarn, "qty": 10, "rate": 100, "vat_rate": D("0")},
               {"raw_material": w.yarn2, "qty": 10, "rate": 100, "vat_rate": D("13")}],
    )  # fmt: skip
    assert (o.taxable_amount, o.vat_amount, o.total) == (D("2000.00"), D("130.00"), D("2130.00"))


def test_draft_order_editable_then_locked_after_confirm(w):
    o = order(w, confirm=False)
    o = svc.update_order(
        o, header={"notes": "rev"}, lines=[{"raw_material": w.yarn, "qty": 10, "rate": 20}]
    )
    assert o.total == D("226.00") and o.lines.count() == 1
    svc.confirm_order(o)
    with pytest.raises(ValidationError, match="Only draft"):
        svc.update_order(o, header={}, lines=[{"raw_material": w.yarn, "qty": 1, "rate": 1}])
    with pytest.raises(ValidationError, match="Only draft"):
        svc.confirm_order(o)


@pytest.mark.parametrize("line", [{"qty": 0, "rate": 5}, {"qty": 5, "rate": -1}])
def test_order_line_validation(w, line):
    with pytest.raises(ValidationError):
        svc.create_order(
            header={"supplier": w.sup, "date": TODAY}, lines=[{"raw_material": w.yarn, **line}]
        )
    with pytest.raises(ValidationError, match="at least one"):
        svc.create_order(header={"supplier": w.sup, "date": TODAY}, lines=[])


def test_inactive_supplier_or_material_rejected(w):
    w.sup.is_active = False
    w.sup.save()
    with pytest.raises(ValidationError, match="inactive"):
        order(w)


def test_cancel_order_blocked_once_goods_received(w):
    o = order(w)
    r = receipt(w, o, qty=10)
    with pytest.raises(ValidationError, match="cancel the receipts"):
        svc.cancel_order(o)
    svc.cancel_receipt(r)
    assert svc.cancel_order(o).status == "cancelled"


# ------------------------------------------------------------ goods receipts


def test_receipt_posts_stock_value_and_books(w):
    o = order(w)
    r = receipt(w, o, qty=60)  # rate comes from the PO line
    assert (
        r.number.startswith("GRN-2083/84-")
        and r.status == "posted"
        and r.total_value == D("3000.00")
    )
    b = StockBalance.objects.get(raw_material=w.yarn, warehouse=w.ys)
    assert (b.qty, b.value) == (D("60.000"), D("3000.00"))
    assert bal("INV_RAW") == D("3000") and bal("GRNI") == D("3000")
    o.refresh_from_db()
    assert o.status == "partially_received" and o.lines.get().received_qty == D("60.000")
    receipt(w, o, qty=40)
    o.refresh_from_db()
    assert o.status == "received"


def test_over_receipt_is_blocked_and_atomic(w):
    o = order(w, qty=100)
    receipt(w, o, qty=90)
    r = receipt(w, o, qty=20, post=False)
    with pytest.raises(ValidationError, match="would exceed"):
        svc.post_receipt(r)
    r.refresh_from_db()
    assert r.status == "draft"
    assert StockBalance.objects.get(raw_material=w.yarn, warehouse=w.ys).qty == D(
        "90.000"
    )  # no partial stock
    assert StockMovement.objects.filter(ref_no=r.number).count() == 0


def test_receipt_rules(w):
    other = SupplierFactory()
    o = order(w)
    with pytest.raises(ValidationError, match="supplier must match"):
        svc.create_receipt(header={"supplier": other, "date": TODAY, "warehouse": w.ys, "order": o},
                           lines=[{"raw_material": w.yarn, "qty": 1}])  # fmt: skip
    with pytest.raises(ValidationError, match="not on"):
        svc.create_receipt(header={"supplier": w.sup, "date": TODAY, "warehouse": w.ys, "order": o},
                           lines=[{"raw_material": w.yarn2, "qty": 1}])  # fmt: skip
    with pytest.raises(ValidationError, match="rate is required"):
        svc.create_receipt(header={"supplier": w.sup, "date": TODAY, "warehouse": w.ys},
                           lines=[{"raw_material": w.yarn, "qty": 1}])  # fmt: skip
    draft_po = order(w, confirm=False)
    with pytest.raises(ValidationError, match="cannot be received"):
        svc.create_receipt(header={"supplier": w.sup, "date": TODAY, "warehouse": w.ys, "order": draft_po},
                           lines=[{"raw_material": w.yarn, "qty": 1}])  # fmt: skip


def test_draft_receipt_changes_nothing_until_posted(w):
    r = receipt(w, post=False)
    assert StockMovement.objects.count() == 0 and bal("GRNI") == 0
    r = svc.update_receipt(
        r, header={"supplier_ref": "CH-9"}, lines=[{"raw_material": w.yarn, "qty": 5, "rate": 40}]
    )
    assert r.total_value == D("200.00")
    svc.post_receipt(r)
    with pytest.raises(ValidationError, match="Only draft"):
        svc.update_receipt(r, header={}, lines=[{"raw_material": w.yarn, "qty": 1, "rate": 1}])
    with pytest.raises(ValidationError, match="Only draft"):
        svc.post_receipt(r)


def test_cancel_receipt_reverses_stock_books_and_order(w):
    o = order(w)
    r = receipt(w, o, qty=60)
    svc.cancel_receipt(r)
    assert StockBalance.objects.get(raw_material=w.yarn, warehouse=w.ys).qty == 0
    assert bal("INV_RAW") == 0 and bal("GRNI") == 0
    o.refresh_from_db()
    assert o.status == "confirmed" and o.lines.get().received_qty == 0
    with pytest.raises(ValidationError, match="already cancelled"):
        svc.cancel_receipt(r)


def test_cancel_receipt_blocked_when_stock_used_or_invoiced(w):
    r = receipt(w, qty=60)
    stock.post_movement(
        date=TODAY, warehouse=w.ys, movement_type="MATERIAL_ISSUE", raw_material=w.yarn, qty_out=50
    )
    with pytest.raises(ValidationError, match="Insufficient"):
        svc.cancel_receipt(r)
    r.refresh_from_db()
    assert r.status == "posted"
    r2 = receipt(w, qty=10)
    inv = svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r2})
    with pytest.raises(ValidationError, match=inv.number):
        svc.cancel_receipt(r2)


# ------------------------------------------------------------ invoices


def test_invoice_from_receipt_clears_grni_and_creates_payable(w):
    o = order(w)
    r = receipt(w, o, qty=60)
    inv = svc.create_invoice(
        header={"supplier": w.sup, "date": TODAY, "receipt": r, "supplier_bill_no": "B-77"}
    )
    assert inv.number.startswith("PI-2083/84-") and inv.due_date == TODAY + dt.timedelta(days=30)
    assert (inv.taxable_amount, inv.vat_amount, inv.total) == (
        D("3000.00"),
        D("390.00"),
        D("3390.00"),
    )
    assert bal("AP") == 0  # drafts post nothing
    svc.post_invoice(inv)
    assert bal("GRNI") == 0 and bal("AP") == D("3390") and bal("VAT_INPUT") == D("390")
    assert acc.party_balance("supplier", w.sup.pk, "AP") == D("3390")
    assert bal("INV_RAW") == D("3000")  # inventory untouched by the invoice
    with pytest.raises(ValidationError, match="already been invoiced"):
        svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r})


def test_invoice_vat_override_and_receipt_must_be_posted(w):
    r = receipt(w, qty=10)
    inv = svc.create_invoice(
        header={"supplier": w.sup, "date": TODAY, "receipt": r}, vat_rate=D("0")
    )
    assert inv.vat_amount == 0 and inv.total == D("500.00")
    draft = receipt(w, qty=5, post=False)
    with pytest.raises(ValidationError, match="posted goods receipt"):
        svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": draft})


def test_standalone_expense_invoice(w):
    elec = Account.objects.get(code="5300")
    inv = svc.create_invoice(
        header={"supplier": w.sup, "date": TODAY},
        lines=[
            {
                "account": elec,
                "description": "Nov bill",
                "qty": 1,
                "rate": 10000,
                "vat_rate": D("13"),
            }
        ],
    )
    svc.post_invoice(inv)
    assert (
        bal("ELECTRICITY") == D("10000")
        and bal("VAT_INPUT") == D("1300")
        and bal("AP") == D("11300")
    )
    with pytest.raises(ValidationError, match="expense account or a yarn"):
        svc.create_invoice(header={"supplier": w.sup, "date": TODAY}, lines=[{"rate": 5, "qty": 1}])
    with pytest.raises(ValidationError, match="not a usable expense"):
        svc.create_invoice(header={"supplier": w.sup, "date": TODAY},
                           lines=[{"account": Account.objects.get(code="1110"), "rate": 5}])  # fmt: skip


def test_posted_invoice_is_immutable_and_cancel_reverses(w):
    r = receipt(w, qty=60)
    inv = svc.post_invoice(
        svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r})
    )
    with pytest.raises(ValidationError, match="Only draft"):
        svc.update_invoice(inv, header={"notes": "x"})
    with pytest.raises(ValidationError, match="Only draft"):
        svc.post_invoice(inv)
    svc.cancel_invoice(inv)
    assert bal("AP") == 0 and bal("GRNI") == D("3000") and bal("VAT_INPUT") == 0
    # the receipt can be invoiced again after cancellation
    again = svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r})
    assert again.status == "draft"


# ------------------------------------------------------------ payments


def posted_invoice(w, qty=60):
    r = receipt(w, qty=qty)
    return svc.post_invoice(
        svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r})
    )


def pay(w, amount, allocs=(), **kw):
    return svc.create_payment(
        header={"supplier": w.sup, "date": TODAY, "amount": amount, "method": "cash", **kw},
        allocations=[{"invoice": i, "amount": a} for i, a in allocs],
    )


def test_payment_allocates_and_books_cash(w):
    inv = posted_invoice(w)  # total 3390
    p = pay(w, 1000, [(inv, 1000)])
    inv.refresh_from_db()
    assert (
        p.number.startswith("PMT-2083/84-")
        and inv.paid_amount == D("1000.00")
        and inv.outstanding == D("2390.00")
    )
    assert bal("AP") == D("2390") and bal("CASH") == D("-1000")
    pay(w, 2390, [(inv, 2390)], method="bank")
    inv.refresh_from_db()
    assert inv.outstanding == 0 and bal("AP") == 0 and bal("BANK") == D("-2390")


@pytest.mark.parametrize(
    ("amount", "alloc", "msg"),
    [(5000, 4000, "exceeds the outstanding"), (1000, 1500, "exceeds the payment amount"),
     (0, 0, "greater than zero")],
)  # fmt: skip
def test_payment_validation(w, amount, alloc, msg):
    inv = posted_invoice(w)
    with pytest.raises(ValidationError, match=msg):
        pay(w, amount, [(inv, alloc)] if alloc else [])


def test_payment_rejects_foreign_unposted_and_non_cash_account(w):
    inv = posted_invoice(w)
    other = SupplierFactory()
    with pytest.raises(ValidationError, match="not a posted invoice of this supplier"):
        svc.create_payment(header={"supplier": other, "date": TODAY, "amount": 10, "method": "cash"},
                           allocations=[{"invoice": inv, "amount": 10}])  # fmt: skip
    draft = svc.create_invoice(header={"supplier": w.sup, "date": TODAY},
                               lines=[{"account": Account.objects.get(code="5300"), "rate": 100}])  # fmt: skip
    with pytest.raises(ValidationError, match="not a posted invoice"):
        pay(w, 10, [(draft, 10)])
    with pytest.raises(ValidationError, match="not a cash or bank"):
        pay(w, 10, account=Account.objects.get(code="1200"))


def test_advance_payment_is_unallocated_and_reduces_what_we_owe(w):
    pay(w, 500)
    assert svc.supplier_outstanding(w.sup) == D("-500")
    assert acc.party_balance("supplier", w.sup.pk, "AP") == D("-500")
    posted_invoice(w)
    assert svc.supplier_outstanding(w.sup) == D("2890.00")


def test_cancel_payment_restores_invoice_and_books(w):
    inv = posted_invoice(w)
    p = pay(w, 1000, [(inv, 1000)])
    with pytest.raises(ValidationError, match="Payments are allocated"):
        svc.cancel_invoice(inv)
    svc.cancel_payment(p)
    inv.refresh_from_db()
    assert inv.paid_amount == 0 and bal("AP") == D("3390") and bal("CASH") == 0
    with pytest.raises(ValidationError, match="already cancelled"):
        svc.cancel_payment(p)
    assert svc.cancel_invoice(inv).status == "cancelled"


def test_supplier_outstanding_includes_opening_balance(w):
    w.sup.opening_balance = D("1000")
    w.sup.save()
    posted_invoice(w)
    assert svc.supplier_outstanding(w.sup) == D("4390.00")


def test_full_cycle_books_balance_and_match_stock(w):
    o = order(w, qty=100, rate=50)
    r1, r2 = receipt(w, o, qty=60), receipt(w, o, qty=40)
    i1 = svc.post_invoice(
        svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r1})
    )
    i2 = svc.post_invoice(
        svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r2})
    )
    pay(w, i1.total + i2.total, [(i1, i1.total), (i2, i2.total)])
    assert bal("GRNI") == 0 and bal("AP") == 0 and bal("INV_RAW") == D("5000")
    assert bal("VAT_INPUT") == D("650") and bal("CASH") == D("-5650")
    assert bal("INV_RAW") == StockBalance.objects.get(raw_material=w.yarn).value
    assert PurchaseOrder.objects.get(pk=o.pk).status == "received"
    assert GoodsReceipt.objects.filter(status="posted").count() == 2
    assert PurchaseInvoice.objects.filter(status="posted").count() == 2


def test_yarn_bought_on_a_direct_invoice_enters_and_leaves_stock(client_for, db):
    from django.db.models import Sum

    from apps.accounting.models import JournalLine
    from apps.inventory.models import StockBalance
    from apps.masters.tests.factories import RawMaterialFactory, SupplierFactory

    sup, yarn = SupplierFactory(), RawMaterialFactory()
    cli = client_for("accountant")
    body = {"supplier": sup.pk, "date": "2026-12-01",
            "lines": [{"raw_material": yarn.pk, "qty": "10", "rate": "5000", "vat_rate": "13"}]}  # fmt: skip
    res = cli.post("/api/purchases/invoices/", body, format="json")
    assert res.status_code == 201, res.data
    inv = res.data["id"]

    def qty():
        return StockBalance.objects.filter(raw_material=yarn).aggregate(q=Sum("qty"))["q"] or 0

    assert qty() == 0  # nothing yet: draft
    assert cli.post(f"/api/purchases/invoices/{inv}/post/").status_code == 200
    assert qty() == 10
    assert cli.post(f"/api/purchases/invoices/{inv}/cancel/").status_code == 200
    assert qty() == 0
    t = JournalLine.objects.aggregate(d=Sum("debit"), c=Sum("credit"))
    assert t["d"] == t["c"]
    inv_raw = JournalLine.objects.filter(account__system_key="INV_RAW").aggregate(
        d=Sum("debit"), c=Sum("credit")
    )
    assert (inv_raw["d"] or 0) == (inv_raw["c"] or 0)


# ------------------------------------------------------------ imports from India


def test_india_order_adds_border_tax_transport_and_vat_on_goods_plus_border_tax(w):
    o = order(w, confirm=False, qty=1000, rate=100, origin="india", transport_cost=D("5000"))
    # goods 100,000; border tax 1% = 1,000; VAT 13% of (100,000 + 1,000) = 13,130; + transport
    assert o.border_tax_amount == D("1000.00")
    assert (o.taxable_amount, o.vat_amount) == (D("101000.00"), D("13130.00"))
    assert o.total == D("119130.00")
    # a Nepal order ignores the import fields
    n = order(w, confirm=False, qty=1000, rate=100, transport_cost=D("5000"))
    assert (n.border_tax_amount, n.transport_cost, n.total) == (
        D("0.00"),
        D("0.00"),
        D("113000.00"),
    )
    # editing a draft order recalculates
    o2 = svc.update_order(
        o, header={"supplier": w.sup, "date": TODAY, "origin": "india", "transport_cost": D("0"),
                   "border_tax_rate": D("2")},
        lines=[{"raw_material": w.yarn, "qty": 1000, "rate": 100}],
    )  # fmt: skip
    assert (o2.border_tax_amount, o2.total) == (D("2000.00"), D("115260.00"))


def test_india_invoice_bills_border_tax_and_transport_across_partial_receipts(w):
    o = order(w, qty=1000, rate=100, origin="india", transport_cost=D("5000"))
    r1 = receipt(w, o, qty=400)
    i1 = svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r1})
    # 40% of goods: 40,000 + transport 2,000 (no VAT); VAT 13% of 40,000 = 5,200. The border
    # tax is paid at the border, not billed by the supplier.
    assert (i1.taxable_amount, i1.vat_amount, i1.total) == (
        D("42000.00"), D("5200.00"), D("47200.00"),
    )  # fmt: skip
    r2 = receipt(w, o, qty=600)
    i2 = svc.create_invoice(header={"supplier": w.sup, "date": TODAY, "receipt": r2})
    # the final receipt takes exactly what is left, so the two invoices add up to the order
    assert o.total == D("119130.00")
    assert i1.total + i2.total == D("118000.00")  # order total less the border tax and its VAT
    svc.post_invoice(i1)
    svc.post_invoice(i2)
    assert bal("GRNI") == D("1000.00")  # border tax still to be paid
    svc.update_shipment(o, data={"border_tax_paid_date": TODAY, "border_tax_method": "cash"})
    assert bal("GRNI") == D("0")
    assert bal("CASH") == D("-1130.00")  # border tax 1,000 + 13% VAT
    # border tax, transport and goods are all in the yarn's cost: 100,000 + 1,000 + 5,000
    value = StockBalance.objects.filter(raw_material=w.yarn).aggregate(v=Sum("value"))["v"]
    assert value == D("106000.00")
    svc.update_shipment(o, data={"border_tax_paid_date": None})  # un-pay reverses it
    assert bal("GRNI") == D("1000.00")


def test_india_shipment_stages_and_payment_due(client_for, w):
    o = order(w, qty=100, rate=50, origin="india")
    assert o.payment_due_date == TODAY + dt.timedelta(days=90)
    assert o.shipment_stage == "Ordered"
    cli = client_for("store")
    url = f"/api/purchases/orders/{o.pk}/shipment/"
    res = cli.post(url, {"bbni_no": "BBNI-17", "bbni_date": str(TODAY)}, format="json")
    assert res.status_code == 200 and res.data["shipment_stage"] == "BBNI sent"
    res = cli.post(url, {"border_arrival_date": str(TODAY)}, format="json")
    assert res.data["shipment_stage"] == "At border" and res.data["bbni_no"] == "BBNI-17"
    res = cli.post(url, {"border_tax_paid_date": str(TODAY)}, format="json")
    assert res.status_code == 400  # how was it paid?
    res = cli.post(url, {"border_tax_paid_date": str(TODAY), "border_tax_method": "bank"},
                   format="json")  # fmt: skip
    assert res.data["shipment_stage"] == "Border tax paid"
    res = cli.post(url, {"delivered_date": str(TODAY), "payment_due_date": "2027-03-01"},
                   format="json")  # fmt: skip
    assert (
        res.data["shipment_stage"] == "Delivered" and res.data["payment_due_date"] == "2027-03-01"
    )
    assert (res.data["billed_amount"], res.data["paid_amount"]) == ("0", "0")
    # clearing a date steps the stage back
    res = cli.post(url, {"delivered_date": None}, format="json")
    assert res.data["shipment_stage"] == "Border tax paid"
    # local orders have no shipment stages
    n = order(w, qty=10, rate=5)
    assert cli.post(f"/api/purchases/orders/{n.pk}/shipment/", {}, format="json").status_code == 400
    assert n.shipment_stage == "" and n.payment_due_date is None


def test_marking_india_order_delivered_adds_the_bags_to_stock(client_for, w):
    from django.db.models import Sum

    def stock_qty():
        return StockBalance.objects.filter(raw_material=w.yarn).aggregate(q=Sum("qty"))["q"] or 0

    o = order(w, confirm=False, qty=40, rate=500, origin="india")  # still a draft
    cli = client_for("store")
    url = f"/api/purchases/orders/{o.pk}/shipment/"
    assert stock_qty() == 0
    res = cli.post(url, {"border_arrival_date": str(TODAY)}, format="json")
    assert stock_qty() == 0  # only the delivery stage moves stock
    tomorrow = TODAY + dt.timedelta(days=1)
    assert cli.post(url, {"delivered_date": str(tomorrow)}, format="json").status_code == 400
    res = cli.post(url, {"delivered_date": str(TODAY)}, format="json")
    assert res.status_code == 200 and res.data["shipment_stage"] == "Delivered"
    assert res.data["stock_added"] == [
        {"name": w.yarn.name, "qty": "40.000", "unit": w.yarn.unit.code}
    ]
    assert stock_qty() == 40
    o.refresh_from_db()
    assert o.status == "received" and o.delivery_receipt.status == "posted"
    # changing the date again does not add the yarn twice
    cli.post(url, {"delivered_date": str(TODAY - dt.timedelta(days=1))}, format="json")
    assert stock_qty() == 40
    # the receipt can be billed with the border tax and transport as before
    inv = svc.create_invoice(
        header={"supplier": w.sup, "date": TODAY, "receipt": o.delivery_receipt}
    )
    # (the border tax and its VAT are paid at the border, not billed by the supplier)
    assert inv.total == o.total - o.border_tax_amount - svc.border_tax_vat(o)
    # while it is billed the stock cannot be taken back out
    assert cli.post(url, {"delivered_date": None}, format="json").status_code == 400
    assert stock_qty() == 40
    svc.cancel_invoice(inv)
    res = cli.post(url, {"delivered_date": None}, format="json")
    assert res.status_code == 200 and stock_qty() == 0
    assert res.data["shipment_stage"] != "Delivered"


def test_order_marked_delivered_earlier_without_stock_is_received_when_date_is_saved_again(w):
    from django.db.models import Sum

    o = order(w, qty=25, rate=10, origin="india")
    PurchaseOrder.objects.filter(pk=o.pk).update(delivered_date=TODAY)  # as before auto-receipt
    o.refresh_from_db()
    assert o.delivery_receipt_id is None
    o = svc.update_shipment(o, data={"delivered_date": TODAY})
    got = StockBalance.objects.filter(raw_material=w.yarn).aggregate(q=Sum("qty"))["q"]
    assert got == 25 and o.delivery_receipt.status == "posted"
    svc.update_shipment(o, data={"delivered_date": TODAY})  # saving again adds nothing more
    assert StockBalance.objects.filter(raw_material=w.yarn).aggregate(q=Sum("qty"))["q"] == 25
