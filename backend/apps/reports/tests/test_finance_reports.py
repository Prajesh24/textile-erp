"""A small company's year in miniature; every statement is checked against hand-worked figures.

capital 500,000 cash | yarn bought 10,000 + VAT 1,300, paid by bank | production uses 4,000 of yarn
-> 100 m (60 + 40 m rolls) | sold for 8,000 + VAT 1,040 on credit, 4,000 received in cash
| the 40 m roll returned (credit 3,200 + VAT 416) | rent 2,000 + VAT 260 paid cash | 100,000 cash -> bank
"""

import datetime as dt
from decimal import Decimal as D
from io import BytesIO

import pytest
from openpyxl import load_workbook

from apps.accounting import services as acc
from apps.accounting.models import Account
from apps.accounts_users.roles import Role
from apps.inventory import services as stock
from apps.inventory.models import FabricRoll
from apps.masters.tests.factories import (
    CustomerFactory,
    FabricVariantFactory,
    LoomFactory,
    RawMaterialFactory,
    SupplierFactory,
    WarehouseFactory,
)
from apps.production import services as prod
from apps.purchases import services as buy
from apps.sales import services as sell

pytestmark = pytest.mark.django_db
R = "/api/reports"
TODAY = dt.date.today()


def ago(n):
    return TODAY - dt.timedelta(days=n)


def acct(code):
    return Account.objects.get(code=code)


@pytest.fixture
def books(make_user):
    class B:
        pass

    b = B()
    b.admin = make_user("admin", "boss")
    b.sup = SupplierFactory(name="Nepal Spinning", pan_vat_no="601111111")
    b.cust = CustomerFactory(name="Himal Garments", pan_vat_no="301111111", credit_limit=0)
    b.ys, b.fg = WarehouseFactory(code="YS"), WarehouseFactory(code="FG")
    b.yarn, b.loom, b.v = RawMaterialFactory(code="Y30"), LoomFactory(), FabricVariantFactory()

    acc.post_journal(date=ago(30), voucher_type="JOURNAL", narration="Owner capital",
                     lines=[acc.line("CASH", debit=500000), acc.line("CAPITAL", credit=500000)])  # fmt: skip
    po = buy.confirm_order(buy.create_order(header={"supplier": b.sup, "date": ago(20)},
                           lines=[{"raw_material": b.yarn, "qty": 100, "rate": 100}]))  # fmt: skip
    grn = buy.post_receipt(buy.create_receipt(header={"supplier": b.sup, "order": po, "warehouse": b.ys, "date": ago(20)},
                           lines=[{"raw_material": b.yarn, "qty": 100}]))  # fmt: skip
    pinv = buy.post_invoice(buy.create_invoice(header={"supplier": b.sup, "date": ago(20), "receipt": grn,
                            "supplier_bill_no": "B-501"}))  # fmt: skip
    buy.create_payment(header={"supplier": b.sup, "date": ago(19), "amount": pinv.total, "method": "bank"},
                       allocations=[{"invoice": pinv, "amount": pinv.total}])  # fmt: skip
    entry = prod.create_entry(
        header={"date": ago(10), "shift": "day", "loom": b.loom, "variant": b.v, "warehouse": b.fg},
        yarn_lines=[{"raw_material": b.yarn, "warehouse": b.ys, "qty_kg": 40}],
        roll_lines=[{"length_m": 60}, {"length_m": 40}],
    )
    prod.confirm_entry(entry, user=b.admin)
    r60, r40 = FabricRoll.objects.order_by("id")
    inv = sell.post_invoice(sell.create_invoice(header={"customer": b.cust, "date": ago(5)}, rolls=[r60, r40],
                            pricing={b.v.pk: {"rate": D("80")}}))  # fmt: skip
    sell.create_receipt(header={"customer": b.cust, "date": ago(4), "amount": 4000, "method": "cash"},
                        allocations=[{"invoice": inv, "amount": 4000}])  # fmt: skip
    b.ret = sell.create_return(header={"invoice": inv, "date": ago(2), "reason": "Fade"},
                               invoice_rolls=[inv.rolls.get(roll=r40)])  # fmt: skip
    acc.post_expense(date=ago(3), paid_from=acc.account_by_key("CASH"),
                     items=[{"account": acct("5500"), "amount": 2000, "vat": 260}], narration="November rent")  # fmt: skip
    acc.post_contra(date=ago(1), from_account=acc.account_by_key("CASH"), to_account=acc.account_by_key("BANK"),
                    amount=100000)  # fmt: skip
    b.inv = inv
    return b


