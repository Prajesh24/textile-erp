"""Adjustments (admin approval) and transfers: service rules and the HTTP API."""

import datetime as dt
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError

from apps.accounts_users.roles import Role
from apps.core.models import AuditLog
from apps.inventory import services as svc
from apps.inventory.models import FabricRoll, MovementType, StockBalance, StockMovement
from apps.masters.tests.factories import FabricVariantFactory, RawMaterialFactory, WarehouseFactory

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 12, 1)
INV = "/api/inventory"


@pytest.fixture
def world():
    class W:
        ys = WarehouseFactory(code="YS")
        fg = WarehouseFactory(code="FG")
        yarn = RawMaterialFactory(code="Y30")
        variant = FabricVariantFactory()

    w = W()
    svc.post_movement(
        date=TODAY,
        warehouse=w.ys,
        movement_type="OPENING",
        raw_material=w.yarn,
        qty_in=100,
        rate=10,
    )
    w.roll = svc.receive_roll(
        variant=w.variant,
        warehouse=w.fg,
        length_m=100,
        rate_per_m=50,
        date=TODAY,
        movement_type="OPENING",
    )
    return w


def qty(yarn, wh):
    return StockBalance.objects.get(raw_material=yarn, warehouse=wh).qty


# ------------------------------------------------------------ adjustments


def adj_payload(w, **over):
    p = {
        "date": "2026-12-01", "kind": "adjustment", "warehouse": w.ys.pk, "reason": "Stock count",
        "lines": [{"raw_material": w.yarn.pk, "qty_change": "-4.5"}],
    }  # fmt: skip
    return {**p, **over}


def test_pending_adjustment_does_not_touch_stock(client_for, world):
    res = client_for(Role.STORE).post(f"{INV}/adjustments/", adj_payload(world), format="json")
    assert res.status_code == 201 and res.data["status"] == "pending"
    assert res.data["number"].startswith("ADJ-2083/84-")
    assert qty(world.yarn, world.ys) == 100


def test_only_admin_can_approve_and_reject(client_for, world):
    store = client_for(Role.STORE)
    aid = store.post(f"{INV}/adjustments/", adj_payload(world), format="json").data["id"]
    assert store.post(f"{INV}/adjustments/{aid}/approve/").status_code == 403
    assert store.post(f"{INV}/adjustments/{aid}/reject/").status_code == 403
    assert client_for(Role.ACCOUNTANT).post(f"{INV}/adjustments/{aid}/approve/").status_code == 403
    admin = client_for(Role.ADMIN)
    res = admin.post(f"{INV}/adjustments/{aid}/approve/")
    assert res.status_code == 200 and res.data["status"] == "approved"
    assert qty(world.yarn, world.ys) == D("95.5")
    assert (
        StockMovement.objects.filter(
            ref_type="stock_adjustment", movement_type="ADJUSTMENT"
        ).count()
        == 1
    )
    assert AuditLog.objects.filter(
        model_label="inventory.StockAdjustment", action="update"
    ).exists()


def test_approved_adjustment_cannot_be_approved_again_or_edited(client_for, world):
    store, admin = client_for(Role.STORE), client_for(Role.ADMIN)
    aid = store.post(f"{INV}/adjustments/", adj_payload(world), format="json").data["id"]
    admin.post(f"{INV}/adjustments/{aid}/approve/")
    assert admin.post(f"{INV}/adjustments/{aid}/approve/").status_code == 400
    assert (
        store.put(
            f"{INV}/adjustments/{aid}/", adj_payload(world, reason="x"), format="json"
        ).status_code
        == 400
    )
    assert qty(world.yarn, world.ys) == D("95.5")


def test_pending_adjustment_can_be_edited_then_rejected(client_for, world):
    store, admin = client_for(Role.STORE), client_for(Role.ADMIN)
    aid = store.post(f"{INV}/adjustments/", adj_payload(world), format="json").data["id"]
    res = store.put(
        f"{INV}/adjustments/{aid}/",
        adj_payload(world, lines=[{"raw_material": world.yarn.pk, "qty_change": "-1"}]),
        format="json",
    )
    assert res.status_code == 200 and len(res.data["lines"]) == 1
    rej = admin.post(f"{INV}/adjustments/{aid}/reject/", {"reason": "Recount first"})
    assert rej.data["status"] == "rejected" and rej.data["rejection_reason"] == "Recount first"
    assert qty(world.yarn, world.ys) == 100
    assert admin.post(f"{INV}/adjustments/{aid}/approve/").status_code == 400


