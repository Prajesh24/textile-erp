"""List endpoints must not run a query per row (N+1)."""

import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounts_users.roles import Role
from apps.inventory import services as stock
from apps.inventory.models import FabricRoll
from apps.masters.tests.factories import (
    CustomerFactory,
    FabricVariantFactory,
    LoomFactory,
    RawMaterialFactory,
    SupplierFactory,
    WarehouseFactory,
)
from apps.production import services as prod
from apps.purchases import services as buy
from apps.sales import services as sell

pytestmark = pytest.mark.django_db
TODAY = dt.date.today()
N = 12  # rows per list


@pytest.fixture
def busy(make_user):
    class B:
        pass

    b = B()
    b.admin = make_user("admin", "boss")
    b.fg, b.ys = WarehouseFactory(code="FG"), WarehouseFactory(code="YS")
    b.v, b.yarn, b.sup = (
        FabricVariantFactory(selling_price=D("100")),
        RawMaterialFactory(code="Y1"),
        SupplierFactory(),
    )
    b.cust = CustomerFactory(credit_limit=0)
    stock.post_opening_stock(date=TODAY - dt.timedelta(days=40), materials=[
        {"raw_material": b.yarn, "warehouse": b.ys, "qty": D("100000"), "rate": D("10")}], rolls=[
        {"variant": b.v, "warehouse": b.fg, "length_m": 50, "rate_per_m": 40}] * (N * 2))  # fmt: skip
    rolls = list(FabricRoll.objects.order_by("id"))
    for i in range(N):
        sell.post_invoice(sell.create_invoice(header={"customer": b.cust, "date": TODAY - dt.timedelta(days=i)},
                                              rolls=rolls[2 * i: 2 * i + 2]))  # fmt: skip
        po = buy.confirm_order(buy.create_order(header={"supplier": b.sup, "date": TODAY},
                               lines=[{"raw_material": b.yarn, "qty": 10, "rate": 10}] * 2))  # fmt: skip
        buy.post_receipt(buy.create_receipt(header={"supplier": b.sup, "order": po, "warehouse": b.ys, "date": TODAY},
                                            lines=[{"raw_material": b.yarn, "qty": 5}] * 2))  # fmt: skip
    from apps.core.services import log_audit

    for _ in range(3):
        log_audit(
            user=b.admin, action="create", model_label="masters.Customer", changes={"a": ["1", "2"]}
        )
    for i in range(N):
        loom = LoomFactory()
        e = prod.create_entry(header={"date": TODAY - dt.timedelta(days=i), "shift": "day", "loom": loom, "variant": b.v,
                                      "warehouse": b.fg}, yarn_lines=[{"raw_material": b.yarn, "warehouse": b.ys, "qty_kg": 5}] * 2,
                              roll_lines=[{"length_m": 30}] * 2)  # fmt: skip
        prod.confirm_entry(e, user=b.admin)
    return b


@pytest.mark.parametrize(
    ("role", "url", "budget"),
    [
        (Role.ADMIN, "/api/sales/invoices/", 14),
        (Role.ADMIN, "/api/sales/invoices/?search=ROLL", 16),
        (Role.ADMIN, "/api/production/entries/", 14),
        (Role.ADMIN, "/api/purchases/orders/", 12),
        (Role.ADMIN, "/api/purchases/receipts/", 12),
        (Role.ADMIN, "/api/inventory/rolls/", 10),
        (Role.ADMIN, "/api/inventory/movements/", 10),
        (Role.ADMIN, "/api/accounting/journals/", 10),
        (Role.ADMIN, "/api/core/audit-logs/", 10),
        (Role.SALES, "/api/sales/available-rolls/", 10),
        (Role.ADMIN, "/api/masters/variants/", 10),
    ],
)  # fmt: skip
def test_list_endpoints_use_a_bounded_number_of_queries(
    client_for, busy, django_assert_max_num_queries, role, url, budget
):
    c = client_for(role)
    c.get(url)  # warm caches (content types, settings)
    with django_assert_max_num_queries(budget):
        res = c.get(url)
    assert (
        res.status_code == 200
        and (res.data["count"] if "count" in res.data else len(res.data)) >= 1
    )


def test_query_count_does_not_grow_with_rows(client_for, busy, django_assert_num_queries):
    """Same query count for 1 row and for a full page: no per-row queries."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    c = client_for(Role.ADMIN)
    c.get("/api/sales/invoices/")
    counts = []
    for size in (1, N):
        with CaptureQueriesContext(connection) as ctx:
            c.get(f"/api/sales/invoices/?page_size={size}")
        counts.append(len(ctx))
    assert counts[0] == counts[1]
