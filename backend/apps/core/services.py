"""Business logic for core: audit logging, fiscal years, document numbering."""

from __future__ import annotations

import datetime as dt
from typing import Any

from django.core.exceptions import ValidationError
from django.db import models, transaction

from . import bsdate
from .models import AuditLog, DocumentSequence, FiscalYear

# ---------------------------------------------------------------- audit


def _client_ip(request) -> str | None:
    if request is None:
        return None
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")


def log_audit(
    *,
    user,
    action: str,
    instance: models.Model | None = None,
    model_label: str = "",
    changes: dict[str, Any] | None = None,
    request=None,
) -> AuditLog:
    if instance is not None:
        model_label = instance._meta.label
    return AuditLog.objects.create(
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action,
        model_label=model_label,
        object_id=str(instance.pk) if instance is not None and instance.pk else "",
        object_repr=str(instance)[:255] if instance is not None else "",
        changes=changes or {},
        ip_address=_client_ip(request),
    )


def diff_instances(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list]:
    """{field: [old, new]} for fields whose value changed. Values are stringified."""
    return {
        k: [str(before.get(k)), str(after.get(k))]
        for k in after
        if str(before.get(k)) != str(after.get(k))
    }


# ---------------------------------------------------------------- fiscal year


def get_or_create_fiscal_year(on_date: dt.date) -> FiscalYear:
    """Return the fiscal year containing `on_date`, creating it (Shrawan 1 .. Ashadh end)."""
    fy = FiscalYear.objects.filter(start_date__lte=on_date, end_date__gte=on_date).first()
    if fy:
        return fy
    start_year = bsdate.fiscal_year_start_bs_year(on_date)
    start, end = bsdate.fiscal_year_bounds(start_year)
    fy = FiscalYear(label=bsdate.fiscal_year_label(start_year), start_date=start, end_date=end)
    fy.full_clean()
    fy.save()
    return fy


def get_current_fiscal_year(today: dt.date | None = None) -> FiscalYear:
    today = today or dt.date.today()
    fy = get_or_create_fiscal_year(today)
    if not FiscalYear.objects.filter(is_current=True).exists():
        FiscalYear.objects.filter(pk=fy.pk).update(is_current=True)
        fy.is_current = True
    return fy


# ---------------------------------------------------------------- numbering

DEFAULT_PREFIXES = {
    "invoice": "INV",
    "sales_order": "SO",
    "quotation": "QT",
    "delivery": "DN",
    "purchase_order": "PO",
    "grn": "GRN",
    "purchase_invoice": "PI",
    "production": "PRD",
    "receipt": "RCT",
    "payment": "PMT",
    "journal": "JV",
    "roll": "ROLL",
    "opening": "OPN",
    "adjustment": "ADJ",
    "transfer": "TRF",
    "credit_note": "CN",
}


def resolve_prefix(doc_type: str) -> str:
    from .models import AppSetting

    overrides = AppSetting.load().document_prefixes or {}
    try:
        return overrides.get(doc_type) or DEFAULT_PREFIXES[doc_type]
    except KeyError as exc:
        raise ValueError(f"Unknown document type: {doc_type}") from exc


def next_document_number(doc_type: str, on_date: dt.date | None = None) -> str:
    """Atomically allocate e.g. 'INV-2083/84-00001'. Numbering restarts every fiscal year."""
    on_date = on_date or dt.date.today()
    prefix = resolve_prefix(doc_type)
    with transaction.atomic():
        fy = get_or_create_fiscal_year(on_date)
        if fy.is_closed:
            raise ValidationError(f"Fiscal year {fy.label} is closed.")
        seq, _ = DocumentSequence.objects.select_for_update().get_or_create(
            prefix=prefix, fiscal_year=fy
        )
        seq.last_number += 1
        seq.save(update_fields=["last_number"])
        return f"{prefix}-{fy.label}-{seq.last_number:05d}"
