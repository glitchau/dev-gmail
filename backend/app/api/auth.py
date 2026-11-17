"""Signing in: password, then an authenticator code (set up on the first sign-in). D-005."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AdminUser, AuthSession
from app.security import crypto, totp
from app.security.passwords import hash_password, needs_rehash, password_problem, verify_password
from app.security.sessions import (
    audit,
    client_ip,
    end_other_sessions,
    end_session,
    is_locked_out,
    optional_session,
    record_attempt,
    require_admin,
    require_pending,
    start_session,
)

router = APIRouter(prefix="/auth", tags=["auth"])

Db = Annotated[Session, Depends(get_db)]
WRONG = "Wrong username or password."
LOCKED = "Too many failed attempts. Try again in a few minutes."


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class LoginOut(BaseModel):
    next: Literal["totp", "totp_setup"]
    csrf_token: str


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class TotpSetupOut(BaseModel):
    secret: str
    otpauth_uri: str
    qr_code: str


class MeOut(BaseModel):
    authenticated: bool
    stage: Literal["password", "full"] | None = None
    username: str | None = None
    csrf_token: str | None = None
    totp_enabled: bool = False


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, request: Request, response: Response, db: Db) -> LoginOut:
    username = body.username.strip().lower()
    ip = client_ip(request)
    if is_locked_out(db, username, ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, LOCKED)
    user = db.scalar(select(AdminUser).where(AdminUser.username == username))
    if not verify_password(user.password_hash if user else None, body.password) or user is None:
        record_attempt(db, username, ip, succeeded=False)
        audit(db, "login.failed", request, username)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, WRONG)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    # A password-only session: it can do nothing but finish the sign-in with a code.
    session = start_session(db, user, "password", request, response)
    db.commit()
    return LoginOut(
        next="totp" if user.totp_enabled_at else "totp_setup", csrf_token=session.csrf_token
    )


@router.get("/totp/setup", response_model=TotpSetupOut)
def totp_setup(session: Annotated[AuthSession, Depends(require_pending)], db: Db) -> TotpSetupOut:
    """First sign-in only: the secret to add to an authenticator app."""
    user = session.user
    if user.totp_enabled_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-step sign-in is already set up.")
    if user.totp_secret_enc is None:
        user.totp_secret_enc = crypto.encrypt(totp.new_secret())
        db.commit()
    secret = crypto.decrypt(user.totp_secret_enc)
    uri = totp.provisioning_uri(secret, user.username)
    return TotpSetupOut(secret=secret, otpauth_uri=uri, qr_code=totp.qr_data_uri(uri))


@router.post("/totp", response_model=MeOut)
def totp_verify(
    body: CodeIn,
    request: Request,
    response: Response,
    session: Annotated[AuthSession, Depends(require_pending)],
    db: Db,
) -> MeOut:
    """The authenticator code: finishes the sign-in (and the set-up, the first time)."""
    user = session.user
    ip = client_ip(request)
    if is_locked_out(db, user.username, ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, LOCKED)
    step = None
    if user.totp_secret_enc:
        step = totp.matching_step(crypto.decrypt(user.totp_secret_enc), body.code)
    if step is None or (user.totp_last_step is not None and step <= user.totp_last_step):
        record_attempt(db, user.username, ip, succeeded=False)
        audit(db, "login.code_failed", request, user.username)
        db.commit()
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "That code isn't right. Try the next one."
        )

    first_time = user.totp_enabled_at is None
    now = datetime.now(UTC)
    user.totp_last_step = step
    user.last_login_at = now
    if first_time:
        user.totp_enabled_at = now
    record_attempt(db, user.username, ip, succeeded=True)
    audit(db, "totp.enabled" if first_time else "login.succeeded", request, user.username)
    db.delete(session)
    full = start_session(db, user, "full", request, response)
    db.commit()
    return MeOut(
        authenticated=True,
        stage="full",
        username=user.username,
        csrf_token=full.csrf_token,
        totp_enabled=True,
    )


@router.get("/me", response_model=MeOut)
def me(session: Annotated[AuthSession | None, Depends(optional_session)]) -> MeOut:
    if session is None:
        return MeOut(authenticated=False)
    return MeOut(
        authenticated=session.stage == "full",
        stage=session.stage,  # type: ignore[arg-type]
        username=session.user.username,
        csrf_token=session.csrf_token,
        totp_enabled=session.user.totp_enabled_at is not None,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    session: Annotated[AuthSession | None, Depends(optional_session)],
    db: Db,
) -> Response:
    if session is not None:
        audit(db, "logout", request, session.user.username)
    end_session(db, session, response)
    db.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordIn,
    request: Request,
    session: Annotated[AuthSession, Depends(require_admin)],
    db: Db,
) -> None:
    user = session.user
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The current password is wrong.")
    problem = password_problem(body.new_password, user.username)
    if problem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, problem)
    user.password_hash = hash_password(body.new_password)
    user.password_changed_at = datetime.now(UTC)
    end_other_sessions(db, user, keep=session)
    audit(db, "password.changed", request, user.username)
    db.commit()
