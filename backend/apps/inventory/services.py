"""Stock business logic. All stock changes go through `post_movement`.

Valuation is weighted-average cost per item per warehouse:
  * receipts add qty and value;
  * issues are valued at the current average cost (value / qty) and reduce both.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.core import services as core
from apps.core.models import AppSetting
from apps.core.money import ZERO, D, q2, q3, q4
from apps.masters.models import FabricVariant, RawMaterial, Unit, Warehouse

from .models import (
    FabricRoll,
    MovementType,
    StockAdjustment,
    StockAdjustmentLine,
    StockBalance,
    StockMovement,
    StockTransfer,
    StockTransferLine,
)

# ------------------------------------------------------------------ helpers


def _post_books(movements, *, date, offset_key, ref_type, ref_id, ref_no, narration, user):
    """Mirror stock movements into the general ledger (inventory accounts stay equal to stock)."""
    from apps.accounting.integration import post_stock_journal

    return post_stock_journal(
        movements, date=date, offset_key=offset_key, ref_type=ref_type, ref_id=ref_id,
        ref_no=ref_no, narration=narration, user=user,
    )  # fmt: skip


def default_warehouse() -> Warehouse:
    """The first active warehouse; a "Main store" is created if none exists yet."""
    wh = Warehouse.objects.filter(is_active=True).order_by("id").first()
    return wh or Warehouse.objects.get_or_create(code="MAIN", defaults={"name": "Main store"})[0]


def _fabric_unit() -> Unit:
    unit, _ = Unit.objects.get_or_create(code="meter", defaults={"name": "Meter"})
    return unit


def _balance_for_update(raw_material, variant, warehouse) -> StockBalance:
    key = {"raw_material": raw_material, "variant": variant, "warehouse": warehouse}
    bal, _ = StockBalance.objects.get_or_create(**key)
    return StockBalance.objects.select_for_update().get(pk=bal.pk)


def _item_label(raw_material, variant) -> str:
    return str(raw_material or variant)


# ------------------------------------------------------------------ the ledger


@transaction.atomic
def post_movement(
    *,
    date: dt.date,
    warehouse: Warehouse,
    movement_type: str,
    raw_material: RawMaterial | None = None,
    variant: FabricVariant | None = None,
    roll: FabricRoll | None = None,
    qty_in: Any = 0,
    qty_out: Any = 0,
    rate: Any = None,
    value: Any = None,
    ref_type: str = "",
    ref_id: int | None = None,
    ref_no: str = "",
    user=None,
    reverses: StockMovement | None = None,
) -> StockMovement:
    """Append one immutable movement and update the balance cache atomically.

    Receipts need `rate` (per unit) or `value` (total). Issues are valued at average cost.
    """
    if (raw_material is None) == (variant is None):
        raise ValidationError(
            "A stock movement needs exactly one of raw material or fabric variant."
        )
    fabric = variant is not None
    quant = q2 if fabric else q3
    qty_in, qty_out = quant(qty_in), quant(qty_out)
    if (qty_in > 0) == (qty_out > 0):
        raise ValidationError(
            "A stock movement must have a quantity in or out (not both, not zero)."
        )

    unit = _fabric_unit() if fabric else raw_material.unit
    bal = _balance_for_update(raw_material, variant, warehouse)

    if qty_in > 0:
        if value is None:
            if rate is None:
                raise ValidationError("A rate or value is required for stock receipts.")
            if D(rate) < 0:
                raise ValidationError("Rate cannot be negative.")
            value = q2(qty_in * D(rate))
        else:
            value = q2(value)
            if value < 0:
                raise ValidationError("Value cannot be negative.")
        eff_rate = q4(value / qty_in)
        bal.qty += qty_in
        bal.value += value
    else:
        if bal.qty - qty_out < 0 and not AppSetting.load().allow_negative_stock:
            raise ValidationError(
                f"Insufficient stock for {_item_label(raw_material, variant)} in {warehouse.code}: "
                f"available {bal.qty}, requested {qty_out}."
            )
        if qty_out == bal.qty:
            value = bal.value  # clearing the position: no rounding residue left behind
        elif bal.qty > 0:
            value = q2(qty_out * bal.value / bal.qty)
        else:
            value = q2(qty_out * D(rate or 0))  # negative-stock mode: no cost basis available
        eff_rate = q4(value / qty_out)
        bal.qty -= qty_out
        bal.value -= value
    bal.save(update_fields=["qty", "value", "updated_at"])

    return StockMovement.objects.create(
        date=date,
        raw_material=raw_material,
        variant=variant,
        roll=roll,
        warehouse=warehouse,
        qty_in=qty_in,
        qty_out=qty_out,
        unit=unit,
        rate=eff_rate,
        value=value,
        movement_type=movement_type,
        ref_type=ref_type,
        ref_id=ref_id,
        ref_no=ref_no,
        is_reversal=reverses is not None,
        reverses=reverses,
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )


@transaction.atomic
def reverse_movement(m: StockMovement, *, date: dt.date, user=None, ref=None) -> StockMovement:
    """Append the opposite of `m`. Issues come back at their original value; receipts leave at
    current average cost. Fails if stock has since been consumed (negative-stock rule)."""
    if m.is_reversal or m.reversed_by.exists():
        raise ValidationError(f"Movement #{m.pk} is already reversed.")
    common: dict[str, Any] = {
        "date": date,
        "warehouse": m.warehouse,
        "movement_type": m.movement_type,
        "raw_material": m.raw_material,
        "variant": m.variant,
        "roll": m.roll,
        "ref_type": ref[0] if ref else m.ref_type,
        "ref_id": ref[1] if ref else m.ref_id,
        "ref_no": ref[2] if ref else m.ref_no,
        "user": user,
        "reverses": m,
    }
    if m.qty_out > 0:
        return post_movement(qty_in=m.qty_out, value=m.value, **common)
    return post_movement(qty_out=m.qty_in, **common)


def rebuild_balances() -> int:
    """Recompute the StockBalance cache from the ledger (integrity repair / audit)."""
    with transaction.atomic():
        StockBalance.objects.all().delete()
        rows = StockMovement.objects.values("raw_material", "variant", "warehouse").annotate(
            qin=Sum("qty_in"),
            qout=Sum("qty_out"),
            vin=Sum("value", filter=Q(qty_in__gt=0)),
            vout=Sum("value", filter=Q(qty_out__gt=0)),
        )
        objs = [
            StockBalance(
                raw_material_id=r["raw_material"],
                variant_id=r["variant"],
                warehouse_id=r["warehouse"],
                qty=r["qin"] - r["qout"],
                value=(r["vin"] or ZERO) - (r["vout"] or ZERO),
            )
            for r in rows
        ]
        StockBalance.objects.bulk_create(objs)
    return len(objs)


# ------------------------------------------------------------------ rolls


@transaction.atomic
def receive_roll(
    *,
    variant: FabricVariant,
    warehouse: Warehouse,
    length_m: Any,
    date: dt.date,
    movement_type: str,
    weight_kg: Any = 0,
    grade: str = FabricRoll.Grade.A,
    loom=None,
    rate_per_m: Any = None,
    value: Any = None,
    ref_type: str = "",
    ref_id: int | None = None,
    ref_no: str = "",
    user=None,
    roll_no: str | None = None,
    production_entry=None,
    origin: str | None = None,
) -> FabricRoll:
    length = q2(length_m)
    if length <= 0:
        raise ValidationError("Roll length must be greater than zero.")
    roll = FabricRoll.objects.create(
        roll_no=roll_no or core.next_document_number("roll", date),
        variant=variant,
        loom=loom,
        length_m=length,
        weight_kg=q3(weight_kg),
        grade=grade,
        warehouse=warehouse,
        status=FabricRoll.Status.IN_STOCK,
        origin=origin
        or (
            FabricRoll.Origin.OPENING
            if movement_type == MovementType.OPENING
            else FabricRoll.Origin.PRODUCTION
        ),
        produced_date=date,
        production_entry=production_entry,
    )
    post_movement(
        date=date,
        warehouse=warehouse,
        movement_type=movement_type,
        variant=variant,
        roll=roll,
        qty_in=length,
        rate=rate_per_m,
        value=value,
        ref_type=ref_type,
        ref_id=ref_id,
        ref_no=ref_no,
        user=user,
    )
    return roll


@transaction.atomic
def issue_roll(
    roll: FabricRoll,
    *,
    date: dt.date,
    movement_type: str,
    new_status: str | None,
    ref_type: str = "",
    ref_id: int | None = None,
    ref_no: str = "",
    user=None,
    expected_warehouse: Warehouse | None = None,
    allowed_statuses: tuple[str, ...] = (FabricRoll.Status.IN_STOCK,),
) -> StockMovement:
    """Take a whole roll out of stock (sale, write-off, transfer-out)."""
    roll = FabricRoll.objects.select_for_update().get(pk=roll.pk)
    if roll.status not in allowed_statuses:
        raise ValidationError(f"Roll {roll.roll_no} is not in stock (status: {roll.status}).")
    if expected_warehouse and roll.warehouse_id != expected_warehouse.pk:
        raise ValidationError(f"Roll {roll.roll_no} is not in warehouse {expected_warehouse.code}.")
    mv = post_movement(
        date=date,
        warehouse=roll.warehouse,
        movement_type=movement_type,
        variant=roll.variant,
        roll=roll,
        qty_out=roll.length_m,
        ref_type=ref_type,
        ref_id=ref_id,
        ref_no=ref_no,
        user=user,
    )
    if new_status:
        roll.status = new_status
        roll.save(update_fields=["status", "updated_at"])
    return mv


@transaction.atomic
def return_roll(
    roll: FabricRoll,
    *,
    value,
    date: dt.date,
    movement_type: str = MovementType.SALES_RETURN,
    ref_type: str = "",
    ref_id: int | None = None,
    ref_no: str = "",
    user=None,
) -> StockMovement:
    """Put a previously issued (sold) roll back into stock at the given value."""
    roll = FabricRoll.objects.select_for_update().get(pk=roll.pk)
    if roll.status != FabricRoll.Status.SOLD:
        raise ValidationError(f"Roll {roll.roll_no} is not a sold roll (status: {roll.status}).")
    mv = post_movement(
        date=date, warehouse=roll.warehouse, movement_type=movement_type, variant=roll.variant,
        roll=roll, qty_in=roll.length_m, value=value, ref_type=ref_type, ref_id=ref_id,
        ref_no=ref_no, user=user,
    )  # fmt: skip
    roll.status = FabricRoll.Status.IN_STOCK
    roll.save(update_fields=["status", "updated_at"])
    return mv


# ------------------------------------------------------------------ opening stock


@transaction.atomic
def post_opening_stock(
    *,
    date: dt.date,
    materials: list[dict[str, Any]],
    rolls: list[dict[str, Any]],
    user=None,
) -> dict[str, Any]:
    """Load opening balances. materials: {raw_material, warehouse, qty, rate};
    rolls: {variant, warehouse, length_m, weight_kg, grade, rate_per_m, loom?, roll_no?}."""
    if not materials and not rolls:
        raise ValidationError("Add at least one line.")
    ref_no = core.next_document_number("opening", date)
    ref = {"ref_type": "opening", "ref_no": ref_no, "user": user}
    n_mat = n_roll = 0
    for line in materials:
        if D(line["qty"]) <= 0:
            raise ValidationError("Opening quantity must be greater than zero.")
        post_movement(
            date=date,
            warehouse=line.get("warehouse") or default_warehouse(),
            movement_type=MovementType.OPENING,
            raw_material=line["raw_material"],
            qty_in=line["qty"],
            rate=line["rate"],
            **ref,
        )
        n_mat += 1
    for line in rolls:
        receive_roll(
            variant=line["variant"],
            warehouse=line.get("warehouse") or default_warehouse(),
            length_m=line["length_m"],
            weight_kg=line.get("weight_kg", 0),
            grade=line.get("grade", FabricRoll.Grade.A),
            loom=line.get("loom"),
            rate_per_m=line["rate_per_m"],
            date=date,
            movement_type=MovementType.OPENING,
            roll_no=line.get("roll_no") or None,
            # rolls tied to a loom are new fabric; a true opening balance has no loom
            origin=FabricRoll.Origin.ADDED if line.get("loom") else FabricRoll.Origin.OPENING,
            **ref,
        )
        n_roll += 1
    _post_books(
        StockMovement.objects.filter(ref_type="opening", ref_no=ref_no),
        date=date, offset_key="OPENING_EQUITY", ref_type="opening", ref_id=None, ref_no=ref_no,
        narration=f"Opening stock {ref_no}", user=user,
    )  # fmt: skip
    return {"ref_no": ref_no, "materials": n_mat, "rolls": n_roll}


# ------------------------------------------------------------------ fabric quantity (add / subtract)


def fabric_in_stock(variant: FabricVariant) -> Decimal:
    """Meters of this fabric that are free (in stock, not reserved for a delivery)."""
    total = FabricRoll.objects.filter(variant=variant, status=FabricRoll.Status.IN_STOCK).aggregate(
        t=Sum("length_m")
    )["t"]
    return total or ZERO


def fabric_recipe(variant: FabricVariant) -> list[tuple[RawMaterial, Decimal]]:
    """Yarns (and bags per 100 m) the fabric's quality is set to use up."""
    q = variant.quality
    return [
        (mat, bags)
        for mat, bags in ((q.warp_yarn, q.warp_bags_per_100m), (q.weft_yarn, q.weft_bags_per_100m))
        if mat is not None and bags > 0
    ]