def get(client, slug, **params):
    return client.get(f"{R}/{slug}/", params)


def by(res, key):
    return {r[key]: r for r in res.data["rows"]}


def amt(res, label):
    return D(str(next(r["amount"] for r in res.data["rows"] if r["label"].startswith(label))))


# ------------------------------------------------------------ statements


def test_trial_balance_balances_and_matches_hand_figures(client_for, books):
    res = get(client_for(Role.ACCOUNTANT), "trial-balance")
    t = res.data["totals"]
    assert (
        D(t["close_dr"]) == D(t["close_cr"])
        and D(t["dr"]) == D(t["cr"])
        and D(t["open_dr"]) == D(t["open_cr"]) == 0
    )
    rows = by(res, "code")
    assert D(rows["1110"]["close_dr"]) == D("401740")  # cash
    assert D(rows["1120"]["close_dr"]) == D("88700")  # bank
    assert D(rows["1200"]["close_dr"]) == D("1424")  # receivable
    assert D(rows["1310"]["close_dr"]) == D("6000") and D(rows["1320"]["close_dr"]) == D("1600")
    assert D(rows["1400"]["close_dr"]) == D("1560") and D(rows["2130"]["close_cr"]) == D("624")
    assert D(rows["3100"]["close_cr"]) == D("500000") and D(rows["5100"]["close_dr"]) == D("2400")
    assert D(rows["2110"]["dr"]) == D(rows["2110"]["cr"]) == D("11300")  # billed, then fully paid
    assert rows["2110"]["close_dr"] is None and rows["2110"]["close_cr"] is None


def test_trial_balance_opening_columns_for_a_later_period(client_for, books):
    res = get(client_for(Role.ACCOUNTANT), "trial-balance", date_from=ago(3).isoformat())
    rows = by(res, "code")
    # cash before 3 days ago: 500,000 + 4,000 (receipt 4 days ago); rent and contra fall inside the period
    assert D(rows["1110"]["open_dr"]) == D("504000") and D(rows["1110"]["close_dr"]) == D("401740")
    assert D(res.data["totals"]["open_dr"]) == D(res.data["totals"]["open_cr"])
    assert D(res.data["totals"]["close_dr"]) == D(res.data["totals"]["close_cr"])


def test_profit_and_loss(client_for, books):
    res = get(client_for(Role.ACCOUNTANT), "profit-loss")
    assert amt(res, "Total income") == D("4800")  # sales 8,000 less returns 3,200
    assert amt(res, "Total cost of goods sold") == D("2400")
    assert amt(res, "Gross profit") == D("2400")
    assert amt(res, "Total operating expenses") == D("2000")
    assert amt(res, "Net profit") == D("400")
    assert {r.get("_style") for r in res.data["rows"]} >= {"section", "total"}
    assert (
        amt(get(client_for(Role.ADMIN), "profit-loss", date_from=ago(1).isoformat()), "Net profit")
        == 0
    )


def test_balance_sheet_balances(client_for, books):
    res = get(client_for(Role.ACCOUNTANT), "balance-sheet")
    assert amt(res, "Total assets") == D("501024")
    assert amt(res, "Total liabilities") == D("624")
    assert amt(res, "Total equity") == D("500400")
    assert amt(res, "Total liabilities and equity") == amt(res, "Total assets")
    assert not any("OUT OF BALANCE" in r["label"] for r in res.data["rows"])
    early = get(client_for(Role.ACCOUNTANT), "balance-sheet", as_of=ago(25).isoformat())
    assert amt(early, "Total assets") == D("500000") == amt(early, "Total equity")


