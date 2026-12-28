import datetime as dt
from decimal import Decimal as D
from io import BytesIO

import pytest
from openpyxl import load_workbook

from apps.accounts_users.roles import Role
from apps.core.exports import build_pdf_html
from apps.inventory import services as svc
from apps.inventory.models import FabricRoll, MovementType
from apps.masters.tests.factories import (
    ColorFactory,
    FabricQualityFactory,
    FabricVariantFactory,
    LoomFactory,
    RawMaterialFactory,
    WarehouseFactory,
)

pytestmark = pytest.mark.django_db
R = "/api/reports"
TODAY = dt.date.today()


@pytest.fixture
def world():
    class W:
        fg = WarehouseFactory(code="FG")
        ys = WarehouseFactory(code="YS")
        loom = LoomFactory(code="Loom-01")
        v1 = FabricVariantFactory(quality=FabricQualityFactory(name="Poplin"), color=ColorFactory(name="Navy"),
                                  reorder_level_m=D("500"))  # fmt: skip
        v2 = FabricVariantFactory(
            quality=FabricQualityFactory(name="Twill"), color=ColorFactory(name="Red")
        )
        yarn = RawMaterialFactory(code="Y30", name="Cotton 30s", reorder_level=D("100"))

    w = W()

    def roll(v, length, rate, age=0, grade="A"):
        return svc.receive_roll(
            variant=v, warehouse=w.fg, length_m=length, rate_per_m=rate, grade=grade, loom=w.loom,
            weight_kg=length / 4, date=TODAY - dt.timedelta(days=age), movement_type=MovementType.PRODUCTION_IN,
        )  # fmt: skip

    w.r1 = roll(w.v1, 100, 50, age=5)
    w.r2 = roll(w.v1, 120, 60, age=45)
    w.r3 = roll(w.v2, 80, 70, age=120, grade="B")
    svc.post_movement(date=TODAY - dt.timedelta(days=10), warehouse=w.ys, movement_type="OPENING",
                      raw_material=w.yarn, qty_in=60, rate=100)  # fmt: skip
    svc.post_movement(date=TODAY - dt.timedelta(days=2), warehouse=w.ys, movement_type="MATERIAL_ISSUE",
                      raw_material=w.yarn, qty_out=10)  # fmt: skip
    return w


def get(client, slug, **params):
    return client.get(f"{R}/{slug}/", params)


def test_stock_summary_by_quality_and_color(client_for, world):
    res = get(client_for(Role.STORE), "stock-summary")
    assert res.status_code == 200
    rows = {r["sku"]: r for r in res.data["rows"]}
    assert len(rows) == 2
    navy = rows[world.v1.sku]
    assert (navy["rolls"], D(navy["meters"]), D(navy["value"])) == (2, D("220.00"), D("12200.00"))
    assert D(res.data["totals"]["meters"]) == D("300.00")
    assert D(res.data["totals"]["value"]) == D("17800.00")


def test_summary_excludes_sold_rolls_and_filters(client_for, world):
    svc.issue_roll(
        world.r1, date=TODAY, movement_type="SALE_OUT", new_status=FabricRoll.Status.SOLD
    )
    c = client_for(Role.STORE)
    navy = {r["sku"]: r for r in get(c, "stock-summary").data["rows"]}[world.v1.sku]
    assert (navy["rolls"], D(navy["meters"])) == (1, D("120.00"))
    assert len(get(c, "stock-summary", quality=world.v2.quality_id).data["rows"]) == 1


def test_sales_role_does_not_see_valuation(client_for, world):
    res = get(client_for(Role.SALES), "stock-summary")
    keys = {c["key"] for c in res.data["columns"]}
    assert "meters" in keys and "value" not in keys and "avg_cost" not in keys
    assert all("value" not in r for r in res.data["rows"])
    assert "value" not in res.data["totals"]
    assert "value" in {
        c["key"] for c in get(client_for(Role.ACCOUNTANT), "stock-summary").data["columns"]
    }


def test_roll_list_age_grade_and_filters(client_for, world):
    c = client_for(Role.PRODUCTION)
    rows = get(c, "roll-list").data["rows"]
    by_no = {r["roll_no"]: r for r in rows}
    assert (
        by_no[world.r3.roll_no]["age_days"] == 120 and by_no[world.r3.roll_no]["loom"] == "Loom-01"
    )
    assert [r["grade"] for r in get(c, "roll-list", grade="B").data["rows"]] == ["B"]
    assert len(get(c, "roll-list", variant=world.v1.pk).data["rows"]) == 2
    assert get(c, "roll-list", warehouse=world.ys.pk).data["rows"] == []


