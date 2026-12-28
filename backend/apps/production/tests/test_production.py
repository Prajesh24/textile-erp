import datetime as dt
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError

from apps.accounts_users.roles import Role
from apps.core.models import AuditLog
from apps.inventory import services as stock
from apps.inventory.models import FabricRoll, StockBalance, StockMovement
from apps.masters.models import Employee
from apps.masters.tests.factories import (
    FabricVariantFactory,
    LoomFactory,
    RawMaterialFactory,
    WarehouseFactory,
)
from apps.production import services as svc

pytestmark = pytest.mark.django_db
TODAY = dt.date.today()
P = "/api/production"


@pytest.fixture
def w():
    class W:
        ys = WarehouseFactory(code="YS")
        fg = WarehouseFactory(code="FG")
        yarn = RawMaterialFactory(code="Y30")
        yarn2 = RawMaterialFactory(code="Y40")
        loom = LoomFactory(code="Loom-01")
        loom2 = LoomFactory(code="Loom-02")
        variant = FabricVariantFactory()
        op = Employee.objects.create(name="Ram")

    x = W()
    for yarn, rate in ((x.yarn, 100), (x.yarn2, 130)):
        stock.post_movement(
            date=TODAY - dt.timedelta(days=5), warehouse=x.ys, movement_type="OPENING",
            raw_material=yarn, qty_in=1000, rate=rate,
        )  # fmt: skip
    return x


def payload(w, **over):
    p = {
        "date": TODAY.isoformat(), "shift": "day", "loom": w.loom.pk, "operator": w.op.pk,
        "variant": w.variant.pk, "warehouse": w.fg.pk, "efficiency_pct": "82.5",
        "downtime_minutes": 20, "downtime_reason": "Warp break",
        "yarn_lines": [{"raw_material": w.yarn.pk, "warehouse": w.ys.pk, "qty_kg": "30"}],
        "roll_lines": [
            {"length_m": "100", "weight_kg": "12", "grade": "A"},
            {"length_m": "50", "weight_kg": "6", "grade": "B"},
        ],
    }  # fmt: skip
    return {**p, **over}


def header(w, **over):
    h = {"date": TODAY, "shift": "day", "loom": w.loom, "variant": w.variant, "warehouse": w.fg}
    return {**h, **over}


def yarn(w, qty="30", material=None):
    return {"raw_material": material or w.yarn, "warehouse": w.ys, "qty_kg": qty}


ROLLS = [{"length_m": "100", "grade": "A"}, {"length_m": "50", "grade": "B"}]


def make(w, **over):
    return svc.create_entry(
        header=header(w, **over), yarn_lines=[yarn(w)], roll_lines=[dict(r) for r in ROLLS]
    )


# ------------------------------------------------------------ draft


def test_draft_changes_no_stock_and_derives_meters(w):
    e = make(w)
    assert e.number.startswith("PRD-2083/84-") and e.status == "draft"
    assert e.meters_produced == D("150.00")
    assert StockMovement.objects.filter(ref_type="production_entry").count() == 0
    assert FabricRoll.objects.count() == 0


@pytest.mark.parametrize(
    ("over", "msg"),
    [
        ({"date": TODAY + dt.timedelta(days=1)}, "future"),
        ({"efficiency_pct": D("101")}, "between 0 and 100"),
    ],
)
def test_header_validation(w, over, msg):
    with pytest.raises(ValidationError, match=msg):
        make(w, **over)


def test_line_validation(w):
    ok_h = header(w)
    with pytest.raises(ValidationError, match="at least one roll"):
        svc.create_entry(header=ok_h, yarn_lines=[yarn(w)], roll_lines=[])
    with pytest.raises(ValidationError, match="yarn consumed"):
        svc.create_entry(header=ok_h, yarn_lines=[], roll_lines=[dict(r) for r in ROLLS])
    with pytest.raises(ValidationError, match="Grade"):
        svc.create_entry(
            header=ok_h, yarn_lines=[yarn(w)], roll_lines=[{"length_m": 10, "grade": "Z"}]
        )
    with pytest.raises(ValidationError, match="Roll length"):
        svc.create_entry(header=ok_h, yarn_lines=[yarn(w)], roll_lines=[{"length_m": 0}])
    with pytest.raises(ValidationError, match="Yarn quantity"):
        svc.create_entry(
            header=ok_h, yarn_lines=[yarn(w, "0")], roll_lines=[dict(r) for r in ROLLS]
        )


