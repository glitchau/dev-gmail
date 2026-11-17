"""AI categories (D-021 to D-023): the list, the worker's key and status, the worker's queue."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from app import preferences
from app.categories import service
from app.db import get_db
from app.gmail import sync
from app.models import AuthSession, Category, Classification, GmailAccount, Message, WorkerToken
from app.security.sessions import audit, client_ip, require_admin

router = APIRouter(tags=["categories"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]
TOKEN_PREFIX = "mtw_"  # noqa: S105 - a prefix, not a secret


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def require_worker(request: Request, db: Db) -> WorkerToken:
    """The PC worker's key (Authorization: Bearer mtw_...): no cookie, so no CSRF (D-022)."""
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    row = None
    if token.startswith(TOKEN_PREFIX):
        wanted = _hash(token)
        for candidate in db.scalars(select(WorkerToken)):
            if hmac.compare_digest(candidate.token_hash, wanted):
                row = candidate
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not a worker key.")
    row.last_seen_at = datetime.now(UTC)
    row.last_seen_ip = client_ip(request)
    return row


Worker = Annotated[WorkerToken, Depends(require_worker)]


class CategoryIn(BaseModel):
    key: str | None = Field(None, max_length=40)
    name: str = Field(min_length=1, max_length=60)
    hint: str = Field("", max_length=300)

    @field_validator("name", "hint")
    @classmethod
    def _strip(cls, value: str) -> str:
        return " ".join(value.split())


class CategoriesIn(BaseModel):
    categories: list[CategoryIn] = Field(min_length=1, max_length=20)


class CategoryOut(BaseModel):
    key: str
    name: str
    hint: str


class StatusOut(BaseModel):
    categories: list[CategoryOut]
    version: str
    worker_connected: bool
    worker_last_seen: datetime | None
    worker_model: str | None
    classified: int
    remaining: int
    messages: int
    pause: "PauseOut"


class PauseOut(BaseModel):
    """Whether the worker gets emails now (D-036), and the owner's settings for it."""

    # None: it may run. paused (until resumed) | until (a moment) | hours (outside the hours)
    paused: Literal["paused", "until", "hours"] | None
    # When it runs again on its own (until / hours); None when paused until resumed.
    resumes_at: datetime | None
    paused_until: datetime | None
    paused_indefinitely: bool
    hours_enabled: bool
    # Local times, "HH:MM", in hours_tz.
    hours_start: str
    hours_end: str
    hours_tz: str


StatusOut.model_rebuild()


class PauseIn(BaseModel):
    # Pause until this moment; or until resumed when indefinitely is set.
    until: datetime | None = None
    indefinitely: bool = False

    @model_validator(mode="after")
    def _one(self) -> "PauseIn":
        if self.indefinitely == (self.until is not None):
            raise ValueError("pause until a moment, or until resumed")
        return self


_HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class HoursIn(BaseModel):
    enabled: bool
    start: str = Field(pattern=_HHMM)
    end: str = Field(pattern=_HHMM)
    tz: str = Field(max_length=64)

    @field_validator("tz")
    @classmethod
    def _zone(cls, value: str) -> str:
        if preferences.zone(value).key != value:
            raise ValueError("not a time zone")
        return value


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _pause(db: Session) -> PauseOut:
    row = preferences.get(db)
    why, resumes = preferences.ai_paused(db)
    return PauseOut(
        paused=why, resumes_at=resumes, paused_until=row.ai_paused_until,  # type: ignore[arg-type]
        paused_indefinitely=row.ai_paused, hours_enabled=row.ai_window_enabled,
        hours_start=_hhmm(row.ai_window_start), hours_end=_hhmm(row.ai_window_end),
        hours_tz=row.ai_window_tz,
    )  # fmt: skip


class TokenOut(BaseModel):
    token: str


class Bucket(BaseModel):
    key: str
    name: str
    count: int
    bytes: int


class ClaimIn(BaseModel):
    limit: int = Field(10, ge=1, le=service.MAX_CLAIM)
    model: str = Field("", max_length=100)


class ClaimItem(BaseModel):
    gmail_id: str
    from_name: str
    from_email: str
    subject: str
    snippet: str
    body: str


class ClaimOut(BaseModel):
    version: str
    categories: list[CategoryOut]
    items: list[ClaimItem]
    # Why there is nothing to do while the owner has paused it (D-036); the worker just waits.
    paused: str | None = None


class ResultIn(BaseModel):
    gmail_id: str = Field(pattern=r"^[A-Za-z0-9]{1,32}$")
    category: str = Field(max_length=40)
    confidence: float = Field(ge=0, le=1)


class ResultsIn(BaseModel):
    version: str = Field(max_length=16)
    model: str = Field("", max_length=100)
    results: list[ResultIn] = Field(max_length=service.MAX_CLAIM)


class StoredOut(BaseModel):
    stored: int


def _out(items: list[Category]) -> list[CategoryOut]:
    return [CategoryOut(key=c.key, name=c.name, hint=c.hint) for c in items]


def _status(db: Session) -> StatusOut:
    items = service.categories(db)
    version = service.list_version(items)
    worker = db.scalar(select(WorkerToken).order_by(WorkerToken.id.desc()))
    classified = (
        db.scalar(
            select(func.count())
            .select_from(Classification)
            .join(Message, Message.gmail_id == Classification.gmail_id)
            .where(Classification.list_version == version)
        )
        or 0
    )
    return StatusOut(
        categories=_out(items),
        version=version,
        worker_connected=worker is not None,
        worker_last_seen=worker.last_seen_at if worker else None,
        worker_model=worker.last_model if worker else None,
        classified=classified,
        remaining=service.remaining(db, version),
        messages=db.scalar(select(func.count()).select_from(Message)) or 0,
        pause=_pause(db),
    )