def test_vat_summary_and_registers(client_for, books):
    c = client_for(Role.ACCOUNTANT)
    s = get(c, "vat-summary")
    assert amt(s, "Output VAT on sales") == D("1040") and amt(s, "Less: VAT on credit") == D("-416")
    assert amt(s, "Net output") == D("624") and amt(s, "Input VAT") == D("1560")
    assert amt(s, "VAT payable") == D("-936")  # a refundable position

    sales = get(c, "vat-sales-register")
    rows = sales.data["rows"]
    assert [r["kind"] for r in rows] == ["Invoice", "Credit note"]
    assert (
        rows[0]["pan"] == "301111111"
        and D(rows[0]["vat"]) == D("1040")
        and D(rows[1]["vat"]) == D("-416")
    )
    assert len(rows[0]["bs"]) == 10 and rows[0]["bs"][4] == "-"  # BS date like 2083-08-11
    assert D(sales.data["totals"]["taxable"]) == D("4800") and D(sales.data["totals"]["vat"]) == D(
        "624"
    )

    purchases = get(c, "vat-purchase-register")
    prow = purchases.data["rows"]
    assert {r["number"] for r in prow} >= {"B-501"}  # the supplier's own bill number
    assert D(purchases.data["totals"]["vat"]) == D("1560")  # purchase 1,300 + expense voucher 260
    assert D(purchases.data["totals"]["taxable"]) == D("12000")


def test_vat_summary_ignores_reversed_documents(client_for, books):
    sell.cancel_return(books.ret)
    s = get(client_for(Role.ACCOUNTANT), "vat-summary")
    assert amt(s, "Less: VAT on credit") == 0 and amt(s, "Net output") == D("1040")


# ------------------------------------------------------------ ledgers and books


def test_general_ledger_running_balance(client_for, books):
    c = client_for(Role.ACCOUNTANT)
    res = get(c, "general-ledger", account=acct("1110").pk)
    rows = res.data["rows"]
    assert rows[0]["type"] == "Opening balance" and D(rows[0]["balance"]) == 0
    bal = [D(str(r["balance"])) for r in rows[1:-1]]
    assert bal == [D("500000"), D("504000"), D("501740"), D("401740")]
    assert rows[-1]["type"] == "Closing balance" and D(rows[-1]["balance"]) == D("401740")
    assert D(rows[-1]["debit"]) == D("504000") and D(rows[-1]["credit"]) == D("102260")
    assert get(c, "general-ledger").status_code == 400
    # a group account rolls up its children
    cur = get(c, "general-ledger", account=acct("1100").pk)
    assert D(cur.data["rows"][-1]["balance"]) == D("501024") - D(
        "0"
    )  # all current assets incl. VAT input


def test_general_ledger_with_opening_balance_in_a_later_period(client_for, books):
    res = get(
        client_for(Role.ACCOUNTANT),
        "general-ledger",
        account=acct("1110").pk,
        date_from=ago(3).isoformat(),
    )
    assert D(res.data["rows"][0]["balance"]) == D("504000")


def test_cash_and_bank_books(client_for, books):
    c = client_for(Role.ACCOUNTANT)
    cash = get(c, "cash-book")
    assert (
        D(cash.data["rows"][-1]["balance"]) == D("401740") and "Cash in Hand" in cash.data["title"]
    )
    bank = get(c, "bank-book")
    assert D(bank.data["rows"][-1]["balance"]) == D("88700") and "Bank - Main" in bank.data["title"]
    assert get(c, "bank-book", account=acct("1130").pk).data["rows"][-1]["balance"] == 0


