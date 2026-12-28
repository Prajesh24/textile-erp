import datetime as dt

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.accounts_users.roles import Role
from apps.core import bsdate, services
from apps.core.models import AppSetting, AuditLog, DocumentSequence, FiscalYear

pytestmark = pytest.mark.django_db


# ------------------------------------------------------------ BS dates


def test_fiscal_year_bounds_2083():
    start, end = bsdate.fiscal_year_bounds(2083)
    assert bsdate.format_bs(start) == "2083-04-01"  # Shrawan 1
    assert bsdate.ad_to_bs(end).month == 3  # last day of Ashadh
    assert bsdate.ad_to_bs(end + dt.timedelta(days=1)).month == 4
    assert bsdate.fiscal_year_label(2083) == "2083/84"
    assert bsdate.fiscal_year_label(2099) == "2099/00"


def test_fiscal_year_for_date_boundaries():
    start, end = bsdate.fiscal_year_bounds(2083)
    assert bsdate.fiscal_year_start_bs_year(start) == 2083
    assert bsdate.fiscal_year_start_bs_year(end) == 2083
    assert bsdate.fiscal_year_start_bs_year(start - dt.timedelta(days=1)) == 2082


def test_bs_roundtrip():
    d = dt.date(2026, 12, 1)
    b = bsdate.ad_to_bs(d)
    assert bsdate.bs_to_ad(b.year, b.month, b.day) == d
    assert (b.year, b.month) == (2083, 8)  # Mangsir 2083


# ------------------------------------------------------------ fiscal year


def test_get_or_create_fiscal_year_is_idempotent():
    d = dt.date(2026, 12, 1)
    a = services.get_or_create_fiscal_year(d)
    b = services.get_or_create_fiscal_year(d)
    assert a.pk == b.pk and a.label == "2083/84"
    assert FiscalYear.objects.count() == 1


def test_overlapping_fiscal_year_rejected():
    fy = services.get_or_create_fiscal_year(dt.date(2026, 12, 1))
    overlap = FiscalYear(
        label="X", start_date=fy.start_date + dt.timedelta(days=10), end_date=fy.end_date
    )
    with pytest.raises(ValidationError):
        overlap.full_clean()


def test_only_one_current_fiscal_year():
    a = services.get_or_create_fiscal_year(dt.date(2026, 12, 1))
    b = services.get_or_create_fiscal_year(dt.date(2027, 12, 1))
    FiscalYear.objects.filter(pk=a.pk).update(is_current=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        FiscalYear.objects.filter(pk=b.pk).update(is_current=True)


# ------------------------------------------------------------ numbering


def test_document_numbers_increment_and_format():
    d = dt.date(2026, 12, 1)
    assert services.next_document_number("invoice", d) == "INV-2083/84-00001"
    assert services.next_document_number("invoice", d) == "INV-2083/84-00002"
    assert services.next_document_number("grn", d) == "GRN-2083/84-00001"  # separate counter


def test_numbering_restarts_each_fiscal_year():
    assert services.next_document_number("invoice", dt.date(2026, 12, 1)) == "INV-2083/84-00001"
    assert services.next_document_number("invoice", dt.date(2027, 12, 1)) == "INV-2084/85-00001"
    assert services.next_document_number("invoice", dt.date(2026, 12, 2)) == "INV-2083/84-00002"


def test_prefix_override_from_settings():
    s = AppSetting.load()
    s.document_prefixes = {"invoice": "TAX"}
    s.save()
    assert services.next_document_number("invoice", dt.date(2026, 12, 1)).startswith("TAX-")


def test_unknown_document_type():
    with pytest.raises(ValueError):
        services.next_document_number("nonsense")


def test_cannot_number_into_closed_fiscal_year():
    d = dt.date(2026, 12, 1)
    fy = services.get_or_create_fiscal_year(d)
    FiscalYear.objects.filter(pk=fy.pk).update(is_closed=True)
    with pytest.raises(ValidationError):
        services.next_document_number("invoice", d)
    assert DocumentSequence.objects.count() == 0


# ------------------------------------------------------------ audit log


def test_audit_log_is_immutable():
    log = services.log_audit(user=None, action="create", model_label="x.Y")
    log.object_repr = "tampered"
    with pytest.raises(ValidationError):
        log.save()
    with pytest.raises(ValidationError):
        log.delete()
    assert AuditLog.objects.count() == 1


def test_diff_instances():
    assert services.diff_instances({"a": 1, "b": 2}, {"a": 1, "b": 3}) == {"b": ["2", "3"]}


# ------------------------------------------------------------ settings singleton & API


def test_settings_singleton():
    a = AppSetting.load()
    b = AppSetting(company_name="Other")
    b.save()
    assert b.pk == 1 and AppSetting.objects.count() == 1
    assert a.allow_negative_stock is False  # default: block negative stock
    with pytest.raises(ValidationError):
        b.delete()


def test_health_is_public(anon_client):
    res = anon_client.get("/api/core/health/")
    assert res.status_code == 200 and res.data == {"status": "ok"}


def test_context_endpoint(client_for):
    res = client_for(Role.SALES).get("/api/core/context/")
    assert res.status_code == 200
    assert {"today_ad", "today_bs", "fiscal_year"} <= res.data.keys()
    assert res.data["fiscal_year"]["is_current"] is True


def test_settings_update_admin_only_and_audited(client_for):
    payload = {"company_name": "Himal Weaving", "allow_negative_stock": True}
    assert client_for(Role.SALES).patch("/api/core/settings/", payload).status_code == 403
    admin = client_for(Role.ADMIN)
    assert admin.patch("/api/core/settings/", payload).status_code == 200
    assert AppSetting.load().company_name == "Himal Weaving"
    assert AuditLog.objects.filter(model_label="core.AppSetting", action="update").exists()
    # anyone authenticated may read
    assert client_for(Role.STORE).get("/api/core/settings/").status_code == 200


def test_openapi_docs_available(anon_client):
    assert anon_client.get("/api/schema/").status_code == 200
    assert anon_client.get("/api/docs/").status_code == 200
