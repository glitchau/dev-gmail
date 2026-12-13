"""Connecting Gmail (OAuth with state + PKCE), the sync, and disconnecting (D-002, D-010)."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app import preferences, tasks
from app.config import get_settings
from app.db import get_db
from app.gmail import oauth, sync
from app.gmail.client import GmailApiError, GmailClient
from app.models import AuthSession, GmailAccount, Message, OAuthState, QueuedTask
from app.rules import engine as rule_engine
from app.security import crypto
from app.security.sessions import audit, require_admin

router = APIRouter(prefix="/gmail", tags=["gmail"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]
CALLBACK = "/api/gmail/oauth/callback"
STATE_MINUTES = 10


class SyncOut(BaseModel):
    state: Literal["idle", "running", "error"]
    kind: str | None
    done: int
    total: int | None
    error: str | None
    started_at: datetime | None
    last_sync_at: datetime | None
    last_full_sync_at: datetime | None


class StatusOut(BaseModel):
    configured: bool
    connected: bool
    email: str | None = None
    connected_at: datetime | None = None
    messages: int = 0
    # Hours between scheduled syncs, each followed by the rules; 0 = off (D-035).
    sync_interval_hours: int
    sync_interval_choices: list[int] = list(preferences.SYNC_CHOICES)
    # When the next scheduled sync (and so the next rule run) is due; None when off.
    next_sync_at: datetime | None = None
    # A sync is waiting in the queue (D-034).
    sync_queued: bool = False
    # How many rules a sync with the rules would run: enabled, approved, not Keep (D-046).
    rules_to_run: int = 0
    sync: SyncOut | None = None


class StartOut(BaseModel):
    url: str


class SyncIn(BaseModel):
    full: bool = False
    # Then run every approved rule, as the scheduled sync does (D-046).
    run_rules: bool = False


class SyncStartOut(BaseModel):
    started: bool
    queued: bool = False
    ahead: int | None = None


class ScheduleIn(BaseModel):
    sync_interval_hours: int

    @field_validator("sync_interval_hours")
    @classmethod
    def _choice(cls, value: int) -> int:
        if value not in preferences.SYNC_CHOICES:
            raise ValueError(f"choose one of {preferences.SYNC_CHOICES}")
        return value


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _redirect_uri(request: Request) -> str:
    base = get_settings().public_url or str(request.base_url)
    return base.rstrip("/") + CALLBACK


def get_status(db: Session) -> StatusOut:
    s = get_settings()
    account = db.scalar(select(GmailAccount))
    interval = preferences.sync_interval_hours(db)
    if account is None:
        return StatusOut(
            configured=s.gmail_configured,
            connected=False,
            sync_interval_hours=interval,
        )
    return StatusOut(
        configured=s.gmail_configured,
        connected=True,
        email=account.email,
        connected_at=account.connected_at,
        messages=db.scalar(select(func.count()).select_from(Message)) or 0,
        sync_interval_hours=interval,
        next_sync_at=preferences.next_sync_at(db, account),
        sync_queued=any(t.kind == "sync" for t in tasks.waiting(db)),
        rules_to_run=len(rule_engine.runnable(db)),
        sync=SyncOut(
            state=account.sync_state,  # type: ignore[arg-type]
            kind=account.sync_kind,
            done=account.sync_done,
            total=account.sync_total,
            error=account.sync_error,
            started_at=account.sync_started_at,
            last_sync_at=account.last_sync_at,
            last_full_sync_at=account.last_full_sync_at,
        ),
    )


@router.get("/status", response_model=StatusOut)
def status_(_: Admin, db: Db) -> StatusOut:
    return get_status(db)


@router.post("/oauth/start", response_model=StartOut)
def oauth_start(request: Request, session: Admin, db: Db) -> StartOut:
    """The Google consent page to send the browser to."""
    if not get_settings().gmail_configured:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Google isn't set up yet: GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET "
            "(docs/GOOGLE_SETUP.md).",
        )
    now = datetime.now(UTC)
    db.execute(delete(OAuthState).where(OAuthState.expires_at < now))
    state = secrets.token_urlsafe(32)
    verifier, challenge = oauth.new_pkce()
    redirect_uri = _redirect_uri(request)
    db.add(
        OAuthState(
            state_hash=_hash(state),
            code_verifier_enc=crypto.encrypt(verifier),
            redirect_uri=redirect_uri,
            created_by=session.user.username,
            created_at=now,
            expires_at=now + timedelta(minutes=STATE_MINUTES),
        )
    )
    db.commit()
    return StartOut(url=oauth.authorize_url(redirect_uri, state, challenge))


def _back(**params: str) -> RedirectResponse:
    return RedirectResponse("/settings?" + urlencode(params), status_code=status.HTTP_303_SEE_OTHER)


@router.get("/oauth/callback", include_in_schema=False)
def oauth_callback(
    request: Request,
    db: Db,
    state: str = "",
    code: str = "",
    error: str = "",
) -> RedirectResponse:
    """Google sends the browser back here. The session cookie (SameSite=Strict) is not sent on
    this cross-site navigation, so the single-use `state`, created by a signed-in admin, is what
    proves the request is ours."""
    record = (
        db.scalar(select(OAuthState).where(OAuthState.state_hash == _hash(state)))
        if state
        else None
    )
    if record is None or record.expires_at < datetime.now(UTC):
        return _back(gmail_error="That sign-in link expired. Press Connect again.")
    db.delete(record)
    db.commit()
    if error or not code:
        return _back(
            gmail_error="Google sign-in was cancelled."
            if error == "access_denied"
            else "Google sign-in failed."
        )

    try:
        tokens = oauth.exchange_code(
            code, crypto.decrypt(record.code_verifier_enc), record.redirect_uri
        )
    except oauth.OAuthError as exc:
        return _back(gmail_error=str(exc))
    refresh_token = tokens.get("refresh_token")
    granted = tokens.get("scope", "")
    if not refresh_token:
        return _back(
            gmail_error="Google gave no lasting access. Remove dev-gmail at "
            "myaccount.google.com/permissions and connect again."
        )
    if oauth.SCOPE not in granted.split():
        oauth.revoke(refresh_token)
        return _back(gmail_error="The Gmail permission wasn't granted. Connect again and tick it.")
    try:
        email = GmailClient(refresh_token).profile()["emailAddress"].lower()
    except (GmailApiError, oauth.OAuthError, KeyError):
        return _back(gmail_error="Connected, but Gmail didn't answer. Try again.")

    account = db.scalar(select(GmailAccount))
    if account is not None and account.email != email:
        # One mailbox only (decided 2026-11-17): a different address replaces the old one.
        db.execute(delete(Message))
        db.delete(account)
        db.flush()
        account = None
    if account is None:
        account = GmailAccount(email=email, refresh_token_enc="", scopes="")
        db.add(account)
    account.refresh_token_enc = crypto.encrypt(refresh_token)
    account.scopes = granted
    account.connected_at = datetime.now(UTC)
    audit(db, "gmail.connected", request, record.created_by, email=email)
    tasks.enqueue_sync(db, full=account.history_id is None, run_rules=False,
                       created_by=record.created_by)  # fmt: skip
    db.commit()
    tasks.kick()
    return _back(gmail="connected")


@router.post("/sync", status_code=status.HTTP_202_ACCEPTED, response_model=SyncStartOut)
def sync_now(body: SyncIn, request: Request, session: Admin, db: Db) -> SyncStartOut:
    """Sync now, or as soon as the queue gets to it (D-034). One waiting sync at most."""
    if db.scalar(select(GmailAccount)) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Gmail first.")
    task = tasks.enqueue_sync(db, full=body.full, run_rules=body.run_rules,
                              created_by=session.user.username)  # fmt: skip
    audit(db, "gmail.sync_started", request, session.user.username, full=body.full,
          run_rules=body.run_rules)  # fmt: skip
    db.commit()
    task_id = task.id
    tasks.kick()
    db.expire_all()
    task = db.get(QueuedTask, task_id)
    if task is not None and task.status == "queued":
        return SyncStartOut(started=True, queued=True, ahead=tasks.ahead_of(db, task))
    return SyncStartOut(started=True)


@router.put("/schedule", response_model=StatusOut)
def set_schedule(body: ScheduleIn, request: Request, session: Admin, db: Db) -> StatusOut:
    """How often to sync on its own (and run the rules after), or off (D-035)."""
    preferences.get(db).sync_interval_hours = body.sync_interval_hours
    audit(db, "gmail.schedule", request, session.user.username,
          sync_interval_hours=body.sync_interval_hours)  # fmt: skip
    db.commit()
    return get_status(db)


@router.post("/disconnect", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(request: Request, session: Admin, db: Db) -> None:
    """Forget the token (and tell Google) and the synced metadata. The archive stays."""
    if sync.is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "Wait for the running task to finish.")
    account = db.scalar(select(GmailAccount))
    if account is None:
        return
    tasks.cancel_all(db)  # nothing waiting can run without Gmail
    oauth.revoke(crypto.decrypt(account.refresh_token_enc))
    db.execute(delete(Message))
    db.delete(account)
    audit(db, "gmail.disconnected", request, session.user.username, email=account.email)
    db.commit()
