"""Inventory reports. Each report is a function (params, show_values) -> Report."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum

from apps.core.money import ZERO, q2
from apps.inventory.models import FabricRoll, StockBalance, StockMovement
from apps.masters.models import FabricVariant, RawMaterial


@dataclass
class Col:
    key: str
    label: str
    kind: str = "text"  # text | money | qty | int | date
    sensitive: bool = False  # cost/valuation: hidden from roles that may not see values


@dataclass
class Report:
    title: str
    columns: list[Col]
    rows: list[dict[str, Any]]  # a row may set "_style": "section" | "total"
    subtitle: str = ""
    totals: dict[str, Any] = field(default_factory=dict)

    def visible(self, show_values: bool) -> Report:
        keep = [c for c in self.columns if show_values or not c.sensitive]
        keys = {c.key for c in keep}
        return Report(
            self.title,
            keep,
            [{k: v for k, v in r.items() if k in keys or k == "_style"} for r in self.rows],
            self.subtitle,
            {k: v for k, v in self.totals.items() if k in keys},
        )


def _int(params, key):
    v = params.get(key)
    if v in (None, ""):
        return None
    try:
        return int(v)
    except ValueError as exc:
        raise ValidationError(f"{key} must be a number.") from exc


def _date(params, key):
    v = params.get(key)
    if not v:
        return None
    try:
        return dt.date.fromisoformat(v)
    except ValueError as exc:
        raise ValidationError(f"{key} must be YYYY-MM-DD.") from exc


def _sum(rows, key):
    return sum((Decimal(r[key]) for r in rows), ZERO)


# ------------------------------------------------------------------ reports


def stock_summary(params, _user=None) -> Report:
    """Finished fabric on hand by quality x colour: rolls, meters, kg, value."""
    wh = _int(params, "warehouse")
    rolls = FabricRoll.objects.filter(status=FabricRoll.Status.IN_STOCK)
    bal = StockBalance.objects.filter(variant__isnull=False)
    if wh:
        rolls, bal = rolls.filter(warehouse_id=wh), bal.filter(warehouse_id=wh)
    if q := _int(params, "quality"):
        rolls, bal = rolls.filter(variant__quality_id=q), bal.filter(variant__quality_id=q)
    if c := _int(params, "color"):
        rolls, bal = rolls.filter(variant__color_id=c), bal.filter(variant__color_id=c)

    values = {r["variant"]: r["v"] for r in bal.values("variant").annotate(v=Sum("value"))}
    agg = (
        rolls.values("variant", "variant__sku", "variant__quality__name", "variant__color__name")
        .annotate(n=Count("id"), m=Sum("length_m"), kg=Sum("weight_kg"))
        .order_by("variant__sku")
    )
    rows = []
    for a in agg:
        value = values.get(a["variant"], ZERO)
        rows.append(
            {
                "sku": a["variant__sku"],
                "quality": a["variant__quality__name"],
                "color": a["variant__color__name"],
                "rolls": a["n"],
                "meters": a["m"],
                "weight_kg": a["kg"],
                "value": value,
                "avg_cost": q2(value / a["m"]) if a["m"] else ZERO,
            }
        )
    totals = {
        "rolls": sum(r["rolls"] for r in rows),
        "meters": _sum(rows, "meters"),
        "weight_kg": _sum(rows, "weight_kg"),
        "value": _sum(rows, "value"),
    }
    return Report(
        "Fabric stock summary",
        [
            Col("sku", "SKU"),
            Col("quality", "Quality"),
            Col("color", "Color"),
            Col("rolls", "Rolls", "int"),
            Col("meters", "Meters", "qty"),
            Col("weight_kg", "Weight (kg)", "qty"),
            Col("value", "Value (NPR)", "money", True),
            Col("avg_cost", "Avg cost / m", "money", True),
        ],  # fmt: skip
        rows,
        f"As of {dt.date.today().isoformat()}",
        totals,
    )


def stock_by_loom(params, _user=None) -> Report:
    """Finished fabric in stock by loom x fabric type (quality + colour), with loom subtotals."""
    rolls = FabricRoll.objects.filter(status=FabricRoll.Status.IN_STOCK)
    if wh := _int(params, "warehouse"):
        rolls = rolls.filter(warehouse_id=wh)
    if lm := _int(params, "loom"):
        rolls = rolls.filter(loom_id=lm)
    if q := _int(params, "quality"):
        rolls = rolls.filter(variant__quality_id=q)
    agg = (
        rolls.values("loom__code", "variant__sku", "variant__quality__name", "variant__color__name")
        .annotate(n=Count("id"), m=Sum("length_m"), kg=Sum("weight_kg"))
        .order_by("loom__code", "variant__sku")
    )
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in agg:
        groups[a["loom__code"] or "No loom"].append(
            {
                "loom": a["loom__code"] or "No loom",
                "quality": a["variant__quality__name"],
                "color": a["variant__color__name"],
                "sku": a["variant__sku"],
                "rolls": a["n"],
                "meters": a["m"],
                "weight_kg": a["kg"],
            }
        )
    rows: list[dict[str, Any]] = []
    for loom_code, items in groups.items():
        rows.extend(items)
        if len(items) > 1:
            rows.append(
                {
                    "loom": f"{loom_code} total",
                    "rolls": sum(i["rolls"] for i in items),
                    "meters": _sum(items, "meters"),
                    "weight_kg": _sum(items, "weight_kg"),
                    "_style": "total",
                }
            )
    detail = [r for r in rows if r.get("_style") != "total"]
    totals = {
        "rolls": sum(r["rolls"] for r in detail),
        "meters": _sum(detail, "meters"),
        "weight_kg": _sum(detail, "weight_kg"),
    }
    return Report(
        "Fabric stock by loom",
        [
            Col("loom", "Loom"),
            Col("quality", "Fabric type"),
            Col("color", "Color"),
            Col("sku", "SKU"),
            Col("rolls", "Rolls", "int"),
            Col("meters", "Meters", "qty"),
            Col("weight_kg", "Weight (kg)", "qty"),
        ],
        rows,
        f"As of {dt.date.today().isoformat()}",
        totals,
    )


def roll_list(params, _user=None) -> Report:
    qs = FabricRoll.objects.select_related(
        "variant__quality", "variant__color", "loom", "warehouse"
    )
    status = params.get("status") or FabricRoll.Status.IN_STOCK
    if status != "all":
        qs = qs.filter(status=status)
    for key, lookup in [
        ("warehouse", "warehouse_id"), ("quality", "variant__quality_id"),
        ("color", "variant__color_id"), ("loom", "loom_id"), ("variant", "variant_id"),
    ]:  # fmt: skip
        if (v := _int(params, key)) is not None:
            qs = qs.filter(**{lookup: v})
    if g := params.get("grade"):
        qs = qs.filter(grade=g)
    today = dt.date.today()
    rows = [
        {
            "roll_no": r.roll_no,
            "sku": r.variant.sku,
            "quality": r.variant.quality.name,
            "color": r.variant.color.name,
            "loom": r.loom.code if r.loom else "",
            "grade": r.grade,
            "warehouse": r.warehouse.code,
            "produced_date": r.produced_date,
            "age_days": (today - r.produced_date).days,
            "length_m": r.length_m,
            "weight_kg": r.weight_kg,
            "status": r.status,
        }  # fmt: skip
        for r in qs.order_by("produced_date", "roll_no")
    ]
    return Report(
        "Roll-wise stock list",
        [
            Col("roll_no", "Roll no"),
            Col("sku", "SKU"),
            Col("quality", "Quality"),
            Col("color", "Color"),
            Col("loom", "Loom"),
            Col("grade", "Grade"),
            Col("warehouse", "Warehouse"),
            Col("produced_date", "Produced", "date"),
            Col("age_days", "Age (days)", "int"),
            Col("length_m", "Length (m)", "qty"),
            Col("weight_kg", "Weight (kg)", "qty"),
            Col("status", "Status"),
        ],  # fmt: skip
        rows,
        f"{len(rows)} rolls",
        {"length_m": _sum(rows, "length_m"), "weight_kg": _sum(rows, "weight_kg")},
    )


def raw_material_stock(params, _user=None) -> Report:
    wh = _int(params, "warehouse")
    bal = StockBalance.objects.filter(raw_material__isnull=False)
    if wh:
        bal = bal.filter(warehouse_id=wh)
    totals_by = {
        b["raw_material"]: b
        for b in bal.values("raw_material").annotate(q=Sum("qty"), v=Sum("value"))
    }
    mats = RawMaterial.objects.filter(is_active=True).select_related("unit").order_by("code")
    if t := params.get("type"):
        mats = mats.filter(type=t)
    rows = []
    for m in mats:
        b = totals_by.get(m.pk, {"q": ZERO, "v": ZERO})
        qty, val = b["q"] or ZERO, b["v"] or ZERO
        rows.append(
            {
                "code": m.code, "name": m.name, "type": m.type, "unit": m.unit.code,
                "qty": qty, "avg_cost": q2(val / qty) if qty else ZERO, "value": val,
                "reorder_level": m.reorder_level,
                "low": "LOW" if m.reorder_level and qty <= m.reorder_level else "",
            }
        )  # fmt: skip
    return Report(
        "Raw material stock",
        [
            Col("code", "Code"),
            Col("name", "Name"),
            Col("type", "Type"),
            Col("unit", "Unit"),
            Col("qty", "Qty", "qty"),
            Col("avg_cost", "Avg cost", "money", True),
            Col("value", "Value (NPR)", "money", True),
            Col("reorder_level", "Reorder level", "qty"),
            Col("low", "Alert"),
        ],  # fmt: skip
        rows,
        f"As of {dt.date.today().isoformat()}",
        {"value": _sum(rows, "value")},
    )


def yarn_stock(params, _user=None) -> Report:
    """Yarn on hand by kind (name, count) and color."""
    bal = StockBalance.objects.filter(raw_material__type=RawMaterial.Type.YARN)
    if wh := _int(params, "warehouse"):
        bal = bal.filter(warehouse_id=wh)
    by = {
        b["raw_material"]: b
        for b in bal.values("raw_material").annotate(q=Sum("qty"), v=Sum("value"))
    }
    mats = RawMaterial.objects.filter(is_active=True, type=RawMaterial.Type.YARN)
    mats = mats.select_related("unit", "color").order_by("name", "color__name")
    if c := _int(params, "color"):
        mats = mats.filter(color_id=c)
    rows = []
    for m in mats:
        b = by.get(m.pk, {"q": ZERO, "v": ZERO})
        qty, val = b["q"] or ZERO, b["v"] or ZERO
        rows.append(
            {
                "name": m.name, "count": m.count_denier, "color": m.color.name if m.color else "",
                "company": m.company, "unit": m.unit.code, "qty": qty, "avg_cost": q2(val / qty) if qty else ZERO,
                "value": val,
                "low": "LOW" if m.reorder_level and qty <= m.reorder_level else "",
            }
        )  # fmt: skip
    return Report(
        "Yarn stock",
        [
            Col("name", "Yarn"),
            Col("count", "Count / denier"),
            Col("color", "Color"),
            Col("company", "Company"),
            Col("unit", "Unit"),
            Col("qty", "In stock", "qty"),
            Col("avg_cost", "Avg cost / unit", "money", True),
            Col("value", "Value (NPR)", "money", True),
            Col("low", "Alert"),
        ],  # fmt: skip
        rows,
        f"As of {dt.date.today().isoformat()}",
        {"qty": _sum(rows, "qty"), "value": _sum(rows, "value")},
    )


def stock_ledger(params, _user=None) -> Report:
    """Movement history of one item with running balance (opening row for date_from)."""
    item_type, item_id = params.get("item_type"), _int(params, "item_id")
    if item_type not in ("raw_material", "variant") or item_id is None:
        raise ValidationError("Choose an item (item_type and item_id).")
    qs = StockMovement.objects.filter(**{f"{item_type}_id": item_id}).select_related("warehouse")
    if wh := _int(params, "warehouse"):
        qs = qs.filter(warehouse_id=wh)
    d_from, d_to = _date(params, "date_from"), _date(params, "date_to")
    opening_qty = opening_val = ZERO
    if d_from:
        prior = qs.filter(date__lt=d_from).aggregate(
            qi=Sum("qty_in"), qo=Sum("qty_out"),
            vi=Sum("value", filter=Q(qty_in__gt=0)), vo=Sum("value", filter=Q(qty_out__gt=0)),
        )  # fmt: skip
        opening_qty = (prior["qi"] or ZERO) - (prior["qo"] or ZERO)
        opening_val = (prior["vi"] or ZERO) - (prior["vo"] or ZERO)
        qs = qs.filter(date__gte=d_from)
    if d_to:
        qs = qs.filter(date__lte=d_to)

    rows: list[dict[str, Any]] = []
    run = opening_qty
    if d_from:
        rows.append({"date": d_from, "type": "OPENING BALANCE", "ref_no": "", "warehouse": "",
                     "qty_in": None, "qty_out": None, "balance": run, "rate": None,
                     "value": opening_val})  # fmt: skip
    t_in = t_out = ZERO
    for m in qs.order_by("date", "id"):
        run += m.qty_in - m.qty_out
        t_in, t_out = t_in + m.qty_in, t_out + m.qty_out
        rows.append(
            {
                "date": m.date,
                "type": ("Reversal: " if m.is_reversal else "") + m.get_movement_type_display(),
                "ref_no": m.ref_no, "warehouse": m.warehouse.code,
                "qty_in": m.qty_in or None, "qty_out": m.qty_out or None,
                "balance": run, "rate": m.rate, "value": m.value,
            }
        )  # fmt: skip
    name = (
        str(RawMaterial.objects.filter(pk=item_id).first() or "")
        if item_type == "raw_material"
        else str(FabricVariant.objects.filter(pk=item_id).first() or "")
    )
    return Report(
        f"Stock ledger - {name}",
        [
            Col("date", "Date", "date"),
            Col("type", "Type"),
            Col("ref_no", "Reference"),
            Col("warehouse", "Warehouse"),
            Col("qty_in", "In", "qty"),
            Col("qty_out", "Out", "qty"),
            Col("balance", "Balance", "qty"),
            Col("rate", "Rate", "money", True),
            Col("value", "Value", "money", True),
        ],  # fmt: skip
        rows,
        f"{d_from or 'start'} to {d_to or 'today'}",
        {"qty_in": t_in, "qty_out": t_out, "balance": run},
    )


def low_stock(params, _user=None) -> Report:
    rows: list[dict[str, Any]] = []
    fabric = {
        b["variant"]: b["q"]
        for b in StockBalance.objects.filter(variant__isnull=False)
        .values("variant")
        .annotate(q=Sum("qty"))
    }
    for v in FabricVariant.objects.filter(is_active=True, reorder_level_m__gt=0).select_related(
        "quality", "color"
    ):
        qty = fabric.get(v.pk, ZERO)
        if qty <= v.reorder_level_m:
            name = f"{v.quality.name} / {v.color.name}"
            rows.append(
                {
                    "kind": "Fabric",
                    "code": v.sku,
                    "name": name,
                    "on_hand": qty,
                    "reorder_level": v.reorder_level_m,
                    "shortfall": v.reorder_level_m - qty,
                    "unit": "m",
                }  # fmt: skip
            )
    mats = {
        b["raw_material"]: b["q"]
        for b in StockBalance.objects.filter(raw_material__isnull=False)
        .values("raw_material")
        .annotate(q=Sum("qty"))
    }
    for m in RawMaterial.objects.filter(is_active=True, reorder_level__gt=0).select_related("unit"):
        qty = mats.get(m.pk, ZERO)
        if qty <= m.reorder_level:
            rows.append({"kind": "Raw material", "code": m.code, "name": m.name, "on_hand": qty,
                         "reorder_level": m.reorder_level, "shortfall": m.reorder_level - qty,
                         "unit": m.unit.code})  # fmt: skip
    return Report(
        "Low stock / reorder",
        [
            Col("kind", "Type"),
            Col("code", "Code"),
            Col("name", "Name"),
            Col("unit", "Unit"),
            Col("on_hand", "On hand", "qty"),
            Col("reorder_level", "Reorder level", "qty"),
            Col("shortfall", "Shortfall", "qty"),
        ],  # fmt: skip
        rows,
        f"{len(rows)} items at or below reorder level",
    )


BUCKETS = [("b0_30", "0-30 days", 0, 30), ("b31_60", "31-60 days", 31, 60),
           ("b61_90", "61-90 days", 61, 90), ("b90", "90+ days", 91, 10**6)]  # fmt: skip


def stock_ageing(params, _user=None) -> Report:
    """Fabric on hand by age bucket (meters). The 90+ column is the slow-moving stock."""
    today = dt.date.today()
    qs = FabricRoll.objects.filter(status=FabricRoll.Status.IN_STOCK).select_related(
        "variant__quality", "variant__color"
    )
    if wh := _int(params, "warehouse"):
        qs = qs.filter(warehouse_id=wh)
    acc: dict[int, dict[str, Any]] = defaultdict(
        lambda: {k: ZERO for k, *_ in BUCKETS} | {"oldest": 0}
    )
    meta: dict[int, tuple[str, str, str]] = {}
    for r in qs:
        age = (today - r.produced_date).days
        for key, _label, lo, hi in BUCKETS:
            if lo <= age <= hi:
                acc[r.variant_id][key] += r.length_m
        acc[r.variant_id]["oldest"] = max(acc[r.variant_id]["oldest"], age)
        meta[r.variant_id] = (r.variant.sku, r.variant.quality.name, r.variant.color.name)
    rows = []
    for vid, a in sorted(acc.items(), key=lambda kv: meta[kv[0]][0]):
        sku, qual, col = meta[vid]
        total = sum((a[k] for k, *_ in BUCKETS), ZERO)
        rows.append(
            {
                "sku": sku,
                "quality": qual,
                "color": col,
                **{k: a[k] for k, *_ in BUCKETS},
                "total": total,
                "oldest": a["oldest"],
            }  # fmt: skip
        )
    return Report(
        "Stock ageing (meters)",
        [
            Col("sku", "SKU"),
            Col("quality", "Quality"),
            Col("color", "Color"),
            *[Col(k, label, "qty") for k, label, *_ in BUCKETS],
            Col("total", "Total (m)", "qty"),
            Col("oldest", "Oldest (days)", "int"),
        ],  # fmt: skip
        rows,
        f"As of {today.isoformat()}",
        {**{k: _sum(rows, k) for k, *_ in BUCKETS}, "total": _sum(rows, "total")},
    )


META = {  # slug: (title, group, allowed roles; None = everyone with the reports module)
    "stock-summary": ("Fabric stock summary", "Inventory", None),
    "stock-by-loom": ("Fabric stock by loom", "Inventory", None),
    "roll-list": ("Roll-wise stock list", "Inventory", None),
    "yarn-stock": ("Yarn stock", "Inventory", None),
    "raw-material-stock": ("Raw material stock", "Inventory", None),
    "stock-ledger": ("Stock ledger / item movement", "Inventory", None),
    "low-stock": ("Low stock / reorder", "Inventory", None),
    "stock-ageing": ("Slow-moving / ageing stock", "Inventory", None),
}

REGISTRY = {
    "stock-summary": stock_summary,
    "stock-by-loom": stock_by_loom,
    "roll-list": roll_list,
    "yarn-stock": yarn_stock,
    "raw-material-stock": raw_material_stock,
    "stock-ledger": stock_ledger,
    "low-stock": low_stock,
    "stock-ageing": stock_ageing,
}
