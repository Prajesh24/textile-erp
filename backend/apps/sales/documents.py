"""Printable sales documents as HTML (rendered to PDF with WeasyPrint, or printed from the browser).

The invoice follows the Nepal VAT invoice layout: seller and buyer name/address/PAN, invoice number,
date in BS and AD, item details, taxable amount, VAT, total and the amount in words (NPR).
"""

from __future__ import annotations

import datetime as dt
import html
from decimal import Decimal

from apps.core import bsdate
from apps.core.models import AppSetting

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
         "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]  # fmt: skip
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_100(n: int) -> str:
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else ""))


def _below_1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if rest:
        parts.append(_below_100(rest))
    return " ".join(parts)


def number_to_words(n: int) -> str:
    """Indian/Nepali grouping: crore, lakh, thousand."""
    if n == 0:
        return "Zero"
    parts = []
    for size, name in ((10**7, "Crore"), (10**5, "Lakh"), (10**3, "Thousand")):
        chunk, n = divmod(n, size)
        if chunk:
            parts.append(f"{number_to_words(chunk) if chunk >= 100 else _below_100(chunk)} {name}")
    if n:
        parts.append(_below_1000(n))
    return " ".join(parts)


def amount_in_words(amount: Decimal) -> str:
    """e.g. 123456.78 -> 'Rupees One Lakh Twenty Three Thousand Four Hundred Fifty Six and Paisa
    Seventy Eight Only'."""
    amount = Decimal(amount).quantize(Decimal("0.01"))
    rupees, paisa = divmod(int(amount * 100), 100)
    words = f"Rupees {number_to_words(rupees)}"
    if paisa:
        words += f" and Paisa {number_to_words(paisa)}"
    return words + " Only"


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _money(v) -> str:
    """1,00,000.00 (Indian digit grouping)."""
    v = Decimal(v).quantize(Decimal("0.01"))
    sign, v = ("-", -v) if v < 0 else ("", v)
    whole, frac = f"{v:.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{sign}{whole}.{frac}"


def _qty(v) -> str:
    return f"{Decimal(v):,.2f}"


def _dates(d: dt.date) -> str:
    return f"{bsdate.format_bs(d)} BS &nbsp;/&nbsp; {d.isoformat()} AD"


CSS = """
@page { size: A4; margin: 14mm; }
body { font-family: sans-serif; font-size: 9.5pt; color: #111; position: relative; }
h1 { font-size: 15pt; text-align: center; margin: 0 0 2pt; letter-spacing: 1px; }
.sub { text-align: center; color: #555; margin-bottom: 8pt; }
.seller { text-align: center; margin-bottom: 8pt; }
.seller b { font-size: 13pt; }
.cols { display: table; width: 100%; margin-bottom: 8pt; }
.col { display: table-cell; width: 50%; vertical-align: top; }
table.items { width: 100%; border-collapse: collapse; }
table.items th, table.items td { border: 1px solid #888; padding: 3pt 5pt; }
table.items th { background: #eee; text-align: left; }
.r { text-align: right; }
.totals { width: 55%; margin-left: auto; margin-top: 6pt; border-collapse: collapse; }
.totals td { padding: 2pt 5pt; }
.totals tr.grand td { border-top: 1px solid #000; font-weight: bold; }
.words { margin-top: 8pt; }
.sign { display: table; width: 100%; margin-top: 36pt; }
.sign div { display: table-cell; text-align: center; width: 33%; border-top: 1px solid #888; }
.mark { position: absolute; top: 40%; left: 15%; font-size: 70pt; color: rgba(200,0,0,0.12);
        transform: rotate(-30deg); }
.badge { float: right; border: 1px solid #333; padding: 1pt 6pt; font-size: 8.5pt; }
"""


