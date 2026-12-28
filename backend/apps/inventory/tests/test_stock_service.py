import datetime as dt
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError

from apps.core.models import AppSetting
from apps.inventory import services as svc
from apps.inventory.models import (
    FabricRoll,
    MovementType,
    StockBalance,
    StockMovement,
)
from apps.masters.tests.factories import (
    FabricVariantFactory,
    LoomFactory,
    RawMaterialFactory,
    WarehouseFactory,
)

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 12, 1)


@pytest.fixture
def wh():
    return WarehouseFactory(code="YS")


@pytest.fixture
def yarn():
    return RawMaterialFactory(code="Y30")


def receive(yarn, wh, qty, rate):
    return svc.post_movement(
        date=TODAY, warehouse=wh, movement_type=MovementType.PURCHASE_RECEIPT,
        raw_material=yarn, qty_in=qty, rate=rate,
    )  # fmt: skip


def issue(yarn, wh, qty):
    return svc.post_movement(
        date=TODAY, warehouse=wh, movement_type=MovementType.MATERIAL_ISSUE,
        raw_material=yarn, qty_out=qty,
    )  # fmt: skip


def bal(yarn, wh):
    return StockBalance.objects.get(raw_material=yarn, warehouse=wh)


# ------------------------------------------------------------ weighted average cost


def test_weighted_average_cost(yarn, wh):
    receive(yarn, wh, 100, 10)
    receive(yarn, wh, 100, 20)
    b = bal(yarn, wh)
    assert (b.qty, b.value, b.avg_cost) == (D("200.000"), D("3000.00"), D("15"))
    out = issue(yarn, wh, 50)
    assert out.value == D("750.00") and out.rate == D("15.0000")
    b.refresh_from_db()
    assert (b.qty, b.value) == (D("150.000"), D("2250.00"))


def test_issue_after_new_receipt_uses_new_average(yarn, wh):
    receive(yarn, wh, 100, 10)
    issue(yarn, wh, 40)  # 60 left @10 = 600
    receive(yarn, wh, 40, 25)  # 100 units, value 1600 -> avg 16
    out = issue(yarn, wh, 10)
    assert out.rate == D("16.0000") and out.value == D("160.00")


def test_issuing_everything_leaves_no_value_residue(yarn, wh):
    receive(yarn, wh, D("3"), D("10.01"))  # value 30.03
    receive(yarn, wh, D("3"), D("10.02"))  # value 30.06
    issue(yarn, wh, D("2.5"))
    issue(yarn, wh, D("3.5"))
    b = bal(yarn, wh)
    assert b.qty == 0 and b.value == 0


def test_kg_quantities_use_three_decimals(yarn, wh):
    m = receive(yarn, wh, D("10.12345"), 1)
    assert m.qty_in == D("10.123")


def test_balance_cache_always_matches_ledger(yarn, wh):
    other = WarehouseFactory(code="FG")
    receive(yarn, wh, 100, 10)
    receive(yarn, other, 50, 12)
    issue(yarn, wh, 33)
    before = {
        (b.raw_material_id, b.warehouse_id): (b.qty, b.value) for b in StockBalance.objects.all()
    }
    svc.rebuild_balances()
    after = {
        (b.raw_material_id, b.warehouse_id): (b.qty, b.value) for b in StockBalance.objects.all()
    }
    assert before == after


# ------------------------------------------------------------ negative stock


def test_negative_stock_blocked_by_default(yarn, wh):
    receive(yarn, wh, 10, 5)
    with pytest.raises(ValidationError, match="Insufficient stock"):
        issue(yarn, wh, 10.001)
    assert StockMovement.objects.count() == 1  # nothing partially written
    assert bal(yarn, wh).qty == D("10.000")


def test_negative_stock_allowed_when_setting_enabled(yarn, wh):
    s = AppSetting.load()
    s.allow_negative_stock = True
    s.save()
    receive(yarn, wh, 10, 5)
    issue(yarn, wh, 15)
    assert bal(yarn, wh).qty == D("-5.000")


