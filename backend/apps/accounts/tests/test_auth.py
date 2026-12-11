"""Module 3 tests: register, login, throttle, refresh, logout, me, permissions."""

from typing import Any

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient, APIRequestFactory

from apps.accounts.models import User, UserSession
from apps.accounts.permissions import IsAdmin, IsClerk, IsOps, IsOwnerOrStaff, IsPassenger
from apps.accounts.services import mask_id_proof

pytestmark = pytest.mark.django_db

REGISTER = {
    "email": "Asha@Example.com",
    "password": "Kv7rail-Ticket",
    "full_name": "Asha Rao",
    "mobile": "9876543210",
    "gender": "F",
    "id_proof_type": "AADHAAR",
    "id_proof_no": "123412341234",
}


@pytest.fixture(autouse=True)
def local_cache(settings: Any) -> Any:
    """Use an in-memory cache so throttle tests do not need Redis."""
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def client() -> APIClient:
    return APIClient()


def make_user(role: str = "PASSENGER", email: str = "u@example.com") -> User:
    return User.objects.create_user(
        email,
        "Kv7rail-Ticket",
        full_name="Test User",
        mobile="9876543210",
        gender="M",
        role_code=role,
    )


def login(client: APIClient, email: str = "u@example.com", password: str = "Kv7rail-Ticket") -> Any:
    return client.post("/api/v1/auth/login/", {"email": email, "password": password}, format="json")


def test_register_success_and_masked_id(client: APIClient) -> None:
    resp = client.post("/api/v1/auth/register/", REGISTER, format="json")
    assert resp.status_code == 201
    body = resp.json()
    assert body["access"] and body["refresh"]
    assert body["user"]["email"] == "asha@example.com"
    assert body["user"]["role"] == "PASSENGER"
    assert body["user"]["id_proof_no"] == "XXXXXXXX1234"
    assert User.objects.get(email="asha@example.com").id_proof_no == "XXXXXXXX1234"


def test_register_duplicate_email_case_insensitive(client: APIClient) -> None:
    assert client.post("/api/v1/auth/register/", REGISTER, format="json").status_code == 201
    dup = client.post(
        "/api/v1/auth/register/", {**REGISTER, "email": "ASHA@example.com"}, format="json"
    )
    assert dup.status_code == 400
    assert dup.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "email" in dup.json()["error"]["details"]["fields"]


@pytest.mark.parametrize(
    "patch",
    [
        {"mobile": "1234567890"},
        {"password": "onlyletters"},
        {"password": "12345678"},
        {"password": "a1"},
        {"id_proof_no": "123"},
        {"id_proof_type": "PAN", "id_proof_no": "123412341234"},
    ],
)
def test_register_validation(client: APIClient, patch: dict[str, str]) -> None:
    resp = client.post("/api/v1/auth/register/", {**REGISTER, **patch}, format="json")
    assert resp.status_code == 400


def test_login_success_creates_session_and_claims(client: APIClient) -> None:
    user = make_user("CLERK")
    resp = login(client)
    assert resp.status_code == 200
    body = resp.json()
    assert body["user"]["role"] == "CLERK"
    from rest_framework_simplejwt.tokens import AccessToken

    claims = AccessToken(body["access"])
    assert claims["role"] == "CLERK" and claims["full_name"] == "Test User"
    assert UserSession.objects.filter(user=user).count() == 1


def test_login_fail(client: APIClient) -> None:
    make_user()
    resp = login(client, password="Wrong1234")
    assert resp.status_code == 401
    assert "error" in resp.json()


def test_eleventh_login_is_throttled(client: APIClient) -> None:
    make_user()
    for _ in range(10):
        assert login(client, password="Wrong1234").status_code == 401
    resp = login(client)
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "THROTTLED"


def test_refresh_rotation_blacklists_old_token(client: APIClient) -> None:
    make_user()
    first = login(client).json()["refresh"]
    rotated = client.post("/api/v1/auth/refresh/", {"refresh": first}, format="json")
    assert rotated.status_code == 200
    assert rotated.json()["refresh"] != first and rotated.json()["access"]
    reuse = client.post("/api/v1/auth/refresh/", {"refresh": first}, format="json")
    assert reuse.status_code == 401


