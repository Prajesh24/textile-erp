import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounts_users.roles import Role
from apps.inventory import services as stock
from apps.masters.tests.factories import (
    FabricQualityFactory,
    FabricVariantFactory,
    LoomFactory,
    RawMaterialFactory,
    WarehouseFactory,
)
from apps.production import services as svc
from apps.production.models import LoomMaintenanceLog

pytestmark = pytest.mark.django_db
R = "/api/reports"
D1, D2, D3 = dt.date(2026, 11, 10), dt.date(2026, 11, 11), dt.date(2026, 12, 1)
RANGE = {"date_from": "2026-11-01", "date_to": "2026-12-31"}


@pytest.fixture
def world():
    class W:
        ys = WarehouseFactory(code="YS")
        fg = WarehouseFactory(code="FG")
        yarn = RawMaterialFactory(code="Y30")
        l1 = LoomFactory(code="Loom-01")
        l2 = LoomFactory(code="Loom-02")
        l3 = LoomFactory(code="Loom-03")  # never works
        poplin = FabricVariantFactory(quality=FabricQualityFactory(name="Poplin"))
        twill = FabricVariantFactory(quality=FabricQualityFactory(name="Twill"))

    w = W()
    stock.post_movement(
        date=dt.date(2026, 10, 1), warehouse=w.ys, movement_type="OPENING",
        raw_material=w.yarn, qty_in=5000, rate=100,
    )  # fmt: skip

    def entry(date, loom, variant, shift, eff, down, yarn_kg, rolls, confirm=True):
        e = svc.create_entry(
            header={"date": date, "shift": shift, "loom": loom, "variant": variant,
                    "warehouse": w.fg, "efficiency_pct": eff, "downtime_minutes": down},
            yarn_lines=[{"raw_material": w.yarn, "warehouse": w.ys, "qty_kg": yarn_kg}],
            roll_lines=rolls,
        )  # fmt: skip
        return svc.confirm_entry(e, user=None) if confirm else e

    A, B, Rj = "A", "B", "REJECT"
    entry(
        D1,
        w.l1,
        w.poplin,
        "day",
        D("80"),
        30,
        20,
        [{"length_m": 90, "grade": A}, {"length_m": 10, "grade": B}],
    )
    entry(D2, w.l1, w.poplin, "day", D("90"), 10, 10, [{"length_m": 100, "grade": A}])
    entry(
        D1,
        w.l2,
        w.twill,
        "night",
        D("70"),
        60,
        40,
        [{"length_m": 80, "grade": A}, {"length_m": 20, "grade": Rj}],
    )
    entry(D3, w.l2, w.twill, "day", None, 0, 5, [{"length_m": 50, "grade": A}])  # December
    entry(
        D2, w.l2, w.twill, "day", D("99"), 0, 99, [{"length_m": 999, "grade": A}], confirm=False
    )  # draft
    c = entry(D3, w.l1, w.poplin, "day", D("50"), 0, 7, [{"length_m": 70, "grade": A}])
    svc.cancel_entry(c, user=None)  # cancelled: ignored
    LoomMaintenanceLog.objects.create(
        loom=w.l1, date=D1, issue="Belt", downtime_minutes=120, cost=D("2500")
    )
    LoomMaintenanceLog.objects.create(
        loom=w.l1, date=D2, issue="Reed", downtime_minutes=60, cost=D("500")
    )
    return w


def get(client, slug, **params):
    return client.get(f"{R}/{slug}/", {**RANGE, **params})


def rows_by(res, key):
    return {r[key]: r for r in res.data["rows"]}


def test_daily_production_lists_only_confirmed_entries(client_for, world):
    c = client_for(Role.PRODUCTION)
    res = get(c, "production-daily")
    assert res.status_code == 200
    assert len(res.data["rows"]) == 4  # draft and cancelled excluded
    assert D(res.data["totals"]["meters"]) == D("350")
    assert [r["date"] for r in res.data["rows"]] == sorted(r["date"] for r in res.data["rows"])
    only_l2 = get(c, "production-daily", loom=world.l2.pk)
    assert len(only_l2.data["rows"]) == 2
    night = get(c, "production-daily", shift="night")
    assert [r["loom"] for r in night.data["rows"]] == ["Loom-02"]


def test_daily_range_filter(client_for, world):
    res = client_for(Role.PRODUCTION).get(
        f"{R}/production-daily/", {"date_from": "2026-12-01", "date_to": "2026-12-31"}
    )
    assert [D(r["meters"]) for r in res.data["rows"]] == [D("50")]


