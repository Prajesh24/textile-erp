from io import BytesIO

import pytest
from django.db import IntegrityError, transaction
from openpyxl import load_workbook

from apps.accounts_users.roles import Role
from apps.core.models import AuditLog
from apps.masters.models import Customer, FabricVariant, Unit

from .factories import ColorFactory, FabricQualityFactory, FabricVariantFactory

pytestmark = pytest.mark.django_db
BASE = "/api/masters"


def test_standard_units_are_seeded():
    assert set(Unit.objects.values_list("code", flat=True)) >= {
        "kg",
        "meter",
        "roll",
        "piece",
        "liter",
    }


def test_variant_sku_is_generated_and_pair_is_unique():
    q, c = FabricQualityFactory(code="plain60"), ColorFactory(code="red")
    v = FabricVariant.objects.create(quality=q, color=c)
    assert v.sku == "PLAIN60-RED"
    with pytest.raises(IntegrityError), transaction.atomic():
        FabricVariant.objects.create(quality=q, color=c)


def test_sku_cannot_be_set_through_api(client_for):
    q, c = FabricQualityFactory(code="TWL"), ColorFactory(code="BLU")
    res = client_for(Role.STORE).post(
        f"{BASE}/variants/", {"quality": q.pk, "color": c.pk, "sku": "HACK"}
    )
    assert res.status_code == 201 and res.data["sku"] == "TWL-BLU"


def test_anonymous_is_rejected(anon_client):
    assert anon_client.get(f"{BASE}/looms/").status_code == 401


@pytest.mark.parametrize(
    ("role", "path", "payload", "ok"),
    [
        (Role.SALES, "customers", {"name": "ABC Traders"}, True),
        (Role.ACCOUNTANT, "customers", {"name": "XYZ"}, True),
        (Role.STORE, "customers", {"name": "Nope"}, False),
        (Role.PRODUCTION, "looms", {"code": "Loom-01"}, True),
        (Role.SALES, "looms", {"code": "Loom-02"}, False),
        (Role.STORE, "warehouses", {"code": "YS", "name": "Yarn Store"}, True),
        (Role.PRODUCTION, "warehouses", {"code": "YS", "name": "Yarn Store"}, False),
        (Role.ADMIN, "colors", {"code": "RED", "name": "Red"}, True),
    ],
)
def test_write_permissions_by_role(client_for, role, path, payload, ok):
    res = client_for(role).post(f"{BASE}/{path}/", payload)
    assert res.status_code == (201 if ok else 403), res.data


def test_everyone_with_masters_can_read(client_for):
    for role in (Role.SALES, Role.STORE, Role.PRODUCTION, Role.ACCOUNTANT):
        assert client_for(role).get(f"{BASE}/customers/").status_code == 200


def test_duplicate_code_rejected(client_for):
    c = client_for(Role.ADMIN)
    assert c.post(f"{BASE}/colors/", {"code": "RED", "name": "Red"}).status_code == 201
    assert c.post(f"{BASE}/colors/", {"code": "RED", "name": "Other"}).status_code == 400


def test_delete_is_soft_and_audited(client_for):
    c = client_for(Role.ADMIN)
    cid = c.post(f"{BASE}/customers/", {"name": "Gone Ltd"}).data["id"]
    assert c.delete(f"{BASE}/customers/{cid}/").status_code == 204
    assert Customer.objects.get(pk=cid).is_active is False
    assert AuditLog.objects.filter(action="delete", object_id=str(cid)).exists()
    # still retrievable and filterable; can be reactivated
    assert c.get(f"{BASE}/customers/?is_active=false").data["count"] == 1
    assert c.patch(f"{BASE}/customers/{cid}/", {"is_active": True}).status_code == 200


def test_update_audit_records_changed_fields_only(client_for):
    c = client_for(Role.ADMIN)
    cid = c.post(f"{BASE}/customers/", {"name": "A", "credit_limit": "1000"}).data["id"]
    c.patch(f"{BASE}/customers/{cid}/", {"credit_limit": "2500.00"})
    log = AuditLog.objects.filter(action="update", object_id=str(cid)).latest("id")
    assert log.changes == {"credit_limit": ["1000.00", "2500.00"]}


def test_search_and_filter(client_for):
    FabricVariantFactory(quality__name="Poplin", color__name="Navy")
    FabricVariantFactory(quality__name="Twill", color__name="Red")
    c = client_for(Role.SALES)
    assert c.get(f"{BASE}/variants/?search=poplin").data["count"] == 1
    assert c.get(f"{BASE}/variants/?search=red").data["count"] == 1


def test_excel_export_of_filtered_list(client_for):
    FabricVariantFactory(quality__name="Poplin", color__name="Navy")
    FabricVariantFactory(quality__name="Twill", color__name="Red")
    res = client_for(Role.SALES).get(f"{BASE}/variants/?export=xlsx&search=twill")
    assert res.status_code == 200 and "spreadsheetml" in res["Content-Type"]
    ws = load_workbook(BytesIO(res.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0][0] == "SKU" and len(rows) == 2 and rows[1][1] == "Twill"


def test_page_size_param(client_for):
    for i in range(30):
        ColorFactory(code=f"X{i}")
    res = client_for(Role.SALES).get(f"{BASE}/colors/?page_size=100")
    assert len(res.data["results"]) == 30


def test_loom_running_fabric_is_saved_and_shown(client_for):
    from apps.masters.tests.factories import ColorFactory, FabricQualityFactory, LoomFactory

    loom, q, c = LoomFactory(), FabricQualityFactory(name="Poplin"), ColorFactory(name="Navy")
    cli = client_for("production")
    res = cli.patch(
        f"/api/masters/looms/{loom.pk}/", {"current_quality": q.pk, "current_color": c.pk}
    )
    assert res.status_code == 200
    assert (res.data["current_quality_name"], res.data["current_color_name"]) == ("Poplin", "Navy")
    board = cli.get("/api/production/loom-board/").data["looms"]
    assert [(b["fabric_type"], b["color"]) for b in board if b["id"] == loom.pk] == [
        ("Poplin", "Navy")
    ]
