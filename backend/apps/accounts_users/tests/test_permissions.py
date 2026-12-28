import pytest
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from apps.accounts_users.permissions import HasModuleAccess
from apps.accounts_users.roles import ROLE_MODULES, Module, Role
from apps.core.models import AuditLog

pytestmark = pytest.mark.django_db


class SalesOnlyView(APIView):
    permission_classes = [HasModuleAccess]
    module = Module.SALES

    def get(self, request):
        return Response({"ok": True})


class NoModuleView(APIView):
    permission_classes = [HasModuleAccess]

    def get(self, request):
        return Response({"ok": True})


def call(view, user):
    req = APIRequestFactory().get("/x")
    force_authenticate(req, user=user)
    return view.as_view()(req).status_code


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        (Role.ADMIN, True),
        (Role.ACCOUNTANT, True),
        (Role.SALES, True),
        (Role.STORE, False),
        (Role.PRODUCTION, False),
    ],
)
def test_module_access_matrix(make_user, role, allowed):
    user = make_user(role, f"u_{role}")
    assert call(SalesOnlyView, user) == (200 if allowed else 403)


def test_view_without_module_is_denied(make_user):
    assert call(NoModuleView, make_user(Role.ADMIN, "a")) == 403


def test_only_admin_sees_settings_users_audit():
    for role, modules in ROLE_MODULES.items():
        restricted = {Module.SETTINGS, Module.USERS, Module.AUDIT}
        assert (restricted <= set(modules)) == (role == Role.ADMIN)


def test_sales_cannot_see_accounting_or_inventory():
    assert Module.ACCOUNTING not in ROLE_MODULES[Role.SALES]
    assert Module.INVENTORY not in ROLE_MODULES[Role.SALES]


def test_user_management_is_admin_only(client_for):
    assert client_for(Role.ADMIN).get("/api/auth/users/").status_code == 200
    for role in (Role.ACCOUNTANT, Role.SALES, Role.STORE, Role.PRODUCTION):
        assert client_for(role).get("/api/auth/users/").status_code == 403


def test_admin_creates_and_updates_user_with_audit(client_for):
    c = client_for(Role.ADMIN)
    res = c.post(
        "/api/auth/users/",
        {"username": "new1", "password": "Another-pass-987", "role": "store"},
    )
    assert res.status_code == 201
    assert "password" not in res.data
    uid = res.data["id"]
    assert c.patch(f"/api/auth/users/{uid}/", {"role": "production"}).status_code == 200
    log = AuditLog.objects.filter(action="update", object_id=str(uid)).first()
    assert log.changes["role"] == ["store", "production"]
    assert AuditLog.objects.filter(action="create", object_id=str(uid)).exists()


def test_create_user_requires_strong_password(client_for):
    res = client_for(Role.ADMIN).post(
        "/api/auth/users/", {"username": "weak", "password": "123", "role": "sales"}
    )
    assert res.status_code == 400


def test_users_cannot_be_deleted(client_for):
    c = client_for(Role.ADMIN)
    uid = c.post(
        "/api/auth/users/", {"username": "x", "password": "Another-pass-987", "role": "sales"}
    ).data["id"]
    assert c.delete(f"/api/auth/users/{uid}/").status_code == 405
