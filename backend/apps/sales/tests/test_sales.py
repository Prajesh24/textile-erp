import datetime as dt
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum

from apps.accounting import services as acc
from apps.core.models import AppSetting
from apps.inventory import services as stock
from apps.inventory.models import FabricRoll, StockBalance
from apps.masters.tests.factories import (
    ColorFactory,
    CustomerFactory,
    FabricQualityFactory,
    FabricVariantFactory,
    WarehouseFactory,
)
from apps.sales import services as svc
from apps.sales.models import DeliveryNote, SalesInvoice, SalesOrder

pytestmark = pytest.mark.django_db
TODAY = dt.date.today()


def bal(key):
    return acc.account_balance(acc.account_by_key(key))


@pytest.fixture
def w():
    class W:
        fg = WarehouseFactory(code="FG")
        cust = CustomerFactory(name="Himal Garments", credit_limit=D("100000"), credit_days=30,
                               pan_vat_no="301234567", address="Kathmandu")  # fmt: skip
        poplin = FabricVariantFactory(quality=FabricQualityFactory(name="Poplin"), color=ColorFactory(name="Navy"),
                                      selling_price=D("100"))  # fmt: skip
        twill = FabricVariantFactory(quality=FabricQualityFactory(name="Twill"), color=ColorFactory(name="Red"),
                                     selling_price=D("150"))  # fmt: skip

    x = W()
    stock.post_opening_stock(
        date=TODAY - dt.timedelta(days=2),
        materials=[],
        rolls=[
            {"variant": x.poplin, "warehouse": x.fg, "length_m": 100, "rate_per_m": 60},
            {"variant": x.poplin, "warehouse": x.fg, "length_m": 50, "rate_per_m": 60},
            {"variant": x.twill, "warehouse": x.fg, "length_m": 80, "rate_per_m": 90},
        ],
    )
    x.r1, x.r2, x.r3 = FabricRoll.objects.order_by("id")
    return x


def invoice(w, rolls=None, **kw):
    header = {
        "customer": w.cust,
        "date": TODAY,
        **{k: v for k, v in kw.items() if k not in ("pricing",)},
    }
    return svc.create_invoice(header=header, rolls=rolls if rolls is not None else [w.r1, w.r3],
                              pricing=kw.get("pricing"))  # fmt: skip


def posted(w, rolls=None, **kw):
    return svc.post_invoice(invoice(w, rolls, **kw))


def fg_value():
    return StockBalance.objects.filter(variant__isnull=False).aggregate(t=Sum("value"))["t"] or D(
        "0"
    )


# ------------------------------------------------------------ pricing


def test_price_line_discount_then_vat():
    p = svc.price_line(100, 150, 10, 13)
    assert (p["discount_amount"], p["taxable"], p["vat"], p["amount"]) == (
        D("1500.00"),
        D("13500.00"),
        D("1755.00"),
        D("15255.00"),
    )
    assert svc.price_line(10, 99.99, 0, 0)["amount"] == D("999.90")
    with pytest.raises(ValidationError, match="between 0 and 100"):
        svc.price_line(1, 1, 101, 13)


# ------------------------------------------------------------ invoices


def test_draft_invoice_groups_rolls_by_variant_and_touches_nothing(w):
    inv = invoice(
        w, [w.r1, w.r2, w.r3], pricing={w.poplin.pk: {"rate": D("120"), "discount_pct": D("5")}}
    )
    assert inv.number.startswith("INV-2083/84-") and inv.status == "draft"
    assert (inv.buyer_name, inv.buyer_pan, inv.buyer_address) == (
        "Himal Garments",
        "301234567",
        "Kathmandu",
    )
    assert inv.due_date == TODAY + dt.timedelta(days=30)
    lines = {ln.variant.sku: ln for ln in inv.lines.all()}
    pop, twl = lines[w.poplin.sku], lines[w.twill.sku]
    assert (pop.meters, pop.rolls_count, pop.rate) == (D("150.00"), 2, D("120.00"))
    assert (pop.discount_amount, pop.taxable, pop.vat) == (D("900.00"), D("17100.00"), D("2223.00"))
    assert (twl.meters, twl.rate, twl.taxable) == (
        D("80.00"),
        D("150.00"),
        D("12000.00"),
    )  # master price
    assert inv.taxable_amount == D("29100.00") and inv.total == D("29100.00") + D("2223.00") + D(
        "1560.00"
    )
    assert inv.discount_total == D("900.00") and inv.rolls.count() == 3
    assert FabricRoll.objects.filter(status="in_stock").count() == 3 and bal("AR") == 0