def _seller() -> str:
    s = AppSetting.load()
    logo = getattr(s, "logo_data_url", "") or ""
    img = (
        f'<img src="{_e(logo)}" style="max-height:48px"><br>'
        if logo.startswith("data:image")
        else ""
    )
    pan = f"PAN/VAT: {_e(s.pan_number)}" if s.pan_number else ""
    contact = " | ".join(x for x in (_e(s.phone), _e(s.email)) if x)
    return (
        f'<div class="seller">{img}<b>{_e(s.company_name)}</b><br>{_e(s.address)}<br>'
        f"{pan}<br>{contact}</div>"
    )


def _wrap(title: str, body: str, mark: str = "") -> str:
    watermark = f'<div class="mark">{_e(mark)}</div>' if mark else ""
    return (
        f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body>{watermark}'
        f"{_seller()}<h1>{title}</h1>{body}</body></html>"
    )


def copy_label(print_count: int) -> tuple[str, str]:
    """(badge, watermark): first print is the original, later prints are marked as copies."""
    if print_count <= 1:
        return "ORIGINAL", ""
    return f"COPY OF ORIGINAL (print {print_count})", "COPY"


def invoice_html(invoice, print_count: int = 1) -> str:
    badge, mark = copy_label(print_count)
    rows = []
    for i, ln in enumerate(invoice.lines.select_related("variant__quality", "variant__color"), 1):
        rows.append(
            f"<tr><td>{i}</td><td>{_e(ln.variant.quality.name)} - {_e(ln.variant.color.name)}<br>"
            f"<small>{_e(ln.variant.sku)}</small></td><td class='r'>{ln.rolls_count}</td>"
            f"<td class='r'>{_qty(ln.meters)}</td><td class='r'>{_money(ln.rate)}</td>"
            f"<td class='r'>{_money(ln.discount_amount)}</td><td class='r'>{_money(ln.taxable)}</td></tr>"
        )
    roll_list = ", ".join(_e(r.roll.roll_no) for r in invoice.rolls.select_related("roll"))
    gross = invoice.taxable_amount + invoice.discount_total
    body = f"""
<div class="sub">{_e("Tax Invoice")} <span class="badge">{_e(badge)}</span></div>
<div class="cols"><div class="col">
  <b>Buyer</b><br>{_e(invoice.buyer_name)}<br>{_e(invoice.buyer_address)}<br>
  PAN/VAT: {_e(invoice.buyer_pan) or "-"}
</div><div class="col" style="text-align:right">
  <b>Invoice no.:</b> {_e(invoice.number)}<br>
  <b>Date:</b> {_dates(invoice.date)}<br>
  <b>Payment:</b> {_e(invoice.get_payment_mode_display())}
  {f"<br><b>Due:</b> {_dates(invoice.due_date)}" if invoice.due_date else ""}
</div></div>
<table class="items"><thead><tr><th>S.N.</th><th>Description</th><th class="r">Rolls</th>
<th class="r">Meters</th><th class="r">Rate</th><th class="r">Discount</th>
<th class="r">Taxable amount</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
<table class="totals">
<tr><td>Gross amount</td><td class="r">{_money(gross)}</td></tr>
<tr><td>Discount</td><td class="r">{_money(invoice.discount_total)}</td></tr>
<tr><td>Taxable amount</td><td class="r">{_money(invoice.taxable_amount)}</td></tr>
<tr><td>VAT</td><td class="r">{_money(invoice.vat_amount)}</td></tr>
<tr class="grand"><td>Total (NPR)</td><td class="r">{_money(invoice.total)}</td></tr></table>
<div class="words"><b>In words:</b> {_e(amount_in_words(invoice.total))}</div>
<div class="words"><small>Rolls: {roll_list}</small></div>
{f"<div class='words'><small>{_e(invoice.notes)}</small></div>" if invoice.notes else ""}
<div class="sign"><div>Received by</div><div>Prepared by</div><div>Authorised signatory</div></div>"""
    return _wrap("TAX INVOICE", body, mark)