def test_adjustment_increase_uses_given_rate_or_average(client_for, world):
    store, admin = client_for(Role.STORE), client_for(Role.ADMIN)
    pl = adj_payload(world, lines=[{"raw_material": world.yarn.pk, "qty_change": "10"}])
    admin.post(
        f"{INV}/adjustments/{store.post(f'{INV}/adjustments/', pl, format='json').data['id']}/approve/"
    )
    b = StockBalance.objects.get(raw_material=world.yarn, warehouse=world.ys)
    assert (b.qty, b.value) == (D("110.000"), D("1100.00"))  # added at avg cost 10
    pl["lines"][0]["rate"] = "20"
    admin.post(
        f"{INV}/adjustments/{store.post(f'{INV}/adjustments/', pl, format='json').data['id']}/approve/"
    )
    b.refresh_from_db()
    assert b.value == D("1300.00")


def test_damage_adjustment_must_reduce_stock_and_writes_off_rolls(client_for, world):
    store, admin = client_for(Role.STORE), client_for(Role.ADMIN)
    bad = adj_payload(
        world, kind="damage", lines=[{"raw_material": world.yarn.pk, "qty_change": "5"}]
    )
    assert store.post(f"{INV}/adjustments/", bad, format="json").status_code == 400
    ok = adj_payload(world, kind="damage", warehouse=world.fg.pk, lines=[{"roll": world.roll.pk}])
    aid = store.post(f"{INV}/adjustments/", ok, format="json").data["id"]
    admin.post(f"{INV}/adjustments/{aid}/approve/")
    world.roll.refresh_from_db()
    assert world.roll.status == "damaged"
    assert StockMovement.objects.filter(movement_type="DAMAGE", roll=world.roll).count() == 1
    assert StockBalance.objects.get(variant=world.variant, warehouse=world.fg).qty == 0


def test_cancel_approved_adjustment_reverses_stock_and_restores_roll(client_for, world):
    store, admin = client_for(Role.STORE), client_for(Role.ADMIN)
    pl = adj_payload(world, kind="damage", warehouse=world.fg.pk, lines=[{"roll": world.roll.pk}])
    aid = store.post(f"{INV}/adjustments/", pl, format="json").data["id"]
    admin.post(f"{INV}/adjustments/{aid}/approve/")
    assert store.post(f"{INV}/adjustments/{aid}/cancel/").status_code == 403  # approved: admin only
    res = admin.post(f"{INV}/adjustments/{aid}/cancel/")
    assert res.status_code == 200 and res.data["status"] == "cancelled"
    world.roll.refresh_from_db()
    assert world.roll.status == "in_stock"
    assert StockBalance.objects.get(variant=world.variant, warehouse=world.fg).qty == D("100.00")
    # original movement still there, plus a reversal row: history is never rewritten
    assert StockMovement.objects.filter(roll=world.roll, is_reversal=True).count() == 1


def test_adjustment_rejects_roll_not_in_selected_warehouse(client_for, world):
    pl = adj_payload(world, kind="damage", warehouse=world.ys.pk, lines=[{"roll": world.roll.pk}])
    assert client_for(Role.STORE).post(f"{INV}/adjustments/", pl, format="json").status_code == 400


def test_adjustment_blocked_at_approval_if_stock_gone(client_for, world):
    store, admin = client_for(Role.STORE), client_for(Role.ADMIN)
    pl = adj_payload(world, lines=[{"raw_material": world.yarn.pk, "qty_change": "-80"}])
    a1 = store.post(f"{INV}/adjustments/", pl, format="json").data["id"]
    a2 = store.post(f"{INV}/adjustments/", pl, format="json").data["id"]
    assert admin.post(f"{INV}/adjustments/{a1}/approve/").status_code == 200
    res = admin.post(f"{INV}/adjustments/{a2}/approve/")
    assert res.status_code == 400 and "Insufficient" in res.data["detail"]
    assert qty(world.yarn, world.ys) == 20  # failed approval left no trace
    assert StockMovement.objects.filter(ref_no__startswith="ADJ").count() == 1