def test_inactive_loom_rejected(w):
    w.loom.is_active = False
    w.loom.save()
    with pytest.raises(ValidationError, match="inactive"):
        make(w)


def test_one_entry_per_loom_date_shift_until_cancelled(w):
    first = make(w)
    with pytest.raises(ValidationError, match="already has"):
        make(w)
    make(w, shift="night")  # other shift is fine
    make(w, loom=w.loom2)  # other loom is fine
    svc.cancel_entry(first, user=None)
    make(w)  # slot is free again


def test_draft_can_be_edited_and_meters_follow(w):
    e = make(w)
    e = svc.update_entry(
        e,
        header=header(w),
        yarn_lines=[yarn(w, "10")],
        roll_lines=[{"length_m": "40", "grade": "A"}],
    )
    assert (
        e.meters_produced == D("40.00") and e.yarn_lines.count() == 1 and e.roll_lines.count() == 1
    )


# ------------------------------------------------------------ confirm


def test_confirm_issues_yarn_and_creates_costed_rolls(w):
    e = svc.confirm_entry(make(w), user=None)
    assert e.status == "confirmed" and e.yarn_cost == D("3000.00") and e.cost_per_m == D("20.0000")
    out = StockMovement.objects.get(ref_type="production_entry", movement_type="MATERIAL_ISSUE")
    assert (out.qty_out, out.value, out.raw_material_id) == (D("30.000"), D("3000.00"), w.yarn.pk)
    rolls = list(e.rolls.order_by("id"))
    assert [r.length_m for r in rolls] == [D("100.00"), D("50.00")]
    assert all(
        r.loom_id == w.loom.pk and r.warehouse_id == w.fg.pk and r.status == "in_stock"
        for r in rolls
    )
    assert [r.grade for r in rolls] == ["A", "B"]
    ins = StockMovement.objects.filter(movement_type="PRODUCTION_IN", ref_id=e.pk)
    assert sorted(m.value for m in ins) == [D("1000.00"), D("2000.00")]
    assert StockBalance.objects.get(raw_material=w.yarn, warehouse=w.ys).qty == D("970.000")
    fab = StockBalance.objects.get(variant=w.variant, warehouse=w.fg)
    assert (fab.qty, fab.value) == (D("150.00"), D("3000.00"))


def test_value_is_conserved_when_cost_does_not_divide_evenly(w):
    e = svc.create_entry(
        header=header(w), yarn_lines=[yarn(w, "10.001")],
        roll_lines=[{"length_m": "33.33"}, {"length_m": "33.33"}, {"length_m": "33.34"}],
    )  # fmt: skip
    e = svc.confirm_entry(e, user=None)
    total_in = sum(m.value for m in StockMovement.objects.filter(movement_type="PRODUCTION_IN"))
    assert total_in == e.yarn_cost == D("1000.10")


def test_multiple_yarns_are_summed_into_the_cost(w):
    e = svc.create_entry(
        header=header(w),
        yarn_lines=[yarn(w, "10"), yarn(w, "5", w.yarn2)],
        roll_lines=[{"length_m": "50"}],
    )
    e = svc.confirm_entry(e, user=None)
    assert e.yarn_cost == D("1650.00") and e.cost_per_m == D("33.0000")


def test_confirm_with_insufficient_yarn_changes_nothing(w):
    e = svc.create_entry(
        header=header(w), yarn_lines=[yarn(w, "50"), yarn(w, "5000", w.yarn2)],
        roll_lines=[{"length_m": "50"}],
    )  # fmt: skip
    with pytest.raises(ValidationError, match="Insufficient stock"):
        svc.confirm_entry(e, user=None)
    e.refresh_from_db()
    assert e.status == "draft" and FabricRoll.objects.count() == 0
    assert StockBalance.objects.get(raw_material=w.yarn, warehouse=w.ys).qty == D("1000.000")
    assert StockMovement.objects.filter(ref_type="production_entry").count() == 0