def yarn_needed(variant: FabricVariant, meters: Any) -> list[tuple[RawMaterial, Decimal]]:
    return [(mat, q3(D(meters) / 100 * bags)) for mat, bags in fabric_recipe(variant)]


@transaction.atomic
def add_fabric_rolls(
    *,
    variant: FabricVariant,
    lengths: list[Any],
    date: dt.date,
    loom=None,
    use_yarn: bool = True,
    user=None,
) -> list[FabricRoll]:
    """Add rolls of a fabric, one per length. If the fabric has a yarn recipe the yarn is taken
    out of stock and its cost becomes the cost of the rolls; otherwise they are valued at the
    fabric's current average cost."""
    lengths = [q2(x) for x in lengths]
    if not lengths or any(x <= 0 for x in lengths):
        raise ValidationError("Enter the meters of each roll (greater than zero).")
    wh = default_warehouse()
    bal = StockBalance.objects.filter(variant=variant, warehouse=wh).first()
    rate = q4(bal.value / bal.qty) if bal and bal.qty > 0 else ZERO
    ref_no = core.next_document_number("adjustment", date)
    if use_yarn:
        yarn_cost = ZERO
        for mat, need in yarn_needed(variant, sum(lengths, ZERO)):
            if need <= 0:
                continue
            have = (
                StockBalance.objects.filter(raw_material=mat, warehouse=wh).aggregate(q=Sum("qty"))[
                    "q"
                ]
                or ZERO
            )
            if have < need and not AppSetting.load().allow_negative_stock:
                raise ValidationError(
                    f"Not enough {mat.name}: these rolls use {need} bags and {have} are in "
                    "stock. Add the yarn first, or untick 'Use yarn from stock'."
                )
            mv = post_movement(
                date=date, warehouse=wh, movement_type=MovementType.ADJUSTMENT, raw_material=mat,
                qty_out=need, ref_type="fabric_stock", ref_no=ref_no, user=user,
            )  # fmt: skip
            yarn_cost += mv.value
        if yarn_cost > 0:
            rate = q4(yarn_cost / sum(lengths, ZERO))
    rolls = [
        receive_roll(
            variant=variant,
            warehouse=wh,
            length_m=length,
            date=date,
            loom=loom,
            rate_per_m=rate,
            movement_type=MovementType.ADJUSTMENT,
            ref_type="fabric_stock",
            ref_no=ref_no,
            user=user,
            origin=FabricRoll.Origin.ADDED,
        )  # fmt: skip
        for length in lengths
    ]
    _post_books(
        StockMovement.objects.filter(ref_type="fabric_stock", ref_no=ref_no),
        date=date, offset_key="OPENING_EQUITY", ref_type="fabric_stock", ref_id=None,
        ref_no=ref_no, narration=f"Fabric added {ref_no}", user=user,
    )  # fmt: skip
    return rolls