def test_only_inventory_roles_can_use_adjustments(client_for, world):
    for role in (Role.SALES, Role.PRODUCTION):
        assert client_for(role).get(f"{INV}/adjustments/").status_code == 403


# ------------------------------------------------------------ transfers


def trf_payload(w, **over):
    p = {
        "date": "2026-12-01", "from_warehouse": w.ys.pk, "to_warehouse": w.fg.pk,
        "lines": [{"raw_material": w.yarn.pk, "qty": "30"}],
    }  # fmt: skip
    return {**p, **over}


def test_transfer_draft_then_post_moves_stock_and_value(client_for, world):
    c = client_for(Role.STORE)
    t = c.post(f"{INV}/transfers/", trf_payload(world), format="json")
    assert t.status_code == 201 and t.data["status"] == "draft"
    assert qty(world.yarn, world.ys) == 100  # draft moves nothing
    assert c.post(f"{INV}/transfers/{t.data['id']}/post/").data["status"] == "posted"
    assert qty(world.yarn, world.ys) == 70
    dest = StockBalance.objects.get(raw_material=world.yarn, warehouse=world.fg)
    assert (dest.qty, dest.value) == (D("30.000"), D("300.00"))
    kinds = set(
        StockMovement.objects.filter(ref_no=t.data["number"]).values_list(
            "movement_type", flat=True
        )
    )
    assert kinds == {"TRANSFER_OUT", "TRANSFER_IN"}


def test_transfer_roll_changes_warehouse_and_keeps_cost(client_for, world):
    c = client_for(Role.STORE)
    dispatch = WarehouseFactory(code="DSP")
    pl = trf_payload(
        world, from_warehouse=world.fg.pk, to_warehouse=dispatch.pk, lines=[{"roll": world.roll.pk}]
    )
    tid = c.post(f"{INV}/transfers/", pl, format="json").data["id"]
    c.post(f"{INV}/transfers/{tid}/post/")
    world.roll.refresh_from_db()
    assert world.roll.warehouse_id == dispatch.pk and world.roll.status == "in_stock"
    assert StockBalance.objects.get(variant=world.variant, warehouse=dispatch).value == D("5000.00")
    assert StockBalance.objects.get(variant=world.variant, warehouse=world.fg).qty == 0


def test_transfer_validation(client_for, world):
    c = client_for(Role.STORE)
    same = trf_payload(world, to_warehouse=world.ys.pk)
    assert c.post(f"{INV}/transfers/", same, format="json").status_code == 400
    assert (
        c.post(f"{INV}/transfers/", trf_payload(world, lines=[]), format="json").status_code == 400
    )
    zero = trf_payload(world, lines=[{"raw_material": world.yarn.pk, "qty": "0"}])
    assert c.post(f"{INV}/transfers/", zero, format="json").status_code == 400


def test_transfer_post_blocked_when_insufficient_and_is_atomic(client_for, world):
    c = client_for(Role.STORE)
    pl = trf_payload(
        world,
        lines=[
            {"raw_material": world.yarn.pk, "qty": "60"},
            {"raw_material": world.yarn.pk, "qty": "60"},
        ],
    )
    tid = c.post(f"{INV}/transfers/", pl, format="json").data["id"]
    res = c.post(f"{INV}/transfers/{tid}/post/")
    assert res.status_code == 400 and "Insufficient" in res.data["detail"]
    assert qty(world.yarn, world.ys) == 100  # first line rolled back too
    assert c.get(f"{INV}/transfers/{tid}/").data["status"] == "draft"