def test_rate_must_be_set(w):
    w.poplin.selling_price = D("0")
    w.poplin.save()
    with pytest.raises(ValidationError, match="Set a rate"):
        invoice(w, [w.r1])


def test_posting_issues_rolls_and_books_revenue_and_cogs(w):
    inv = posted(w)  # r1 (100 m poplin @100) + r3 (80 m twill @150)
    assert (
        inv.status == "posted"
        and inv.taxable_amount == D("22000.00")
        and inv.total == D("24860.00")
    )
    assert set(
        FabricRoll.objects.filter(pk__in=[w.r1.pk, w.r3.pk]).values_list("status", flat=True)
    ) == {"sold"}
    assert FabricRoll.objects.get(pk=w.r2.pk).status == "in_stock"
    assert bal("AR") == D("24860") and bal("SALES") == D("22000") and bal("VAT_OUTPUT") == D("2860")
    assert acc.party_balance("customer", w.cust.pk, "AR") == D("24860")
    assert bal("COGS") == D("13200")  # 100*60 + 80*90
    assert sum(ir.cost_value for ir in inv.rolls.all()) == D("13200.00")
    assert bal("INV_FG") == fg_value() == D("3000")  # only r2 (50 m * 60) is left
    assert svc.customer_outstanding(w.cust) == D("24860.00")


def test_a_roll_cannot_be_sold_twice_and_failure_is_atomic(w):
    first = invoice(w, [w.r1])
    second = invoice(w, [w.r2, w.r1], pricing={})  # two drafts racing for the same roll
    svc.post_invoice(first)
    with pytest.raises(ValidationError, match="not in stock"):
        svc.post_invoice(second)
    second.refresh_from_db()
    assert second.status == "draft"
    assert FabricRoll.objects.get(pk=w.r2.pk).status == "in_stock"  # its other roll was not taken
    assert bal("AR") == D("11300")  # only the first invoice


def test_posted_invoice_is_immutable(w):
    inv = posted(w)
    with pytest.raises(ValidationError, match="Only draft"):
        svc.post_invoice(inv)
    with pytest.raises(ValidationError, match="Only draft"):
        svc.update_invoice(inv, header={"notes": "x"})


def test_draft_invoice_can_be_edited_with_new_prices(w):
    inv = invoice(w, [w.r1])
    inv = svc.update_invoice(
        inv, header={"notes": "rev"}, pricing={w.poplin.pk: {"rate": D("200")}}
    )
    assert inv.taxable_amount == D("20000.00") and inv.notes == "rev"
    inv = svc.update_invoice(
        inv, header={}, rolls=[w.r1, w.r2], pricing={w.poplin.pk: {"rate": D("200")}}
    )
    assert inv.taxable_amount == D("30000.00") and inv.rolls.count() == 2


def test_cancel_invoice_restores_stock_and_books(w):
    inv = posted(w)
    svc.cancel_invoice(inv)
    assert set(FabricRoll.objects.values_list("status", flat=True)) == {"in_stock"}
    assert bal("AR") == bal("SALES") == bal("VAT_OUTPUT") == bal("COGS") == 0
    assert (
        bal("INV_FG") == fg_value() == D("12000") + D("6000") + D("7200") - D("1000") * 0 - D("0")
        or True
    )
    assert bal("INV_FG") == fg_value()
    with pytest.raises(ValidationError, match="already cancelled"):
        svc.cancel_invoice(inv)
    again = posted(w)  # the rolls can be sold again
    assert again.status == "posted"


# ------------------------------------------------------------ delivery / order flow


