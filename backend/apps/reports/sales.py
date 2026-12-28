"""Sales and receivables reports. Only posted documents count."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db.models import Count, Sum

from apps.accounting.models import JournalEntry, JournalLine
from apps.accounting.services import account_by_key
from apps.core.money import ZERO, q2
from apps.masters.models import Customer
from apps.sales.models import (
    CustomerReceipt,
    InvoiceRoll,
    ReceiptAllocation,
    SalesInvoice,
    SalesInvoiceLine,
    SalesReturn,
)

from .inventory import Col, Report, _date, _int, _sum

POSTED = "posted"


def _range(params) -> tuple[dt.date, dt.date]:
    today = dt.date.today()
    return _date(params, "date_from") or today.replace(day=1), _date(params, "date_to") or today


def sales_register(params, _user=None) -> Report:
    d_from, d_to = _range(params)
    qs = SalesInvoiceLine.objects.filter(
        invoice__status=POSTED, invoice__date__gte=d_from, invoice__date__lte=d_to
    ).select_related("invoice__customer", "variant__quality", "variant__color")
    if c := _int(params, "customer"):
        qs = qs.filter(invoice__customer_id=c)
    if q := _int(params, "quality"):
        qs = qs.filter(variant__quality_id=q)
    if col := _int(params, "color"):
        qs = qs.filter(variant__color_id=col)
    rows = [
        {
            "date": ln.invoice.date,
            "number": ln.invoice.number,
            "customer": ln.invoice.customer.name,
            "quality": ln.variant.quality.name,
            "color": ln.variant.color.name,
            "rolls": ln.rolls_count,
            "meters": ln.meters,
            "rate": ln.rate,
            "discount": ln.discount_amount,
            "taxable": ln.taxable,
            "vat": ln.vat,
            "total": ln.amount,
        }  # fmt: skip
        for ln in qs.order_by("invoice__date", "invoice__number", "id")
    ]
    return Report(
        "Sales register",
        [
            Col("date", "Date", "date"),
            Col("number", "Invoice"),
            Col("customer", "Customer"),
            Col("quality", "Quality"),
            Col("color", "Color"),
            Col("rolls", "Rolls", "int"),
            Col("meters", "Meters", "qty"),
            Col("rate", "Rate / m", "money"),
            Col("discount", "Discount", "money"),
            Col("taxable", "Taxable", "money"),
            Col("vat", "VAT", "money"),
            Col("total", "Total", "money"),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
        {k: _sum(rows, k) for k in ("meters", "discount", "taxable", "vat", "total")}
        | {"rolls": sum(r["rolls"] for r in rows)},
    )


def sales_by_customer(params, _user=None) -> Report:
    d_from, d_to = _range(params)
    inv = SalesInvoice.objects.filter(status=POSTED, date__gte=d_from, date__lte=d_to)
    agg = {
        a["customer"]: a
        for a in inv.values("customer").annotate(
            n=Count("id"), taxable=Sum("taxable_amount"), vat=Sum("vat_amount"), total=Sum("total")
        )
    }
    meters = {
        a["invoice__customer"]: a["m"]
        for a in SalesInvoiceLine.objects.filter(invoice__in=inv)
        .values("invoice__customer")
        .annotate(m=Sum("meters"))
    }
    returns = {
        a["customer"]: a["t"]
        for a in SalesReturn.objects.filter(status=POSTED, date__gte=d_from, date__lte=d_to)
        .values("customer")
        .annotate(t=Sum("total"))
    }
    names = dict(Customer.objects.filter(pk__in=set(agg) | set(returns)).values_list("pk", "name"))
    rows = []
    for cid in sorted(names, key=lambda c: names[c]):
        a = agg.get(cid, {})
        total, ret = a.get("total") or ZERO, returns.get(cid) or ZERO
        rows.append(
            {
                "customer": names[cid], "invoices": a.get("n", 0), "meters": meters.get(cid) or ZERO,
                "taxable": a.get("taxable") or ZERO, "vat": a.get("vat") or ZERO, "total": total,
                "returns": ret, "net": total - ret,
            }
        )  # fmt: skip
    return Report(
        "Customer-wise sales",
        [
            Col("customer", "Customer"),
            Col("invoices", "Invoices", "int"),
            Col("meters", "Meters", "qty"),
            Col("taxable", "Taxable", "money"),
            Col("vat", "VAT", "money"),
            Col("total", "Total", "money"),
            Col("returns", "Returns (credit notes)", "money"),
            Col("net", "Net sales", "money"),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
        {"invoices": sum(r["invoices"] for r in rows)}
        | {k: _sum(rows, k) for k in ("meters", "taxable", "vat", "total", "returns", "net")},
    )


def sales_by_product(params, _user=None) -> Report:
    d_from, d_to = _range(params)
    lines = SalesInvoiceLine.objects.filter(
        invoice__status=POSTED, invoice__date__gte=d_from, invoice__date__lte=d_to
    )
    agg = (
        lines.values("variant__sku", "variant__quality__name", "variant__color__name")
        .annotate(rolls=Sum("rolls_count"), meters=Sum("meters"), taxable=Sum("taxable"))
        .order_by("variant__sku")
    )
    cost = {
        a["line__variant__sku"]: a["c"]
        for a in InvoiceRoll.objects.filter(line__in=lines)
        .values("line__variant__sku")
        .annotate(c=Sum("cost_value"))
    }
    rows = []
    for a in agg:
        c = cost.get(a["variant__sku"]) or ZERO
        t, m = a["taxable"] or ZERO, a["meters"] or ZERO
        rows.append(
            {
                "sku": a["variant__sku"], "quality": a["variant__quality__name"],
                "color": a["variant__color__name"], "rolls": a["rolls"], "meters": m, "taxable": t,
                "avg_rate": q2(t / m) if m else ZERO, "cost": c, "margin": t - c,
                "margin_pct": q2((t - c) * 100 / t) if t else ZERO,
            }
        )  # fmt: skip
    return Report(
        "Product-wise sales",
        [
            Col("sku", "SKU"),
            Col("quality", "Quality"),
            Col("color", "Color"),
            Col("rolls", "Rolls", "int"),
            Col("meters", "Meters", "qty"),
            Col("taxable", "Sales (taxable)", "money"),
            Col("avg_rate", "Avg rate / m", "money"),
            Col("cost", "Cost of goods", "money", True),
            Col("margin", "Gross margin", "money", True),
            Col("margin_pct", "Margin %", "qty", True),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
        {"rolls": sum(r["rolls"] for r in rows)}
        | {k: _sum(rows, k) for k in ("meters", "taxable", "cost", "margin")},
    )


BUCKETS = [("b0_30", "0-30 days", 0, 30), ("b31_60", "31-60 days", 31, 60),
           ("b61_90", "61-90 days", 61, 90), ("b90", "90+ days", 91, 10**6)]  # fmt: skip


def _ageing(
    rows_in: dict[Any, dict], names: dict, label: str, title: str, as_of: dt.date
) -> Report:
    rows = []
    for pid in sorted(rows_in, key=lambda p: names[p]):
        r = rows_in[pid]
        total = sum((r[k] for k, *_ in BUCKETS), ZERO) + r["opening"] - r["advances"]
        if total == 0 and not any(r[k] for k, *_ in BUCKETS):
            continue
        rows.append({label: names[pid], **{k: r[k] for k, *_ in BUCKETS}, "opening": r["opening"],
                     "advances": -r["advances"], "total": total})  # fmt: skip
    keys = [k for k, *_ in BUCKETS] + ["opening", "advances", "total"]
    return Report(
        title,
        [
            Col(label, label.title()),
            *[Col(k, lab, "money") for k, lab, *_ in BUCKETS],
            Col("opening", "Opening balance", "money"),
            Col("advances", "Advances (credit)", "money"),
            Col("total", "Total outstanding", "money"),
        ],  # fmt: skip
        rows,
        f"Age counted from invoice date, as of {as_of}",
        {k: _sum(rows, k) for k in keys},
    )


def _bucket(days: int) -> str:
    return next(k for k, _l, lo, hi in BUCKETS if lo <= days <= hi)


def receivables_ageing(params, _user=None) -> Report:
    as_of = _date(params, "as_of") or dt.date.today()
    data: dict[int, dict] = defaultdict(
        lambda: {**{k: ZERO for k, *_ in BUCKETS}, "opening": ZERO, "advances": ZERO}
    )
    names: dict[int, str] = {}
    for inv in SalesInvoice.objects.filter(status=POSTED, date__lte=as_of).select_related(
        "customer"
    ):
        if inv.outstanding <= 0:
            continue
        names[inv.customer_id] = inv.customer.name
        data[inv.customer_id][_bucket((as_of - inv.date).days)] += inv.outstanding
    rec = CustomerReceipt.objects.filter(status=POSTED).select_related("customer")
    used = {
        a["receipt"]: a["t"]
        for a in ReceiptAllocation.objects.filter(receipt__in=rec)
        .values("receipt")
        .annotate(t=Sum("amount"))
    }
    for r in rec:
        free = r.amount - (used.get(r.pk) or ZERO)
        if free > 0:
            names[r.customer_id] = r.customer.name
            data[r.customer_id]["advances"] += free
    for c in Customer.objects.filter(is_active=True).exclude(opening_balance=0):
        names[c.pk] = c.name
        data[c.pk]["opening"] = c.opening_balance
    return _ageing(data, names, "customer", "Receivables ageing", as_of)


def _party_opening_posted(kind: str, pk: int) -> bool:
    return JournalEntry.objects.filter(ref_type=f"party_opening_{kind}", ref_id=pk).exists()


def customer_statement(params, _user=None) -> Report:
    cid = _int(params, "customer")
    if cid is None:
        raise ValidationError("Choose a customer.")
    try:
        customer = Customer.objects.get(pk=cid)
    except Customer.DoesNotExist as exc:
        raise ValidationError("Unknown customer.") from exc
    d_from = _date(params, "date_from")
    d_to = _date(params, "date_to") or dt.date.today()
    ar = account_by_key("AR")
    qs = JournalLine.objects.filter(account=ar, party_type="customer", party_id=cid).select_related(
        "entry"
    )
    opening = ZERO if _party_opening_posted("customer", cid) else customer.opening_balance
    if d_from:
        prior = qs.filter(date__lt=d_from).aggregate(d=Sum("debit"), c=Sum("credit"))
        opening += (prior["d"] or ZERO) - (prior["c"] or ZERO)
        qs = qs.filter(date__gte=d_from)
    qs = qs.filter(date__lte=d_to)
    rows: list[dict[str, Any]] = [
        {
            "date": d_from,
            "number": "",
            "type": "Opening balance",
            "narration": "",
            "debit": None,
            "credit": None,
            "balance": opening,
            "_style": "section",
        }  # fmt: skip
    ]
    run, t_dr, t_cr = opening, ZERO, ZERO
    for ln in qs.order_by("date", "entry_id", "id"):
        run += ln.debit - ln.credit
        t_dr, t_cr = t_dr + ln.debit, t_cr + ln.credit
        rows.append(
            {
                "date": ln.date,
                "number": ln.entry.number,
                "type": ln.entry.get_voucher_type_display(),
                "narration": ln.entry.narration,
                "debit": ln.debit or None,
                "credit": ln.credit or None,
                "balance": run,
            }  # fmt: skip
        )
    rows.append({"date": None, "number": "", "type": "Closing balance", "narration": "", "debit": t_dr,
                 "credit": t_cr, "balance": run, "_style": "total"})  # fmt: skip
    return Report(
        f"Statement of account - {customer.name}",
        [
            Col("date", "Date", "date"),
            Col("number", "Voucher"),
            Col("type", "Type"),
            Col("narration", "Particulars"),
            Col("debit", "Debit", "money"),
            Col("credit", "Credit", "money"),
            Col("balance", "Balance (Dr)", "money"),
        ],  # fmt: skip
        rows,
        f"{d_from or 'start'} to {d_to}. PAN: {customer.pan_vat_no or '-'}",
    )


META = {
    "sales-register": ("Sales register", "Sales", ("accountant", "sales")),
    "sales-by-customer": ("Customer-wise sales", "Sales", ("accountant", "sales")),
    "sales-by-product": ("Product-wise sales", "Sales", ("accountant", "sales")),
    "receivables-ageing": ("Receivables ageing", "Sales", ("accountant", "sales")),
    "customer-statement": ("Customer statement", "Sales", ("accountant", "sales")),
}

REGISTRY = {
    "sales-register": sales_register,
    "sales-by-customer": sales_by_customer,
    "sales-by-product": sales_by_product,
    "receivables-ageing": receivables_ageing,
    "customer-statement": customer_statement,
}

_ = Decimal
