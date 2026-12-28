import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounts_users.roles import Role
from apps.core import bsdate
from apps.reports.dashboard import SECTION_ROLES, bs_month_bounds, build_dashboard

from .test_finance_reports import books  # noqa: F401  (the shared mini-company fixture)

pytestmark = pytest.mark.django_db
D_URL = "/api/dashboard/"


def sections(client):
    return client.get(D_URL).data["sections"]


def test_bs_month_bounds_follow_the_nepali_calendar():
    start, end, label = bs_month_bounds(dt.date(2026, 12, 1))  # 2083-08-15 (Mangsir)
    assert label == "Mangsir 2083" and bsdate.format_bs(start) == "2083-08-01"
    assert bsdate.ad_to_bs(end + dt.timedelta(days=1)).month == 9 and (end - start).days in (
        28,
        29,
        30,
        31,
    )
    s2, e2, l2 = bs_month_bounds(dt.date(2027, 4, 5))  # around the BS new year
    assert bsdate.ad_to_bs(s2).day == 1 and l2.endswith(str(bsdate.ad_to_bs(s2).year))


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        (Role.ADMIN, {"production", "stock", "low_stock", "sales", "receivables", "payables", "cash_bank", "profit"}),
        (Role.ACCOUNTANT, {"stock", "low_stock", "sales", "receivables", "payables", "cash_bank", "profit"}),
        (Role.SALES, {"stock", "low_stock", "sales", "receivables"}),
        (Role.STORE, {"stock", "low_stock"}),
        (Role.PRODUCTION, {"production", "stock", "low_stock"}),
    ],
)  # fmt: skip
def test_each_role_only_gets_its_sections(client_for, books, role, expected):  # noqa: F811
    assert (
        set(sections(client_for(role)))
        == expected
        == {k for k, v in SECTION_ROLES.items() if role in v}
    )


def test_sales_staff_never_receive_profit_bank_or_stock_value(client_for, books):  # noqa: F811
    res = client_for(Role.SALES).get(D_URL).data
    assert (
        "profit" not in res["sections"]
        and "cash_bank" not in res["sections"]
        and "payables" not in res["sections"]
    )
    assert "value" not in res["sections"]["stock"]
    text = str(res)
    assert "Bank - Main" not in text and "gross_profit" not in text


def test_accountant_sees_the_money_widgets_with_correct_figures(client_for, books):  # noqa: F811
    s = sections(client_for(Role.ACCOUNTANT))
    assert D(str(s["cash_bank"]["total"])) == D("490440")
    names = {a["name"]: D(str(a["balance"])) for a in s["cash_bank"]["accounts"]}
    assert names["Cash in Hand"] == D("401740") and names["Bank - Main Account"] == D("88700")
    assert (
        D(str(s["receivables"]["outstanding"])) == D("1424")
        and D(str(s["receivables"]["overdue_total"])) == 0
    )
    assert D(str(s["payables"]["outstanding"])) == 0
    assert D(str(s["sales"]["fiscal_year"])) == D("4800")  # 8,000 sold less 3,200 returned
    assert len(s["sales"]["monthly"]) == 12 and s["sales"]["monthly"][0]["label"] == "Shrawan"
    assert sum(D(str(m["sales"])) for m in s["sales"]["monthly"]) == D("4800")
    p = s["profit"]
    assert D(str(p["gross_profit"])) == D(str(p["sales"])) - D(str(p["cogs"]))
    stock = s["stock"]
    assert (
        stock["rolls"] == 1
        and D(str(stock["meters"])) == D("40")
        and D(str(stock["value"])) == D("1600")
    )
    assert stock["top_variants"][0]["meters"] == D("40") or D(
        str(stock["top_variants"][0]["meters"])
    ) == D("40")


def test_overdue_receivables_and_payables_due(client_for, books):  # noqa: F811
    from apps.accounting.models import Account
    from apps.masters.tests.factories import SupplierFactory
    from apps.purchases import services as buy

    sup = SupplierFactory(name="Late Supplier", credit_days=0)
    buy.post_invoice(buy.create_invoice(
        header={"supplier": sup, "date": dt.date.today() - dt.timedelta(days=9)},
        lines=[{"account": Account.objects.get(code="5300"), "rate": 700, "qty": 1, "vat_rate": D("0")}]))  # fmt: skip
    books.inv.due_date = dt.date.today() - dt.timedelta(days=3)
    books.inv.save(update_fields=["due_date"])
    s = sections(client_for(Role.ADMIN))
    assert s["receivables"]["overdue_count"] == 1
    assert s["receivables"]["overdue_customers"][0]["customer"] == "Himal Garments"
    assert s["receivables"]["overdue_customers"][0]["oldest_days"] == 3
    assert D(str(s["payables"]["due_total"])) == D("700")
    assert s["payables"]["due_invoices"][0]["overdue"] is True


def test_production_widget_counts_todays_confirmed_output(client_for, books):  # noqa: F811
    from apps.production import services as prod

    for loom, shift in ((books.loom, "day"),):
        e = prod.create_entry(
            header={
                "date": dt.date.today(),
                "shift": shift,
                "loom": loom,
                "variant": books.v,
                "warehouse": books.fg,
            },
            yarn_lines=[{"raw_material": books.yarn, "warehouse": books.ys, "qty_kg": 10}],
            roll_lines=[{"length_m": 55}],
        )
        prod.confirm_entry(e, user=books.admin)
    p = sections(client_for(Role.PRODUCTION))["production"]
    assert D(str(p["meters_today"])) == D("55") and p["shifts_today"] == 1
    assert any(
        lm["code"] == books.loom.code and D(str(lm["meters"])) == D("55") for lm in p["looms"]
    )


def test_low_stock_widget(client_for, books):  # noqa: F811
    books.v.reorder_level_m = D("500")
    books.v.save()
    low = sections(client_for(Role.STORE))["low_stock"]
    assert low["count"] == 1 and low["items"][0]["code"] == books.v.sku


def test_dashboard_requires_login_and_works_for_every_role(client_for, anon_client):
    assert anon_client.get(D_URL).status_code == 401
    for role in Role.values:
        assert client_for(role).get(D_URL).status_code == 200


def test_build_dashboard_for_an_empty_company(make_user):
    d = build_dashboard(make_user("admin", "root"))
    assert D(str(d["sections"]["cash_bank"]["total"])) == 0 and d["sections"]["stock"]["rolls"] == 0
    assert d["sections"]["sales"]["monthly"][0]["sales"] == 0
