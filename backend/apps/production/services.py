"""Production business logic.

Confirming an entry issues yarn (MATERIAL_ISSUE) and receives the woven rolls (PRODUCTION_IN)
in one transaction. Fabric cost = value of the yarn issued (at weighted-average cost), spread
over the rolls by length. Cancelling a confirmed entry reverses both sides.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounting.integration import movements_for, post_stock_journal
from apps.core import services as core
from apps.core.money import ZERO, D, q2, q3, q4
from apps.inventory import services as stock
from apps.inventory.models import FabricRoll, MovementType, StockMovement

from .models import ProductionEntry, ProductionRollLine, ProductionYarnLine

GRADES = {"A", "B", "REJECT"}
REF_TYPE = "production_entry"


def _validate(header: dict[str, Any], yarn_lines: list[dict], roll_lines: list[dict]) -> None:
    if header["date"] > dt.date.today():
        raise ValidationError("Production date cannot be in the future.")
    if not header["loom"].is_active:
        raise ValidationError(f"Loom {header['loom'].code} is inactive.")
    if not header["variant"].is_active:
        raise ValidationError("The fabric variant is inactive.")
    eff = header.get("efficiency_pct")
    if eff is not None and not (0 <= D(eff) <= 100):
        raise ValidationError("Efficiency must be between 0 and 100.")
    if not roll_lines:
        raise ValidationError("Add at least one roll produced.")
    if not yarn_lines:
        raise ValidationError("Record the yarn consumed (needed to cost the fabric).")
    for ln in roll_lines:
        if D(ln["length_m"]) <= 0:
            raise ValidationError("Roll length must be greater than zero.")
        if D(ln.get("weight_kg", 0)) < 0:
            raise ValidationError("Roll weight cannot be negative.")
        if ln.get("grade", "A") not in GRADES:
            raise ValidationError("Grade must be A, B or REJECT.")
    for ln in yarn_lines:
        if D(ln["qty_kg"]) <= 0:
            raise ValidationError("Yarn quantity must be greater than zero.")


def _check_slot_free(header: dict[str, Any], exclude_pk: int | None = None) -> None:
    clash = ProductionEntry.objects.filter(
        loom=header["loom"], date=header["date"], shift=header["shift"]
    ).exclude(status=ProductionEntry.Status.CANCELLED)
    if exclude_pk:
        clash = clash.exclude(pk=exclude_pk)
    if clash.exists():
        raise ValidationError(
            f"{header['loom'].code} already has a {header['shift']}-shift entry "
            f"for {header['date']}."
        )


def _write_lines(entry: ProductionEntry, yarn_lines: list[dict], roll_lines: list[dict]) -> None:
    entry.yarn_lines.all().delete()
    entry.roll_lines.all().delete()
    ProductionYarnLine.objects.bulk_create(
        [
            ProductionYarnLine(
                entry=entry,
                raw_material=ln["raw_material"],
                warehouse=ln["warehouse"],
                qty_kg=q3(ln["qty_kg"]),
            )
            for ln in yarn_lines
        ]
    )
    ProductionRollLine.objects.bulk_create(
        [
            ProductionRollLine(
                entry=entry,
                length_m=q2(ln["length_m"]),
                weight_kg=q3(ln.get("weight_kg", 0)),
                grade=ln.get("grade", "A"),
            )
            for ln in roll_lines
        ]
    )
    entry.meters_produced = sum((q2(ln["length_m"]) for ln in roll_lines), ZERO)
    entry.save(update_fields=["meters_produced", "updated_at"])


@transaction.atomic
def create_entry(
    *, header: dict[str, Any], yarn_lines: list[dict], roll_lines: list[dict], user=None
) -> ProductionEntry:
    _validate(header, yarn_lines, roll_lines)
    _check_slot_free(header)
    entry = ProductionEntry.objects.create(
        number=core.next_document_number("production", header["date"]), created_by=user, **header
    )
    _write_lines(entry, yarn_lines, roll_lines)
    return entry


@transaction.atomic
def update_entry(
    entry: ProductionEntry,
    *,
    header: dict[str, Any],
    yarn_lines: list[dict],
    roll_lines: list[dict],
) -> ProductionEntry:
    entry = ProductionEntry.objects.select_for_update().get(pk=entry.pk)
    if entry.status != ProductionEntry.Status.DRAFT:
        raise ValidationError("Only draft entries can be edited.")
    _validate(header, yarn_lines, roll_lines)
    _check_slot_free(header, exclude_pk=entry.pk)
    for k, v in header.items():
        setattr(entry, k, v)
    entry.save()
    _write_lines(entry, yarn_lines, roll_lines)
    return entry


def _spread(total: Decimal, lengths: list[Decimal]) -> list[Decimal]:
    """Split `total` over rolls by length; the last roll takes the rounding remainder."""
    whole = sum(lengths, ZERO)
    out: list[Decimal] = []
    used = ZERO
    for i, length in enumerate(lengths):
        v = total - used if i == len(lengths) - 1 else q2(total * length / whole)
        out.append(v)
        used += v
    return out


@transaction.atomic
def confirm_entry(entry: ProductionEntry, *, user) -> ProductionEntry:
    entry = ProductionEntry.objects.select_for_update().get(pk=entry.pk)
    if entry.status != ProductionEntry.Status.DRAFT:
        raise ValidationError("Only draft entries can be confirmed.")
    yarn = list(entry.yarn_lines.select_related("raw_material", "warehouse"))
    rolls = list(entry.roll_lines.order_by("id"))
    _validate(
        {
            "date": entry.date,
            "loom": entry.loom,
            "variant": entry.variant,
            "efficiency_pct": entry.efficiency_pct,
        },  # fmt: skip
        [{"qty_kg": ln.qty_kg} for ln in yarn],
        [{"length_m": ln.length_m, "weight_kg": ln.weight_kg, "grade": ln.grade} for ln in rolls],
    )
    ref = {"ref_type": REF_TYPE, "ref_id": entry.pk, "ref_no": entry.number, "user": user}

    total_cost = ZERO
    for ln in yarn:  # lock order is by line id, so concurrent entries cannot deadlock on each other
        mv = stock.post_movement(
            date=entry.date,
            warehouse=ln.warehouse,
            movement_type=MovementType.MATERIAL_ISSUE,
            raw_material=ln.raw_material,
            qty_out=ln.qty_kg,
            **ref,
        )
        total_cost += mv.value

    values = _spread(total_cost, [ln.length_m for ln in rolls])
    for ln, value in zip(rolls, values, strict=True):
        stock.receive_roll(
            variant=entry.variant,
            warehouse=entry.warehouse,
            length_m=ln.length_m,
            weight_kg=ln.weight_kg,
            grade=ln.grade,
            loom=entry.loom,
            value=value,
            date=entry.date,
            movement_type=MovementType.PRODUCTION_IN,
            production_entry=entry,
            **ref,
        )

    entry.status = ProductionEntry.Status.CONFIRMED
    entry.yarn_cost = total_cost
    entry.cost_per_m = q4(total_cost / entry.meters_produced)
    entry.confirmed_by, entry.confirmed_at = user, timezone.now()
    entry.save()
    post_stock_journal(
        movements_for(REF_TYPE, entry.pk), date=entry.date, offset_key="STOCK_VARIANCE",
        ref_type=REF_TYPE, ref_id=entry.pk, ref_no=entry.number,
        narration=f"Production {entry.number}: yarn to fabric", user=user,
    )  # fmt: skip
    return entry


@transaction.atomic
def cancel_entry(entry: ProductionEntry, *, user) -> ProductionEntry:
    entry = ProductionEntry.objects.select_for_update().get(pk=entry.pk)
    if entry.status == ProductionEntry.Status.CANCELLED:
        raise ValidationError("This entry is already cancelled.")
    if entry.status == ProductionEntry.Status.CONFIRMED:
        rolls = list(FabricRoll.objects.select_for_update().filter(production_entry=entry))
        for r in rolls:
            if r.status != FabricRoll.Status.IN_STOCK or r.warehouse_id != entry.warehouse_id:
                raise ValidationError(
                    f"Roll {r.roll_no} has been sold, moved or written off; "
                    "reverse that first before cancelling this production entry."
                )
        today = dt.date.today()
        for mv in StockMovement.objects.filter(
            ref_type=REF_TYPE, ref_id=entry.pk, is_reversal=False
        ).order_by("-id"):
            stock.reverse_movement(mv, date=today, user=user)
        FabricRoll.objects.filter(production_entry=entry).update(status=FabricRoll.Status.VOID)
        post_stock_journal(
            movements_for(REF_TYPE, entry.pk, reversal=True), date=today,
            offset_key="STOCK_VARIANCE", ref_type=REF_TYPE, ref_id=entry.pk, ref_no=entry.number,
            narration=f"Cancelled production {entry.number}", user=user,
        )  # fmt: skip
    entry.status = ProductionEntry.Status.CANCELLED
    entry.cancelled_by, entry.cancelled_at = user, timezone.now()
    entry.save()
    return entry
