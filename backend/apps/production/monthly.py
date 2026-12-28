"""Monthly production, counted from fabric rolls made (production entries) or added on a card."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError

from apps.core import bsdate
from apps.core.money import ZERO
from apps.inventory.models import FabricRoll

BS_MONTHS = ["Baisakh", "Jestha", "Ashadh", "Shrawan", "Bhadra", "Ashwin", "Kartik", "Mangsir",
             "Poush", "Magh", "Falgun", "Chaitra"]  # fmt: skip
AD_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
GROUPS = ("total", "loom", "quality")
COUNTED = (FabricRoll.Origin.PRODUCTION, FabricRoll.Origin.ADDED)


def _bs_month(d: dt.date) -> tuple[dt.date, dt.date, str]:
    b = bsdate.ad_to_bs(d)
    start = bsdate.bs_to_ad(b.year, b.month, 1)
    ny, nm = (b.year + 1, 1) if b.month == 12 else (b.year, b.month + 1)
    return (
        start,
        bsdate.bs_to_ad(ny, nm, 1) - dt.timedelta(days=1),
        f"{BS_MONTHS[b.month - 1]} {b.year}",
    )


def _ad_month(d: dt.date) -> tuple[dt.date, dt.date, str]:
    start = d.replace(day=1)
    nxt = (start + dt.timedelta(days=32)).replace(day=1)
    return start, nxt - dt.timedelta(days=1), f"{AD_MONTHS[d.month - 1]} {d.year}"


def month_windows(today: dt.date, n: int, calendar: str) -> list[tuple[dt.date, dt.date, str]]:
    """The last `n` months (oldest first), the current month included."""
    month = _bs_month if calendar == "bs" else _ad_month
    out = []
    cursor = today
    for _ in range(n):
        start, end, label = month(cursor)
        out.append((start, end, label))
        cursor = start - dt.timedelta(days=1)
    return out[::-1]


def monthly_production(*, calendar: str = "bs", months: int = 12, group: str = "total",
                       today: dt.date | None = None) -> dict[str, Any]:  # fmt: skip
    if calendar not in ("bs", "ad") or group not in GROUPS or not 1 <= months <= 36:
        raise ValidationError("Invalid calendar, group or number of months.")
    today = today or dt.date.today()
    windows = month_windows(today, months, calendar)
    rolls = (
        FabricRoll.objects.filter(
            origin__in=COUNTED, produced_date__gte=windows[0][0], produced_date__lte=windows[-1][1]
        )
        .exclude(status=FabricRoll.Status.VOID)
        .select_related("loom", "variant__quality")
    )
    data: dict[int, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    counts: dict[int, int] = defaultdict(int)
    names: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in rolls:
        i = next(i for i, (s, e, _) in enumerate(windows) if s <= r.produced_date <= e)
        key = (
            "Total" if group == "total"
            else (r.loom.name or r.loom.code) if group == "loom" and r.loom
            else "No loom" if group == "loom"
            else r.variant.quality.name
        )  # fmt: skip
        data[i][key] += r.length_m
        names[key] += r.length_m
        counts[i] += 1
    rows = [
        {
            "label": label,
            "date_from": s,
            "date_to": e,
            "meters": sum(data[i].values(), ZERO),
            "rolls": counts[i],
            "parts": {k: v for k, v in data[i].items()},
        }  # fmt: skip
        for i, (s, e, label) in enumerate(windows)
    ]
    ordered = sorted(names, key=lambda k: -names[k])
    return {"calendar": calendar, "group": group, "names": ordered, "months": rows,
            "totals": {"meters": sum((r["meters"] for r in rows), ZERO),
                       "rolls": sum(r["rolls"] for r in rows)}}  # fmt: skip