def test_monthly_production_per_loom(client_for, world):
    res = get(client_for(Role.PRODUCTION), "production-monthly")
    rows = {(r["month"], r["loom"]): r for r in res.data["rows"]}
    nov_l1 = rows[("2026-11", "Loom-01")]
    assert (nov_l1["shifts"], D(nov_l1["meters"]), D(nov_l1["per_shift"])) == (
        2,
        D("200"),
        D("100"),
    )
    assert D(nov_l1["efficiency"]) == D("85")  # avg of 80 and 90
    assert D(rows[("2026-12", "Loom-02")]["meters"]) == D("50")
    assert rows[("2026-12", "Loom-02")]["efficiency"] is None  # no efficiency recorded
    assert D(res.data["totals"]["meters"]) == D("350")


def test_loom_efficiency_and_downtime_include_maintenance(client_for, world):
    res = get(client_for(Role.ADMIN), "loom-efficiency")
    rows = rows_by(res, "loom")
    assert set(rows) == {"Loom-01", "Loom-02", "Loom-03"}
    l1 = rows["Loom-01"]
    assert (l1["shifts"], D(l1["meters"]), D(l1["efficiency"])) == (2, D("200"), D("85"))
    assert (l1["downtime_min"], l1["maint_events"], l1["maint_min"]) == (40, 2, 180)
    assert D(l1["downtime_hours"]) == D("3.67")  # (40 + 180) / 60
    assert D(l1["maint_cost"]) == D("3000")
    l3 = rows["Loom-03"]
    assert (l3["shifts"], D(l3["meters"]), l3["efficiency"]) == (0, D("0"), None)
    assert res.data["totals"]["maint_events"] == 2


def test_maintenance_cost_hidden_from_production_role(client_for, world):
    res = get(client_for(Role.PRODUCTION), "loom-efficiency")
    keys = {c["key"] for c in res.data["columns"]}
    assert "maint_events" in keys and "maint_cost" not in keys


def test_yarn_consumption_vs_output(client_for, world):
    res = get(client_for(Role.ACCOUNTANT), "yarn-consumption")
    rows = rows_by(res, "quality")
    p, t = rows["Poplin"], rows["Twill"]
    assert (D(p["meters"]), D(p["yarn_kg"])) == (D("200"), D("30"))
    assert (
        D(p["kg_per_m"]) == D("0.15")
        and D(p["yarn_cost"]) == D("3000")
        and D(p["cost_per_m"]) == D("15")
    )
    assert (D(t["meters"]), D(t["yarn_kg"])) == (D("150"), D("45"))
    assert D(res.data["totals"]["yarn_kg"]) == D("75")
    assert D(res.data["totals"]["kg_per_m"]) == D("0.2143")  # 75 / 350


def test_yarn_cost_hidden_but_kg_visible_for_production(client_for, world):
    res = get(client_for(Role.PRODUCTION), "yarn-consumption")
    keys = {c["key"] for c in res.data["columns"]}
    assert {"yarn_kg", "kg_per_m"} <= keys and not ({"yarn_cost", "cost_per_m"} & keys)


def test_quality_grade_summary(client_for, world):
    res = get(client_for(Role.PRODUCTION), "quality-grades")
    rows = rows_by(res, "quality")
    p, t = rows["Poplin"], rows["Twill"]
    assert (D(p["a_m"]), D(p["b_m"]), D(p["r_m"])) == (D("190"), D("10"), D("0"))
    assert (D(p["a_pct"]), D(p["b_pct"])) == (D("95"), D("5"))
    assert (D(t["a_m"]), D(t["r_m"]), D(t["r_pct"])) == (D("130"), D("20"), D("13.33"))
    tot = res.data["totals"]
    assert D(tot["total"]) == D("350") and D(tot["a_pct"]) == D("91.43") and tot["rolls"] == 6


def test_cancelled_production_is_excluded_from_grades(client_for, world):
    res = get(client_for(Role.PRODUCTION), "quality-grades", quality=world.poplin.quality_id)
    assert D(res.data["totals"]["total"]) == D("200")  # the cancelled 70 m is not counted


def test_exports_and_access(client_for, anon_client, world):
    c = client_for(Role.PRODUCTION)
    res = get(c, "production-daily", export="xlsx")
    assert res.status_code == 200 and "spreadsheetml" in res["Content-Type"]
    assert anon_client.get(f"{R}/loom-efficiency/").status_code == 401
    assert get(c, "production-daily", date_from="nope").status_code == 400
