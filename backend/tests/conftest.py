"""Tests run against a real PostgreSQL: TEST_DATABASE_URL (never the development database).

The schema comes from the migrations, so they are tested too; every table is emptied after each
test.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet


def _read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


TEST_URL = os.environ.get("TEST_DATABASE_URL") or _read_env(
    Path(__file__).resolve().parents[2] / ".env"
).get("TEST_DATABASE_URL")
if not TEST_URL:
    raise pytest.UsageError("Set TEST_DATABASE_URL (.env or environment): docs/RUN_LOCALLY.md")

os.environ["DATABASE_URL"] = TEST_URL
os.environ["APP_ENV"] = "test"
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["TRUSTED_PROXIES"] = ""
os.environ["SESSION_COOKIE_SECURE"] = "false"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["GOOGLE_CLIENT_ID"] = "test-client-id"
os.environ["GOOGLE_CLIENT_SECRET"] = "test-client-secret"
os.environ["GMAIL_CONCURRENCY"] = "2"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import Base, get_engine  # noqa: E402
from app.main import create_app  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def schema() -> Iterator[None]:
    get_settings.cache_clear()
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["url"] = get_settings().sqlalchemy_url
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    yield


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    yield
    names = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def inline_queue(monkeypatch) -> None:
    """Queued tasks (D-034) run as soon as they are queued, in the request."""
    from app import tasks  # noqa: PLC0415

    monkeypatch.setattr(tasks, "INLINE", True)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())
