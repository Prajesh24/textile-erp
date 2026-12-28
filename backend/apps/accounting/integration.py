"""Stock-driven postings: keep the inventory accounts equal to the stock ledger.

After a document creates stock movements, call `post_stock_journal` with those movements.
Each inventory account (raw material / finished goods) is debited or credited by the net value
that came in or went out; any remainder goes to the `offset_key` account (e.g. GRNI on a goods
receipt, COGS on a sale, STOCK_LOSS on a write-off). A production run moves yarn into fabric,
so it needs no offset at all.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal

from apps.core.money import ZERO
from apps.inventory.models import StockMovement

from .models import JournalEntry, VoucherType
from .services import line, post_journal


def post_stock_journal(
    movements: Iterable[StockMovement],
    *,
    date: dt.date,
    offset_key: str,
    ref_type: str,
    ref_id: int | None,
    ref_no: str,
    narration: str,
    voucher_type: str = VoucherType.STOCK,
    user=None,
) -> JournalEntry | None:
    net: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for m in movements:
        key = "INV_RAW" if m.raw_material_id else "INV_FG"
        net[key] += m.value if m.qty_in > 0 else -m.value
    lines = []
    for key, amount in net.items():
        if amount > 0:
            lines.append(line(key, debit=amount))
        elif amount < 0:
            lines.append(line(key, credit=-amount))
    total = sum(net.values(), ZERO)
    if total > 0:
        lines.append(line(offset_key, credit=total))
    elif total < 0:
        lines.append(line(offset_key, debit=-total))
    if len(lines) < 2:
        return None  # nothing of value moved
    return post_journal(
        date=date, voucher_type=voucher_type, lines=lines, narration=narration,
        ref_type=ref_type, ref_id=ref_id, ref_no=ref_no, user=user,
    )  # fmt: skip


def movements_for(ref_type: str, ref_id: int, *, reversal: bool = False):
    return StockMovement.objects.filter(ref_type=ref_type, ref_id=ref_id, is_reversal=reversal)
