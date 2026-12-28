"""Financial statements, ledgers, VAT reports and payables ageing (Admin and Accountant)."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any

from django.core.exceptions import ValidationError
from django.db.models import Sum

from apps.accounting.models import Account, JournalEntry, JournalLine
from apps.accounting.services import account_by_key
from apps.core import bsdate
from apps.core import services as core
from apps.core.money import ZERO
from apps.masters.models import Customer, Supplier
from apps.purchases.models import (
    PaymentAllocation,
    PurchaseInvoice,
    SupplierPayment,
)
from apps.sales.models import SalesInvoice, SalesReturn

from .inventory import Col, Report, _date, _int, _sum
from .sales import BUCKETS, _ageing, _bucket

ROLES = ("accountant",)


def _range(params) -> tuple[dt.date, dt.date]:
    """Default period: current fiscal year start to today."""
    today = dt.date.today()
    d_from = _date(params, "date_from") or core.get_or_create_fiscal_year(today).start_date
    return d_from, _date(params, "date_to") or today


def _sums(qs, key="account"):
    return {
        r[key]: (r["d"] or ZERO, r["c"] or ZERO)
        for r in qs.values(key).annotate(d=Sum("debit"), c=Sum("credit"))
    }


def _split(net):
    return (net, None) if net > 0 else ((None, -net) if net < 0 else (None, None))


# ------------------------------------------------------------------ trial balance


def trial_balance(params, _user=None) -> Report:
    d_from, d_to = _range(params)
    before = _sums(JournalLine.objects.filter(date__lt=d_from))
    during = _sums(JournalLine.objects.filter(date__gte=d_from, date__lte=d_to))
    rows = []
    totals = defaultdict(lambda: ZERO)
    for a in Account.objects.filter(is_group=False).order_by("code"):
        bd, bc = before.get(a.pk, (ZERO, ZERO))
        pd, pc = during.get(a.pk, (ZERO, ZERO))
        if not (bd or bc or pd or pc):
            continue
        open_net, close_net = bd - bc, bd - bc + pd - pc
        od, oc = _split(open_net)
        cd, cc = _split(close_net)
        rows.append({"code": a.code, "name": a.name, "type": a.get_type_display(), "open_dr": od,
                     "open_cr": oc, "dr": pd, "cr": pc, "close_dr": cd, "close_cr": cc})  # fmt: skip
        for k, v in (
            ("open_dr", od),
            ("open_cr", oc),
            ("dr", pd),
            ("cr", pc),
            ("close_dr", cd),
            ("close_cr", cc),
        ):
            totals[k] += v or ZERO
    return Report(
        "Trial balance",
        [
            Col("code", "Code"),
            Col("name", "Account"),
            Col("type", "Type"),
            Col("open_dr", "Opening Dr", "money"),
            Col("open_cr", "Opening Cr", "money"),
            Col("dr", "Debit", "money"),
            Col("cr", "Credit", "money"),
            Col("close_dr", "Closing Dr", "money"),
            Col("close_cr", "Closing Cr", "money"),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
        dict(totals),
    )


# ------------------------------------------------------------------ ledgers


def _descendants(acct: Account) -> list[int]:
    ids, frontier = [acct.pk], [acct.pk]
    while frontier:
        frontier = list(Account.objects.filter(parent_id__in=frontier).values_list("pk", flat=True))
        ids += frontier
    return ids


def _party_names(lines) -> dict[tuple[str, int], str]:
    out: dict[tuple[str, int], str] = {}
    for model, kind in ((Customer, "customer"), (Supplier, "supplier")):
        ids = {ln.party_id for ln in lines if ln.party_type == kind}
        out |= {
            (kind, pk): n for pk, n in model.objects.filter(pk__in=ids).values_list("pk", "name")
        }
    return out


def _ledger(account: Account, params, title: str) -> Report:
    d_from, d_to = _range(params)
    ids = _descendants(account)
    base = JournalLine.objects.filter(account_id__in=ids)
    if party := _int(params, "party"):
        base = base.filter(party_id=party)
    prior = base.filter(date__lt=d_from).aggregate(d=Sum("debit"), c=Sum("credit"))
    sign = 1 if account.debit_normal else -1
    opening = sign * ((prior["d"] or ZERO) - (prior["c"] or ZERO))
    lines = list(base.filter(date__gte=d_from, date__lte=d_to).select_related("entry", "account")
                 .order_by("date", "entry_id", "id"))  # fmt: skip
    names = _party_names(lines)
    rows: list[dict[str, Any]] = [
        {
            "date": d_from,
            "number": "",
            "type": "Opening balance",
            "account": "",
            "party": "",
            "narration": "",
            "debit": None,
            "credit": None,
            "balance": opening,
            "_style": "section",
        }  # fmt: skip
    ]
    run, t_dr, t_cr = opening, ZERO, ZERO
    for ln in lines:
        run += sign * (ln.debit - ln.credit)
        t_dr, t_cr = t_dr + ln.debit, t_cr + ln.credit
        rows.append(
            {
                "date": ln.date,
                "number": ln.entry.number,
                "type": ln.entry.get_voucher_type_display(),
                "account": ln.account.name,
                "party": names.get((ln.party_type, ln.party_id), ""),
                "narration": ln.description or ln.entry.narration,
                "debit": ln.debit or None,
                "credit": ln.credit or None,
                "balance": run,
            }  # fmt: skip
        )
    rows.append({"date": None, "number": "", "type": "Closing balance", "account": "", "party": "",
                 "narration": "", "debit": t_dr, "credit": t_cr, "balance": run, "_style": "total"})  # fmt: skip
    return Report(
        f"{title} - {account.code} {account.name}",
        [
            Col("date", "Date", "date"),
            Col("number", "Voucher"),
            Col("type", "Type"),
            Col("account", "Account"),
            Col("party", "Party"),
            Col("narration", "Particulars"),
            Col("debit", "Debit", "money"),
            Col("credit", "Credit", "money"),
            Col("balance", f"Balance ({'Dr' if account.debit_normal else 'Cr'})", "money"),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
    )


def general_ledger(params, _user=None) -> Report:
    pk = _int(params, "account")
    if pk is None:
        raise ValidationError("Choose an account.")
    try:
        return _ledger(Account.objects.get(pk=pk), params, "General ledger")
    except Account.DoesNotExist as exc:
        raise ValidationError("Unknown account.") from exc


def cash_book(params, _user=None) -> Report:
    return _ledger(account_by_key("CASH"), params, "Cash book")


def bank_book(params, _user=None) -> Report:
    pk = _int(params, "account")
    acct = Account.objects.get(pk=pk, is_cash_bank=True) if pk else account_by_key("BANK")
    return _ledger(acct, params, "Bank book")


def day_book(params, _user=None) -> Report:
    d_from, d_to = _range(params)
    if not _date(params, "date_from"):
        d_from = dt.date.today()  # a day book defaults to today
    lines = list(JournalLine.objects.filter(date__gte=d_from, date__lte=d_to)
                 .select_related("entry", "account").order_by("date", "entry_id", "id"))  # fmt: skip
    names = _party_names(lines)
    rows = [
        {
            "date": ln.date,
            "number": ln.entry.number,
            "type": ln.entry.get_voucher_type_display(),
            "account": f"{ln.account.code} {ln.account.name}",
            "party": names.get((ln.party_type, ln.party_id), ""),
            "narration": ln.description or ln.entry.narration,
            "debit": ln.debit or None,
            "credit": ln.credit or None,
        }  # fmt: skip
        for ln in lines
    ]
    return Report(
        "Day book",
        [
            Col("date", "Date", "date"),
            Col("number", "Voucher"),
            Col("type", "Type"),
            Col("account", "Account"),
            Col("party", "Party"),
            Col("narration", "Particulars"),
            Col("debit", "Debit", "money"),
            Col("credit", "Credit", "money"),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
        {
            "debit": _sum([r for r in rows if r["debit"]], "debit"),
            "credit": _sum([r for r in rows if r["credit"]], "credit"),
        },  # fmt: skip
    )


# ------------------------------------------------------------------ statements


def _net(sums, acct: Account) -> Any:
    d, c = sums.get(acct.pk, (ZERO, ZERO))
    return d - c if acct.debit_normal else c - d


def _section(rows, title):
    rows.append({"label": title, "amount": None, "_style": "section"})


def _total(rows, label, amount):
    rows.append({"label": label, "amount": amount, "_style": "total"})


def profit_and_loss(params, _user=None) -> Report:
    d_from, d_to = _range(params)
    sums = _sums(JournalLine.objects.filter(date__gte=d_from, date__lte=d_to))
    accts = list(
        Account.objects.filter(is_group=False, type__in=["income", "expense"]).order_by("code")
    )
    rows: list[dict[str, Any]] = []

    def add(acct):
        v = _net(sums, acct)
        if v:
            rows.append({"label": f"{acct.code} {acct.name}", "amount": v})
        return v

    _section(rows, "Income")
    income = sum((add(a) for a in accts if a.type == "income"), ZERO)
    _total(rows, "Total income", income)
    _section(rows, "Cost of goods sold")
    cogs = sum((add(a) for a in accts if a.system_key == "COGS"), ZERO)
    _total(rows, "Total cost of goods sold", cogs)
    gross = income - cogs
    _total(rows, "Gross profit", gross)
    _section(rows, "Operating expenses")
    opex = sum((add(a) for a in accts if a.type == "expense" and a.system_key != "COGS"), ZERO)
    _total(rows, "Total operating expenses", opex)
    net = gross - opex
    _total(rows, "Net profit / (loss)", net)
    return Report(
        "Profit and loss statement",
        [Col("label", "Particulars"), Col("amount", "Amount (NPR)", "money")],
        rows,
        f"{d_from} to {d_to}",
        {},
    )


def balance_sheet(params, _user=None) -> Report:
    as_of = _date(params, "as_of") or dt.date.today()
    sums = _sums(JournalLine.objects.filter(date__lte=as_of))
    accts = list(Account.objects.filter(is_group=False).order_by("code"))
    rows: list[dict[str, Any]] = []

    def block(kind, title):
        _section(rows, title)
        total = ZERO
        for a in accts:
            if a.type == kind:
                v = _net(sums, a)
                if v:
                    rows.append({"label": f"{a.code} {a.name}", "amount": v})
                    total += v
        return total

    assets = block("asset", "Assets")
    _total(rows, "Total assets", assets)
    liabilities = block("liability", "Liabilities")
    _total(rows, "Total liabilities", liabilities)
    equity = block("equity", "Equity")
    profit = sum((_net(sums, a) for a in accts if a.type == "income"), ZERO) - sum(
        (_net(sums, a) for a in accts if a.type == "expense"), ZERO
    )
    rows.append(
        {"label": "Profit for the period (not yet closed to retained earnings)", "amount": profit}
    )
    equity += profit
    _total(rows, "Total equity", equity)
    _total(rows, "Total liabilities and equity", liabilities + equity)
    diff = assets - liabilities - equity
    if diff:
        rows.append({"label": "OUT OF BALANCE (investigate)", "amount": diff, "_style": "total"})
    return Report(
        "Balance sheet", [Col("label", "Particulars"), Col("amount", "Amount (NPR)", "money")],
        rows, f"As of {as_of}", {},
    )  # fmt: skip


# ------------------------------------------------------------------ VAT


def _bs(d: dt.date) -> str:
    return bsdate.format_bs(d)


def vat_sales_register(params, _user=None) -> Report:
    """IRD-style sales register: invoices and credit notes (credit notes are negative)."""
    d_from, d_to = _range(params)
    rows: list[dict[str, Any]] = []
    for i in SalesInvoice.objects.filter(status="posted", date__gte=d_from, date__lte=d_to):
        rows.append({"date": i.date, "bs": _bs(i.date), "number": i.number, "kind": "Invoice",
                     "party": i.buyer_name, "pan": i.buyer_pan, "total": i.total,
                     "taxable": i.taxable_amount, "vat": i.vat_amount})  # fmt: skip
    for r in SalesReturn.objects.filter(
        status="posted", date__gte=d_from, date__lte=d_to
    ).select_related("invoice"):
        rows.append({"date": r.date, "bs": _bs(r.date), "number": r.number, "kind": "Credit note",
                     "party": r.invoice.buyer_name, "pan": r.invoice.buyer_pan, "total": -r.total,
                     "taxable": -r.taxable_amount, "vat": -r.vat_amount})  # fmt: skip
    rows.sort(key=lambda r: (r["date"], r["number"]))
    return Report(
        "VAT sales register",
        [
            Col("bs", "Date (BS)"),
            Col("date", "Date (AD)", "date"),
            Col("number", "Invoice no."),
            Col("kind", "Type"),
            Col("party", "Buyer"),
            Col("pan", "Buyer PAN"),
            Col("total", "Total sales", "money"),
            Col("taxable", "Taxable amount", "money"),
            Col("vat", "VAT", "money"),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
        {k: _sum(rows, k) for k in ("total", "taxable", "vat")},
    )


def vat_purchase_register(params, _user=None) -> Report:
    d_from, d_to = _range(params)
    rows: list[dict[str, Any]] = []
    for i in PurchaseInvoice.objects.filter(
        status="posted", date__gte=d_from, date__lte=d_to
    ).select_related("supplier"):
        rows.append({"date": i.date, "bs": _bs(i.date), "number": i.supplier_bill_no or i.number,
                     "ref": i.number, "party": i.supplier.name, "pan": i.supplier.pan_vat_no,
                     "total": i.total, "taxable": i.taxable_amount, "vat": i.vat_amount})  # fmt: skip
    vat_acct = account_by_key("VAT_INPUT")
    for e in JournalEntry.objects.filter(voucher_type="EXPENSE", date__gte=d_from, date__lte=d_to,
                                         lines__account=vat_acct, is_reversal=False).distinct():  # fmt: skip
        if JournalEntry.objects.filter(reverses=e).exists():
            continue
        vat = e.lines.filter(account=vat_acct).aggregate(t=Sum("debit"))["t"] or ZERO
        taxable = e.lines.filter(account__type="expense").aggregate(t=Sum("debit"))["t"] or ZERO
        rows.append({"date": e.date, "bs": _bs(e.date), "number": e.number, "ref": e.number,
                     "party": e.narration or "Expense voucher", "pan": "", "total": taxable + vat,
                     "taxable": taxable, "vat": vat})  # fmt: skip
    rows.sort(key=lambda r: (r["date"], r["ref"]))
    return Report(
        "VAT purchase register",
        [
            Col("bs", "Date (BS)"),
            Col("date", "Date (AD)", "date"),
            Col("number", "Bill no."),
            Col("ref", "Our ref."),
            Col("party", "Supplier"),
            Col("pan", "Supplier PAN"),
            Col("total", "Total purchase", "money"),
            Col("taxable", "Taxable amount", "money"),
            Col("vat", "VAT", "money"),
        ],  # fmt: skip
        rows,
        f"{d_from} to {d_to}",
        {k: _sum(rows, k) for k in ("total", "taxable", "vat")},
    )


def vat_summary(params, _user=None) -> Report:
    d_from, d_to = _range(params)
    out_acct, in_acct = account_by_key("VAT_OUTPUT"), account_by_key("VAT_INPUT")
    base = JournalLine.objects.filter(date__gte=d_from, date__lte=d_to, entry__is_reversal=False)

    def total(acct, field, types):
        qs = base.filter(account=acct, entry__voucher_type__in=types)
        # entries that were later reversed cancel out
        qs = qs.exclude(entry__reversed_by__isnull=False)
        return qs.aggregate(t=Sum(field))["t"] or ZERO

    on_sales = total(out_acct, "credit", ["SALES"])
    on_returns = total(out_acct, "debit", ["CREDIT_NOTE"])
    on_purchases = total(in_acct, "debit", ["PURCHASE", "EXPENSE"])
    net_output = on_sales - on_returns
    payable = net_output - on_purchases
    rows = [
        {"label": "Output VAT on sales invoices", "amount": on_sales},
        {"label": "Less: VAT on credit notes (sales returns)", "amount": -on_returns},
        {"label": "Net output VAT", "amount": net_output, "_style": "total"},
        {"label": "Input VAT on purchases and expenses", "amount": on_purchases},
        {"label": "VAT payable / (refundable)", "amount": payable, "_style": "total"},
    ]
    return Report("VAT summary", [Col("label", "Particulars"), Col("amount", "Amount (NPR)", "money")],
                  rows, f"{d_from} to {d_to}", {})  # fmt: skip


# ------------------------------------------------------------------ payables ageing


def payables_ageing(params, _user=None) -> Report:
    as_of = _date(params, "as_of") or dt.date.today()
    data: dict[int, dict] = defaultdict(
        lambda: {**{k: ZERO for k, *_ in BUCKETS}, "opening": ZERO, "advances": ZERO}
    )
    names: dict[int, str] = {}
    for inv in PurchaseInvoice.objects.filter(status="posted", date__lte=as_of).select_related(
        "supplier"
    ):
        if inv.outstanding <= 0:
            continue
        names[inv.supplier_id] = inv.supplier.name
        data[inv.supplier_id][_bucket((as_of - inv.date).days)] += inv.outstanding
    pays = SupplierPayment.objects.filter(status="posted").select_related("supplier")
    used = {a["payment"]: a["t"] for a in PaymentAllocation.objects.filter(payment__in=pays)
            .values("payment").annotate(t=Sum("amount"))}  # fmt: skip
    for p in pays:
        free = p.amount - (used.get(p.pk) or ZERO)
        if free > 0:
            names[p.supplier_id] = p.supplier.name
            data[p.supplier_id]["advances"] += free
    for s in Supplier.objects.filter(is_active=True).exclude(opening_balance=0):
        names[s.pk] = s.name
        data[s.pk]["opening"] = s.opening_balance
    return _ageing(data, names, "supplier", "Payables ageing", as_of)


META = {
    "trial-balance": ("Trial balance", "Accounting", ROLES),
    "general-ledger": ("General ledger", "Accounting", ROLES),
    "day-book": ("Day book", "Accounting", ROLES),
    "cash-book": ("Cash book", "Accounting", ROLES),
    "bank-book": ("Bank book", "Accounting", ROLES),
    "profit-loss": ("Profit and loss", "Accounting", ROLES),
    "balance-sheet": ("Balance sheet", "Accounting", ROLES),
    "vat-sales-register": ("VAT sales register", "VAT", ROLES),
    "vat-purchase-register": ("VAT purchase register", "VAT", ROLES),
    "vat-summary": ("VAT summary", "VAT", ROLES),
    "payables-ageing": ("Payables ageing", "Accounting", ROLES),
}

REGISTRY = {
    "trial-balance": trial_balance,
    "general-ledger": general_ledger,
    "day-book": day_book,
    "cash-book": cash_book,
    "bank-book": bank_book,
    "profit-loss": profit_and_loss,
    "balance-sheet": balance_sheet,
    "vat-sales-register": vat_sales_register,
    "vat-purchase-register": vat_purchase_register,
    "vat-summary": vat_summary,
    "payables-ageing": payables_ageing,
}

_ = _bucket
