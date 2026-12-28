import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounts_users.roles import Role
from apps.core.models import AppSetting, AuditLog
from apps.inventory import services as stock
from apps.inventory.models import FabricRoll
from apps.masters.tests.factories import (
    ColorFactory,
    CustomerFactory,
    FabricQualityFactory,
    FabricVariantFactory,
    SupplierFactory,
    WarehouseFactory,
)
from apps.sales import services as svc
from apps.sales.documents import amount_in_words, copy_label, number_to_words

pytestmark = pytest.mark.django_db
S = "/api/sales"
TODAY = dt.date.today()


@pytest.fixture
def w():
    class W:
        fg = WarehouseFactory(code="FG")
        cust = CustomerFactory(
            name="Everest Traders", credit_limit=D("20000"), pan_vat_no="302345678"
        )
        v = FabricVariantFactory(quality=FabricQualityFactory(name="Poplin"), color=ColorFactory(name="Navy"),
                                 selling_price=D("100"))  # fmt: skip

    x = W()
    stock.post_opening_stock(date=TODAY - dt.timedelta(days=1), materials=[],
                             rolls=[{"variant": x.v, "warehouse": x.fg, "length_m": 100, "rate_per_m": 60},
                                    {"variant": x.v, "warehouse": x.fg, "length_m": 80, "rate_per_m": 60}])  # fmt: skip
    x.r1, x.r2 = FabricRoll.objects.order_by("id")
    return x


# ------------------------------------------------------------ amount in words and documents


@pytest.mark.parametrize(
    ("n", "words"),
    [(0, "Zero"), (7, "Seven"), (19, "Nineteen"), (40, "Forty"), (101, "One Hundred One"),
     (1000, "One Thousand"), (12345, "Twelve Thousand Three Hundred Forty Five"),
     (100000, "One Lakh"), (123456, "One Lakh Twenty Three Thousand Four Hundred Fifty Six"),
     (10000000, "One Crore"), (123456789, "Twelve Crore Thirty Four Lakh Fifty Six Thousand Seven Hundred Eighty Nine"),
     (1000000000, "One Hundred Crore")],
)  # fmt: skip
def test_number_to_words_uses_nepali_grouping(n, words):
    assert number_to_words(n) == words


def test_amount_in_words_rupees_and_paisa():
    assert amount_in_words(D("24860")) == "Rupees Twenty Four Thousand Eight Hundred Sixty Only"
    assert amount_in_words(D("123456.78")) == (
        "Rupees One Lakh Twenty Three Thousand Four Hundred Fifty Six and Paisa Seventy Eight Only"
    )
    assert amount_in_words(D("0.05")) == "Rupees Zero and Paisa Five Only"


def test_copy_label_marks_reprints():
    assert copy_label(1) == ("ORIGINAL", "")
    badge, mark = copy_label(3)
    assert "COPY" in badge and "print 3" in badge and mark == "COPY"


def test_invoice_html_has_the_nepal_vat_fields(w):
    s = AppSetting.load()
    s.company_name, s.address, s.pan_number = (
        "Himal Weaving Pvt. Ltd.",
        "Balaju, Kathmandu",
        "600123456",
    )
    s.save()
    inv = svc.post_invoice(
        svc.create_invoice(header={"customer": w.cust, "date": TODAY}, rolls=[w.r1])
    )
    from apps.sales.documents import invoice_html

    html = invoice_html(inv)
    for needle in ("TAX INVOICE", "Himal Weaving Pvt. Ltd.", "600123456", "Everest Traders", "302345678",
                   inv.number, " BS ", TODAY.isoformat(), "11,300.00", "10,000.00", "1,300.00",
                   "Rupees Eleven Thousand Three Hundred Only", "ORIGINAL", w.r1.roll_no):  # fmt: skip
        assert needle in html, needle
    assert "COPY" in invoice_html(inv, print_count=2)


def test_invoice_html_escapes_buyer_text(w):
    w.cust.name = "<script>alert(1)</script> & Sons"
    w.cust.save()
    from apps.sales.documents import invoice_html

    inv = svc.create_invoice(header={"customer": w.cust, "date": TODAY}, rolls=[w.r1])
    html = invoice_html(inv)
    assert "<script>" not in html and "&lt;script&gt;" in html


# ------------------------------------------------------------ API


def inv_body(w, rolls, **over):
    return {
        "customer": w.cust.pk,
        "date": TODAY.isoformat(),
        "roll_ids": [r.pk for r in rolls],
        **over,
    }


def test_module_access(client_for):
    for role in (Role.STORE, Role.PRODUCTION):
        assert client_for(role).get(f"{S}/invoices/").status_code == 403
    for role in (Role.SALES, Role.ACCOUNTANT, Role.ADMIN):
        assert client_for(role).get(f"{S}/invoices/").status_code == 200