def credit_note_html(ret, print_count: int = 1) -> str:
    badge, mark = copy_label(print_count)
    rows = "".join(
        f"<tr><td>{i}</td><td>{_e(ln.invoice_roll.roll.roll_no)}</td>"
        f"<td>{_e(ln.invoice_line.variant.sku)}</td><td class='r'>{_qty(ln.meters)}</td>"
        f"<td class='r'>{_money(ln.taxable)}</td><td class='r'>{_money(ln.vat)}</td></tr>"
        for i, ln in enumerate(
            ret.lines.select_related("invoice_roll__roll", "invoice_line__variant"), 1
        )
    )
    inv = ret.invoice
    body = f"""
<div class="sub">Credit note <span class="badge">{_e(badge)}</span></div>
<div class="cols"><div class="col"><b>Customer</b><br>{_e(inv.buyer_name)}<br>
  {_e(inv.buyer_address)}<br>PAN/VAT: {_e(inv.buyer_pan) or "-"}</div>
<div class="col" style="text-align:right"><b>Credit note no.:</b> {_e(ret.number)}<br>
  <b>Date:</b> {_dates(ret.date)}<br><b>Against invoice:</b> {_e(inv.number)}<br>
  <b>Reason:</b> {_e(ret.reason)}</div></div>
<table class="items"><thead><tr><th>S.N.</th><th>Roll</th><th>Fabric</th><th class="r">Meters</th>
<th class="r">Taxable</th><th class="r">VAT</th></tr></thead><tbody>{rows}</tbody></table>
<table class="totals"><tr><td>Taxable amount</td><td class="r">{_money(ret.taxable_amount)}</td></tr>
<tr><td>VAT</td><td class="r">{_money(ret.vat_amount)}</td></tr>
<tr class="grand"><td>Total credit (NPR)</td><td class="r">{_money(ret.total)}</td></tr></table>
<div class="words"><b>In words:</b> {_e(amount_in_words(ret.total))}</div>
<div class="sign"><div>Received by</div><div>Prepared by</div><div>Authorised signatory</div></div>"""
    return _wrap("CREDIT NOTE", body, mark)


def challan_html(delivery, print_count: int = 1) -> str:
    badge, mark = copy_label(print_count)
    rolls = list(
        delivery.rolls.select_related(
            "roll__variant__quality", "roll__variant__color", "roll__loom"
        )
    )
    rows = "".join(
        f"<tr><td>{i}</td><td>{_e(r.roll.roll_no)}</td><td>{_e(r.roll.variant.quality.name)}</td>"
        f"<td>{_e(r.roll.variant.color.name)}</td><td>{_e(r.roll.grade)}</td>"
        f"<td class='r'>{_qty(r.roll.length_m)}</td></tr>"
        for i, r in enumerate(rolls, 1)
    )
    total_m = sum((r.roll.length_m for r in rolls), Decimal("0"))
    c = delivery.customer
    body = f"""
<div class="sub">Delivery challan <span class="badge">{_e(badge)}</span></div>
<div class="cols"><div class="col"><b>Deliver to</b><br>{_e(c.name)}<br>{_e(c.address)}<br>
  PAN/VAT: {_e(c.pan_vat_no) or "-"}</div>
<div class="col" style="text-align:right"><b>Challan no.:</b> {_e(delivery.number)}<br>
  <b>Date:</b> {_dates(delivery.date)}<br><b>Vehicle:</b> {_e(delivery.vehicle_no) or "-"}<br>
  <b>Transporter:</b> {_e(delivery.transporter) or "-"}</div></div>
<table class="items"><thead><tr><th>S.N.</th><th>Roll no.</th><th>Quality</th><th>Color</th>
<th>Grade</th><th class="r">Meters</th></tr></thead><tbody>{rows}</tbody></table>
<table class="totals"><tr class="grand"><td>{len(rolls)} rolls, total meters</td>
<td class="r">{_qty(total_m)}</td></tr></table>
{f"<div class='words'><small>{_e(delivery.notes)}</small></div>" if delivery.notes else ""}
<div class="sign"><div>Received by</div><div>Dispatched by</div><div>Authorised signatory</div></div>"""
    return _wrap("DELIVERY CHALLAN", body, mark)
