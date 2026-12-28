import datetime as dt

import pytest

from apps.accounts_users.roles import Role
from apps.masters.tests.factories import RawMaterialFactory, SupplierFactory
from apps.purchases import services as pur

pytestmark = pytest.mark.django_db
TODAY = dt.date.today()
URL = "/api/dashboard/calendar/"


def window(cli, **kw):
    return cli.get(URL, {"date_from": str(TODAY - dt.timedelta(days=5)),
                         "date_to": str(TODAY + dt.timedelta(days=95)), **kw})  # fmt: skip


@pytest.fixture
def india_order():
    o = pur.create_order(
        header={"supplier": SupplierFactory(name="Tirumalai"), "date": TODAY, "origin": "india"},
        lines=[{"raw_material": RawMaterialFactory(), "qty": 10, "rate": 100}],
    )
    pur.confirm_order(o)
    return pur.update_shipment(o, data={"bbni_date": TODAY, "border_arrival_date": TODAY})


def test_calendar_lists_shipment_stages_and_payment_due_for_purchasing_roles(
    client_for, india_order
):
    res = window(client_for(Role.ADMIN))
    assert res.status_code == 200
    kinds = [(e["type"], e["title"]) for e in res.data]
    assert ("shipment", f"BBNI made, given to transport · {india_order.number}") in kinds
    assert ("shipment", f"Yarn reached the border · {india_order.number}") in kinds
    due = next(e for e in res.data if e["type"] == "payment_due")
    assert due["date"] == TODAY + dt.timedelta(days=90) and due["amount"] == india_order.total


def test_calendar_is_limited_to_the_users_modules_and_validates_the_range(client_for, india_order):
    assert window(client_for(Role.PRODUCTION)).data == []  # no purchases or sales access
    bad = client_for(Role.ADMIN).get(URL, {"date_from": "2026-01-01", "date_to": "2027-12-31"})
    assert bad.status_code == 400
    assert client_for(Role.ADMIN).get(URL).status_code == 400
