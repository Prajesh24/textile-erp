"""Role-aware dashboard. Each section is only built (and only sent) for roles allowed to see it.

"This month" and the month-wise chart follow the Bikram Sambat calendar (Shrawan first), and the
fiscal year runs Shrawan to Ashadh, like the books.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Any

from django.db.models import Count, Sum

from apps.accounting.models import Account, JournalLine
from apps.accounts_users.permissions import can_see_values
from apps.accounts_users.roles import Role
from apps.core import bsdate
from apps.core import services as core
from apps.core.money import ZERO
from apps.inventory.models import FabricRoll, StockBalance
from apps.masters.models import Loom
from apps.production.models import ProductionEntry
from apps.purchases.models import PurchaseInvoice
from apps.sales.models import SalesInvoice, SalesReturn

from . import inventory as inv_reports

BS_MONTHS = ["Baisakh", "Jestha", "Ashadh", "Shrawan", "Bhadra", "Ashwin", "Kartik", "Mangsir",
             "Poush", "Magh", "Falgun", "Chaitra"]  # fmt: skip
# BS month number (1..12, Baisakh=1) -> name index; Shrawan = month 4
SECTION_ROLES: dict[str, set[str]] = {
    "production": {Role.ADMIN, Role.PRODUCTION},
    "stock": {Role.ADMIN, Role.STORE, Role.PRODUCTION, Role.ACCOUNTANT, Role.SALES},
    "low_stock": {Role.ADMIN, Role.STORE, Role.PRODUCTION, Role.ACCOUNTANT, Role.SALES},
    "sales": {Role.ADMIN, Role.ACCOUNTANT, Role.SALES},
    "receivables": {Role.ADMIN, Role.ACCOUNTANT, Role.SALES},
    "payables": {Role.ADMIN, Role.ACCOUNTANT},
    "cash_bank": {Role.ADMIN, Role.ACCOUNTANT},
    "profit": {Role.ADMIN, Role.ACCOUNTANT},
}


def bs_month_bounds(d: dt.date) -> tuple[dt.date, dt.date, str]:
    b = bsdate.ad_to_bs(d)
    start = bsdate.bs_to_ad(b.year, b.month, 1)
    ny, nm = (b.year + 1, 1) if b.month == 12 else (b.year, b.month + 1)
    return (
        start,
        bsdate.bs_to_ad(ny, nm, 1) - dt.timedelta(days=1),
        f"{BS_MONTHS[b.month - 1]} {b.year}",
    )


def net_sales(d_from: dt.date, d_to: dt.date) -> Decimal:
    """Taxable sales less credit notes."""
    inv = SalesInvoice.objects.filter(status="posted", date__gte=d_from, date__lte=d_to)
    ret = SalesReturn.objects.filter(status="posted", date__gte=d_from, date__lte=d_to)
    return (inv.aggregate(t=Sum("taxable_amount"))["t"] or ZERO) - (
        ret.aggregate(t=Sum("taxable_amount"))["t"] or ZERO
    )


def _production(today: dt.date) -> dict[str, Any]:
    done = {
        r["loom"]: r
        for r in ProductionEntry.objects.filter(date=today, status="confirmed")
        .values("loom")
        .annotate(m=Sum("meters_produced"), n=Count("id"))
    }
    looms = [
        {"code": lm.code, "status": lm.status, "meters": done.get(lm.pk, {}).get("m") or ZERO}
        for lm in Loom.objects.filter(is_active=True).order_by("code")
    ]
    counts: dict[str, int] = defaultdict(int)
    for lm in looms:
        counts[lm["status"]] += 1
    return {
        "date": today, "meters_today": sum((lm["meters"] for lm in looms), ZERO),
        "shifts_today": sum(r["n"] for r in done.values()), "looms": looms, "status_counts": dict(counts),
    }  # fmt: skip


def _stock(show_value: bool) -> dict[str, Any]:
    rolls = FabricRoll.objects.filter(status="in_stock")
    tot = rolls.aggregate(n=Count("id"), m=Sum("length_m"))
    top = list(
        rolls.values("variant__sku", "variant__quality__name", "variant__color__name")
        .annotate(m=Sum("length_m"), n=Count("id"))
        .order_by("-m")[:5]
    )
    by_q = list(
        rolls.values("variant__quality__name").annotate(m=Sum("length_m")).order_by("-m")[:5]
    )
    by_c = list(rolls.values("variant__color__name").annotate(m=Sum("length_m")).order_by("-m")[:5])
    out: dict[str, Any] = {
        "rolls": tot["n"], "meters": tot["m"] or ZERO,
        "top_variants": [{"sku": t["variant__sku"], "quality": t["variant__quality__name"],
                          "color": t["variant__color__name"], "meters": t["m"], "rolls": t["n"]} for t in top],
        "top_qualities": [{"name": t["variant__quality__name"], "meters": t["m"]} for t in by_q],
        "top_colors": [{"name": t["variant__color__name"], "meters": t["m"]} for t in by_c],
    }  # fmt: skip
    if show_value:
        out["value"] = (
            StockBalance.objects.filter(variant__isnull=False).aggregate(t=Sum("value"))["t"]
            or ZERO
        )
    return out


def _low_stock() -> dict[str, Any]:
    rep = inv_reports.low_stock({})
    return {"count": len(rep.rows), "items": rep.rows[:6]}


def _sales(today: dt.date) -> dict[str, Any]:
    m_start, m_end, m_label = bs_month_bounds(today)
    fy = core.get_or_create_fiscal_year(today)
    start_year = bsdate.fiscal_year_start_bs_year(today)
    monthly = []
    for i in range(12):
        bm = 4 + i
        y = start_year if bm <= 12 else start_year + 1
        bm = bm if bm <= 12 else bm - 12
        s, e, _ = bs_month_bounds(bsdate.bs_to_ad(y, bm, 1))
        monthly.append(
            {"label": BS_MONTHS[bm - 1], "sales": net_sales(s, e) if s <= today else ZERO}
        )
    return {
        "today": net_sales(today, today), "month": net_sales(m_start, m_end), "month_label": m_label,
        "fiscal_year": net_sales(fy.start_date, fy.end_date), "fiscal_year_label": fy.label,
        "invoices_today": SalesInvoice.objects.filter(status="posted", date=today).count(),
        "monthly": monthly,
    }  # fmt: skip


def _receivables(today: dt.date) -> dict[str, Any]:
    open_inv = [
        i
        for i in SalesInvoice.objects.filter(status="posted").select_related("customer")
        if i.outstanding > 0
    ]
    overdue: dict[str, dict] = {}
    for i in open_inv:
        if i.due_date and i.due_date < today:
            o = overdue.setdefault(
                i.customer.name, {"customer": i.customer.name, "amount": ZERO, "oldest_days": 0}
            )
            o["amount"] += i.outstanding
            o["oldest_days"] = max(o["oldest_days"], (today - i.due_date).days)
    top = sorted(overdue.values(), key=lambda o: -o["amount"])
    return {
        "outstanding": sum((i.outstanding for i in open_inv), ZERO),
        "overdue_total": sum((o["amount"] for o in top), ZERO),
        "overdue_customers": top[:5], "overdue_count": len(top),
    }  # fmt: skip


def _payables(today: dt.date) -> dict[str, Any]:
    open_inv = [
        i
        for i in PurchaseInvoice.objects.filter(status="posted").select_related("supplier")
        if i.outstanding > 0
    ]
    due = [i for i in open_inv if i.due_date and i.due_date <= today + dt.timedelta(days=7)]
    soon = sorted(due, key=lambda i: i.due_date)[:5]
    return {
        "outstanding": sum((i.outstanding for i in open_inv), ZERO),
        "due_total": sum((i.outstanding for i in due), ZERO),
        "due_invoices": [{"supplier": i.supplier.name, "number": i.number, "due_date": i.due_date,
                          "amount": i.outstanding, "overdue": i.due_date < today} for i in soon],
    }  # fmt: skip


def _cash_bank() -> dict[str, Any]:
    accounts = []
    for a in Account.objects.filter(is_cash_bank=True, is_active=True).order_by("code"):
        t = JournalLine.objects.filter(account=a).aggregate(d=Sum("debit"), c=Sum("credit"))
        accounts.append({"name": a.name, "balance": (t["d"] or ZERO) - (t["c"] or ZERO)})
    return {"accounts": accounts, "total": sum((a["balance"] for a in accounts), ZERO)}


def _profit(today: dt.date) -> dict[str, Any]:
    start, end, label = bs_month_bounds(today)
    lines = JournalLine.objects.filter(date__gte=start, date__lte=end)

    def bal(key: str, credit: bool) -> Decimal:
        t = lines.filter(account__system_key=key).aggregate(d=Sum("debit"), c=Sum("credit"))
        return (
            ((t["c"] or ZERO) - (t["d"] or ZERO))
            if credit
            else ((t["d"] or ZERO) - (t["c"] or ZERO))
        )

    sales = bal("SALES", True) + bal("SALES_RETURN", True)  # returns carry a debit balance
    cogs = bal("COGS", False)
    return {
        "month_label": label, "sales": sales, "cogs": cogs, "gross_profit": sales - cogs,
        "margin_pct": ((sales - cogs) * 100 / sales).quantize(Decimal("0.01")) if sales else ZERO,
    }  # fmt: skip


def build_dashboard(user, today: dt.date | None = None) -> dict[str, Any]:
    today = today or dt.date.today()
    role = Role.ADMIN if user.is_superuser else user.role
    show_value = can_see_values(user)
    builders = {
        "production": lambda: _production(today),
        "stock": lambda: _stock(show_value),
        "low_stock": _low_stock,
        "sales": lambda: _sales(today),
        "receivables": lambda: _receivables(today),
        "payables": lambda: _payables(today),
        "cash_bank": _cash_bank,
        "profit": lambda: _profit(today),
    }
    sections = {name: fn() for name, fn in builders.items() if role in SECTION_ROLES[name]}
    return {
        "role": role, "today": today, "today_bs": bsdate.format_bs(today),
        "fiscal_year": core.get_or_create_fiscal_year(today).label, "sections": sections,
    }  # fmt: skip
