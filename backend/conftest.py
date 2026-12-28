import pytest
from rest_framework.test import APIClient

from apps.accounts_users.models import User
from apps.accounts_users.roles import Role

PASSWORD = "S3cure-pass-123"


@pytest.fixture
def make_user(db):
    def _make(role: str = Role.SALES, username: str | None = None, **kw) -> User:
        return User.objects.create_user(
            username=username or f"{role}_user", password=PASSWORD, role=role, **kw
        )

    return _make


@pytest.fixture
def client_for(make_user):
    def _client(role: str) -> APIClient:
        client = APIClient()
        user = User.objects.filter(username=f"{role}_user").first() or make_user(role)
        client.force_authenticate(user)
        return client

    return _client


@pytest.fixture
def anon_client():
    return APIClient()


@pytest.fixture(autouse=True)
def _no_seeded_looms(request):
    """The migration seeds Loom-01..14; tests build their own looms, so start from none."""
    if request.node.get_closest_marker("django_db") or "db" in request.fixturenames:
        from apps.masters.models import Loom

        Loom.objects.all().delete()
    yield