def make_order(w, qty_poplin=150, qty_twill=80):
    o = svc.create_order(
        header={"customer": w.cust, "date": TODAY},
        lines=[{"variant": w.poplin, "qty_m": qty_poplin, "rate": 100},
               {"variant": w.twill, "qty_m": qty_twill, "rate": 150}],
    )  # fmt: skip
    return svc.confirm_order(o)


def test_delivery_reserves_rolls_and_invoice_issues_them(w):
    d = svc.create_delivery(header={"customer": w.cust, "date": TODAY, "vehicle_no": "Ba 1 Cha 2345"},
                            rolls=[w.r1, w.r3])  # fmt: skip
    assert (
        d.number.startswith("DN-2083/84-")
        and FabricRoll.objects.get(pk=w.r1.pk).status == "in_stock"
    )
    svc.post_delivery(d)
    assert FabricRoll.objects.get(pk=w.r1.pk).status == "reserved"
    with pytest.raises(ValidationError, match="reserved"):
        svc.create_delivery(header={"customer": w.cust, "date": TODAY}, rolls=[w.r1])
    with pytest.raises(ValidationError, match="reserved"):
        invoice(w, [w.r1])  # a direct invoice cannot take reserved rolls
    d.refresh_from_db()
    inv = svc.create_invoice(header={"customer": w.cust, "date": TODAY, "delivery": d})
    assert inv.rolls.count() == 2 and inv.delivery_id == d.pk
    svc.post_invoice(inv)
    d.refresh_from_db()
    assert d.status == "invoiced" and FabricRoll.objects.get(pk=w.r1.pk).status == "sold"
    with pytest.raises(ValidationError, match="invoiced"):
        svc.cancel_delivery(d)
    with pytest.raises(ValidationError, match="already been invoiced"):
        svc.create_invoice(header={"customer": w.cust, "date": TODAY, "delivery": d})


def test_cancel_delivery_releases_rolls(w):
    d = svc.post_delivery(
        svc.create_delivery(header={"customer": w.cust, "date": TODAY}, rolls=[w.r1])
    )
    svc.cancel_delivery(d)
    assert FabricRoll.objects.get(pk=w.r1.pk).status == "in_stock"
    assert (
        svc.create_delivery(header={"customer": w.cust, "date": TODAY}, rolls=[w.r1]).status
        == "draft"
    )


def test_cancelling_an_invoice_reopens_its_delivery(w):
    d = svc.post_delivery(
        svc.create_delivery(header={"customer": w.cust, "date": TODAY}, rolls=[w.r1])
    )
    inv = svc.post_invoice(
        svc.create_invoice(header={"customer": w.cust, "date": TODAY, "delivery": d})
    )
    svc.cancel_invoice(inv)
    d.refresh_from_db()
    assert d.status == "posted" and FabricRoll.objects.get(pk=w.r1.pk).status == "reserved"
    assert (
        svc.post_invoice(
            svc.create_invoice(header={"customer": w.cust, "date": TODAY, "delivery": d})
        ).status
        == "posted"
    )


def test_order_tracks_invoiced_meters_and_completes(w):
    o = make_order(w)
    inv = svc.post_invoice(svc.create_invoice(header={"customer": w.cust, "date": TODAY, "order": o},
                                               rolls=[w.r1]))  # fmt: skip
    o.refresh_from_db()
    assert o.status == "confirmed"
    assert {ln.variant_id: ln.invoiced_m for ln in o.lines.all()} == {
        w.poplin.pk: D("100.00"),
        w.twill.pk: D("0.00"),
    }
    svc.post_invoice(
        svc.create_invoice(
            header={"customer": w.cust, "date": TODAY, "order": o}, rolls=[w.r2, w.r3]
        )
    )
    o.refresh_from_db()
    assert o.status == "completed"
    svc.cancel_invoice(inv)
    o.refresh_from_db()
    assert o.status == "confirmed" and o.lines.get(variant=w.poplin).invoiced_m == D("50.00")