@router.post("/categories/pause", response_model=StatusOut)
def pause(body: PauseIn, request: Request, session: Admin, db: Db) -> StatusOut:
    """Pause the AI categories for a while or until resumed (D-036): the worker gets nothing."""
    row = preferences.get(db)
    row.ai_paused = body.indefinitely
    row.ai_paused_until = body.until
    audit(db, "categories.paused", request, session.user.username,
          until=body.until.isoformat() if body.until else None)  # fmt: skip
    db.commit()
    return _status(db)


@router.post("/categories/resume", response_model=StatusOut)
def resume(request: Request, session: Admin, db: Db) -> StatusOut:
    """End a pause. Set hours still apply."""
    row = preferences.get(db)
    row.ai_paused, row.ai_paused_until = False, None
    audit(db, "categories.resumed", request, session.user.username)
    db.commit()
    return _status(db)


@router.put("/categories/hours", response_model=StatusOut)
def set_hours(body: HoursIn, request: Request, session: Admin, db: Db) -> StatusOut:
    """Only categorise between these local times, e.g. overnight (D-036)."""
    row = preferences.get(db)
    row.ai_window_enabled = body.enabled
    row.ai_window_start, row.ai_window_end = _minutes(body.start), _minutes(body.end)
    row.ai_window_tz = body.tz
    audit(db, "categories.hours", request, session.user.username, enabled=body.enabled,
          start=body.start, end=body.end, tz=body.tz)  # fmt: skip
    db.commit()
    return _status(db)


@router.get("/categories", response_model=StatusOut)
def status_(_: Admin, db: Db) -> StatusOut:
    return _status(db)


@router.put("/categories", response_model=StatusOut)
def replace(body: CategoriesIn, request: Request, session: Admin, db: Db) -> StatusOut:
    """The whole list, in order. A changed list re-categorises everything (D-021)."""
    existing = {c.key: c for c in service.categories(db)}
    seen: set[str] = set()
    wanted: list[tuple[str, CategoryIn]] = []
    for item in body.categories:
        key = (item.key or "").strip().lower() or service.slug(item.name)
        if not service.KEY.match(key) or key == service.OTHER:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"'{key}' can't be a key.")
        if key in seen:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, f"Two categories are '{key}'."
            )
        seen.add(key)
        wanted.append((key, item))
    before = service.current_version(db)
    for key in set(existing) - seen:
        db.delete(existing[key])
    db.flush()
    for position, (key, item) in enumerate(wanted):
        row = existing.get(key) or Category(key=key)
        row.name, row.hint, row.position = item.name, item.hint, position
        db.add(row)
    db.flush()
    after = service.current_version(db)
    audit(
        db,
        "categories.changed",
        request,
        session.user.username,
        categories=[k for k, _ in wanted],
        recategorise=before != after,
    )
    db.commit()
    return _status(db)


@router.post("/categories/token", response_model=TokenOut)
def new_token(request: Request, session: Admin, db: Db) -> TokenOut:
    """A new key for the worker (shown once); any older key stops working."""
    db.execute(delete(WorkerToken))
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    db.add(WorkerToken(token_hash=_hash(token)))
    audit(db, "categories.worker_key", request, session.user.username)
    db.commit()
    return TokenOut(token=token)


@router.delete("/categories/token", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(request: Request, session: Admin, db: Db) -> None:
    db.execute(delete(WorkerToken))
    audit(db, "categories.worker_key_revoked", request, session.user.username)
    db.commit()


@router.get("/analysis/categories", response_model=list[Bucket])
def by_category(_: Admin, db: Db) -> list[Bucket]:
    """Emails and space per AI category (current list), plus not yet categorised."""
    items = service.categories(db)
    version = service.list_version(items)
    names = {c.key: c.name for c in items} | {service.OTHER: "Other"}
    key = case((Classification.list_version == version, Classification.category), else_="__none__")
    rows = db.execute(
        select(key, func.count(), func.coalesce(func.sum(Message.size_bytes), 0))
        .select_from(Message)
        .outerjoin(Classification, Classification.gmail_id == Message.gmail_id)
        .group_by(key)
    ).all()
    out = [
        Bucket(
            key=k or "__none__",
            name=names.get(k, "Not categorised yet") if k != "__none__" else "Not categorised yet",
            count=n,
            bytes=int(b),
        )
        for k, n, b in rows
    ]
    return sorted(out, key=lambda b: (b.key == "__none__", -b.count))


# --- the worker on the owner's PC ------------------------------------------------------------


@router.post("/worker/claim", response_model=ClaimOut)
def claim(body: ClaimIn, worker: Worker, db: Db) -> ClaimOut:
    """A few emails to categorise, newest first, with the start of their text (D-021)."""
    worker.last_model = body.model or worker.last_model
    db.commit()
    account = db.scalar(select(GmailAccount))
    items = service.categories(db)
    why, _resumes = preferences.ai_paused(db)
    if account is None or why is not None:
        return ClaimOut(
            version=service.list_version(items), categories=_out(items), items=[], paused=why
        )
    version, found = service.claim(db, sync.make_client(account), body.limit)
    return ClaimOut(version=version, categories=_out(items), items=[ClaimItem(**f) for f in found])


@router.post("/worker/results", response_model=StoredOut)
def results(body: ResultsIn, worker: Worker, db: Db) -> StoredOut:
    try:
        stored = service.store(
            db,
            body.version,
            body.model or worker.last_model or "",
            [r.model_dump() for r in body.results],
        )
    except service.StaleList as exc:
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return StoredOut(stored=stored)