@transaction.atomic
def subtract_fabric_rolls(
    *,
    variant: FabricVariant,
    items: list[tuple[int, Any]],
    date: dt.date,
    note: str = "",
    user=None,
) -> dict[str, Any]:
    """Take meters out of chosen rolls. Taking a roll's full length writes the roll off; taking
    less keeps a new roll with the remainder (same loom and cost per meter)."""
    if not items:
        raise ValidationError("Choose at least one roll.")
    ids = [i for i, _ in items]
    if len(set(ids)) != len(ids):
        raise ValidationError("A roll can only be listed once.")
    rolls = {
        r.pk: r for r in FabricRoll.objects.select_for_update().filter(pk__in=ids, variant=variant)
    }
    ref_no = core.next_document_number("adjustment", date)
    ref = {"ref_type": "fabric_stock", "ref_no": ref_no, "user": user}
    removed, n_rolls = ZERO, 0
    for roll_id, meters in items:
        roll = rolls.get(roll_id)
        take = q2(meters)
        if roll is None:
            raise ValidationError("A chosen roll does not belong to this fabric.")
        if take <= 0 or take > roll.length_m:
            raise ValidationError(f"Roll {roll.roll_no}: choose between 0 and {roll.length_m} m.")
        mv = issue_roll(
            roll, date=date, movement_type=MovementType.ADJUSTMENT,
            new_status=FabricRoll.Status.DAMAGED, **ref,
        )  # fmt: skip
        if take < roll.length_m:
            left = roll.length_m - take
            receive_roll(
                variant=variant, warehouse=roll.warehouse, length_m=left, loom=roll.loom,
                date=date, movement_type=MovementType.ADJUSTMENT,
                value=q2(mv.value * left / roll.length_m), origin=FabricRoll.Origin.CUT, **ref,
            )  # fmt: skip
        removed += take
        n_rolls += 1
    _post_books(
        StockMovement.objects.filter(ref_type="fabric_stock", ref_no=ref_no),
        date=date, offset_key="STOCK_LOSS", ref_type="fabric_stock", ref_id=None, ref_no=ref_no,
        narration=f"Fabric removed {ref_no}" + (f": {note}" if note else ""), user=user,
    )  # fmt: skip
    return {"ref_no": ref_no, "removed_m": removed, "rolls": n_rolls}


