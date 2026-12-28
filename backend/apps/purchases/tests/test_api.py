import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounting.models import Account
from apps.accounts_users.roles import Role
from apps.core.models import AuditLog
from apps.masters.tests.factories import RawMaterialFactory, SupplierFactory, WarehouseFactory

pytestmark = pytest.mark.django_db
P = "/api/purchases"
TODAY = dt.date.today().isoformat()


@pytest.fixture
def w():
    class W:
        sup = SupplierFactory()
        ys = WarehouseFactory(code="YS")
        yarn = RawMaterialFactory(code="Y30")

    return W()


def po_body(w, **over):
    return {"supplier": w.sup.pk, "date": TODAY,
            "lines": [{"raw_material": w.yarn.pk, "qty": "100", "rate": "50"}], **over}  # fmt: skip


def test_module_access_by_role(client_for):
    assert client_for(Role.SALES).get(f"{P}/orders/").status_code == 403
    assert client_for(Role.PRODUCTION).get(f"{P}/invoices/").status_code == 403
    for role in (Role.STORE, Role.ACCOUNTANT, Role.ADMIN):
        assert client_for(role).get(f"{P}/orders/").status_code == 200


def test_store_keeper_buys_and_receives_but_cannot_invoice_or_pay(client_for, w):
    store = client_for(Role.STORE)
    oid = store.post(f"{P}/orders/", po_body(w), format="json").data["id"]
    assert store.post(f"{P}/orders/{oid}/confirm/").status_code == 200
    rid = store.post(f"{P}/receipts/", {"supplier": w.sup.pk, "order": oid, "warehouse": w.ys.pk, "date": TODAY,
                     "lines": [{"raw_material": w.yarn.pk, "qty": "60"}]}, format="json").data["id"]  # fmt: skip
    assert store.post(f"{P}/receipts/{rid}/post/").status_code == 200
    assert store.get(f"{P}/invoices/").status_code == 200  # can look
    assert (
        store.post(
            f"{P}/invoices/", {"supplier": w.sup.pk, "date": TODAY, "receipt": rid}, format="json"
        ).status_code
        == 403
    )
    assert (
        store.post(
            f"{P}/payments/", {"supplier": w.sup.pk, "date": TODAY, "amount": "1", "method": "cash"}
        ).status_code
        == 403
    )


def test_full_api_chain_with_books(client_for, w):
    acct, store = client_for(Role.ACCOUNTANT), client_for(Role.STORE)
    res = store.post(f"{P}/orders/", po_body(w), format="json")
    assert (
        res.status_code == 201
        and res.data["total"] == "5650.00"
        and res.data["lines"][0]["amount"] == "5650.00"
    )
    oid = res.data["id"]
    assert store.post(f"{P}/orders/{oid}/confirm/").data["status"] == "confirmed"
    rid = store.post(f"{P}/receipts/", {"supplier": w.sup.pk, "order": oid, "warehouse": w.ys.pk, "date": TODAY,
                     "supplier_ref": "CH-1", "lines": [{"raw_material": w.yarn.pk, "qty": "100"}]}, format="json").data["id"]  # fmt: skip
    got = store.post(f"{P}/receipts/{rid}/post/")
    assert got.data["status"] == "posted" and got.data["total_value"] == "5000.00"
    assert store.get(f"{P}/orders/{oid}/").data["status"] == "received"

    inv = acct.post(
        f"{P}/invoices/",
        {"supplier": w.sup.pk, "date": TODAY, "receipt": rid, "supplier_bill_no": "B-1"},
        format="json",
    )
    assert inv.status_code == 201, inv.data
    assert inv.data["total"] == "5650.00" and inv.data["receipt_number"] == got.data["number"]
    iid = inv.data["id"]
    assert acct.post(f"{P}/invoices/{iid}/post/").data["status"] == "posted"
    assert acct.get(f"{P}/receipts/{rid}/").data["invoice_number"] == inv.data["number"]

    pay = acct.post(
        f"{P}/payments/",
        {
            "supplier": w.sup.pk,
            "date": TODAY,
            "amount": "5650",
            "method": "bank",
            "reference": "CHQ-55",
            "allocations": [{"invoice": iid, "amount": "5650"}],
        },
        format="json",
    )
    assert pay.status_code == 201, pay.data
    assert pay.data["unallocated"] == "0.00" and pay.data["account_name"] == "Bank - Main Account"
    after = acct.get(f"{P}/invoices/{iid}/").data
    assert after["paid_amount"] == "5650.00" and after["outstanding"] == "0.00"
    pid = pay.data["id"]
    assert acct.put(f"{P}/payments/{pid}/", {}, format="json").status_code == 405  # immutable
    assert acct.post(f"{P}/payments/{pid}/cancel/").data["status"] == "cancelled"
    assert acct.get(f"{P}/invoices/{iid}/").data["outstanding"] == "5650.00"
    kinds = set(
        AuditLog.objects.filter(model_label="purchases.SupplierPayment").values_list(
            "action", flat=True
        )
    )
    assert {"create", "cancel"} <= kinds


def test_state_errors_return_400_with_message(client_for, w):
    store = client_for(Role.STORE)
    oid = store.post(f"{P}/orders/", po_body(w), format="json").data["id"]
    res = store.post(
        f"{P}/receipts/",
        {
            "supplier": w.sup.pk,
            "order": oid,
            "warehouse": w.ys.pk,
            "date": TODAY,
            "lines": [{"raw_material": w.yarn.pk, "qty": "5"}],
        },
        format="json",
    )
    assert res.status_code == 400 and "cannot be received" in res.data["detail"]  # PO still draft
    assert store.post(f"{P}/orders/{oid}/confirm/").status_code == 200
    assert store.post(f"{P}/orders/{oid}/confirm/").status_code == 400
    assert (
        store.put(f"{P}/orders/{oid}/", po_body(w), format="json").status_code == 400
    )  # confirmed: locked
    assert store.delete(f"{P}/orders/{oid}/").status_code == 405


def test_standalone_expense_invoice_via_api(client_for, w):
    acct = client_for(Role.ACCOUNTANT)
    elec = Account.objects.get(code="5300").pk
    res = acct.post(
        f"{P}/invoices/",
        {
            "supplier": w.sup.pk,
            "date": TODAY,
            "supplier_bill_no": "E-5",
            "lines": [{"account": elec, "description": "Power", "rate": "2000", "qty": "1"}],
        },
        format="json",
    )
    assert res.status_code == 201 and D(res.data["total"]) == D("2260.00")
    assert res.data["lines"][0]["account_name"] == "Electricity"
    bad = acct.post(
        f"{P}/invoices/",
        {
            "supplier": w.sup.pk,
            "date": TODAY,
            "lines": [{"account": Account.objects.get(code="1110").pk, "rate": "1"}],
        },
        format="json",
    )
    assert bad.status_code == 400  # not an expense account (serializer queryset)


def test_lists_filter_search_and_export(client_for, w):
    store = client_for(Role.STORE)
    store.post(f"{P}/orders/", po_body(w), format="json")
    other = SupplierFactory()
    store.post(f"{P}/orders/", po_body(w, supplier=other.pk), format="json")
    assert store.get(f"{P}/orders/?supplier={other.pk}").data["count"] == 1
    assert store.get(f"{P}/orders/?status=confirmed").data["count"] == 0
    assert store.get(f"{P}/orders/?date_from=2999-01-01").data["count"] == 0
    assert "spreadsheetml" in store.get(f"{P}/orders/?export=xlsx")["Content-Type"]
