"""Sign-in sessions, the CSRF check, the lockout and the visitor's real address."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import AdminUser, AuditEvent, AuthSession, LoginAttempt

COOKIE_NAME = "gm_session"
PENDING_MINUTES = 10
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request) -> str:
    """The visitor's address: X-Forwarded-For is believed only from TRUSTED_PROXIES."""
    peer = request.client.host if request.client else "unknown"
    trusted = get_settings().trusted_proxy_list
    if peer not in trusted:
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    for hop in reversed(hops):
        if hop not in trusted:
            return hop
    return peer


def audit(db: Session, action: str, request: Request | None, actor: str | None, **detail) -> None:
    db.add(
        AuditEvent(
            action=action,
            actor=actor,
            ip=client_ip(request) if request else None,
            detail=detail,
        )
    )


def is_locked_out(db: Session, username: str, ip: str) -> bool:
    s = get_settings()
    since = datetime.now(UTC) - timedelta(minutes=s.login_lockout_minutes)
    last_success = db.scalar(
        select(func.max(LoginAttempt.created_at)).where(
            LoginAttempt.username == username, LoginAttempt.ip == ip, LoginAttempt.succeeded
        )
    )
    if last_success and last_success > since:
        since = last_success
    failures = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.username == username,
            LoginAttempt.ip == ip,
            LoginAttempt.succeeded.is_(False),
            LoginAttempt.created_at > since,
        )
    )
    return (failures or 0) >= s.login_max_failures


def record_attempt(db: Session, username: str, ip: str, succeeded: bool) -> None:
    db.add(LoginAttempt(username=username, ip=ip, succeeded=succeeded))


def start_session(
    db: Session, user: AdminUser, stage: str, request: Request, response: Response
) -> AuthSession:
    """A new session (and a new token: never reuse one across stages)."""
    s = get_settings()
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    lifetime = (
        timedelta(hours=s.session_hours) if stage == "full" else timedelta(minutes=PENDING_MINUTES)
    )
    session = AuthSession(
        token_hash=_hash(token),
        csrf_token=secrets.token_urlsafe(32),
        user=user,
        stage=stage,
        created_at=now,
        last_seen_at=now,
        expires_at=now + lifetime,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent", "")[:300],
    )
    db.add(session)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(lifetime.total_seconds()),
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
        path="/",
    )
    return session


def end_session(db: Session, session: AuthSession | None, response: Response) -> None:
    if session is not None:
        db.delete(session)
    response.delete_cookie(
        COOKIE_NAME, path="/", secure=get_settings().cookie_secure, samesite="strict"
    )


def end_other_sessions(db: Session, user: AdminUser, keep: AuthSession | None) -> None:
    query = delete(AuthSession).where(AuthSession.user_id == user.id)
    if keep is not None:
        query = query.where(AuthSession.id != keep.id)
    db.execute(query)


def optional_session(
    request: Request, db: Annotated[Session, Depends(get_db)]
) -> AuthSession | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token)))
    now = datetime.now(UTC)
    if session is None or session.expires_at <= now:
        return None
    if (now - session.last_seen_at) > timedelta(minutes=1):
        session.last_seen_at = now
        db.commit()
    return session


def _check_csrf(request: Request, session: AuthSession) -> None:
    if request.method in SAFE_METHODS:
        return
    sent = request.headers.get("x-csrf-token", "")
    if not hmac.compare_digest(sent, session.csrf_token):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing or wrong CSRF token.")


def require_pending(
    request: Request, session: Annotated[AuthSession | None, Depends(optional_session)]
) -> AuthSession:
    """The password was right; the authenticator code is next."""
    if session is None or session.stage != "password":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in with your password first.")
    _check_csrf(request, session)
    return session


def require_admin(
    request: Request, session: Annotated[AuthSession | None, Depends(optional_session)]
) -> AuthSession:
    """Signed in with password and code. Every protected route depends on this."""
    if session is None or session.stage != "full":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in first.")
    _check_csrf(request, session)
    return session
