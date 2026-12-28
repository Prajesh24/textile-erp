import datetime as dt
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.accounting import services as acc
from apps.accounting.integration import movements_for, post_stock_journal
from apps.accounting.models import Account, JournalEntry, JournalLine, VoucherType
from apps.core.models import FiscalYear
from apps.inventory import services as stock
from apps.masters.tests.factories import (
    CustomerFactory,
    FabricVariantFactory,
    RawMaterialFactory,
    SupplierFactory,
    WarehouseFactory,
)

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 12, 1)
L = acc.line


def post(lines, date=TODAY, **kw):
    return acc.post_journal(date=date, voucher_type=VoucherType.JOURNAL, lines=lines, **kw)


def test_default_chart_of_accounts_is_seeded():
    keys = set(Account.objects.exclude(system_key="").values_list("system_key", flat=True))
    assert {"CASH", "BANK", "AR", "AP", "INV_RAW", "INV_FG", "VAT_INPUT", "VAT_OUTPUT", "SALES",
            "COGS", "WAGES", "ELECTRICITY", "MAINTENANCE", "RENT", "GRNI"} <= keys  # fmt: skip
    assert Account.objects.get(code="1310").parent.code == "1300"
    assert Account.objects.filter(is_cash_bank=True).count() == 3


def test_balanced_journal_posts_and_numbers():
    e = post([L("CASH", debit=500), L("CAPITAL", credit=500)])
    assert e.number.startswith("JV-2083/84-") and e.lines.count() == 2
    assert acc.account_balance(acc.account_by_key("CASH")) == D("500")
    assert acc.account_balance(acc.account_by_key("CAPITAL")) == D("500")


@pytest.mark.parametrize(
    "make_lines",
    [
        lambda: [L("CASH", debit=100), L("CAPITAL", credit=99.99)],  # unbalanced
        lambda: [L("CASH", debit=100)],  # single line
        lambda: [L("CASH", debit=0), L("CAPITAL", credit=0)],  # zero lines
        lambda: [L("CASH", debit=50, credit=50), L("CAPITAL", credit=0, debit=0)],  # both sides
    ],
)
def test_invalid_journals_are_rejected_and_leave_nothing(make_lines):
    with pytest.raises(ValidationError):
        post(make_lines())
    assert JournalEntry.objects.count() == 0 and JournalLine.objects.count() == 0


def test_cannot_post_to_group_or_inactive_account():
    group = Account.objects.get(code="1100")
    with pytest.raises(ValidationError, match="cannot be posted"):
        post([L(group, debit=1), L("CAPITAL", credit=1)])
    cash = acc.account_by_key("CASH")
    cash.is_active = False
    cash.save()
    with pytest.raises(ValidationError, match="cannot be posted"):
        post([L(cash, debit=1), L("CAPITAL", credit=1)])


def test_receivable_and_payable_lines_need_the_right_party():
    cust, sup = CustomerFactory(), SupplierFactory()
    with pytest.raises(ValidationError, match="need a customer"):
        post([L("AR", debit=10), L("SALES", credit=10)])
    with pytest.raises(ValidationError, match="need a customer, got supplier"):
        post([L("AR", debit=10, party=sup), L("SALES", credit=10)])
    e = post([L("AR", debit=10, party=cust), L("SALES", credit=10)])
    assert acc.party_balance("customer", cust.pk, "AR") == D("10")
    assert acc.party_balance("customer", CustomerFactory().pk, "AR") == 0  # other customer: nothing
    e2 = post([L("INV_RAW", debit=7), L("AP", credit=7, party=sup)])
    assert acc.party_balance("supplier", sup.pk, "AP") == D("7") and e.pk != e2.pk