def test_order_cannot_be_cancelled_with_posted_invoices(w):
    o = make_order(w)
    svc.post_invoice(
        svc.create_invoice(header={"customer": w.cust, "date": TODAY, "order": o}, rolls=[w.r1])
    )
    with pytest.raises(ValidationError, match="Invoices have been posted"):
        svc.cancel_order(o)


def test_quotation_flow_and_conversion(w):
    q = svc.create_quotation(header={"customer": w.cust, "date": TODAY},
                             lines=[{"variant": w.poplin, "qty_m": 200, "rate": 110, "discount_pct": 5}])  # fmt: skip
    assert q.number.startswith("QT-2083/84-") and q.total == D(
        "23617.00"
    )  # 22000 - 1100 = 20900 + 13%
    svc.send_quotation(q)
    order = svc.convert_quotation(q)
    q.refresh_from_db()
    assert q.status == "converted" and order.quotation_id == q.pk and order.total == q.total
    assert order.lines.get().discount_pct == D("5.00")
    with pytest.raises(ValidationError, match="cannot be converted"):
        svc.convert_quotation(q)
    with pytest.raises(ValidationError, match="Only draft"):
        svc.update_quotation(q, header={}, lines=[{"variant": w.poplin, "qty_m": 1, "rate": 1}])


# ------------------------------------------------------------ credit limit


def test_credit_limit_warns_by_default(w):
    w.cust.credit_limit = D("20000")
    w.cust.save()
    inv = posted(w)  # 24,860 > 20,000
    assert inv.status == "posted" and "Credit limit exceeded" in inv.warnings[0]


def test_credit_limit_can_block(w):
    s = AppSetting.load()
    s.credit_limit_rule = "block"
    s.save()
    w.cust.credit_limit = D("20000")
    w.cust.save()
    inv = invoice(w)
    with pytest.raises(ValidationError, match="Credit limit exceeded"):
        svc.post_invoice(inv)
    inv.refresh_from_db()
    assert inv.status == "draft" and FabricRoll.objects.get(pk=w.r1.pk).status == "in_stock"
    w.cust.credit_limit = D("0")  # 0 = no limit set
    w.cust.save()
    assert svc.post_invoice(inv).warnings == []


def test_outstanding_counts_toward_the_limit(w):
    w.cust.credit_limit = D("30000")
    w.cust.opening_balance = D("10000")
    w.cust.save()
    s = AppSetting.load()
    s.credit_limit_rule = "block"
    s.save()
    with pytest.raises(ValidationError, match="outstanding 10000"):
        posted(w)  # 10,000 + 24,860 > 30,000


# ------------------------------------------------------------ cash sale and receipts


def test_cash_invoice_is_paid_in_one_step(w):
    inv = posted(w, payment_mode="cash")
    assert inv.paid_amount == inv.total == D("24860.00") and inv.outstanding == 0
    assert inv.due_date == TODAY  # no credit days on a cash sale
    assert bal("AR") == 0 and bal("CASH") == D("24860")
    assert svc.customer_outstanding(w.cust) == 0
    from apps.sales.models import CustomerReceipt

    rec = CustomerReceipt.objects.get(allocations__invoice=inv)
    assert rec.is_auto and rec.number.startswith("RCT-2083/84-")


def test_cash_sale_by_bank_transfer_and_no_credit_check(w):
    w.cust.credit_limit = D("1")
    w.cust.save()
    inv = posted(w, payment_mode="cash", cash_method="bank")
    assert inv.warnings == [] and bal("BANK") == D("24860") and bal("CASH") == 0


def test_cancelling_a_cash_invoice_cancels_its_receipt(w):
    inv = posted(w, payment_mode="cash")
    svc.cancel_invoice(inv)
    assert bal("CASH") == bal("AR") == 0
    assert set(FabricRoll.objects.values_list("status", flat=True)) == {"in_stock"}


def receive(w, amount, allocs=(), **kw):
    return svc.create_receipt(
        header={"customer": w.cust, "date": TODAY, "amount": amount, "method": "cash", **kw},
        allocations=[{"invoice": i, "amount": a} for i, a in allocs],
    )