def test_day_book_lists_every_line_of_the_day(client_for, books):
    res = get(
        client_for(Role.ACCOUNTANT),
        "day-book",
        date_from=ago(3).isoformat(),
        date_to=ago(3).isoformat(),
    )
    assert {r["account"] for r in res.data["rows"]} == {
        "5500 Rent",
        "1400 VAT Input (Receivable)",
        "1110 Cash in Hand",
    }
    assert D(res.data["totals"]["debit"]) == D(res.data["totals"]["credit"]) == D("2260")
    assert any("November rent" in r["narration"] for r in res.data["rows"])


# ------------------------------------------------------------ party reports


def test_customer_statement_ends_at_the_outstanding_balance(client_for, books):
    res = get(client_for(Role.ACCOUNTANT), "customer-statement", customer=books.cust.pk)
    rows = res.data["rows"]
    kinds = [r["type"] for r in rows]
    assert kinds == [
        "Opening balance",
        "Sales invoice",
        "Receipt",
        "Credit note",
        "Closing balance",
    ]
    assert [D(str(r["balance"])) for r in rows] == [
        D("0"),
        D("9040"),
        D("5040"),
        D("1424"),
        D("1424"),
    ]
    assert D(str(rows[-1]["balance"])) == sell.customer_outstanding(books.cust)
    assert "301111111" in res.data["subtitle"]
    assert (
        get(client_for(Role.SALES), "customer-statement", customer=books.cust.pk).status_code == 200
    )
    assert get(client_for(Role.ADMIN), "customer-statement").status_code == 400


def test_receivables_and_payables_ageing_buckets(client_for, books):
    old = CustomerFactory(name="Old Debtor", credit_limit=0)
    stock.post_opening_stock(date=ago(100), materials=[], rolls=[{"variant": books.v, "warehouse": books.fg,
                             "length_m": 10, "rate_per_m": 40}] * 2)  # fmt: skip
    a, b = FabricRoll.objects.order_by("-id")[:2]
    sell.post_invoice(
        sell.create_invoice(
            header={"customer": old, "date": ago(95)},
            rolls=[a],
            pricing={books.v.pk: {"rate": D("100")}},
        )
    )
    sell.post_invoice(
        sell.create_invoice(
            header={"customer": old, "date": ago(45)},
            rolls=[b],
            pricing={books.v.pk: {"rate": D("100")}},
        )
    )
    old.opening_balance = D("500")
    old.save()
    res = get(client_for(Role.ACCOUNTANT), "receivables-ageing")
    rows = by(res, "customer")
    assert D(rows["Himal Garments"]["b0_30"]) == D("1424") and D(
        rows["Himal Garments"]["total"]
    ) == D("1424")
    o = rows["Old Debtor"]
    assert (D(o["b31_60"]), D(o["b90"]), D(o["opening"])) == (D("1130"), D("1130"), D("500"))
    assert D(o["total"]) == D("2760")
    assert D(res.data["totals"]["total"]) == D("1424") + D("2760")

    sell.create_receipt(
        header={"customer": old, "date": TODAY, "amount": 300, "method": "cash"}
    )  # advance
    res = get(client_for(Role.ACCOUNTANT), "receivables-ageing")
    assert D(by(res, "customer")["Old Debtor"]["advances"]) == D("-300")
    assert D(by(res, "customer")["Old Debtor"]["total"]) == D("2460")

    sup = SupplierFactory(name="Slow Supplier")
    inv = buy.post_invoice(buy.create_invoice(header={"supplier": sup, "date": ago(70)},
                           lines=[{"account": acct("5300"), "rate": 1000, "qty": 1, "vat_rate": D("0")}]))  # fmt: skip
    pay = get(client_for(Role.ACCOUNTANT), "payables-ageing")
    assert D(by(pay, "supplier")["Slow Supplier"]["b61_90"]) == D("1000") and inv.total == D("1000")