def test_period_lock_and_closed_fiscal_year():
    acc.set_period_lock(locked_until=dt.date(2026, 11, 30), user=None)
    with pytest.raises(ValidationError, match="locked"):
        post([L("CASH", debit=1), L("CAPITAL", credit=1)], date=dt.date(2026, 11, 30))
    post(
        [L("CASH", debit=1), L("CAPITAL", credit=1)], date=dt.date(2026, 12, 1)
    )  # after the lock: fine
    acc.set_period_lock(locked_until=None, user=None)
    post([L("CASH", debit=1), L("CAPITAL", credit=1)], date=dt.date(2026, 11, 30))
    FiscalYear.objects.filter(label="2083/84").update(is_closed=True)
    with pytest.raises(ValidationError, match="closed"):
        post([L("CASH", debit=1), L("CAPITAL", credit=1)])


def test_entries_and_lines_are_immutable():
    e = post([L("CASH", debit=5), L("CAPITAL", credit=5)])
    e.narration = "tampered"
    with pytest.raises(ValidationError):
        e.save()
    with pytest.raises(ValidationError):
        e.delete()
    with pytest.raises(ValidationError):
        JournalEntry.objects.update(narration="x")
    ln = e.lines.first()
    with pytest.raises(ValidationError):
        ln.delete()
    with pytest.raises(ValidationError):
        JournalLine.objects.all().delete()
    with pytest.raises(IntegrityError), transaction.atomic():  # DB-level guard as well
        JournalLine.objects.create(entry=e, date=TODAY, account=ln.account, debit=0, credit=0)


def test_reversal_mirrors_and_cannot_repeat():
    cust = CustomerFactory()
    e = post([L("AR", debit=100, party=cust), L("SALES", credit=100)])
    r = acc.reverse_journal(e, date=TODAY, user=None)
    assert r.is_reversal and r.reverses_id == e.pk
    assert acc.party_balance("customer", cust.pk, "AR") == 0
    assert acc.account_balance(acc.account_by_key("SALES")) == 0
    with pytest.raises(ValidationError, match="already been reversed"):
        acc.reverse_journal(e)
    with pytest.raises(ValidationError, match="cannot itself"):
        acc.reverse_journal(r)
    assert JournalEntry.objects.count() == 2  # history kept


def test_trial_balance_always_balances():
    cust = CustomerFactory()
    post([L("CASH", debit=1000), L("CAPITAL", credit=1000)])
    post([L("AR", debit=565, party=cust), L("SALES", credit=500), L("VAT_OUTPUT", credit=65)])
    post([L("RENT", debit=200), L("CASH", credit=200)])
    from django.db.models import Sum

    t = JournalLine.objects.aggregate(d=Sum("debit"), c=Sum("credit"))
    assert t["d"] == t["c"] == D("1765")


# ------------------------------------------------------------ stock journals


@pytest.fixture
def stockworld():
    class W:
        ys = WarehouseFactory(code="YS")
        fg = WarehouseFactory(code="FG")
        yarn = RawMaterialFactory(code="Y30")
        v = FabricVariantFactory()

    return W()


def test_stock_journal_for_a_receipt_uses_the_offset_account(stockworld):
    w = stockworld
    stock.post_movement(date=TODAY, warehouse=w.ys, movement_type="PURCHASE_RECEIPT",
                        raw_material=w.yarn, qty_in=10, rate=50, ref_type="grn", ref_id=1, ref_no="G1")  # fmt: skip
    je = post_stock_journal(movements_for("grn", 1), date=TODAY, offset_key="GRNI", ref_type="grn",
                            ref_id=1, ref_no="G1", narration="GRN")  # fmt: skip
    assert acc.account_balance(acc.account_by_key("INV_RAW")) == D("500")
    assert acc.account_balance(acc.account_by_key("GRNI")) == D("500")
    assert je.lines.count() == 2


def test_production_stock_journal_needs_no_offset(stockworld):
    w = stockworld
    stock.post_movement(date=TODAY, warehouse=w.ys, movement_type="OPENING", raw_material=w.yarn,
                        qty_in=100, rate=10)  # fmt: skip
    stock.post_movement(date=TODAY, warehouse=w.ys, movement_type="MATERIAL_ISSUE", raw_material=w.yarn,
                        qty_out=40, ref_type="p", ref_id=9)  # fmt: skip
    stock.receive_roll(variant=w.v, warehouse=w.fg, length_m=100, value=400, date=TODAY,
                       movement_type="PRODUCTION_IN", ref_type="p", ref_id=9)  # fmt: skip
    je = post_stock_journal(movements_for("p", 9), date=TODAY, offset_key="STOCK_VARIANCE",
                            ref_type="p", ref_id=9, ref_no="P", narration="x")  # fmt: skip
    assert je.lines.count() == 2  # Dr FG / Cr RM, no variance line
    assert acc.account_balance(acc.account_by_key("INV_FG")) == D("400")
    assert acc.account_balance(acc.account_by_key("INV_RAW")) == D(
        "-400"
    )  # (opening not journaled here)