def test_logout_blacklists_refresh(client: APIClient) -> None:
    make_user()
    refresh = login(client).json()["refresh"]
    assert (
        client.post("/api/v1/auth/logout/", {"refresh": refresh}, format="json").status_code == 205
    )
    again = client.post("/api/v1/auth/refresh/", {"refresh": refresh}, format="json")
    assert again.status_code == 401


def test_me_get_patch(client: APIClient) -> None:
    client.post("/api/v1/auth/register/", REGISTER, format="json")
    token = login(client, "asha@example.com").json()["access"]
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    me = client.get("/api/v1/auth/me/")
    assert me.status_code == 200
    assert me.json()["id_proof_no"] == "XXXXXXXX1234" and me.json()["role"] == "PASSENGER"

    patched = client.patch(
        "/api/v1/auth/me/",
        {"full_name": "Asha R", "email": "evil@example.com", "role": "ADMIN",
         "id_proof_type": "PAN", "id_proof_no": "abcde1234f"},
        format="json",
    )  # fmt: skip
    assert patched.status_code == 200
    data = patched.json()
    assert data["full_name"] == "Asha R"
    assert data["email"] == "asha@example.com" and data["role"] == "PASSENGER"
    assert data["id_proof_type"] == "PAN" and data["id_proof_no"] == "XXXXXX234F"

    bad = client.patch("/api/v1/auth/me/", {"mobile": "123"}, format="json")
    assert bad.status_code == 400


def test_me_requires_auth(client: APIClient) -> None:
    resp = client.get("/api/v1/auth/me/")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_change_password(client: APIClient) -> None:
    make_user()
    tokens = login(client).json()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    wrong = client.post(
        "/api/v1/auth/change-password/",
        {"old_password": "nope1234", "new_password": "Zq4new-Ticket9"},
        format="json",
    )
    assert wrong.status_code == 422
    weak = client.post(
        "/api/v1/auth/change-password/",
        {"old_password": "Kv7rail-Ticket", "new_password": "allletters"},
        format="json",
    )
    assert weak.status_code == 400
    ok = client.post(
        "/api/v1/auth/change-password/",
        {"old_password": "Kv7rail-Ticket", "new_password": "Zq4new-Ticket9"},
        format="json",
    )
    assert ok.status_code == 204
    client.credentials()
    assert login(client, password="Zq4new-Ticket9").status_code == 200
    stale = client.post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json")
    assert stale.status_code == 401


def test_permission_classes_per_role() -> None:
    factory = APIRequestFactory()
    users = {
        r: make_user(r, f"{r.lower()}@example.com") for r in ("PASSENGER", "CLERK", "ADMIN", "OPS")
    }
    expected = {
        IsPassenger: {"PASSENGER"},
        IsClerk: {"CLERK"},
        IsAdmin: {"ADMIN"},
        IsOps: {"OPS", "ADMIN"},
    }
    for perm_cls, allowed in expected.items():
        for role, user in users.items():
            request = factory.get("/")
            request.user = user  # type: ignore[assignment]
            assert perm_cls().has_permission(request, None) is (role in allowed), (perm_cls, role)  # type: ignore[arg-type]

    class Obj:
        user_id = users["PASSENGER"].pk

    other = make_user("PASSENGER", "other@example.com")
    for user, ok in (
        (users["PASSENGER"], True),
        (other, False),
        (users["CLERK"], True),
        (users["OPS"], True),
    ):
        request = factory.get("/")
        request.user = user  # type: ignore[assignment]
        assert IsOwnerOrStaff().has_object_permission(request, None, Obj()) is ok  # type: ignore[arg-type]


def test_mask_helper() -> None:
    assert mask_id_proof("ABCDE1234F") == "XXXXXX234F"


def test_openapi_has_bearer_scheme_and_auth_paths(client: APIClient) -> None:
    schema = client.get("/api/schema/?format=json").json()
    assert "/api/v1/auth/me/" in schema["paths"]
    schemes = schema["components"]["securitySchemes"]
    assert any(s.get("scheme") == "bearer" for s in schemes.values())