def test_stock_is_tracked_per_warehouse(yarn, wh):
    other = WarehouseFactory(code="FG")
    receive(yarn, wh, 10, 5)
    with pytest.raises(ValidationError):
        issue(yarn, other, 1)


# ------------------------------------------------------------ validation


def test_movement_needs_one_item_and_one_direction(yarn, wh):
    v = FabricVariantFactory()
    with pytest.raises(ValidationError):
        svc.post_movement(date=TODAY, warehouse=wh, movement_type="OPENING", qty_in=1, rate=1)
    with pytest.raises(ValidationError):
        svc.post_movement(
            date=TODAY,
            warehouse=wh,
            movement_type="OPENING",
            raw_material=yarn,
            variant=v,
            qty_in=1,
            rate=1,
        )
    with pytest.raises(ValidationError):
        svc.post_movement(date=TODAY, warehouse=wh, movement_type="OPENING", raw_material=yarn)
    with pytest.raises(ValidationError):
        svc.post_movement(
            date=TODAY,
            warehouse=wh,
            movement_type="OPENING",
            raw_material=yarn,
            qty_in=1,
            qty_out=1,
            rate=1,
        )


def test_receipt_requires_rate(yarn, wh):
    with pytest.raises(ValidationError, match="rate"):
        svc.post_movement(
            date=TODAY, warehouse=wh, movement_type="OPENING", raw_material=yarn, qty_in=1
        )


# ------------------------------------------------------------ immutability


def test_movements_cannot_be_edited_or_deleted(yarn, wh):
    m = receive(yarn, wh, 10, 5)
    m.qty_in = 999
    with pytest.raises(ValidationError):
        m.save()
    with pytest.raises(ValidationError):
        m.delete()
    with pytest.raises(ValidationError):
        StockMovement.objects.update(qty_in=1)
    with pytest.raises(ValidationError):
        StockMovement.objects.all().delete()
    assert StockMovement.objects.get(pk=m.pk).qty_in == D("10.000")


def test_reversal_is_a_new_row_and_cannot_repeat(yarn, wh):
    m = receive(yarn, wh, 10, 5)
    rev = svc.reverse_movement(m, date=TODAY)
    assert rev.is_reversal and rev.reverses_id == m.pk and rev.qty_out == D("10.000")
    assert bal(yarn, wh).qty == 0
    with pytest.raises(ValidationError, match="already reversed"):
        svc.reverse_movement(m, date=TODAY)


def test_reversing_a_receipt_fails_if_stock_was_consumed(yarn, wh):
    m = receive(yarn, wh, 10, 5)
    issue(yarn, wh, 8)
    with pytest.raises(ValidationError, match="Insufficient"):
        svc.reverse_movement(m, date=TODAY)


# ------------------------------------------------------------ rolls


def make_roll(v, wh, length="100", rate="50", **kw):
    return svc.receive_roll(
        variant=v, warehouse=wh, length_m=length, rate_per_m=rate, date=TODAY,
        movement_type=MovementType.OPENING, weight_kg="25", **kw,
    )  # fmt: skip


def test_roll_receipt_creates_roll_and_movement(wh):
    v = FabricVariantFactory()
    roll = make_roll(v, wh, loom=LoomFactory())
    assert roll.roll_no.startswith("ROLL-2083/84-") and roll.status == "in_stock"
    mv = roll.movements.get()
    assert (mv.qty_in, mv.value, mv.variant_id) == (D("100.00"), D("5000.00"), v.pk)


def test_fabric_issue_uses_average_cost_per_meter(wh):
    v = FabricVariantFactory()
    a, b = make_roll(v, wh, "100", "50"), make_roll(v, wh, "100", "70")  # avg 60/m
    mv = svc.issue_roll(a, date=TODAY, movement_type=MovementType.SALE_OUT, new_status="sold")
    assert mv.value == D("6000.00") and mv.rate == D("60.0000")
    a.refresh_from_db()
    assert a.status == "sold"
    assert StockBalance.objects.get(variant=v, warehouse=wh).value == D("6000.00")
    assert b.status == "in_stock"