# ------------------------------------------------------------------ yarn quantity (add / subtract)


@transaction.atomic
def add_yarn_quantity(
    *, material: RawMaterial, qty: Any, date: dt.date, rate: Any = None, user=None
) -> StockMovement:
    """Receive yarn (bags). Without a rate it is valued at the current average cost."""
    qty = q3(qty)
    if qty <= 0:
        raise ValidationError("Enter a quantity greater than zero.")
    wh = default_warehouse()
    if rate is None:
        bal = StockBalance.objects.filter(raw_material=material, warehouse=wh).first()
        rate = q4(bal.value / bal.qty) if bal and bal.qty > 0 else ZERO
    ref_no = core.next_document_number("adjustment", date)
    mv = post_movement(
        date=date, warehouse=wh, movement_type=MovementType.ADJUSTMENT, raw_material=material,
        qty_in=qty, rate=rate, ref_type="yarn_stock", ref_no=ref_no, user=user,
    )  # fmt: skip
    _post_books(
        StockMovement.objects.filter(ref_type="yarn_stock", ref_no=ref_no),
        date=date, offset_key="OPENING_EQUITY", ref_type="yarn_stock", ref_id=None,
        ref_no=ref_no, narration=f"Yarn added {ref_no}", user=user,
    )  # fmt: skip
    return mv