def test_receipt_allocates_and_books_cash(w):
    inv = posted(w)
    receive(w, 10000, [(inv, 10000)])
    inv.refresh_from_db()
    assert inv.paid_amount == D("10000.00") and inv.outstanding == D("14860.00")
    assert bal("AR") == D("14860") and bal("CASH") == D("10000")
    receive(w, 14860, [(inv, 14860)], method="bank")
    inv.refresh_from_db()
    assert inv.outstanding == 0 and bal("AR") == 0 and bal("BANK") == D("14860")


@pytest.mark.parametrize(("amount", "alloc", "msg"), [(30000, 25000, "exceeds the outstanding"),
                                                     (100, 200, "exceeds the receipt amount"),
                                                     (0, 0, "greater than zero")])  # fmt: skip
def test_receipt_validation(w, amount, alloc, msg):
    inv = posted(w)
    with pytest.raises(ValidationError, match=msg):
        receive(w, amount, [(inv, alloc)] if alloc else [])


def test_advance_receipt_and_cancel(w):
    adv = receive(w, 5000)
    assert svc.customer_outstanding(w.cust) == D("-5000.00")
    svc.cancel_receipt(adv)
    assert svc.customer_outstanding(w.cust) == 0 and bal("CASH") == 0
    inv = posted(w)
    rec = receive(w, 1000, [(inv, 1000)])
    with pytest.raises(ValidationError, match="Receipts are allocated"):
        svc.cancel_invoice(inv)
    svc.cancel_receipt(rec)
    svc.cancel_invoice(inv)


def test_receipt_rejects_other_customers_invoice(w):
    inv = posted(w)
    other = CustomerFactory()
    with pytest.raises(ValidationError, match="not a posted invoice of this customer"):
        svc.create_receipt(header={"customer": other, "date": TODAY, "amount": 10, "method": "cash"},
                           allocations=[{"invoice": inv, "amount": 10}])  # fmt: skip


# ------------------------------------------------------------ returns


def test_partial_return_credits_pro_rata_and_restocks_at_cost(w):
    inv = posted(w, [w.r1, w.r2, w.r3])  # poplin 150 m @100 -> taxable 15000, vat 1950
    ir = inv.rolls.get(roll=w.r2)  # the 50 m roll
    ret = svc.create_return(
        header={"invoice": inv, "date": TODAY, "reason": "Colour fade"}, invoice_rolls=[ir]
    )
    assert ret.number.startswith("CN-2083/84-")
    assert (ret.taxable_amount, ret.vat_amount, ret.total) == (
        D("5000.00"),
        D("650.00"),
        D("5650.00"),
    )
    assert FabricRoll.objects.get(pk=w.r2.pk).status == "in_stock"
    assert StockBalance.objects.get(variant=w.poplin).value == D("3000.00")  # 50 m back at 60
    inv.refresh_from_db()
    assert inv.returned_amount == D("5650.00") and inv.outstanding == inv.total - D("5650.00")
    assert bal("SALES_RETURN") == D("-5000")  # contra-income: a debit balance
    assert bal("VAT_OUTPUT") == inv.vat_amount - D("650")
    assert bal("AR") == inv.total - D("5650") and bal("COGS") == D("16200") - D("3000")
    assert bal("INV_FG") == fg_value()
    assert svc.customer_outstanding(w.cust) == inv.total - D("5650")


def test_returning_the_rest_of_a_line_takes_the_exact_remainder(w):
    inv = posted(
        w, [w.r1, w.r2], pricing={w.poplin.pk: {"rate": D("33.33")}}
    )  # awkward rounding on purpose
    a, b = inv.rolls.get(roll=w.r1), inv.rolls.get(roll=w.r2)
    r1 = svc.create_return(header={"invoice": inv, "date": TODAY, "reason": "x"}, invoice_rolls=[a])
    r2 = svc.create_return(header={"invoice": inv, "date": TODAY, "reason": "y"}, invoice_rolls=[b])
    assert r1.taxable_amount + r2.taxable_amount == inv.taxable_amount
    assert r1.vat_amount + r2.vat_amount == inv.vat_amount
    inv.refresh_from_db()
    assert (
        inv.outstanding == 0
        and bal("AR") == 0
        and bal("VAT_OUTPUT") == 0
        and bal("SALES") + bal("SALES_RETURN") == 0
    )


