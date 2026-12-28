import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounting import services as acc
from apps.accounting.models import Account, JournalEntry
from apps.accounts_users.roles import Role
from apps.core.models import AuditLog
from apps.masters.tests.factories import CustomerFactory, SupplierFactory

pytestmark = pytest.mark.django_db
A = "/api/accounting"
TODAY = dt.date.today().isoformat()


def acct(code):
    return Account.objects.get(code=code).pk


def test_only_accounting_roles_can_use_the_module(client_for):
    for role in (Role.SALES, Role.STORE, Role.PRODUCTION):
        assert client_for(role).get(f"{A}/accounts/").status_code == 403
    assert client_for(Role.ACCOUNTANT).get(f"{A}/accounts/").status_code == 200
    assert client_for(Role.ADMIN).get(f"{A}/journals/").status_code == 200


def test_chart_of_accounts_tree_and_rules(client_for):
    c = client_for(Role.ACCOUNTANT)
    res = c.get(f"{A}/accounts/?page_size=1000")
    assert res.status_code == 200 and res.data["count"] >= 40  # the whole tree fits one page
    new = c.post(
        f"{A}/accounts/",
        {"code": "5660", "name": "Fuel", "type": "expense", "parent": acct("5000")},
    )
    assert new.status_code == 201
    bad_parent = c.post(
        f"{A}/accounts/", {"code": "5651", "name": "X", "type": "expense", "parent": acct("5100")}
    )
    assert bad_parent.status_code == 400  # parent must be a group
    wrong_type = c.post(
        f"{A}/accounts/", {"code": "5652", "name": "X", "type": "asset", "parent": acct("5000")}
    )
    assert wrong_type.status_code == 400
    assert c.delete(f"{A}/accounts/{acct('1110')}/").status_code == 400  # system account
    assert c.delete(f"{A}/accounts/{new.data['id']}/").status_code == 204
    assert Account.objects.get(code="5660").is_active is False


def test_account_with_postings_cannot_change_type(client_for):
    acc.post_journal(date=dt.date.today(), voucher_type="JOURNAL",
                     lines=[acc.line("RENT", debit=5), acc.line("CASH", credit=5)])  # fmt: skip
    c = client_for(Role.ACCOUNTANT)
    assert c.patch(f"{A}/accounts/{acct('5500')}/", {"type": "asset"}).status_code == 400
    assert c.patch(f"{A}/accounts/{acct('5500')}/", {"name": "Premises rent"}).status_code == 200


def test_manual_journal_create_view_and_reverse(client_for):
    c = client_for(Role.ACCOUNTANT)
    body = {"date": TODAY, "narration": "Owner capital",
            "lines": [{"account": acct("1110"), "debit": "5000"}, {"account": acct("3100"), "credit": "5000"}]}  # fmt: skip
    res = c.post(f"{A}/journals/", body, format="json")
    assert res.status_code == 201, res.data
    jid = res.data["id"]
    assert (
        res.data["voucher_type"] == "JOURNAL"
        and D(res.data["total"]) == D("5000")
        and len(res.data["lines"]) == 2
    )
    assert AuditLog.objects.filter(model_label="accounting.JournalEntry", action="create").exists()
    rev = c.post(f"{A}/journals/{jid}/reverse/", {"narration": "Entered twice"})
    assert rev.status_code == 200 and rev.data["is_reversal"] is True
    assert c.post(f"{A}/journals/{jid}/reverse/").status_code == 400  # already reversed
    assert c.get(f"{A}/journals/{jid}/").data["reversed"] is True
    assert c.delete(f"{A}/journals/{jid}/").status_code == 405
    assert c.put(f"{A}/journals/{jid}/", body, format="json").status_code == 405


def test_unbalanced_manual_journal_returns_400(client_for):
    body = {
        "date": TODAY,
        "lines": [
            {"account": acct("1110"), "debit": "100"},
            {"account": acct("3100"), "credit": "90"},
        ],
    }
    res = client_for(Role.ACCOUNTANT).post(f"{A}/journals/", body, format="json")
    assert res.status_code == 400 and "not balanced" in res.data["detail"]
    assert JournalEntry.objects.count() == 0


def test_manual_journal_party_lines(client_for):
    cust = CustomerFactory()
    c = client_for(Role.ACCOUNTANT)
    body = {"date": TODAY, "lines": [{"account": acct("1200"), "debit": "100", "party_id": cust.pk},
                                     {"account": acct("4300"), "credit": "100"}]}  # fmt: skip
    assert c.post(f"{A}/journals/", body, format="json").status_code == 201
    assert acc.party_balance("customer", cust.pk, "AR") == D("100")
    body["lines"][0].pop("party_id")
    assert c.post(f"{A}/journals/", body, format="json").status_code == 400  # party required