def test_party_opening_balances_reach_the_books_once(client_for, books):
    books.cust.opening_balance = D("2500")
    books.cust.save()
    sup = SupplierFactory(opening_balance=D("700"))
    first = acc.post_party_opening_balances(date=ago(29))
    assert first == {"customers": 1, "suppliers": 1}
    assert acc.post_party_opening_balances(date=ago(29)) == {
        "customers": 0,
        "suppliers": 0,
    }  # idempotent
    assert acc.party_balance("customer", books.cust.pk, "AR") == D("1424") + D("2500")
    assert acc.party_balance("supplier", sup.pk, "AP") == D("700")
    res = get(client_for(Role.ACCOUNTANT), "customer-statement", customer=books.cust.pk)
    assert (
        D(str(res.data["rows"][-1]["balance"]))
        == sell.customer_outstanding(books.cust)
        == D("3924")
    )
    assert (
        D(str(res.data["rows"][0]["balance"])) == 0
        or res.data["rows"][1]["type"] == "Opening balance"
    )
    tb = get(client_for(Role.ACCOUNTANT), "trial-balance").data["totals"]
    assert D(tb["close_dr"]) == D(tb["close_cr"])


# ------------------------------------------------------------ sales reports


def test_sales_register_customer_and_product_reports(client_for, books):
    c = client_for(Role.ACCOUNTANT)
    reg = get(c, "sales-register", date_from=ago(10).isoformat())
    assert len(reg.data["rows"]) == 1 and D(reg.data["rows"][0]["meters"]) == D("100")
    assert D(reg.data["totals"]["taxable"]) == D("8000") and D(reg.data["totals"]["total"]) == D(
        "9040"
    )
    assert get(c, "sales-register", customer=books.cust.pk + 99).data["rows"] == []

    cust = get(c, "sales-by-customer", date_from=ago(10).isoformat())
    row = cust.data["rows"][0]
    assert (D(row["total"]), D(row["returns"]), D(row["net"])) == (D("9040"), D("3616"), D("5424"))

    prod_rep = get(c, "sales-by-product", date_from=ago(10).isoformat())
    p = prod_rep.data["rows"][0]
    assert (D(p["meters"]), D(p["taxable"]), D(p["avg_rate"]), D(p["cost"]), D(p["margin"])) == (
        D("100"), D("8000"), D("80"), D("4000"), D("4000"))  # fmt: skip


def test_sales_role_sees_sales_reports_but_no_margin_or_statements(client_for, books):
    sales = client_for(Role.SALES)
    rep = get(sales, "sales-by-product", date_from=ago(10).isoformat())
    keys = {c["key"] for c in rep.data["columns"]}
    assert "taxable" in keys and not ({"cost", "margin", "margin_pct"} & keys)
    for slug in (
        "trial-balance",
        "profit-loss",
        "balance-sheet",
        "vat-summary",
        "payables-ageing",
        "day-book",
    ):
        assert get(sales, slug).status_code == 403, slug


def test_report_access_by_role(client_for, books):
    assert get(client_for(Role.STORE), "sales-register").status_code == 403
    assert get(client_for(Role.PRODUCTION), "profit-loss").status_code == 403
    assert (
        get(client_for(Role.STORE), "stock-summary").status_code == 200
    )  # inventory stays open to them
    index = {r["slug"] for r in client_for(Role.SALES).get(f"{R}/").data}
    assert "sales-register" in index and "stock-summary" in index and "trial-balance" not in index
    acct_index = {r["slug"] for r in client_for(Role.ACCOUNTANT).get(f"{R}/").data}
    assert {"trial-balance", "vat-summary", "payables-ageing", "receivables-ageing"} <= acct_index
    admin = client_for(Role.ADMIN).get(f"{R}/").data
    assert len(admin) == len({r["slug"] for r in admin}) >= 27


def test_statement_exports_to_excel(client_for, books):
    res = get(client_for(Role.ACCOUNTANT), "profit-loss", export="xlsx")
    assert res.status_code == 200 and "spreadsheetml" in res["Content-Type"]
    rows = list(load_workbook(BytesIO(res.content)).active.iter_rows(values_only=True))
    assert rows[0][0] == "Particulars" and any(
        r[0] == "Net profit / (loss)" and r[1] == D("400") or r[1] == 400 for r in rows
    )
