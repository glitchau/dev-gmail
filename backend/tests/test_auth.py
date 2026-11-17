"""Signing in with password + authenticator code (D-005)."""

from urllib.parse import unquote

import pyotp
import pytest
from fastapi.testclient import TestClient

from app.db import get_sessionmaker
from app.models import AdminUser
from app.security.passwords import hash_password

PASSWORD = "correct horse battery"


@pytest.fixture
def admin() -> None:
    with get_sessionmaker()() as db:
        db.add(AdminUser(username="matt", password_hash=hash_password(PASSWORD)))
        db.commit()


def login(client: TestClient, password: str = PASSWORD):
    return client.post("/api/auth/login", json={"username": "Matt", "password": password})


def enrol(client: TestClient) -> tuple[str, str]:
    """First sign-in: password, set up the authenticator. Returns (secret, csrf token)."""
    csrf = login(client).json()["csrf_token"]
    setup = client.get("/api/auth/totp/setup").json()
    # A standalone SVG (with its namespace), or browsers show nothing.
    qr = unquote(setup["qr_code"])
    assert qr.startswith("data:image/svg+xml") and "xmlns='http://www.w3.org/2000/svg'" in qr
    code = pyotp.TOTP(setup["secret"]).now()
    done = client.post("/api/auth/totp", json={"code": code}, headers={"X-CSRF-Token": csrf})
    assert done.status_code == 200, done.text
    return setup["secret"], done.json()["csrf_token"]


def test_wrong_password_is_rejected(client, admin):
    response = login(client, "wrong password here")
    assert response.status_code == 401
    assert client.get("/api/auth/me").json()["authenticated"] is False


def test_unknown_user_gets_the_same_answer(client, admin):
    response = client.post("/api/auth/login", json={"username": "nobody", "password": "x" * 12})
    assert response.status_code == 401
    assert response.json()["detail"] == "Wrong username or password."


def test_first_sign_in_sets_up_the_authenticator(client, admin):
    first = login(client).json()
    assert first["next"] == "totp_setup"
    # A password alone is not signed in.
    me = client.get("/api/auth/me").json()
    assert me == {**me, "authenticated": False, "stage": "password"}
    assert client.get("/api/overview").status_code == 401

    enrol(client)
    me = client.get("/api/auth/me").json()
    assert me["authenticated"] is True and me["totp_enabled"] is True
    assert client.get("/api/overview").status_code == 200


def test_next_sign_in_needs_the_code(client, admin):
    secret, csrf = enrol(client)
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    again = login(client).json()
    assert again["next"] == "totp"
    assert client.get("/api/auth/totp/setup").status_code == 409

    bad = client.post(
        "/api/auth/totp", json={"code": "000000"}, headers={"X-CSRF-Token": again["csrf_token"]}
    )
    assert bad.status_code == 401


def test_a_code_works_only_once(client, admin):
    secret, csrf = enrol(client)
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    pending = login(client).json()["csrf_token"]
    reused = client.post(
        "/api/auth/totp", json={"code": pyotp.TOTP(secret).now()}, headers={"X-CSRF-Token": pending}
    )
    assert reused.status_code == 401


def test_lockout_after_five_failures(client, admin):
    for _ in range(5):
        assert login(client, "wrong password here").status_code == 401
    assert login(client).status_code == 429


def test_protected_writes_need_the_csrf_token(client, admin):
    _, csrf = enrol(client)
    body = {"current_password": PASSWORD, "new_password": "a brand new passphrase"}
    assert client.post("/api/auth/password", json=body).status_code == 403
    assert (
        client.post("/api/auth/password", json=body, headers={"X-CSRF-Token": csrf}).status_code
        == 204
    )
    assert login(client, "a brand new passphrase").status_code == 200


def test_new_password_rules(client, admin):
    _, csrf = enrol(client)
    body = {"current_password": PASSWORD, "new_password": "short"}
    response = client.post("/api/auth/password", json=body, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 400


def test_session_cookie_is_http_only_and_strict(client, admin):
    response = login(client)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
