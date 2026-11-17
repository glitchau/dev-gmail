"""Health, security headers, settings and the one-off commands."""

from sqlalchemy import func, select

from app import cli
from app.config import Settings
from app.db import get_sessionmaker
from app.models import AdminUser


def test_health_answers_without_signing_in(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_security_headers(client):
    headers = client.get("/api/health").headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["cache-control"] == "no-store"


def test_unknown_api_path_is_a_json_404(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found."}


def test_plain_postgres_url_is_converted_for_psycopg():
    settings = Settings(
        database_url="postgresql://u:p@127.0.0.1:5432/gmail", encryption_key="k" * 44
    )
    assert settings.sqlalchemy_url == "postgresql+psycopg://u:p@127.0.0.1:5432/gmail"


def test_secure_cookies_by_default_only_in_production():
    base = {
        "database_url": "postgresql://x",
        "encryption_key": "k" * 44,
        "session_cookie_secure": None,
    }
    assert Settings(**base, app_env="production").cookie_secure is True
    assert Settings(**base, app_env="development").cookie_secure is False


def test_create_admin_once_only(monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "a long enough password")
    assert cli.main(["create-admin", "--username", "Matt"]) == 0
    assert cli.main(["create-admin", "--username", "other"]) == 1
    with get_sessionmaker()() as db:
        assert db.scalar(select(func.count()).select_from(AdminUser)) == 1
        assert db.scalar(select(AdminUser.username)) == "matt"


def test_generate_key_prints_a_fernet_key(capsys):
    assert cli.main(["generate-key"]) == 0
    assert len(capsys.readouterr().out.strip()) == 44
