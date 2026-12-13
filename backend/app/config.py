"""Every setting, read from environment variables (and the repository's `.env` in development).

`.env.example` at the repository root documents each one.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> the repository root. In the image the layout is the same (/app).
REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_env: Literal["development", "test", "production"] = "development"
    # Where the app listens. 0.0.0.0 inside a container; 127.0.0.1 with host networking.
    app_host: str = "127.0.0.1"
    port: int = 8000

    # postgresql://user:password@host:5432/name (converted for psycopg 3 below).
    database_url: str
    # Fernet key for secrets kept in the database (TOTP secret, later the Gmail token):
    # `python -m app.cli generate-key`.
    encryption_key: str = Field(min_length=44)

    # Persistent files (the email archive). /data in the image.
    data_dir: Path = REPO_ROOT / "data"
    frontend_dist: Path = REPO_ROOT / "frontend" / "dist"

    # Proxies whose X-Forwarded-For is believed (nginx on the server: 127.0.0.1,::1).
    trusted_proxies: str = ""
    # None: secure cookies in production only.
    session_cookie_secure: bool | None = None
    session_hours: int = 12
    login_max_failures: int = 5
    login_lockout_minutes: int = 15

    # Gmail (docs/GOOGLE_SETUP.md). Both empty: the Connect button explains what is missing.
    google_client_id: str = ""
    google_client_secret: str = ""
    # The site's public address, for Google's redirect (https://mail.example.com). Empty: taken
    # from each request (fine for http://localhost:5173 in development).
    public_url: str = ""
    # Where to ask about the site, linked from /about, /privacy and /terms (D-047): mailto: or
    # https:. Empty: they point to the support email on Google's consent screen.
    contact_url: str = ""
    # Automatic incremental sync (D-010); off in the tests.
    sync_interval_hours: int = 24
    scheduler_enabled: bool = True
    # Gmail requests in flight at once during a sync.
    gmail_concurrency: int = 4
    # Gmail quota units spent per second at most (D-015). Gmail allows 15,000 a minute per user
    # (250/s); 150 leaves room for the rules and the site. Reading one email's metadata costs 5.
    gmail_units_per_second: float = 150
    # Archiving stops while the disk holding DATA_DIR has less than this much free (D-017).
    archive_min_free_mb: int = 2048

    @property
    def gmail_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @property
    def cookie_secure(self) -> bool:
        if self.session_cookie_secure is None:
            return self.app_env == "production"
        return self.session_cookie_secure

    @property
    def trusted_proxy_list(self) -> set[str]:
        return {p.strip() for p in self.trusted_proxies.split(",") if p.strip()}

    @property
    def archive_dir(self) -> Path:
        """Finished, checked archive files only (copied off the server as they are)."""
        return self.data_dir / "archive"

    @property
    def tmp_dir(self) -> Path:
        """Downloads in progress: the same disk as the archive, so moving one in is atomic."""
        return self.data_dir / "tmp"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