def test_roll_cannot_be_issued_twice(wh):
    roll = make_roll(FabricVariantFactory(), wh)
    svc.issue_roll(roll, date=TODAY, movement_type=MovementType.SALE_OUT, new_status="sold")
    with pytest.raises(ValidationError, match="not in stock"):
        svc.issue_roll(roll, date=TODAY, movement_type=MovementType.SALE_OUT, new_status="sold")


def test_roll_length_must_be_positive(wh):
    with pytest.raises(ValidationError):
        make_roll(FabricVariantFactory(), wh, length="0")


# ------------------------------------------------------------ opening stock


def test_opening_stock_loads_materials_and_rolls(yarn, wh):
    v = FabricVariantFactory()
    res = svc.post_opening_stock(
        date=TODAY,
        materials=[{"raw_material": yarn, "warehouse": wh, "qty": D("500"), "rate": D("12.5")}],
        rolls=[
            {
                "variant": v,
                "warehouse": wh,
                "length_m": D("80"),
                "weight_kg": D("20"),
                "rate_per_m": D("40"),
            },
            {
                "variant": v,
                "warehouse": wh,
                "length_m": D("60"),
                "rate_per_m": D("40"),
                "grade": "B",
            },
        ],
    )
    assert res["ref_no"].startswith("OPN-2083/84-") and (res["materials"], res["rolls"]) == (1, 2)
    assert bal(yarn, wh).value == D("6250.00")
    assert FabricRoll.objects.filter(variant=v).count() == 2
    assert StockMovement.objects.filter(movement_type="OPENING", ref_no=res["ref_no"]).count() == 3


def test_opening_stock_is_all_or_nothing(yarn, wh):
    bad = {"raw_material": yarn, "warehouse": wh, "qty": D("0"), "rate": D("1")}
    ok = {"raw_material": yarn, "warehouse": wh, "qty": D("5"), "rate": D("1")}
    with pytest.raises(ValidationError):
        svc.post_opening_stock(date=TODAY, materials=[ok, bad], rolls=[])
    assert StockMovement.objects.count() == 0 and StockBalance.objects.count() == 0


def test_fabric_rolls_without_warehouse_use_default(db):
    from apps.masters.models import Warehouse
    from apps.masters.tests.factories import FabricVariantFactory, LoomFactory

    v, lm = FabricVariantFactory(), LoomFactory()
    res = svc.post_opening_stock(
        date=dt.date.today(), materials=[],
        rolls=[{"variant": v, "loom": lm, "length_m": D("50"), "rate_per_m": D("0")}],
    )  # fmt: skip
    assert res["rolls"] == 1
    roll = FabricRoll.objects.get()
    assert roll.warehouse == Warehouse.objects.get(code="MAIN") and roll.loom == lm


def test_opening_roll_line_accepts_quality_and_color(db):
    from apps.inventory.serializers import OpeningRollLine
    from apps.masters.models import FabricVariant
    from apps.masters.tests.factories import ColorFactory, FabricQualityFactory

    q, c = FabricQualityFactory(), ColorFactory()
    ser = OpeningRollLine(data={"quality": q.pk, "color": c.pk, "length_m": "40"})
    assert ser.is_valid(), ser.errors
    assert ser.validated_data["variant"] == FabricVariant.objects.get(quality=q, color=c)
    assert not OpeningRollLine(data={"length_m": "40"}).is_valid()


