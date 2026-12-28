"""Double-entry engine. Everything that touches the books goes through `post_journal`.

Rules enforced here: at least two lines, each line one-sided, total debit == total credit,
only active leaf accounts, party required on receivable/payable lines, no posting into a
locked period or closed fiscal year.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

from apps.core import services as core
from apps.core.money import ZERO, D, q2

from .models import Account, JournalEntry, JournalLine, PeriodLock, VoucherType

PARTY_KEYS = {"AR": "customer", "AP": "supplier"}


def account_by_key(key: str) -> Account:
    try:
        return Account.objects.get(system_key=key)
    except Account.DoesNotExist as exc:
        raise ValidationError(
            f"System account '{key}' is missing from the chart of accounts."
        ) from exc


def line(account: Account | str, debit: Any = 0, credit: Any = 0, *, party=None, description=""):
    """Build a journal line.

    `account` may be an Account or a system key; `party` a Customer or Supplier.
    """
    acct = account_by_key(account) if isinstance(account, str) else account
    return {
        "account": acct,
        "debit": q2(debit),
        "credit": q2(credit),
        "party": party,
        "description": description,
    }


def check_period_open(date: dt.date) -> None:
    lock = PeriodLock.load()
    if lock.locked_until and date <= lock.locked_until:
        raise ValidationError(
            f"The books are locked up to {lock.locked_until}; cannot post on {date}."
        )
    fy = core.get_or_create_fiscal_year(date)
    if fy.is_closed:
        raise ValidationError(f"Fiscal year {fy.label} is closed; cannot post on {date}.")


def _party_fields(acct: Account, party) -> tuple[str, int | None]:
    need = PARTY_KEYS.get(acct.system_key)
    if need is None:
        return "", None
    if party is None:
        raise ValidationError(f"{acct.name} lines need a {need}.")
    kind = party._meta.model_name
    if kind != need:
        raise ValidationError(f"{acct.name} lines need a {need}, got {kind}.")
    return kind, party.pk


@transaction.atomic
def post_journal(
    *,
    date: dt.date,
    voucher_type: str,
    lines: list[dict[str, Any]],
    narration: str = "",
    ref_type: str = "",
    ref_id: int | None = None,
    ref_no: str = "",
    user=None,
    reverses: JournalEntry | None = None,
) -> JournalEntry:
    if len(lines) < 2:
        raise ValidationError("A journal needs at least two lines.")
    check_period_open(date)
    total_dr = total_cr = ZERO
    prepared = []
    for ln in lines:
        acct: Account = ln["account"]
        dr, cr = q2(ln.get("debit", 0)), q2(ln.get("credit", 0))
        if dr < 0 or cr < 0 or (dr > 0) == (cr > 0):
            raise ValidationError("Each journal line must have either a debit or a credit amount.")
        if acct.is_group or not acct.is_active:
            raise ValidationError(f"Account {acct.code} {acct.name} cannot be posted to.")
        ptype, pid = _party_fields(acct, ln.get("party"))
        total_dr, total_cr = total_dr + dr, total_cr + cr
        prepared.append((acct, dr, cr, ptype, pid, ln.get("description", "")))
    if total_dr != total_cr:
        raise ValidationError(
            f"Journal is not balanced: debit {total_dr} does not equal credit {total_cr}."
        )
    entry = JournalEntry.objects.create(
        number=core.next_document_number("journal", date),
        date=date,
        voucher_type=voucher_type,
        narration=narration[:500],
        ref_type=ref_type,
        ref_id=ref_id,
        ref_no=ref_no,
        is_reversal=reverses is not None,
        reverses=reverses,
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )
    JournalLine.objects.bulk_create(
        [
            JournalLine(entry=entry, date=date, account=a, debit=dr, credit=cr,
                        party_type=pt, party_id=pid, description=desc)
            for a, dr, cr, pt, pid, desc in prepared
        ]
    )  # fmt: skip
    return entry


@transaction.atomic
def reverse_journal(
    entry: JournalEntry, *, date: dt.date | None = None, user=None, narration: str = ""
) -> JournalEntry:
    """Post the mirror image of `entry` (debits and credits swapped)."""
    if entry.is_reversal:
        raise ValidationError("A reversing entry cannot itself be reversed.")
    if JournalEntry.objects.filter(reverses=entry).exists():
        raise ValidationError(f"{entry.number} has already been reversed.")
    lines = []
    for ln in entry.lines.select_related("account"):
        party = None
        if ln.party_type:
            from apps.masters.models import Customer, Supplier

            party = (Customer if ln.party_type == "customer" else Supplier).objects.get(
                pk=ln.party_id
            )
        lines.append(
            {"account": ln.account, "debit": ln.credit, "credit": ln.debit, "party": party,
             "description": ln.description}
        )  # fmt: skip
    return post_journal(
        date=date or dt.date.today(),
        voucher_type=entry.voucher_type,
        lines=lines,
        narration=narration or f"Reversal of {entry.number}",
        ref_type=entry.ref_type,
        ref_id=entry.ref_id,
        ref_no=entry.ref_no,
        user=user,
        reverses=entry,
    )


def reverse_for_ref(
    ref_type: str, ref_id: int, *, date=None, user=None, exclude_types: tuple[str, ...] = ()
) -> int:
    """Reverse every un-reversed, non-reversal journal of a document. Returns how many."""
    n = 0
    qs = JournalEntry.objects.filter(ref_type=ref_type, ref_id=ref_id, is_reversal=False)
    for e in qs.exclude(voucher_type__in=exclude_types):
        if not JournalEntry.objects.filter(reverses=e).exists():
            reverse_journal(e, date=date, user=user)
            n += 1
    return n


def account_balance(
    account: Account, *, date_from: dt.date | None = None, date_to: dt.date | None = None
) -> Decimal:
    """Signed in the account's normal direction (assets/expenses: Dr-Cr; others: Cr-Dr)."""
    qs = JournalLine.objects.filter(account=account)
    if date_from:
        qs = qs.filter(date__gte=date_from)
    if date_to:
        qs = qs.filter(date__lte=date_to)
    t = qs.aggregate(dr=Sum("debit"), cr=Sum("credit"))
    dr, cr = t["dr"] or ZERO, t["cr"] or ZERO
    return dr - cr if account.debit_normal else cr - dr


