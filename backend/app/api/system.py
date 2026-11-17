"""Health (for the deploy and Docker) and the overview figures."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.config import get_settings
from app.db import get_db
from app.models import AuthSession
from app.security.sessions import require_admin

router = APIRouter(tags=["system"])


class HealthOut(BaseModel):
    status: str
    version: str


class ArchiveOut(BaseModel):
    messages: int
    bytes: int


class OverviewOut(BaseModel):
    gmail_connected: bool
    archive: ArchiveOut
    active_rules: int
    version: str


@router.get("/health", response_model=HealthOut)
def health(db: Annotated[Session, Depends(get_db)]) -> HealthOut:
    """Unauthenticated and quick: answers 200 once the database is reachable."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - any database failure means "not ready"
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database unavailable.") from exc
    return HealthOut(status="ok", version=__version__)


def _archive_usage(root: Path) -> ArchiveOut:
    messages = size = 0
    if root.is_dir():
        for path in root.rglob("*"):
            if path.is_file():
                size += path.stat().st_size
                if path.suffix == ".eml":
                    messages += 1
    return ArchiveOut(messages=messages, bytes=size)


@router.get("/overview", response_model=OverviewOut)
def overview(_: Annotated[AuthSession, Depends(require_admin)]) -> OverviewOut:
    # Gmail and rules arrive in phases 2 and 3 (docs/ROADMAP.md).
    return OverviewOut(
        gmail_connected=False,
        archive=_archive_usage(get_settings().archive_dir),
        active_rules=0,
        version=__version__,
    )