@transaction.atomic
def subtract_yarn_quantity(
    *, material: RawMaterial, qty: Any, date: dt.date, note: str = "", user=None
) -> StockMovement:
    """Take yarn (bags) out of stock at average cost; refused if it would go below zero."""
    qty = q3(qty)
    if qty <= 0:
        raise ValidationError("Enter a quantity greater than zero.")
    wh = default_warehouse()
    ref_no = core.next_document_number("adjustment", date)
    mv = post_movement(
        date=date, warehouse=wh, movement_type=MovementType.ADJUSTMENT, raw_material=material,
        qty_out=qty, ref_type="yarn_stock", ref_no=ref_no, user=user,
    )  # fmt: skip
    _post_books(
        StockMovement.objects.filter(ref_type="yarn_stock", ref_no=ref_no),
        date=date, offset_key="STOCK_LOSS", ref_type="yarn_stock", ref_id=None, ref_no=ref_no,
        narration=f"Yarn removed {ref_no}" + (f": {note}" if note else ""), user=user,
    )  # fmt: skip
    return mv


# ------------------------------------------------------------------ adjustments


def _validate_adjustment(adj_kind: str, warehouse: Warehouse, lines: list[dict[str, Any]]) -> None:
    if not lines:
        raise ValidationError("Add at least one line.")
    seen_rolls: set[int] = set()
    for ln in lines:
        rm, roll = ln.get("raw_material"), ln.get("roll")
        if (rm is None) == (roll is None):
            raise ValidationError("Each line needs either a raw material or a fabric roll.")
        if rm is not None:
            qty = D(ln.get("qty_change", 0))
            if qty == 0:
                raise ValidationError("Quantity change cannot be zero.")
            if adj_kind == StockAdjustment.Kind.DAMAGE and qty > 0:
                raise ValidationError("Damage / write-off lines must reduce stock.")
        else:
            if roll.pk in seen_rolls:
                raise ValidationError(f"Roll {roll.roll_no} appears twice.")
            seen_rolls.add(roll.pk)
            if roll.status != FabricRoll.Status.IN_STOCK or roll.warehouse_id != warehouse.pk:
                raise ValidationError(f"Roll {roll.roll_no} is not in stock in {warehouse.code}.")


