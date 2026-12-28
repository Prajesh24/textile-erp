import pytest

from apps.accounts_users.roles import ALL_MODULES, Role
from apps.core.models import AuditLog
from conftest import PASSWORD

pytestmark = pytest.mark.django_db


def login(client, username, password=PASSWORD):
    return client.post("/api/auth/login/", {"username": username, "password": password})


def test_login_returns_tokens_and_profile(anon_client, make_user):
    make_user(Role.ACCOUNTANT, "acct")
    res = login(anon_client, "acct")
    assert res.status_code == 200
    assert {"access", "refresh", "user"} <= res.data.keys()
    assert res.data["user"]["role"] == "accountant"
    assert "accounting" in res.data["user"]["modules"]
    assert AuditLog.objects.filter(action="login", object_repr__contains="acct").exists()


def test_login_wrong_password_rejected(anon_client, make_user):
    make_user(Role.SALES, "bob")
    assert login(anon_client, "bob", "nope").status_code == 401


def test_inactive_user_cannot_login(anon_client, make_user):
    make_user(Role.SALES, "gone", is_active=False)
    assert login(anon_client, "gone").status_code == 401


def test_me_requires_auth(anon_client):
    assert anon_client.get("/api/auth/me/").status_code == 401


def test_me_with_token(anon_client, make_user):
    make_user(Role.STORE, "keeper")
    token = login(anon_client, "keeper").data["access"]
    anon_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    res = anon_client.get("/api/auth/me/")
    assert res.status_code == 200
    assert res.data["username"] == "keeper"
    assert "inventory" in res.data["modules"] and "accounting" not in res.data["modules"]


def test_refresh_issues_new_access_token_repeatedly(anon_client, make_user):
    make_user(Role.SALES, "r")
    refresh = login(anon_client, "r").data["refresh"]
    for _ in range(2):  # parallel refreshes from the BFF must all succeed
        res = anon_client.post("/api/auth/refresh/", {"refresh": refresh})
        assert res.status_code == 200 and res.data["access"]


def test_garbage_refresh_token_rejected(anon_client):
    assert anon_client.post("/api/auth/refresh/", {"refresh": "junk"}).status_code == 401


def test_logout_blacklists_refresh(anon_client, make_user):
    make_user(Role.SALES, "out")
    data = login(anon_client, "out").data
    anon_client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['access']}")
    assert anon_client.post("/api/auth/logout/", {"refresh": data["refresh"]}).status_code == 204
    assert anon_client.post("/api/auth/refresh/", {"refresh": data["refresh"]}).status_code == 401
    assert AuditLog.objects.filter(action="logout").exists()


def test_superuser_gets_all_modules(make_user):
    u = make_user(Role.SALES, "root", is_superuser=True)
    assert set(u.modules) == set(ALL_MODULES)