def test_posted_transfer_is_immutable_but_can_be_cancelled_by_reversal(client_for, world):
    c = client_for(Role.STORE)
    tid = c.post(f"{INV}/transfers/", trf_payload(world), format="json").data["id"]
    c.post(f"{INV}/transfers/{tid}/post/")
    assert c.put(f"{INV}/transfers/{tid}/", trf_payload(world), format="json").status_code == 400
    assert c.delete(f"{INV}/transfers/{tid}/").status_code == 405
    assert c.post(f"{INV}/transfers/{tid}/post/").status_code == 400
    res = c.post(f"{INV}/transfers/{tid}/cancel/")
    assert res.data["status"] == "cancelled"
    assert qty(world.yarn, world.ys) == 100
    assert qty(world.yarn, world.fg) == 0
    assert StockMovement.objects.filter(is_reversal=True).count() == 2


def test_cancel_transfer_blocked_if_roll_moved_on(client_for, world):
    c = client_for(Role.STORE)
    dispatch = WarehouseFactory(code="DSP")
    pl = trf_payload(
        world, from_warehouse=world.fg.pk, to_warehouse=dispatch.pk, lines=[{"roll": world.roll.pk}]
    )
    tid = c.post(f"{INV}/transfers/", pl, format="json").data["id"]
    c.post(f"{INV}/transfers/{tid}/post/")
    svc.issue_roll(
        world.roll,
        date=TODAY,
        movement_type=MovementType.SALE_OUT,
        new_status=FabricRoll.Status.SOLD,
    )
    assert c.post(f"{INV}/transfers/{tid}/cancel/").status_code == 400


def test_draft_transfer_can_be_edited_and_cancelled(client_for, world):
    c = client_for(Role.STORE)
    tid = c.post(f"{INV}/transfers/", trf_payload(world), format="json").data["id"]
    res = c.put(
        f"{INV}/transfers/{tid}/",
        trf_payload(world, lines=[{"raw_material": world.yarn.pk, "qty": "5"}]),
        format="json",
    )
    assert res.status_code == 200 and res.data["lines"][0]["qty"] == "5.000"
    assert c.post(f"{INV}/transfers/{tid}/cancel/").data["status"] == "cancelled"
    assert StockMovement.objects.filter(ref_type="stock_transfer").count() == 0


# ------------------------------------------------------------ opening stock API & read endpoints


def test_opening_stock_api(client_for, world):
    new = RawMaterialFactory(code="DYE1")
    payload = {
        "date": "2026-12-01",
        "materials": [
            {"raw_material": new.pk, "warehouse": world.ys.pk, "qty": "25.5", "rate": "100"}
        ],
        "rolls": [
            {
                "variant": world.variant.pk,
                "warehouse": world.fg.pk,
                "length_m": "75.5",
                "rate_per_m": "40",
                "grade": "B",
            }
        ],
    }
    res = client_for(Role.STORE).post(f"{INV}/opening-stock/", payload, format="json")
    assert res.status_code == 201 and res.data["materials"] == 1 and res.data["rolls"] == 1
    assert qty(new, world.ys) == D("25.5")
    assert AuditLog.objects.filter(model_label="inventory.OpeningStock").exists()
    assert (
        client_for(Role.SALES).post(f"{INV}/opening-stock/", payload, format="json").status_code
        == 403
    )


def test_movement_and_roll_lists_filter_and_export(client_for, world):
    c = client_for(Role.STORE)
    r = c.get(f"{INV}/movements/?raw_material={world.yarn.pk}&date_from=2026-12-01")
    assert r.status_code == 200 and r.data["count"] == 1
    assert c.get(f"{INV}/rolls/?variant={world.variant.pk}&status=in_stock").data["count"] == 1
    assert c.get(f"{INV}/rolls/?export=xlsx").status_code == 200
    # movements are read-only through the API
    assert c.post(f"{INV}/movements/", {}, format="json").status_code == 405
    assert c.delete(f"{INV}/movements/1/").status_code == 405


def test_issue_roll_from_wrong_warehouse_is_rejected(world):
    with pytest.raises(ValidationError):
        svc.issue_roll(world.roll, date=TODAY, movement_type="SALE_OUT", new_status="sold",
                       expected_warehouse=world.ys)  # fmt: skip
