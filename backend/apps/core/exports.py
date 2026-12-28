"""Excel and PDF responses for tabular data (list pages and reports)."""

from __future__ import annotations

import datetime as dt
import html
import json
from decimal import Decimal
from io import BytesIO
from typing import Any

from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.styles import Font
from rest_framework.exceptions import APIException

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _cell(v: Any):
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=None) if v.tzinfo else v
    if v is None or isinstance(v, str | int | float | Decimal | dt.date | dt.time):
        return v
    if isinstance(v, dict | list | tuple):
        return json.dumps(v, default=str)
    return str(v)


def xlsx_response(
    title: str, headers: list[str], rows: list[list[Any]], filename: str
) -> HttpResponse:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
    for row in rows:
        ws.append([_cell(v) for v in row])
    for i, h in enumerate(headers, start=1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:200] if i - 1 < len(r)])
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(width + 2, 50)
    ws.freeze_panes = "A2"
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type=XLSX_TYPE)
    resp["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
    return resp


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, Decimal):
        return f"{v:,.2f}"
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return html.escape(str(v))


def build_pdf_html(title: str, subtitle: str, headers: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{_fmt(v)}</td>" for v in r) + "</tr>" for r in rows)
    return f"""<html><head><meta charset="utf-8"><style>
@page {{ size: A4 landscape; margin: 12mm; }}
body {{ font-family: sans-serif; font-size: 9pt; }}
h1 {{ font-size: 14pt; margin: 0 0 2pt; }} p {{ margin: 0 0 8pt; color: #555; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ border: 1px solid #ccc; padding: 3pt 5pt; text-align: left; }}
th {{ background: #eee; }}
</style></head><body><h1>{html.escape(title)}</h1><p>{html.escape(subtitle)}</p>
<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></body></html>"""


class PdfUnavailable(APIException):
    status_code = 501
    default_detail = "PDF generation is not available on this server."


def pdf_response(
    title: str, subtitle: str, headers: list[str], rows: list[list[Any]], filename: str
) -> HttpResponse:
    try:
        from weasyprint import HTML  # lazy: needs native pango libs (present in Docker image)
    except (ImportError, OSError) as exc:
        raise PdfUnavailable() from exc
    pdf = HTML(string=build_pdf_html(title, subtitle, headers, rows)).write_pdf()
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
    return resp