def _replace_lines(model, fk_name: str, parent, lines: list[dict[str, Any]]) -> None:
    parent.lines.all().delete()
    model.objects.bulk_create([model(**{fk_name: parent}, **ln) for ln in lines])


@transaction.atomic
def create_adjustment(*, header: dict[str, Any], lines: list[dict[str, Any]], user=None):
    _validate_adjustment(header.get("kind", "adjustment"), header["warehouse"], lines)
    adj = StockAdjustment.objects.create(
        number=core.next_document_number("adjustment", header["date"]), created_by=user, **header
    )
    _replace_lines(StockAdjustmentLine, "adjustment", adj, lines)
    return adj


@transaction.atomic
def update_adjustment(adj: StockAdjustment, *, header: dict[str, Any], lines: list[dict[str, Any]]):
    adj = StockAdjustment.objects.select_for_update().get(pk=adj.pk)
    if adj.status != StockAdjustment.Status.PENDING:
        raise ValidationError("Only pending adjustments can be edited.")
    header = {**{f: getattr(adj, f) for f in ("kind", "warehouse")}, **header}
    _validate_adjustment(header["kind"], header["warehouse"], lines)
    for k, v in header.items():
        setattr(adj, k, v)
    adj.save()
    _replace_lines(StockAdjustmentLine, "adjustment", adj, lines)
    return adj


@transaction.atomic
def approve_adjustment(adj: StockAdjustment, *, user) -> StockAdjustment:
    adj = StockAdjustment.objects.select_for_update().get(pk=adj.pk)
    if adj.status != StockAdjustment.Status.PENDING:
        raise ValidationError("Only pending adjustments can be approved.")
    lines = list(adj.lines.select_related("raw_material", "roll"))
    _validate_adjustment(adj.kind, adj.warehouse, [_line_dict(ln) for ln in lines])
    mtype = (
        MovementType.DAMAGE if adj.kind == StockAdjustment.Kind.DAMAGE else MovementType.ADJUSTMENT
    )
    ref = {"ref_type": "stock_adjustment", "ref_id": adj.pk, "ref_no": adj.number, "user": user}
    for ln in lines:
        if ln.roll_id:
            issue_roll(
                ln.roll, date=adj.date, movement_type=mtype,
                new_status=FabricRoll.Status.DAMAGED, expected_warehouse=adj.warehouse, **ref,
            )  # fmt: skip
        elif ln.qty_change > 0:
            rate = ln.rate
            if rate is None:
                bal = StockBalance.objects.filter(
                    raw_material=ln.raw_material, warehouse=adj.warehouse
                ).first()
                if not bal or bal.qty <= 0:
                    raise ValidationError(f"A rate is required to increase {ln.raw_material.name}.")
                rate = bal.avg_cost
            post_movement(
                date=adj.date, warehouse=adj.warehouse, movement_type=mtype,
                raw_material=ln.raw_material, qty_in=ln.qty_change, rate=rate, **ref,
            )  # fmt: skip
        else:
            post_movement(
                date=adj.date, warehouse=adj.warehouse, movement_type=mtype,
                raw_material=ln.raw_material, qty_out=-ln.qty_change, **ref,
            )  # fmt: skip
    adj.status = StockAdjustment.Status.APPROVED
    adj.approved_by, adj.approved_at = user, timezone.now()
    adj.save()
    _post_books(
        StockMovement.objects.filter(ref_type="stock_adjustment", ref_id=adj.pk, is_reversal=False),
        date=adj.date, offset_key="STOCK_LOSS", ref_type="stock_adjustment", ref_id=adj.pk,
        ref_no=adj.number, narration=f"Stock adjustment {adj.number}: {adj.reason}", user=user,
    )  # fmt: skip
    return adj