def test_expense_and_contra_endpoints(client_for):
    c = client_for(Role.ACCOUNTANT)
    sup = SupplierFactory()
    ex = c.post(f"{A}/vouchers/expense/", {"date": TODAY, "paid_from": acct("1110"),
                "items": [{"account": acct("5300"), "amount": "800", "vat": "104"}]}, format="json")  # fmt: skip
    assert (
        ex.status_code == 201
        and ex.data["voucher_type"] == "EXPENSE"
        and D(ex.data["total"]) == D("904")
    )
    credit = c.post(f"{A}/vouchers/expense/", {"date": TODAY, "supplier": sup.pk,
                    "items": [{"account": acct("5500"), "amount": "300"}]}, format="json")  # fmt: skip
    assert credit.status_code == 201 and acc.party_balance("supplier", sup.pk, "AP") == D("300")
    assert (
        c.post(
            f"{A}/vouchers/expense/",
            {"date": TODAY, "items": [{"account": acct("5500"), "amount": "1"}]},
            format="json",
        ).status_code
        == 400
    )  # no payer
    assert (
        c.post(
            f"{A}/vouchers/expense/",
            {
                "date": TODAY,
                "paid_from": acct("1110"),
                "items": [{"account": acct("1200"), "amount": "1"}],
            },
            format="json",
        ).status_code
        == 400
    )  # not expense
    cn = c.post(
        f"{A}/vouchers/contra/",
        {"date": TODAY, "from_account": acct("1110"), "to_account": acct("1120"), "amount": "100"},
    )
    assert cn.status_code == 201 and cn.data["voucher_type"] == "CONTRA"
    assert (
        c.post(
            f"{A}/vouchers/contra/",
            {
                "date": TODAY,
                "from_account": acct("1110"),
                "to_account": acct("1200"),
                "amount": "1",
            },
        ).status_code
        == 400
    )


def test_period_lock_is_admin_only_and_blocks_posting(client_for):
    acc_c, admin = client_for(Role.ACCOUNTANT), client_for(Role.ADMIN)
    assert acc_c.get(f"{A}/period-lock/").data["locked_until"] is None
    assert acc_c.put(f"{A}/period-lock/", {"locked_until": TODAY}).status_code == 403
    assert admin.put(f"{A}/period-lock/", {"locked_until": TODAY}).status_code == 200
    body = {
        "date": TODAY,
        "lines": [
            {"account": acct("1110"), "debit": "1"},
            {"account": acct("3100"), "credit": "1"},
        ],
    }
    res = acc_c.post(f"{A}/journals/", body, format="json")
    assert res.status_code == 400 and "locked" in res.data["detail"]
    assert AuditLog.objects.filter(model_label="accounting.PeriodLock").exists()
    admin.put(f"{A}/period-lock/", {"locked_until": None}, format="json")
    assert acc_c.post(f"{A}/journals/", body, format="json").status_code == 201


def test_close_fiscal_year_rules(client_for):
    from apps.core.models import FiscalYear

    admin = client_for(Role.ADMIN)
    cur = acc.core.get_current_fiscal_year()
    assert admin.post(f"{A}/fiscal-years/{cur.pk}/close/").status_code == 400  # not ended yet
    past = FiscalYear.objects.create(
        label="2080/81", start_date=dt.date(2023, 7, 17), end_date=dt.date(2024, 7, 15)
    )
    assert admin.post(f"{A}/fiscal-years/{past.pk}/close/").data["is_closed"] is True
    assert (
        client_for(Role.ACCOUNTANT).post(f"{A}/fiscal-years/{past.pk}/reopen/").status_code == 403
    )


def test_journal_list_filters_and_export(client_for):
    acc.post_journal(date=dt.date(2026, 11, 5), voucher_type="JOURNAL", narration="old",
                     lines=[acc.line("RENT", debit=5), acc.line("CASH", credit=5)])  # fmt: skip
    acc.post_journal(date=dt.date.today(), voucher_type="EXPENSE", narration="new",
                     lines=[acc.line("RENT", debit=7), acc.line("CASH", credit=7)])  # fmt: skip
    c = client_for(Role.ACCOUNTANT)
    assert c.get(f"{A}/journals/?date_from={dt.date.today()}").data["count"] == 1
    assert c.get(f"{A}/journals/?voucher_type=JOURNAL").data["count"] == 1
    assert c.get(f"{A}/journals/?account={acct('5500')}").data["count"] == 2
    assert c.get(f"{A}/journals/?search=old").data["count"] == 1
    assert "spreadsheetml" in c.get(f"{A}/journals/?export=xlsx")["Content-Type"]
