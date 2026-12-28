"""Production reports. Only confirmed entries count. Default period: this month to date."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Any

from django.db.models import Avg, Count, Sum
from django.db.models.functions import TruncMonth

from apps.core.money import ZERO, q2
from apps.inventory.models import FabricRoll
from apps.masters.models import Loom
from apps.production.models import LoomMaintenanceLog, ProductionEntry, ProductionYarnLine

from .inventory import Col, Report, _date, _int, _sum

CONFIRMED = ProductionEntry.Status.CONFIRMED


def _range(params) -> tuple[dt.date, dt.date]:
    today = dt.date.today()
    d_from = _date(params, "date_from") or today.replace(day=1)
    d_to = _date(params, "date_to") or today
    return d_from, d_to


def _entries(params):
    d_from, d_to = _range(params)
    qs = ProductionEntry.objects.filter(status=CONFIRMED, date__gte=d_from, date__lte=d_to)
    if loom := _int(params, "loom"):
        qs = qs.filter(loom_id=loom)
    if shift := params.get("shift"):
        qs = qs.filter(shift=shift)
    if quality := _int(params, "quality"):
        qs = qs.filter(variant__quality_id=quality)
    return qs, f"{d_from} to {d_to}"


def production_daily(params, _user=None) -> Report:
    qs, period = _entries(params)
    entries = qs.select_related("loom", "variant", "operator").annotate(n_rolls=Count("rolls"))
    rows = [
        {
            "date": e.date,
            "loom": e.loom.code,
            "shift": e.get_shift_display(),
            "operator": e.operator.name if e.operator else "",
            "fabric": e.variant.sku,
            "rolls": e.n_rolls,
            "meters": e.meters_produced,
            "efficiency": e.efficiency_pct,
            "number": e.number,
        }  # fmt: skip
        for e in entries.order_by("date", "loom__code", "shift")
    ]
    return Report(
        "Daily production per loom",
        [
            Col("date", "Date", "date"),
            Col("loom", "Loom"),
            Col("shift", "Shift"),
            Col("operator", "Operator"),
            Col("fabric", "Fabric"),
            Col("rolls", "Rolls", "int"),
            Col("meters", "Meters", "qty"),
            Col("efficiency", "Efficiency %", "qty"),
            Col("number", "Entry"),
        ],  # fmt: skip
        rows,
        period,
        {"rolls": sum(r["rolls"] for r in rows), "meters": _sum(rows, "meters")},
    )


def production_monthly(params, _user=None) -> Report:
    qs, period = _entries(params)
    agg = (
        qs.annotate(month=TruncMonth("date"))
        .values("month", "loom__code")
        .annotate(shifts=Count("id"), meters=Sum("meters_produced"), eff=Avg("efficiency_pct"))
        .order_by("month", "loom__code")
    )
    rows = [
        {
            "month": a["month"].strftime("%Y-%m"),
            "loom": a["loom__code"],
            "shifts": a["shifts"],
            "meters": a["meters"],
            "per_shift": q2(a["meters"] / a["shifts"]),
            "efficiency": q2(a["eff"]) if a["eff"] is not None else None,
        }  # fmt: skip
        for a in agg
    ]
    return Report(
        "Monthly production per loom",
        [
            Col("month", "Month"),
            Col("loom", "Loom"),
            Col("shifts", "Shifts", "int"),
            Col("meters", "Meters", "qty"),
            Col("per_shift", "Meters / shift", "qty"),
            Col("efficiency", "Avg efficiency %", "qty"),
        ],  # fmt: skip
        rows,
        period,
        {"shifts": sum(r["shifts"] for r in rows), "meters": _sum(rows, "meters")},
    )


def loom_efficiency(params, _user=None) -> Report:
    """Output, efficiency and downtime (production + maintenance) for every active loom."""
    d_from, d_to = _range(params)
    qs, period = _entries(params)
    by_loom = {
        a["loom"]: a
        for a in qs.values("loom").annotate(
            shifts=Count("id"),
            meters=Sum("meters_produced"),
            eff=Avg("efficiency_pct"),
            down=Sum("downtime_minutes"),
        )
    }
    maint = {
        a["loom"]: a
        for a in LoomMaintenanceLog.objects.filter(is_active=True, date__gte=d_from, date__lte=d_to)
        .values("loom")
        .annotate(n=Count("id"), down=Sum("downtime_minutes"), cost=Sum("cost"))
    }
    looms = Loom.objects.filter(is_active=True).order_by("code")
    if loom := _int(params, "loom"):
        looms = looms.filter(pk=loom)
    rows = []
    for lm in looms:
        p = by_loom.get(lm.pk, {})
        m = maint.get(lm.pk, {})
        shifts, meters = p.get("shifts", 0), p.get("meters") or ZERO
        down = (p.get("down") or 0) + (m.get("down") or 0)
        rows.append(
            {
                "loom": lm.code, "status": lm.get_status_display(), "shifts": shifts,
                "meters": meters, "per_shift": q2(meters / shifts) if shifts else ZERO,
                "efficiency": q2(p["eff"]) if p.get("eff") is not None else None,
                "downtime_min": p.get("down") or 0, "maint_events": m.get("n", 0),
                "maint_min": m.get("down") or 0, "downtime_hours": q2(Decimal(down) / 60),
                "maint_cost": m.get("cost") or ZERO,
            }
        )  # fmt: skip
    return Report(
        "Loom efficiency and downtime",
        [
            Col("loom", "Loom"),
            Col("status", "Status"),
            Col("shifts", "Shifts", "int"),
            Col("meters", "Meters", "qty"),
            Col("per_shift", "Meters / shift", "qty"),
            Col("efficiency", "Avg efficiency %", "qty"),
            Col("downtime_min", "Production downtime (min)", "int"),
            Col("maint_events", "Maintenance jobs", "int"),
            Col("maint_min", "Maintenance downtime (min)", "int"),
            Col("downtime_hours", "Total downtime (h)", "qty"),
            Col("maint_cost", "Maintenance cost (NPR)", "money", True),
        ],  # fmt: skip
        rows,
        period,
        {
            "shifts": sum(r["shifts"] for r in rows),
            "meters": _sum(rows, "meters"),
            "downtime_min": sum(r["downtime_min"] for r in rows),
            "maint_events": sum(r["maint_events"] for r in rows),
            "maint_min": sum(r["maint_min"] for r in rows),
            "downtime_hours": _sum(rows, "downtime_hours"),
            "maint_cost": _sum(rows, "maint_cost"),
        },
    )


def yarn_consumption(params, _user=None) -> Report:
    """Yarn used versus fabric woven, by quality: kg of yarn per meter and its cost."""
    qs, period = _entries(params)
    meters = {
        a["variant__quality__name"]: a["m"]
        for a in qs.values("variant__quality__name").annotate(m=Sum("meters_produced"))
    }
    cost = {
        a["variant__quality__name"]: a["c"]
        for a in qs.values("variant__quality__name").annotate(c=Sum("yarn_cost"))
    }
    kg = {
        a["entry__variant__quality__name"]: a["kg"]
        for a in ProductionYarnLine.objects.filter(entry__in=qs)
        .values("entry__variant__quality__name")
        .annotate(kg=Sum("qty_kg"))
    }
    rows = []
    for name in sorted(meters):
        m, y, c = meters[name] or ZERO, kg.get(name) or ZERO, cost.get(name) or ZERO
        rows.append(
            {
                "quality": name, "meters": m, "yarn_kg": y,
                "kg_per_m": (y / m).quantize(Decimal("0.0001")) if m else ZERO,
                "yarn_cost": c, "cost_per_m": q2(c / m) if m else ZERO,
            }
        )  # fmt: skip
    tm, ty, tc = _sum(rows, "meters"), _sum(rows, "yarn_kg"), _sum(rows, "yarn_cost")
    return Report(
        "Yarn consumption vs fabric output",
        [
            Col("quality", "Quality"),
            Col("meters", "Fabric (m)", "qty"),
            Col("yarn_kg", "Yarn used (kg)", "qty"),
            Col("kg_per_m", "Kg yarn / m", "qty"),
            Col("yarn_cost", "Yarn cost (NPR)", "money", True),
            Col("cost_per_m", "Cost / m", "money", True),
        ],  # fmt: skip
        rows,
        period,
        {
            "meters": tm,
            "yarn_kg": ty,
            "yarn_cost": tc,
            "kg_per_m": (ty / tm).quantize(Decimal("0.0001")) if tm else ZERO,
            "cost_per_m": q2(tc / tm) if tm else ZERO,
        },  # fmt: skip
    )


def quality_grades(params, _user=None) -> Report:
    """Meters woven by grade (A / B / Reject) and each grade's share, by quality."""
    d_from, d_to = _range(params)
    rolls = FabricRoll.objects.filter(
        production_entry__status=CONFIRMED, produced_date__gte=d_from, produced_date__lte=d_to
    ).exclude(status=FabricRoll.Status.VOID)
    if loom := _int(params, "loom"):
        rolls = rolls.filter(loom_id=loom)
    if quality := _int(params, "quality"):
        rolls = rolls.filter(variant__quality_id=quality)
    agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"n": 0, "A": ZERO, "B": ZERO, "REJECT": ZERO}
    )
    for r in rolls.values("variant__quality__name", "grade").annotate(
        n=Count("id"), m=Sum("length_m")
    ):
        a = agg[r["variant__quality__name"]]
        a["n"] += r["n"]
        a[r["grade"]] += r["m"]

    def pct(part: Decimal, whole: Decimal) -> Decimal:
        return q2(part * 100 / whole) if whole else ZERO

    rows = []
    for name in sorted(agg):
        a = agg[name]
        tot = a["A"] + a["B"] + a["REJECT"]
        rows.append(
            {
                "quality": name, "rolls": a["n"], "total": tot, "a_m": a["A"], "b_m": a["B"],
                "r_m": a["REJECT"], "a_pct": pct(a["A"], tot), "b_pct": pct(a["B"], tot),
                "r_pct": pct(a["REJECT"], tot),
            }
        )  # fmt: skip
    tot = _sum(rows, "total")
    totals = {
        "rolls": sum(r["rolls"] for r in rows),
        "total": tot,
        "a_m": _sum(rows, "a_m"),
        "b_m": _sum(rows, "b_m"),
        "r_m": _sum(rows, "r_m"),
    }
    totals |= {"a_pct": pct(totals["a_m"], tot), "b_pct": pct(totals["b_m"], tot),
               "r_pct": pct(totals["r_m"], tot)}  # fmt: skip
    return Report(
        "Quality grade summary",
        [
            Col("quality", "Quality"),
            Col("rolls", "Rolls", "int"),
            Col("total", "Total (m)", "qty"),
            Col("a_m", "Grade A (m)", "qty"),
            Col("b_m", "Grade B (m)", "qty"),
            Col("r_m", "Reject (m)", "qty"),
            Col("a_pct", "A %", "qty"),
            Col("b_pct", "B %", "qty"),
            Col("r_pct", "Reject %", "qty"),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
        totals,
    )


META = {
    "production-daily": ("Daily production per loom", "Production", None),
    "production-monthly": ("Monthly production per loom", "Production", None),
    "loom-efficiency": ("Loom efficiency and downtime", "Production", None),
    "yarn-consumption": ("Yarn consumption vs output", "Production", None),
    "quality-grades": ("Quality grade summary", "Production", None),
}

REGISTRY = {
    "production-daily": production_daily,
    "production-monthly": production_monthly,
    "loom-efficiency": loom_efficiency,
    "yarn-consumption": yarn_consumption,
    "quality-grades": quality_grades,
}