def test_confirmed_entry_is_immutable_and_cannot_be_confirmed_twice(w):
    e = svc.confirm_entry(make(w), user=None)
    with pytest.raises(ValidationError, match="Only draft"):
        svc.confirm_entry(e, user=None)
    with pytest.raises(ValidationError, match="Only draft"):
        svc.update_entry(
            e, header=header(w), yarn_lines=[yarn(w)], roll_lines=[dict(r) for r in ROLLS]
        )


# ------------------------------------------------------------ cancel


def test_cancel_confirmed_reverses_stock_and_voids_rolls(w):
    e = svc.confirm_entry(make(w), user=None)
    svc.cancel_entry(e, user=None)
    e.refresh_from_db()
    assert e.status == "cancelled"
    assert StockBalance.objects.get(raw_material=w.yarn, warehouse=w.ys).qty == D("1000.000")
    assert StockBalance.objects.get(raw_material=w.yarn, warehouse=w.ys).value == D("100000.00")
    fab = StockBalance.objects.get(variant=w.variant, warehouse=w.fg)
    assert (fab.qty, fab.value) == (0, 0)
    assert set(e.rolls.values_list("status", flat=True)) == {"void"}
    assert StockMovement.objects.filter(ref_id=e.pk, is_reversal=True).count() == 3  # history kept
    with pytest.raises(ValidationError, match="already cancelled"):
        svc.cancel_entry(e, user=None)


def test_cancel_blocked_when_a_roll_was_sold_or_moved(w):
    e = svc.confirm_entry(make(w), user=None)
    roll = e.rolls.first()
    stock.issue_roll(roll, date=TODAY, movement_type="SALE_OUT", new_status="sold")
    with pytest.raises(ValidationError, match="sold, moved or written off"):
        svc.cancel_entry(e, user=None)
    e.refresh_from_db()
    assert e.status == "confirmed" and StockMovement.objects.filter(is_reversal=True).count() == 0


def test_cancel_draft_touches_no_stock(w):
    e = svc.cancel_entry(make(w), user=None)
    assert (
        e.status == "cancelled"
        and StockMovement.objects.filter(ref_type="production_entry").count() == 0
    )


# ------------------------------------------------------------ API


def test_api_flow_create_confirm_cancel_and_audit(client_for, w):
    c = client_for(Role.PRODUCTION)
    res = c.post(f"{P}/entries/", payload(w), format="json")
    assert res.status_code == 201, res.data
    eid = res.data["id"]
    assert res.data["meters_produced"] == "150.00" and res.data["loom_code"] == "Loom-01"
    ok = c.post(f"{P}/entries/{eid}/confirm/")
    assert (
        ok.status_code == 200
        and ok.data["status"] == "confirmed"
        and len(ok.data["roll_numbers"]) == 2
    )
    assert c.put(f"{P}/entries/{eid}/", payload(w), format="json").status_code == 400
    assert c.delete(f"{P}/entries/{eid}/").status_code == 405
    assert c.post(f"{P}/entries/{eid}/cancel/").data["status"] == "cancelled"
    actions = set(AuditLog.objects.filter(object_id=str(eid)).values_list("action", flat=True))
    assert {"create", "update", "cancel"} <= actions


def test_api_duplicate_slot_and_insufficient_yarn_return_400(client_for, w):
    c = client_for(Role.PRODUCTION)
    assert c.post(f"{P}/entries/", payload(w), format="json").status_code == 201
    dup = c.post(f"{P}/entries/", payload(w), format="json")
    assert dup.status_code == 400 and "already has" in dup.data["detail"]
    # a cancelled entry frees its slot, also through the API
    first = c.get(f"{P}/entries/").data["results"][0]["id"]
    assert c.post(f"{P}/entries/{first}/cancel/").status_code == 200
    assert c.post(f"{P}/entries/", payload(w), format="json").status_code == 201
    big = payload(
        w,
        shift="night",
        yarn_lines=[{"raw_material": w.yarn.pk, "warehouse": w.ys.pk, "qty_kg": "99999"}],
    )
    eid = c.post(f"{P}/entries/", big, format="json").data["id"]
    res = c.post(f"{P}/entries/{eid}/confirm/")
    assert res.status_code == 400 and "Insufficient" in res.data["detail"]