def test_roll_list_filters_by_color_quality_and_reed_pick(client_for, db):
    from apps.masters.tests.factories import (
        ColorFactory,
        FabricQualityFactory,
        FabricVariantFactory,
        LoomFactory,
        WarehouseFactory,
    )  # fmt: skip

    q1, q2 = FabricQualityFactory(reed_pick="60x60"), FabricQualityFactory(reed_pick="80x76")
    c1, c2 = ColorFactory(), ColorFactory()
    wh, lm = WarehouseFactory(), LoomFactory()
    for q, c in ((q1, c1), (q2, c1), (q2, c2)):
        svc.receive_roll(
            variant=FabricVariantFactory(quality=q, color=c), warehouse=wh, length_m=10,
            date=dt.date.today(), movement_type="OPENING", loom=lm, rate_per_m=1,
        )  # fmt: skip
    cli = client_for("store")

    def n(**p):
        return cli.get("/api/inventory/rolls/", p).data["count"]

    assert n() == 3
    assert n(reed_pick="80x76") == 2
    assert n(color=c1.pk) == 2
    assert n(quality=q2.pk, color=c2.pk) == 1
    assert n(reed_pick="60x60", color=c2.pk) == 0


def test_fabric_add_and_subtract_rolls_through_api(client_for, db):
    from django.db.models import Sum

    from apps.accounting.models import JournalLine
    from apps.inventory.models import StockBalance
    from apps.masters.tests.factories import FabricVariantFactory, LoomFactory

    v, lm = FabricVariantFactory(), LoomFactory()
    cli = client_for("store")
    base = f"/api/inventory/fabric-stock/{v.pk}"
    res = cli.post(f"{base}/add/", {"rolls": ["62", "58", "50"], "loom": lm.pk}, format="json")
    assert res.status_code == 201 and res.data["rolls"] == 3

    def card():
        return next(c for c in cli.get("/api/inventory/fabric-stock/").data if c["id"] == v.pk)

    assert (card()["rolls"], D(card()["meters"])) == (3, D("170"))
    r62, r58, _ = list(FabricRoll.objects.filter(variant=v).order_by("id"))

    # take the whole 62 m roll and 8 m off the 58 m roll (50 m remainder roll is kept)
    body = {"rolls": [{"roll": r62.pk, "meters": "62"}, {"roll": r58.pk, "meters": "8"}]}
    assert cli.post(f"{base}/subtract/", body, format="json").status_code == 201
    assert (card()["rolls"], D(card()["meters"])) == (2, D("100"))
    over = {"rolls": [{"roll": FabricRoll.objects.filter(variant=v, status="in_stock").first().pk,
                       "meters": "999"}]}  # fmt: skip
    assert cli.post(f"{base}/subtract/", over, format="json").status_code == 400
    assert D(card()["meters"]) == D("100")

    before = sorted((b.qty, b.value) for b in StockBalance.objects.all())
    svc.rebuild_balances()
    assert before == sorted((b.qty, b.value) for b in StockBalance.objects.all())
    t = JournalLine.objects.aggregate(d=Sum("debit"), c=Sum("credit"))
    assert t["d"] == t["c"]


def test_yarn_cards_add_and_subtract_bags(client_for, db):
    from django.db.models import Sum

    from apps.accounting.models import JournalLine
    from apps.masters.tests.factories import ColorFactory, RawMaterialFactory

    y = RawMaterialFactory(name="Cotton", color=ColorFactory(), company="Acme")
    cli = client_for("store")
    base = f"/api/inventory/yarn-stock/{y.pk}"

    def card():
        return next(c for c in cli.get("/api/inventory/yarn-stock/").data if c["id"] == y.pk)

    assert D(card()["qty"]) == 0 and card()["company"] == "Acme"
    assert cli.post(f"{base}/add/", {"qty": "20", "rate": "5000"}).status_code == 201
    assert cli.post(f"{base}/add/", {"qty": "10"}).status_code == 201  # at average cost
    assert D(card()["qty"]) == D("30")
    assert cli.post(f"{base}/subtract/", {"qty": "12", "note": "damaged"}).status_code == 201
    assert D(card()["qty"]) == D("18")
    assert cli.post(f"{base}/subtract/", {"qty": "19"}).status_code == 400
    assert D(card()["qty"]) == D("18")
    t = JournalLine.objects.aggregate(d=Sum("debit"), c=Sum("credit"))
    assert t["d"] == t["c"]