def party_balance(party_type: str, party_id: int, account_key: str) -> Decimal:
    """Receivable (customer) or payable (supplier) balance according to the books."""
    acct = account_by_key(account_key)
    t = JournalLine.objects.filter(
        account=acct, party_type=party_type, party_id=party_id
    ).aggregate(dr=Sum("debit"), cr=Sum("credit"))
    dr, cr = t["dr"] or ZERO, t["cr"] or ZERO
    return dr - cr if acct.debit_normal else cr - dr


# ---------------------------------------------------------------- manual vouchers


def _cash_or_bank(acct: Account) -> None:
    if acct.is_group or not acct.is_cash_bank:
        raise ValidationError(f"{acct.name} is not a cash or bank account.")


def post_expense(
    *,
    date: dt.date,
    paid_from: Account,
    items: list[dict[str, Any]],
    supplier=None,
    narration: str = "",
    user=None,
) -> JournalEntry:
    """Expense voucher.

    Each item: {account (expense), amount (taxable), vat (optional), description}. Paid from
    cash/bank, or on credit to a supplier when `supplier` is given (paid_from is then ignored).
    """
    if not items:
        raise ValidationError("Add at least one expense line.")
    lines, total = [], ZERO
    vat_total = ZERO
    for it in items:
        acct = it["account"]
        if acct.type != Account.Type.EXPENSE:
            raise ValidationError(f"{acct.name} is not an expense account.")
        amount, vat = q2(it["amount"]), q2(it.get("vat", 0))
        if amount <= 0:
            raise ValidationError("Expense amounts must be greater than zero.")
        lines.append(line(acct, debit=amount, description=it.get("description", "")))
        total += amount + vat
        vat_total += vat
    if vat_total > 0:
        lines.append(line("VAT_INPUT", debit=vat_total, description="VAT on expense"))
    if supplier is not None:
        lines.append(line("AP", credit=total, party=supplier))
    else:
        _cash_or_bank(paid_from)
        lines.append(line(paid_from, credit=total))
    return post_journal(
        date=date, voucher_type=VoucherType.EXPENSE, lines=lines, narration=narration, user=user
    )


def post_contra(
    *,
    date: dt.date,
    from_account: Account,
    to_account: Account,
    amount: Any,
    narration="",
    user=None,
) -> JournalEntry:
    if from_account.pk == to_account.pk:
        raise ValidationError("Choose two different accounts.")
    _cash_or_bank(from_account)
    _cash_or_bank(to_account)
    amt = q2(amount)
    if amt <= 0:
        raise ValidationError("Amount must be greater than zero.")
    return post_journal(
        date=date,
        voucher_type=VoucherType.CONTRA,
        lines=[line(to_account, debit=amt), line(from_account, credit=amt)],
        narration=narration or f"Transfer {from_account.name} to {to_account.name}",
        user=user,
    )


def set_period_lock(*, locked_until: dt.date | None, user) -> PeriodLock:
    lock = PeriodLock.load()
    lock.locked_until, lock.updated_by = locked_until, user
    lock.save()
    return lock


_ = D  # re-exported for callers needing Decimal conversion


@transaction.atomic
def post_party_opening_balances(*, date: dt.date, user=None) -> dict[str, int]:
    """Post customers'/suppliers' master opening balances into the books (once each).

    Customer opening > 0 (they owe us): Dr Receivable / Cr Opening Balance Equity.
    Supplier opening > 0 (we owe them): Dr Opening Balance Equity / Cr Payable. Negative reverses.
    """
    from apps.masters.models import Customer, Supplier

    done = {"customers": 0, "suppliers": 0}
    for model, kind, key in ((Customer, "customer", "AR"), (Supplier, "supplier", "AP")):
        for p in model.objects.exclude(opening_balance=0):
            ref = f"party_opening_{kind}"
            if JournalEntry.objects.filter(ref_type=ref, ref_id=p.pk).exists():
                continue
            amt = q2(abs(p.opening_balance))
            owed = p.opening_balance > 0
            party_debit = owed if kind == "customer" else not owed
            lines = (
                [line(key, debit=amt, party=p), line("OPENING_EQUITY", credit=amt)]
                if party_debit
                else [line("OPENING_EQUITY", debit=amt), line(key, credit=amt, party=p)]
            )
            post_journal(
                date=date, voucher_type=VoucherType.OPENING, lines=lines,
                narration=f"Opening balance: {p.name}", ref_type=ref, ref_id=p.pk,
                ref_no=p.name[:60], user=user,
            )  # fmt: skip
            done[kind + "s"] += 1
    return done