def _line_dict(ln) -> dict[str, Any]:
    return {k: getattr(ln, k) for k in ("raw_material", "roll", "qty_change") if hasattr(ln, k)}


@transaction.atomic
def reject_adjustment(adj: StockAdjustment, *, user, reason: str = "") -> StockAdjustment:
    adj = StockAdjustment.objects.select_for_update().get(pk=adj.pk)
    if adj.status != StockAdjustment.Status.PENDING:
        raise ValidationError("Only pending adjustments can be rejected.")
    adj.status = StockAdjustment.Status.REJECTED
    adj.approved_by, adj.approved_at, adj.rejection_reason = user, timezone.now(), reason[:255]
    adj.save()
    return adj


def _reverse_document(ref_type: str, ref_id: int, *, date: dt.date, user) -> None:
    for mv in StockMovement.objects.filter(
        ref_type=ref_type, ref_id=ref_id, is_reversal=False
    ).order_by("-id"):
        reverse_movement(mv, date=date, user=user)


@transaction.atomic
def cancel_adjustment(adj: StockAdjustment, *, user) -> StockAdjustment:
    adj = StockAdjustment.objects.select_for_update().get(pk=adj.pk)
    if adj.status == StockAdjustment.Status.APPROVED:
        today = dt.date.today()
        _reverse_document("stock_adjustment", adj.pk, date=today, user=user)
        _post_books(
            StockMovement.objects.filter(
                ref_type="stock_adjustment", ref_id=adj.pk, is_reversal=True
            ),
            date=today, offset_key="STOCK_LOSS", ref_type="stock_adjustment", ref_id=adj.pk,
            ref_no=adj.number, narration=f"Cancelled adjustment {adj.number}", user=user,
        )  # fmt: skip
        for ln in adj.lines.filter(roll__isnull=False).select_related("roll"):
            FabricRoll.objects.filter(pk=ln.roll_id).update(status=FabricRoll.Status.IN_STOCK)
    elif adj.status != StockAdjustment.Status.PENDING:
        raise ValidationError(f"A {adj.status} adjustment cannot be cancelled.")
    adj.status = StockAdjustment.Status.CANCELLED
    adj.cancelled_by, adj.cancelled_at = user, timezone.now()
    adj.save()
    return adj


# ------------------------------------------------------------------ transfers


def _validate_transfer(from_wh: Warehouse, to_wh: Warehouse, lines: list[dict[str, Any]]) -> None:
    if from_wh.pk == to_wh.pk:
        raise ValidationError("Source and destination warehouses must differ.")
    if not lines:
        raise ValidationError("Add at least one line.")
    seen: set[int] = set()
    for ln in lines:
        rm, roll = ln.get("raw_material"), ln.get("roll")
        if (rm is None) == (roll is None):
            raise ValidationError("Each line needs either a raw material or a fabric roll.")
        if rm is not None and D(ln.get("qty", 0)) <= 0:
            raise ValidationError("Transfer quantity must be greater than zero.")
        if roll is not None:
            if roll.pk in seen:
                raise ValidationError(f"Roll {roll.roll_no} appears twice.")
            seen.add(roll.pk)