def test_raw_material_stock_and_alert(client_for, world):
    row = get(client_for(Role.STORE), "raw-material-stock").data["rows"][0]
    assert (D(row["qty"]), D(row["value"]), D(row["avg_cost"])) == (D("50"), D("5000"), D("100"))
    assert row["low"] == "LOW"  # 50 <= reorder level 100


def test_stock_ledger_running_balance_and_opening(client_for, world):
    c = client_for(Role.STORE)
    res = get(c, "stock-ledger", item_type="raw_material", item_id=world.yarn.pk)
    assert [D(r["balance"]) for r in res.data["rows"]] == [D("60"), D("50")]
    from_ = (TODAY - dt.timedelta(days=5)).isoformat()
    res = get(c, "stock-ledger", item_type="raw_material", item_id=world.yarn.pk, date_from=from_)
    rows = res.data["rows"]
    assert rows[0]["type"] == "OPENING BALANCE" and D(rows[0]["balance"]) == D("60")
    assert D(rows[1]["qty_out"]) == D("10") and D(rows[1]["balance"]) == D("50")
    assert get(c, "stock-ledger").status_code == 400  # item required
    assert (
        get(c, "stock-ledger", item_type="variant", item_id=world.v1.pk, date_to="bad").status_code
        == 400
    )


def test_low_stock_lists_fabric_and_materials(client_for, world):
    rows = get(client_for(Role.STORE), "low-stock").data["rows"]
    codes = {r["code"] for r in rows}
    assert codes == {
        world.v1.sku,
        "Y30",
    }  # v1: 220 <= 500, yarn: 50 <= 100; v2 has no reorder level
    fab = next(r for r in rows if r["code"] == world.v1.sku)
    assert D(fab["shortfall"]) == D("280.00")


def test_ageing_buckets(client_for, world):
    rows = {r["sku"]: r for r in get(client_for(Role.STORE), "stock-ageing").data["rows"]}
    navy, red = rows[world.v1.sku], rows[world.v2.sku]
    assert (D(navy["b0_30"]), D(navy["b31_60"]), D(navy["b90"])) == (D("100"), D("120"), D("0"))
    assert D(red["b90"]) == D("80") and red["oldest"] == 120


def test_excel_export_has_totals_row(client_for, world):
    res = get(client_for(Role.STORE), "stock-summary", export="xlsx")
    assert res.status_code == 200 and "spreadsheetml" in res["Content-Type"]
    rows = list(load_workbook(BytesIO(res.content)).active.iter_rows(values_only=True))
    assert rows[0][0] == "SKU" and rows[-1][0] == "TOTAL" and len(rows) == 4


def test_pdf_html_is_escaped_and_complete():
    html = build_pdf_html("T <x>", "sub", ["A", "B"], [["<b>", D("1234.5")]])
    assert "&lt;b&gt;" in html and "1,234.50" in html and "T &lt;x&gt;" in html


def test_report_access_and_unknown(client_for, anon_client):
    assert anon_client.get(f"{R}/stock-summary/").status_code == 401
    assert get(client_for(Role.ADMIN), "nope").status_code == 404
    assert client_for(Role.SALES).get(f"{R}/").status_code == 200


def test_stock_by_loom_groups_and_totals(client_for, world):
    res = get(client_for(Role.PRODUCTION), "stock-by-loom")
    assert res.status_code == 200
    detail = [r for r in res.data["rows"] if r.get("_style") != "total"]
    assert {(r["loom"], r["sku"]) for r in detail} == {
        ("Loom-01", world.v1.sku),
        ("Loom-01", world.v2.sku),
    }
    assert res.data["totals"]["rolls"] == 3
    assert D(res.data["totals"]["meters"]) == D("300.00")
    subtotal = [r for r in res.data["rows"] if r.get("_style") == "total"]
    assert len(subtotal) == 1 and D(subtotal[0]["meters"]) == D("300.00")


def test_yarn_stock_by_kind_and_color_with_default_warehouse(client_for, world):
    red = ColorFactory(name="Red")
    y = RawMaterialFactory(code="Y40R", name="Cotton", count_denier="40s", color=red)
    svc.post_opening_stock(
        date=TODAY, rolls=[], materials=[{"raw_material": y, "qty": D("75"), "rate": D("0")}]
    )
    res = get(client_for(Role.STORE), "yarn-stock")
    assert res.status_code == 200
    rows = {(r["name"], r["color"]): r for r in res.data["rows"]}
    assert D(rows[("Cotton", "Red")]["qty"]) == D("75")
    assert rows[("Cotton", "Red")]["count"] == "40s"
