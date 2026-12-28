"""The inventory accounts in the general ledger must always equal the stock ledger's value."""

import datetime as dt
from decimal import Decimal as D

import pytest
from django.db.models import Sum

from apps.accounting import services as acc
from apps.accounting.models import JournalEntry
from apps.inventory import services as stock
from apps.inventory.models import StockAdjustment, StockBalance
from apps.masters.tests.factories import (
    FabricVariantFactory,
    LoomFactory,
    RawMaterialFactory,
    WarehouseFactory,
)
from apps.production import services as prod

pytestmark = pytest.mark.django_db
TODAY = dt.date.today()


def stock_value(rm: bool) -> D:
    qs = StockBalance.objects.filter(raw_material__isnull=not rm)
    return qs.aggregate(t=Sum("value"))["t"] or D("0")


def assert_books_match_stock():
    assert acc.account_balance(acc.account_by_key("INV_RAW")) == stock_value(rm=True)
    assert acc.account_balance(acc.account_by_key("INV_FG")) == stock_value(rm=False)


@pytest.fixture
def w():
    class W:
        ys = WarehouseFactory(code="YS")
        fg = WarehouseFactory(code="FG")
        yarn = RawMaterialFactory(code="Y30")
        loom = LoomFactory()
        v = FabricVariantFactory()

    return W()


def test_inventory_accounts_track_stock_through_every_operation(w, make_user):
    admin = make_user("admin", "boss")
    stock.post_opening_stock(
        date=TODAY - dt.timedelta(days=3),
        materials=[{"raw_material": w.yarn, "warehouse": w.ys, "qty": D("500"), "rate": D("120")}],
        rolls=[{"variant": w.v, "warehouse": w.fg, "length_m": D("100"), "rate_per_m": D("55")}],
    )
    assert_books_match_stock()
    assert acc.account_balance(acc.account_by_key("OPENING_EQUITY")) == D("65500")  # 60000 + 5500

    entry = prod.create_entry(
        header={"date": TODAY, "shift": "day", "loom": w.loom, "variant": w.v, "warehouse": w.fg},
        yarn_lines=[{"raw_material": w.yarn, "warehouse": w.ys, "qty_kg": D("30")}],
        roll_lines=[{"length_m": D("100")}, {"length_m": D("60")}],
    )
    prod.confirm_entry(entry, user=admin)
    assert_books_match_stock()
    assert (
        acc.account_balance(acc.account_by_key("STOCK_VARIANCE")) == 0
    )  # nothing leaks to variance

    adj = stock.create_adjustment(
        header={"date": TODAY, "kind": "adjustment", "warehouse": w.ys, "reason": "count"},
        lines=[{"raw_material": w.yarn, "qty_change": D("-5")}],
        user=admin,
    )
    stock.approve_adjustment(adj, user=admin)
    assert_books_match_stock()
    assert acc.account_balance(acc.account_by_key("STOCK_LOSS")) == D("600")  # 5 kg at 120

    stock.cancel_adjustment(StockAdjustment.objects.get(pk=adj.pk), user=admin)
    assert_books_match_stock()
    assert acc.account_balance(acc.account_by_key("STOCK_LOSS")) == 0

    prod.cancel_entry(entry, user=admin)
    assert_books_match_stock()


def test_every_posted_entry_balances(w, make_user):
    stock.post_opening_stock(
        date=TODAY,
        materials=[{"raw_material": w.yarn, "warehouse": w.ys, "qty": D("10"), "rate": D("3.33")}],
        rolls=[],
    )
    from apps.accounting.models import JournalLine

    for e in JournalEntry.objects.all():
        t = JournalLine.objects.filter(entry=e).aggregate(d=Sum("debit"), c=Sum("credit"))
        assert t["d"] == t["c"] > 0


def test_cancelling_production_is_blocked_in_a_locked_period(w, make_user):
    admin = make_user("admin", "boss")
    stock.post_opening_stock(
        date=TODAY,
        materials=[{"raw_material": w.yarn, "warehouse": w.ys, "qty": D("100"), "rate": D("10")}],
        rolls=[],
    )
    entry = prod.create_entry(
        header={"date": TODAY, "shift": "day", "loom": w.loom, "variant": w.v, "warehouse": w.fg},
        yarn_lines=[{"raw_material": w.yarn, "warehouse": w.ys, "qty_kg": D("10")}],
        roll_lines=[{"length_m": D("50")}],
    )
    prod.confirm_entry(entry, user=admin)
    acc.set_period_lock(locked_until=TODAY, user=admin)  # today's books are now locked
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError, match="locked"):
        prod.cancel_entry(entry, user=admin)
    entry.refresh_from_db()
    assert entry.status == "confirmed"  # the whole cancellation rolled back, stock included
    assert stock_value(rm=False) == D("100.00")