def test_sales_invoice_flow_via_api_with_credit_warning(client_for, w):
    c = client_for(Role.SALES)
    res = c.post(f"{S}/invoices/", inv_body(w, [w.r1, w.r2], pricing=[{"variant": w.v.pk, "rate": "150", "discount_pct": "10"}]),
                 format="json")  # fmt: skip
    assert res.status_code == 201, res.data
    assert res.data["taxable_amount"] == "24300.00" and res.data["total"] == "27459.00"
    assert res.data["lines"][0]["rolls_count"] == 2 and res.data["buyer_pan"] == "302345678"
    iid = res.data["id"]
    posted = c.post(f"{S}/invoices/{iid}/post/")
    assert posted.status_code == 200 and posted.data["status"] == "posted"
    assert (
        "Credit limit exceeded" in posted.data["warnings"][0]
    )  # 27,459 > 20,000 (default rule: warn)
    assert c.get(f"{S}/invoices/{iid}/").data["warnings"] == []  # only returned by the post call
    assert AuditLog.objects.filter(model_label="sales.SalesInvoice", action="update").exists()
    assert (
        c.put(f"{S}/invoices/{iid}/", inv_body(w, [w.r1]), format="json").status_code == 400
    )  # posted: locked
    assert c.delete(f"{S}/invoices/{iid}/").status_code == 405


def test_sales_staff_cannot_cancel_but_accountant_can(client_for, w):
    sales, acct = client_for(Role.SALES), client_for(Role.ACCOUNTANT)
    iid = sales.post(f"{S}/invoices/", inv_body(w, [w.r1]), format="json").data["id"]
    sales.post(f"{S}/invoices/{iid}/post/")
    assert sales.post(f"{S}/invoices/{iid}/cancel/").status_code == 403
    res = acct.post(f"{S}/invoices/{iid}/cancel/")
    assert res.status_code == 200 and res.data["status"] == "cancelled"
    assert FabricRoll.objects.get(pk=w.r1.pk).status == "in_stock"
    assert AuditLog.objects.filter(action="cancel", model_label="sales.SalesInvoice").exists()


def test_receipt_and_cancel_permissions(client_for, w):
    sales, acct = client_for(Role.SALES), client_for(Role.ACCOUNTANT)
    iid = sales.post(f"{S}/invoices/", inv_body(w, [w.r1]), format="json").data["id"]
    sales.post(f"{S}/invoices/{iid}/post/")
    rec = sales.post(f"{S}/receipts/", {"customer": w.cust.pk, "date": TODAY.isoformat(), "amount": "11300",
                     "method": "bank", "allocations": [{"invoice": iid, "amount": "11300"}]}, format="json")  # fmt: skip
    assert rec.status_code == 201 and rec.data["unallocated"] == "0.00"
    assert sales.get(f"{S}/invoices/{iid}/").data["outstanding"] == "0.00"
    rid = rec.data["id"]
    assert sales.post(f"{S}/receipts/{rid}/cancel/").status_code == 403
    assert acct.post(f"{S}/receipts/{rid}/cancel/").data["status"] == "cancelled"
    assert acct.put(f"{S}/receipts/{rid}/", {}, format="json").status_code == 405


def test_delivery_order_quotation_via_api(client_for, w):
    c = client_for(Role.SALES)
    q = c.post(f"{S}/quotations/", {"customer": w.cust.pk, "date": TODAY.isoformat(),
               "lines": [{"variant": w.v.pk, "qty_m": "180", "rate": "100"}]}, format="json")  # fmt: skip
    assert q.status_code == 201 and q.data["total"] == "20340.00"
    qid = q.data["id"]
    assert c.post(f"{S}/quotations/{qid}/send/").data["status"] == "sent"
    order = c.post(f"{S}/quotations/{qid}/convert/")
    assert order.status_code == 201 and order.data["quotation"] == qid
    oid = order.data["id"]
    assert c.post(f"{S}/orders/{oid}/confirm/").data["status"] == "confirmed"
    d = c.post(f"{S}/deliveries/", {"customer": w.cust.pk, "order": oid, "date": TODAY.isoformat(),
               "vehicle_no": "Ba 2 Pa 1", "roll_ids": [w.r1.pk, w.r2.pk]}, format="json")  # fmt: skip
    assert d.status_code == 201 and d.data["total_meters"] == "180.00" and len(d.data["rolls"]) == 2
    did = d.data["id"]
    assert c.post(f"{S}/deliveries/{did}/post/").data["status"] == "posted"
    assert FabricRoll.objects.get(pk=w.r1.pk).status == "reserved"
    inv = c.post(
        f"{S}/invoices/",
        {"customer": w.cust.pk, "date": TODAY.isoformat(), "delivery": did},
        format="json",
    )
    assert inv.status_code == 201 and inv.data["order"] == oid and inv.data["total"] == "20340.00"
    c.post(f"{S}/invoices/{inv.data['id']}/post/")
    assert c.get(f"{S}/orders/{oid}/").data["status"] == "completed"
    assert c.get(f"{S}/deliveries/{did}/").data["status"] == "invoiced"