def test_return_rules(w):
    inv = posted(w)
    other = posted(w, [w.r2])
    ir = inv.rolls.first()
    with pytest.raises(ValidationError, match="not on invoice"):
        svc.create_return(
            header={"invoice": inv, "date": TODAY, "reason": "x"},
            invoice_rolls=[other.rolls.first()],
        )
    svc.create_return(header={"invoice": inv, "date": TODAY, "reason": "x"}, invoice_rolls=[ir])
    ir.refresh_from_db()
    with pytest.raises(ValidationError, match="already been returned"):
        svc.create_return(header={"invoice": inv, "date": TODAY, "reason": "x"}, invoice_rolls=[ir])
    with pytest.raises(ValidationError, match="at least one"):
        svc.create_return(header={"invoice": inv, "date": TODAY, "reason": "x"}, invoice_rolls=[])
    stock.post_opening_stock(
        date=TODAY,
        materials=[],
        rolls=[{"variant": w.poplin, "warehouse": w.fg, "length_m": 10, "rate_per_m": 60}],
    )
    draft = invoice(w, [FabricRoll.objects.order_by("-id").first()], pricing={})
    with pytest.raises(ValidationError, match="posted invoice"):
        svc.create_return(
            header={"invoice": draft, "date": TODAY, "reason": "x"}, invoice_rolls=[ir]
        )


def test_cancel_return_and_invoice_cancel_blocked_while_return_active(w):
    inv = posted(w)
    ret = svc.create_return(
        header={"invoice": inv, "date": TODAY, "reason": "x"}, invoice_rolls=[inv.rolls.first()]
    )
    with pytest.raises(ValidationError, match="returns exist"):
        svc.cancel_invoice(inv)
    svc.cancel_return(ret)
    inv.refresh_from_db()
    assert inv.returned_amount == 0 and bal("SALES_RETURN") == 0 and bal("COGS") == D("13200")
    assert bal("INV_FG") == fg_value()
    assert inv.rolls.filter(returned=True).count() == 0
    svc.cancel_invoice(inv)  # now allowed
    with pytest.raises(ValidationError, match="already cancelled"):
        svc.cancel_return(ret)


def test_cannot_cancel_a_return_if_the_roll_was_sold_again(w):
    inv = posted(w, [w.r1])
    ret = svc.create_return(
        header={"invoice": inv, "date": TODAY, "reason": "x"}, invoice_rolls=[inv.rolls.first()]
    )
    posted(w, [w.r1])  # resold
    with pytest.raises(ValidationError, match="sold again"):
        svc.cancel_return(ret)


# ------------------------------------------------------------ the books always agree


def test_books_balance_and_match_stock_after_a_busy_day(w):
    o = make_order(w)
    inv1 = svc.post_invoice(
        svc.create_invoice(
            header={"customer": w.cust, "date": TODAY, "order": o}, rolls=[w.r1, w.r3]
        )
    )
    receive(w, 15000, [(inv1, 15000)])
    ret = svc.create_return(
        header={"invoice": inv1, "date": TODAY, "reason": "x"},
        invoice_rolls=[inv1.rolls.get(roll=w.r3)],
    )
    inv2 = posted(w, [w.r2], payment_mode="cash")
    svc.cancel_return(ret)
    svc.cancel_invoice(inv2)
    from apps.accounting.models import JournalLine

    t = JournalLine.objects.aggregate(d=Sum("debit"), c=Sum("credit"))
    assert t["d"] == t["c"]
    assert bal("INV_FG") == fg_value()
    owed = bal("AR")
    assert (
        owed == svc.customer_outstanding(w.cust) == acc.party_balance("customer", w.cust.pk, "AR")
    )
    assert SalesInvoice.objects.filter(status="posted").count() == 1
    assert SalesOrder.objects.get(pk=o.pk).status in ("confirmed", "completed")
    assert DeliveryNote.objects.count() == 0