@pytest.mark.parametrize(("role", "code"), [(Role.PRODUCTION, 200), (Role.ADMIN, 200), (Role.SALES, 403),
                                           (Role.STORE, 403), (Role.ACCOUNTANT, 403)])  # fmt: skip
def test_only_production_and_admin_use_the_module(client_for, role, code):
    assert client_for(role).get(f"{P}/entries/").status_code == code


def test_list_filters_search_and_export(client_for, w):
    c = client_for(Role.PRODUCTION)
    c.post(f"{P}/entries/", payload(w), format="json")
    c.post(f"{P}/entries/", payload(w, loom=w.loom2.pk), format="json")
    assert c.get(f"{P}/entries/?loom={w.loom2.pk}").data["count"] == 1
    assert c.get(f"{P}/entries/?search=Loom-01").data["count"] == 1
    assert c.get(f"{P}/entries/?status=confirmed").data["count"] == 0
    res = c.get(f"{P}/entries/?export=xlsx")
    assert res.status_code == 200 and "spreadsheetml" in res["Content-Type"]


def test_loom_board_counts_only_confirmed_output_today(client_for, w):
    e1 = make(w)
    svc.confirm_entry(e1, user=None)
    make(w, loom=w.loom2)  # draft: not counted
    old = make(w, date=TODAY - dt.timedelta(days=1))
    svc.confirm_entry(old, user=None)  # yesterday: not counted
    res = client_for(Role.PRODUCTION).get(f"{P}/loom-board/")
    by = {x["code"]: x for x in res.data["looms"]}
    assert D(str(by["Loom-01"]["meters_today"])) == D("150") and by["Loom-01"]["shifts_today"] == 1
    assert by["Loom-02"]["meters_today"] == 0
    assert D(str(res.data["total_meters_today"])) == D("150")


# ------------------------------------------------------------ maintenance


def test_maintenance_log_crud_roles_and_soft_delete(client_for, w):
    body = {"loom": w.loom.pk, "date": TODAY.isoformat(), "issue": "Belt broken",
            "action": "Replaced", "downtime_minutes": 90, "cost": "1500"}  # fmt: skip
    assert client_for(Role.STORE).post(f"{P}/maintenance/", body).status_code == 403
    c = client_for(Role.PRODUCTION)
    res = c.post(f"{P}/maintenance/", body)
    assert res.status_code == 201 and res.data["loom_code"] == "Loom-01"
    lid = res.data["id"]
    assert c.patch(f"{P}/maintenance/{lid}/", {"cost": "1800"}).status_code == 200
    assert c.delete(f"{P}/maintenance/{lid}/").status_code == 204
    assert c.get(f"{P}/maintenance/?is_active=true").data["count"] == 0
    assert c.get(f"{P}/maintenance/?is_active=false").data["count"] == 1


def test_cost_is_hidden_from_production_role_but_not_admin(client_for, w):
    prod, admin = client_for(Role.PRODUCTION), client_for(Role.ADMIN)
    eid = prod.post(f"{P}/entries/", payload(w), format="json").data["id"]
    res = prod.post(f"{P}/entries/{eid}/confirm/")
    assert res.status_code == 200 and "yarn_cost" not in res.data and "cost_per_m" not in res.data
    assert "yarn_cost" not in prod.get(f"{P}/entries/{eid}/").data
    full = admin.get(f"{P}/entries/{eid}/").data
    assert full["yarn_cost"] == "3000.00" and full["cost_per_m"] == "20.0000"
    from io import BytesIO

    from openpyxl import load_workbook

    def headers(client):
        ws = load_workbook(BytesIO(client.get(f"{P}/entries/?export=xlsx").content)).active
        return [c.value for c in ws[1]]

    assert "Yarn cost" not in headers(prod) and "Yarn cost" in headers(admin)