def test_sales_return_via_api(client_for, w):
    c = client_for(Role.SALES)
    iid = c.post(f"{S}/invoices/", inv_body(w, [w.r1, w.r2]), format="json").data["id"]
    c.post(f"{S}/invoices/{iid}/post/")
    inv = c.get(f"{S}/invoices/{iid}/").data
    ir = next(r for r in inv["rolls"] if r["roll"] == w.r2.pk)["id"]
    res = c.post(f"{S}/returns/", {"invoice": iid, "date": TODAY.isoformat(), "reason": "Damaged in transit",
                 "invoice_roll_ids": [ir]}, format="json")  # fmt: skip
    assert res.status_code == 201, res.data
    assert (
        res.data["number"].startswith("CN-") and res.data["total"] == "9040.00"
    )  # 80 m * 100 + 13%
    assert c.get(f"{S}/invoices/{iid}/").data["returned_amount"] == "9040.00"
    assert c.put(f"{S}/returns/{res.data['id']}/", {}, format="json").status_code == 405
    assert c.post(f"{S}/returns/{res.data['id']}/cancel/").status_code == 403  # sales cannot cancel


def test_available_rolls_picker_and_customer_summary(client_for, w):
    c = client_for(Role.SALES)
    res = c.get(f"{S}/available-rolls/", {"search": "poplin"})
    assert res.status_code == 200 and res.data["count"] == 2
    row = res.data["results"][0]
    assert {
        "roll_no",
        "quality_name",
        "color_name",
        "length_m",
        "grade",
        "warehouse_code",
    } <= row.keys()
    assert "cost" not in str(row).lower() and "value" not in row
    FabricRoll.objects.filter(pk=w.r1.pk).update(status="sold")
    assert c.get(f"{S}/available-rolls/").data["count"] == 1  # only rolls in stock
    assert c.get(f"{S}/available-rolls/?grade=B").data["count"] == 0
    s = c.get(f"{S}/customers/{w.cust.pk}/summary/").data
    assert (
        D(str(s["outstanding"])) == 0
        and D(str(s["credit_limit"])) == D("20000")
        and s["open_invoices"] == []
    )
    assert c.get(f"{S}/customers/99999/summary/").status_code == 404


def test_invoice_pdf_endpoint_counts_prints_and_marks_copies(client_for, w):
    c = client_for(Role.SALES)
    iid = c.post(f"{S}/invoices/", inv_body(w, [w.r1]), format="json").data["id"]
    assert c.get(f"{S}/invoices/{iid}/pdf/?html=1").status_code == 400  # drafts cannot be printed
    c.post(f"{S}/invoices/{iid}/post/")
    first = c.get(f"{S}/invoices/{iid}/pdf/?html=1")
    assert (
        first.status_code == 200
        and "text/html" in first["Content-Type"]
        and "ORIGINAL" in first.content.decode()
    )
    second = c.get(f"{S}/invoices/{iid}/pdf/?html=1").content.decode()
    assert "COPY OF ORIGINAL (print 2)" in second
    assert c.get(f"{S}/invoices/{iid}/").data["print_count"] == 2


def test_challan_html_via_api(client_for, w):
    c = client_for(Role.SALES)
    did = c.post(f"{S}/deliveries/", {"customer": w.cust.pk, "date": TODAY.isoformat(), "vehicle_no": "Ba 9 Cha 1",
                 "roll_ids": [w.r1.pk, w.r2.pk]}, format="json").data["id"]  # fmt: skip
    assert c.get(f"{S}/deliveries/{did}/pdf/?html=1").status_code == 400  # not dispatched yet
    c.post(f"{S}/deliveries/{did}/post/")
    html = c.get(f"{S}/deliveries/{did}/pdf/?html=1").content.decode()
    assert (
        "DELIVERY CHALLAN" in html
        and "Ba 9 Cha 1" in html
        and w.r1.roll_no in html
        and "180.00" in html
    )


def test_pdf_falls_back_to_the_printable_page_without_native_libs(client_for, w):
    c = client_for(Role.SALES)
    iid = c.post(f"{S}/invoices/", inv_body(w, [w.r1]), format="json").data["id"]
    c.post(f"{S}/invoices/{iid}/post/")
    res = c.get(f"{S}/invoices/{iid}/pdf/")
    assert res.status_code == 200
    if res.content[:4] != b"%PDF":  # pango missing: the invoice opens in the browser to print
        assert b"window.print()" in res.content and b"Tax Invoice" in res.content


def test_supplier_summary_endpoint(client_for):
    sup = SupplierFactory()
    res = client_for(Role.ACCOUNTANT).get(f"/api/purchases/suppliers/{sup.pk}/summary/")
    assert (
        res.status_code == 200
        and res.data["open_invoices"] == []
        and D(str(res.data["outstanding"])) == 0
    )
    assert client_for(Role.ADMIN).get("/api/purchases/suppliers/99999/summary/").status_code == 404