def test_delete_fabric_and_yarn_cards_only_when_empty(client_for, db):
    from apps.masters.tests.factories import (
        ColorFactory,
        FabricVariantFactory,
        LoomFactory,
        RawMaterialFactory,
    )  # fmt: skip

    cli = client_for("store")
    v, lm = FabricVariantFactory(), LoomFactory()
    cli.post(
        f"/api/inventory/fabric-stock/{v.pk}/add/", {"rolls": ["40"], "loom": lm.pk}, format="json"
    )
    assert cli.delete(f"/api/inventory/fabric-stock/{v.pk}/").status_code == 400
    roll = FabricRoll.objects.get(variant=v)
    body = {"rolls": [{"roll": roll.pk, "meters": "40"}]}
    cli.post(f"/api/inventory/fabric-stock/{v.pk}/subtract/", body, format="json")
    assert cli.delete(f"/api/inventory/fabric-stock/{v.pk}/").status_code == 204
    assert v.pk not in [c["id"] for c in cli.get("/api/inventory/fabric-stock/").data]
    # the same fabric can be created again
    res = cli.post("/api/inventory/fabric-stock/", {"quality": v.quality_id, "color": v.color_id})
    assert res.status_code == 201 and res.data["id"] == v.pk
    assert (
        cli.post(
            "/api/inventory/fabric-stock/", {"quality": v.quality_id, "color": v.color_id}
        ).status_code
        == 400
    )

    y = RawMaterialFactory(color=ColorFactory())
    cli.post(f"/api/inventory/yarn-stock/{y.pk}/add/", {"qty": "3"})
    assert cli.delete(f"/api/inventory/yarn-stock/{y.pk}/").status_code == 400
    cli.post(f"/api/inventory/yarn-stock/{y.pk}/subtract/", {"qty": "3"})
    assert cli.delete(f"/api/inventory/yarn-stock/{y.pk}/").status_code == 204
    assert y.pk not in [c["id"] for c in cli.get("/api/inventory/yarn-stock/").data]


def test_adding_rolls_uses_up_the_fabrics_yarn_and_costs_the_rolls(wh):
    from apps.accounting import services as acc

    yarn = RawMaterialFactory()
    variant = FabricVariantFactory()
    q = variant.quality
    q.warp_yarn, q.warp_bags_per_100m = yarn, D("2")  # 2 bags of yarn per 100 m of fabric
    q.save()
    svc.add_yarn_quantity(material=yarn, qty=10, date=TODAY, rate=D("1000"))
    rolls = svc.add_fabric_rolls(variant=variant, lengths=[100, 50], date=TODAY)
    left = StockBalance.objects.get(raw_material=yarn)
    assert (left.qty, left.value) == (D("7.000"), D("7000.00"))  # 150 m used 3 bags
    fabric = StockBalance.objects.get(variant=variant)
    assert (fabric.qty, fabric.value) == (D("150.00"), D("3000.00"))  # costs what the yarn cost
    assert len(rolls) == 2
    raw, fg = (
        acc.account_balance(acc.account_by_key("INV_RAW")),
        acc.account_balance(acc.account_by_key("INV_FG")),
    )
    assert (raw, fg) == (D("7000.00"), D("3000.00"))
    # not enough yarn: refused, nothing changes; or choose not to use yarn
    with pytest.raises(ValidationError, match="Not enough"):
        svc.add_fabric_rolls(variant=variant, lengths=[500], date=TODAY)
    svc.add_fabric_rolls(variant=variant, lengths=[500], date=TODAY, use_yarn=False)
    assert StockBalance.objects.get(raw_material=yarn).qty == D("7.000")
