import datetime as dt
import re

import pytest

from apps.accounts_users.roles import Role
from apps.core import services
from apps.core.models import AppSetting, AuditLog

pytestmark = pytest.mark.django_db
S = "/api/core/settings/"
LOGO = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def test_company_details_and_rules_can_be_saved(client_for):
    admin = client_for(Role.ADMIN)
    res = admin.patch(S, {"company_name": "Himal Weaving Pvt. Ltd.", "pan_number": "600123456", "address": "Balaju",
                         "allow_negative_stock": True, "credit_limit_rule": "block", "default_date_display": "ad",
                         "vat_rate": "13.00", "logo_data_url": LOGO, "document_prefixes": {"invoice": "TAX", "grn": "GR"}},
                     format="json")  # fmt: skip
    assert res.status_code == 200, res.data
    s = AppSetting.load()
    assert (s.allow_negative_stock, s.credit_limit_rule, s.pan_number) == (
        True,
        "block",
        "600123456",
    )
    assert services.next_document_number("invoice", dt.date(2026, 12, 1)).startswith("TAX-2083/84-")
    log = AuditLog.objects.filter(model_label="core.AppSetting").latest("id")
    assert "credit_limit_rule" in log.changes and log.changes["credit_limit_rule"] == [
        "warn",
        "block",
    ]


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"pan_number": "12345"}, "pan_number"),
        ({"pan_number": "ABCDEFGHI"}, "pan_number"),
        ({"vat_rate": "130"}, "vat_rate"),
        ({"logo_data_url": "https://evil.example/logo.png"}, "logo_data_url"),
        ({"logo_data_url": "data:text/html;base64,PHNjcmlwdD4="}, "logo_data_url"),
        ({"logo_data_url": "data:image/png;base64," + "A" * 500_000}, "logo_data_url"),
        ({"document_prefixes": {"nonsense": "X"}}, "document_prefixes"),
        ({"document_prefixes": {"invoice": "bad prefix!"}}, "document_prefixes"),
        ({"credit_limit_rule": "maybe"}, "credit_limit_rule"),
    ],
)
def test_invalid_settings_are_rejected(client_for, payload, field):
    res = client_for(Role.ADMIN).patch(S, payload, format="json")
    assert res.status_code == 400 and field in res.data


def test_only_admin_changes_settings_but_everyone_reads(client_for):
    for role in (Role.ACCOUNTANT, Role.SALES, Role.STORE, Role.PRODUCTION):
        assert client_for(role).patch(S, {"company_name": "x"}, format="json").status_code == 403
        assert client_for(role).get(S).status_code == 200


def test_logo_and_pan_reach_the_printed_invoice():
    s = AppSetting.load()
    s.company_name, s.pan_number, s.logo_data_url = "Himal Weaving", "600123456", LOGO
    s.save()
    from apps.sales.documents import _seller

    html = _seller()
    assert "Himal Weaving" in html and "600123456" in html and LOGO in html
    s.logo_data_url = "javascript:alert(1)"
    s.save()
    assert "javascript" not in _seller()


# ------------------------------------------------------------ audit log API


def test_audit_log_is_admin_only(client_for):
    for role in (Role.ACCOUNTANT, Role.SALES, Role.STORE, Role.PRODUCTION):
        assert client_for(role).get("/api/core/audit-logs/").status_code == 403
    assert client_for(Role.ADMIN).get("/api/core/audit-logs/").status_code == 200


def test_audit_log_lists_filters_searches_and_exports(client_for, make_user):
    admin = client_for(Role.ADMIN)
    sales = client_for(Role.SALES)
    sales.post("/api/masters/customers/", {"name": "Audit Me Traders"})
    cid = admin.get("/api/masters/customers/?search=Audit").data["results"][0]["id"]
    admin.patch(f"/api/masters/customers/{cid}/", {"credit_limit": "5000"})
    rows = admin.get("/api/core/audit-logs/").data["results"]
    assert rows[0]["timestamp"] >= rows[-1]["timestamp"]  # newest first
    created = admin.get("/api/core/audit-logs/?action=create&model_label=masters.Customer").data
    assert created["count"] == 1 and created["results"][0]["username"] == "sales_user"
    upd = admin.get(f"/api/core/audit-logs/?action=update&object_id={cid}").data["results"][0]
    assert upd["username"] == "admin_user" and upd["changes"]["credit_limit"] == ["0.00", "5000.00"]
    assert (
        admin.get("/api/core/audit-logs/?username=SALES_USER").data["count"] >= 1
    )  # case-insensitive
    assert admin.get("/api/core/audit-logs/?search=Audit+Me").data["count"] == 2
    today = dt.date.today().isoformat()
    assert admin.get(f"/api/core/audit-logs/?date_from={today}&date_to={today}").data["count"] >= 2
    assert admin.get("/api/core/audit-logs/?date_from=2999-01-01").data["count"] == 0
    res = admin.get("/api/core/audit-logs/?export=xlsx")
    assert res.status_code == 200 and "spreadsheetml" in res["Content-Type"]


def test_audit_log_endpoint_is_read_only(client_for):
    admin = client_for(Role.ADMIN)
    assert admin.post("/api/core/audit-logs/", {}).status_code == 405
    assert admin.delete("/api/core/audit-logs/1/").status_code == 404
    assert re.match(r"^application/json", admin.get("/api/core/audit-logs/")["Content-Type"])


def test_excel_export_handles_json_and_other_odd_values():
    import io

    from openpyxl import load_workbook

    from apps.core.exports import xlsx_response

    res = xlsx_response("t", ["a", "b", "c"], [[{"x": ["1", "2"]}, ["p", "q"], object]], "t")
    row = list(load_workbook(io.BytesIO(res.content)).active.iter_rows(values_only=True))[1]
    assert row[0] == '{"x": ["1", "2"]}' and row[1] == '["p", "q"]' and "object" in row[2]