def test_zero_value_movements_post_nothing(stockworld):
    w = stockworld
    stock.post_movement(date=TODAY, warehouse=w.ys, movement_type="OPENING", raw_material=w.yarn,
                        qty_in=5, rate=0, ref_type="z", ref_id=1)  # fmt: skip
    assert post_stock_journal(movements_for("z", 1), date=TODAY, offset_key="GRNI", ref_type="z",
                              ref_id=1, ref_no="Z", narration="") is None  # fmt: skip


# ------------------------------------------------------------ expense and contra vouchers


def test_expense_voucher_with_vat_paid_from_cash():
    rent = acc.account_by_key("RENT")
    e = acc.post_expense(date=TODAY, paid_from=acc.account_by_key("CASH"),
                         items=[{"account": rent, "amount": 1000, "vat": 130}])  # fmt: skip
    assert e.voucher_type == "EXPENSE" and e.lines.count() == 3
    assert acc.account_balance(rent) == D("1000")
    assert acc.account_balance(acc.account_by_key("VAT_INPUT")) == D("130")
    assert acc.account_balance(acc.account_by_key("CASH")) == D("-1130")


def test_expense_on_credit_goes_to_the_supplier():
    sup = SupplierFactory()
    acc.post_expense(date=TODAY, paid_from=None, supplier=sup, narration="Electricity bill",
                     items=[{"account": acc.account_by_key("ELECTRICITY"), "amount": 500}])  # fmt: skip
    assert acc.party_balance("supplier", sup.pk, "AP") == D("500")


def test_expense_validation():
    cash = acc.account_by_key("CASH")
    with pytest.raises(ValidationError, match="not an expense"):
        acc.post_expense(date=TODAY, paid_from=cash, items=[{"account": cash, "amount": 5}])
    with pytest.raises(ValidationError, match="greater than zero"):
        acc.post_expense(
            date=TODAY, paid_from=cash, items=[{"account": acc.account_by_key("RENT"), "amount": 0}]
        )
    with pytest.raises(ValidationError, match="not a cash or bank"):
        acc.post_expense(date=TODAY, paid_from=acc.account_by_key("AR"),
                         items=[{"account": acc.account_by_key("RENT"), "amount": 5}])  # fmt: skip


def test_contra_moves_money_between_cash_and_bank():
    cash, bank = acc.account_by_key("CASH"), acc.account_by_key("BANK")
    post([L(cash, debit=2000), L("CAPITAL", credit=2000)])
    acc.post_contra(date=TODAY, from_account=cash, to_account=bank, amount=1500)
    assert acc.account_balance(cash) == D("500") and acc.account_balance(bank) == D("1500")
    with pytest.raises(ValidationError, match="different"):
        acc.post_contra(date=TODAY, from_account=cash, to_account=cash, amount=1)
    with pytest.raises(ValidationError, match="not a cash or bank"):
        acc.post_contra(
            date=TODAY, from_account=cash, to_account=acc.account_by_key("AR"), amount=1
        )


def test_reverse_for_ref_reverses_all_documents_entries():
    post([L("CASH", debit=10), L("CAPITAL", credit=10)], ref_type="doc", ref_id=5)
    post([L("RENT", debit=3), L("CASH", credit=3)], ref_type="doc", ref_id=5)
    assert acc.reverse_for_ref("doc", 5, user=None) == 2
    assert acc.reverse_for_ref("doc", 5, user=None) == 0  # nothing left to reverse
    assert acc.account_balance(acc.account_by_key("CASH")) == 0
