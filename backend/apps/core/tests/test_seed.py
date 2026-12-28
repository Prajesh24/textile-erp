import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts_users.models import User
from apps.accounts_users.roles import Role
from apps.core.models import FiscalYear

pytestmark = pytest.mark.django_db


def test_seed_demo_creates_one_user_per_role_and_is_idempotent(settings):
    settings.DEBUG = True
    call_command("seed_demo")
    call_command("seed_demo")
    assert User.objects.count() == len(Role.values)
    assert set(User.objects.values_list("role", flat=True)) == set(Role.values)
    assert FiscalYear.objects.filter(is_current=True).count() == 1


def test_seed_demo_refuses_when_debug_off(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("seed_demo")


def test_seed_demo_builds_a_consistent_company_and_is_rerunnable(settings):
    from django.db.models import Sum

    from apps.accounting import services as acc
    from apps.accounting.models import JournalLine
    from apps.inventory.models import FabricRoll, StockBalance, StockMovement
    from apps.inventory.services import rebuild_balances
    from apps.masters.models import Customer, FabricVariant, Loom, Supplier, Warehouse
    from apps.masters.tests.factories import RawMaterialFactory
    from apps.production.models import ProductionEntry
    from apps.purchases.models import PurchaseInvoice
    from apps.sales import services as sell
    from apps.sales.models import CustomerReceipt, SalesInvoice, SalesReturn

    RawMaterialFactory(code="DYE-EXTRA")  # a non-seed raw material must not break the seed
    settings.DEBUG = True
    call_command("seed_demo")

    # masters
    assert (Loom.objects.count(), Warehouse.objects.count(), FabricVariant.objects.count()) == (
        14,
        3,
        40,
    )
    assert (Customer.objects.count(), Supplier.objects.count()) == (5, 3)
    # production
    entries = ProductionEntry.objects.filter(status="confirmed")
    assert entries.count() > 300
    one = entries.first()
    assert one.rolls.aggregate(t=Sum("length_m"))["t"] == one.meters_produced
    # purchases and sales
    assert PurchaseInvoice.objects.filter(status="posted").count() >= 5
    assert SalesInvoice.objects.filter(status="posted").count() > 50
    assert SalesInvoice.objects.filter(payment_mode="cash", status="posted").exists()
    assert SalesInvoice.objects.filter(delivery__isnull=False).exists()
    assert CustomerReceipt.objects.filter(is_auto=False).exists() and SalesReturn.objects.exists()

    # stock: never negative, and the cache equals the ledger
    assert not StockBalance.objects.filter(qty__lt=0).exists()
    before = sorted((b.qty, b.value) for b in StockBalance.objects.all())
    rebuild_balances()
    assert before == sorted((b.qty, b.value) for b in StockBalance.objects.all())
    assert StockMovement.objects.filter(movement_type="PRODUCTION_IN").count() > 600
    assert FabricRoll.objects.filter(status="sold").exists()

    # books: balanced, and every control account agrees with its sub-ledger
    t = JournalLine.objects.aggregate(d=Sum("debit"), c=Sum("credit"))
    assert t["d"] == t["c"] > 0
    raw = StockBalance.objects.filter(raw_material__isnull=False).aggregate(t=Sum("value"))["t"]
    fab = StockBalance.objects.filter(variant__isnull=False).aggregate(t=Sum("value"))["t"]
    assert acc.account_balance(acc.account_by_key("INV_RAW")) == raw
    assert acc.account_balance(acc.account_by_key("INV_FG")) == fab
    assert acc.account_balance(acc.account_by_key("GRNI")) == 0
    assert acc.account_balance(acc.account_by_key("STOCK_VARIANCE")) == 0
    owed = sum(sell.customer_outstanding(c) for c in Customer.objects.all())
    assert acc.account_balance(acc.account_by_key("AR")) == owed

    # re-running adds nothing
    counts = (entries.count(), SalesInvoice.objects.count(), StockMovement.objects.count())
    call_command("seed_demo")
    assert (
        ProductionEntry.objects.filter(status="confirmed").count(),
        SalesInvoice.objects.count(),
        StockMovement.objects.count(),
    ) == counts