@transaction.atomic
def create_transfer(*, header: dict[str, Any], lines: list[dict[str, Any]], user=None):
    _validate_transfer(header["from_warehouse"], header["to_warehouse"], lines)
    tr = StockTransfer.objects.create(
        number=core.next_document_number("transfer", header["date"]), created_by=user, **header
    )
    _replace_lines(StockTransferLine, "transfer", tr, lines)
    return tr


@transaction.atomic
def update_transfer(tr: StockTransfer, *, header: dict[str, Any], lines: list[dict[str, Any]]):
    tr = StockTransfer.objects.select_for_update().get(pk=tr.pk)
    if tr.status != StockTransfer.Status.DRAFT:
        raise ValidationError("Only draft transfers can be edited.")
    header = {**{f: getattr(tr, f) for f in ("from_warehouse", "to_warehouse")}, **header}
    _validate_transfer(header["from_warehouse"], header["to_warehouse"], lines)
    for k, v in header.items():
        setattr(tr, k, v)
    tr.save()
    _replace_lines(StockTransferLine, "transfer", tr, lines)
    return tr


@transaction.atomic
def post_transfer(tr: StockTransfer, *, user) -> StockTransfer:
    tr = StockTransfer.objects.select_for_update().get(pk=tr.pk)
    if tr.status != StockTransfer.Status.DRAFT:
        raise ValidationError("Only draft transfers can be posted.")
    ref = {"ref_type": "stock_transfer", "ref_id": tr.pk, "ref_no": tr.number, "user": user}
    for ln in tr.lines.select_related("raw_material", "roll"):
        if ln.roll_id:
            out = issue_roll(
                ln.roll, date=tr.date, movement_type=MovementType.TRANSFER_OUT,
                new_status=None, expected_warehouse=tr.from_warehouse, **ref,
            )  # fmt: skip
            post_movement(
                date=tr.date, warehouse=tr.to_warehouse, movement_type=MovementType.TRANSFER_IN,
                variant=out.variant, roll=ln.roll, qty_in=out.qty_out, value=out.value, **ref,
            )  # fmt: skip
            FabricRoll.objects.filter(pk=ln.roll_id).update(warehouse=tr.to_warehouse)
        else:
            out = post_movement(
                date=tr.date, warehouse=tr.from_warehouse, movement_type=MovementType.TRANSFER_OUT,
                raw_material=ln.raw_material, qty_out=ln.qty, **ref,
            )  # fmt: skip
            post_movement(
                date=tr.date, warehouse=tr.to_warehouse, movement_type=MovementType.TRANSFER_IN,
                raw_material=ln.raw_material, qty_in=out.qty_out, value=out.value, **ref,
            )  # fmt: skip
    tr.status = StockTransfer.Status.POSTED
    tr.save()
    return tr


@transaction.atomic
def cancel_transfer(tr: StockTransfer, *, user) -> StockTransfer:
    tr = StockTransfer.objects.select_for_update().get(pk=tr.pk)
    if tr.status == StockTransfer.Status.POSTED:
        for ln in tr.lines.filter(roll__isnull=False).select_related("roll"):
            roll = FabricRoll.objects.select_for_update().get(pk=ln.roll_id)
            if roll.status != FabricRoll.Status.IN_STOCK or roll.warehouse_id != tr.to_warehouse_id:
                raise ValidationError(f"Roll {roll.roll_no} has moved since this transfer.")
        _reverse_document("stock_transfer", tr.pk, date=dt.date.today(), user=user)
        for ln in tr.lines.filter(roll__isnull=False):
            FabricRoll.objects.filter(pk=ln.roll_id).update(warehouse=tr.from_warehouse)
    elif tr.status != StockTransfer.Status.DRAFT:
        raise ValidationError("This transfer is already cancelled.")
    tr.status = StockTransfer.Status.CANCELLED
    tr.cancelled_by, tr.cancelled_at = user, timezone.now()
    tr.save()
    return tr


# ------------------------------------------------------------------ queries


def current_qty(*, raw_material=None, variant=None, warehouse=None) -> Decimal:
    qs = StockBalance.objects.filter(raw_material=raw_material, variant=variant)
    if warehouse is not None:
        qs = qs.filter(warehouse=warehouse)
    return qs.aggregate(t=Sum("qty"))["t"] or ZERO
