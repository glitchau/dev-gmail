"""Database tables (docs/ARCHITECTURE.md lists them)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class AdminUser(Base):
    """The one admin account (D-005). Created only with `python -m app.cli create-admin`."""

    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    # Encrypted with ENCRYPTION_KEY. Set when enrolment starts; in use once totp_enabled_at is set.
    totp_secret_enc: Mapped[str | None] = mapped_column(Text)
    totp_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The last 30-second step a code was accepted for: a code works once only.
    totp_last_step: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    password_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    sessions: Mapped[list["AuthSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class AuthSession(Base):
    """A browser session. Only a hash of the cookie's token is stored.

    stage "password": the password was right and the authenticator code is still needed (a few
    minutes only). stage "full": signed in.
    """

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id", ondelete="CASCADE"))
    stage: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ip: Mapped[str] = mapped_column(String(64))
    user_agent: Mapped[str] = mapped_column(String(300))

    user: Mapped[AdminUser] = relationship(back_populates="sessions")


class LoginAttempt(Base):
    """Every password and code attempt, for the lockout (D-005)."""

    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    ip: Mapped[str] = mapped_column(String(64))
    succeeded: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class AuditEvent(Base):
    """Who did what, when: sign-ins, security changes, and later every rule run and deletion."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    actor: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=dict
    )


class GmailAccount(Base):
    """The one connected Gmail address (D-002) and the state of its sync (D-010)."""

    __tablename__ = "gmail_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    refresh_token_enc: Mapped[str] = mapped_column(Text)
    scopes: Mapped[str] = mapped_column(Text)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Where the next incremental sync starts (Gmail's users.history).
    history_id: Mapped[str | None] = mapped_column(String(32))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_full_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # idle | running | error
    sync_state: Mapped[str] = mapped_column(String(16), default="idle")
    # full | incremental, while running or for the last run
    sync_kind: Mapped[str | None] = mapped_column(String(16))
    sync_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_done: Mapped[int] = mapped_column(Integer, default=0)
    sync_total: Mapped[int | None] = mapped_column(Integer)
    sync_error: Mapped[str | None] = mapped_column(Text)


class OAuthState(Base):
    """A Google sign-in in progress: the state value (hashed) and its PKCE verifier."""

    __tablename__ = "oauth_states"

    id: Mapped[int] = mapped_column(primary_key=True)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True)
    code_verifier_enc: Mapped[str] = mapped_column(Text)
    redirect_uri: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Message(Base):
    """Metadata of one Gmail message (never its body), for the analysis. No Spam or Bin."""

    __tablename__ = "messages"

    gmail_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(32))
    from_name: Mapped[str] = mapped_column(String(300), default="")
    from_email: Mapped[str] = mapped_column(String(320), index=True)
    from_domain: Mapped[str] = mapped_column(String(255), index=True)
    subject: Mapped[str] = mapped_column(Text, default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, index=True)
    label_ids: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list
    )
    # primary | social | promotions | updates | forums
    category: Mapped[str] = mapped_column(String(16), index=True)
    is_unread: Mapped[bool] = mapped_column(Boolean)
    is_starred: Mapped[bool] = mapped_column(Boolean)
    is_important: Mapped[bool] = mapped_column(Boolean)
    has_attachments: Mapped[bool] = mapped_column(Boolean)
    list_unsubscribe: Mapped[str | None] = mapped_column(Text)
    # Sent by the owner (Gmail's SENT label), and to whom: To, Cc and Bcc addresses and their
    # domains, lower case (D-038). None until the email's metadata is read again after 0009.
    is_sent: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    recipients: Mapped[list[str] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
    )
    recipient_domains: Mapped[list[str] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
    )
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Rule(Base):
    """A rule (D-006, D-013): conditions as a Gmail search, actions, and its approval."""

    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # The definition (app.rules.definition.RuleDefinition), as saved.
    definition: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=dict
    )
    definition_hash: Mapped[str] = mapped_column(String(64))
    # The Gmail search the definition builds (kept for the record and the list view).
    query: Mapped[str] = mapped_column(Text)
    # Set when the owner approved a preview of exactly this definition; cleared by any change.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_hash: Mapped[str | None] = mapped_column(String(64))
    # A scheduled run found more than the cap: how many, waiting for the owner (D-014).
    pending_count: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def approved(self) -> bool:
        return self.approved_at is not None and self.approved_hash == self.definition_hash


class RuleRun(Base):
    """One preview or run of a rule, and what it found and did."""

    __tablename__ = "rule_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("rules.id", ondelete="CASCADE"), index=True)
    # preview | manual | schedule
    trigger: Mapped[str] = mapped_column(String(16))
    # running | preview | done | partial | needs_approval | error
    status: Mapped[str] = mapped_column(String(16))
    definition_hash: Mapped[str] = mapped_column(String(64))
    query: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    matched: Mapped[int] = mapped_column(Integer, default=0)
    acted: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class RuleRunItem(Base):
    """One email a run (or a preview's sample) touched, for the record."""

    __tablename__ = "rule_run_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("rule_runs.id", ondelete="CASCADE"), index=True)
    gmail_id: Mapped[str] = mapped_column(String(32))
    from_email: Mapped[str] = mapped_column(String(320), default="")
    subject: Mapped[str] = mapped_column(Text, default="")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    # sample (preview) | done | failed | skipped
    outcome: Mapped[str] = mapped_column(String(16))


class ArchiveJob(Base):
    """Archiving emails picked by hand (D-016): which ones, what then, and how it went."""

    __tablename__ = "archive_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_by: Mapped[str] = mapped_column(String(64))
    # The search they were picked from, for the record ("" when picked another way).
    query: Mapped[str] = mapped_column(Text, default="")
    # What happens to the Gmail copy once the saved one is checked: bin | keep | label (D-007).
    mode: Mapped[str] = mapped_column(String(16))
    label_name: Mapped[str] = mapped_column(String(100), default="")
    gmail_ids: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list
    )
    # running | done | partial | error
    status: Mapped[str] = mapped_column(String(16), default="running")
    requested: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    # [{gmail_id, error}] for the emails that failed.
    failures: Mapped[list[dict[str, str]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list
    )
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArchivedMessage(Base):
    """One email saved on the server (D-007, D-017): where its .eml is, its hash, its metadata.

    The file is written once and never changed; this row may change (what was done to the Gmail
    copy, a restore).
    """

    __tablename__ = "archived_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    gmail_id: Mapped[str] = mapped_column(String(32), unique=True)
    thread_id: Mapped[str] = mapped_column(String(32))
    # Relative to the archive folder: <yyyy>/<mm>/<gmail id>.eml
    path: Mapped[str] = mapped_column(String(300), unique=True)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    from_name: Mapped[str] = mapped_column(String(300), default="")
    from_email: Mapped[str] = mapped_column(String(320), index=True)
    from_domain: Mapped[str] = mapped_column(String(255), index=True)
    to_addrs: Mapped[str] = mapped_column(Text, default="")
    cc_addrs: Mapped[str] = mapped_column(Text, default="")
    subject: Mapped[str] = mapped_column(Text, default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    label_ids: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list
    )
    label_names: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list
    )
    has_attachments: Mapped[bool] = mapped_column(Boolean, default=False)
    # Where the text and HTML bodies are in the file: [{type, start, end, encoding, charset}].
    body_parts: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list
    )
    archived_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    # manual | rule
    source: Mapped[str] = mapped_column(String(16))
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("archive_jobs.id", ondelete="SET NULL"), index=True
    )
    rule_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("rule_runs.id", ondelete="SET NULL"), index=True
    )
    # What was done to the Gmail copy: binned | labelled | kept | kept_starred
    gmail_action: Mapped[str] = mapped_column(String(16), default="kept")
    gmail_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Put back into Gmail (D-019): when, as which message, and how (untrash | insert).
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restored_gmail_id: Mapped[str | None] = mapped_column(String(32))
    restored_how: Mapped[str | None] = mapped_column(String(16))

    attachments: Mapped[list["ArchivedAttachment"]] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="ArchivedAttachment.position",
    )


class ArchivedAttachment(Base):
    """An attachment inside an archived .eml: where its bytes are, decoded on download (D-017)."""

    __tablename__ = "archived_attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("archived_messages.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(Text, default="")
    content_type: Mapped[str] = mapped_column(String(200))
    content_id: Mapped[str] = mapped_column(String(300), default="")
    # Shown inside the email (an image the HTML refers to) rather than attached to it.
    inline: Mapped[bool] = mapped_column(Boolean, default=False)
    # Content-Transfer-Encoding: base64 | quoted-printable | 7bit | 8bit | binary
    encoding: Mapped[str] = mapped_column(String(32))
    offset_start: Mapped[int] = mapped_column(BigInteger)
    offset_end: Mapped[int] = mapped_column(BigInteger)
    # Roughly the decoded size.
    size_bytes: Mapped[int] = mapped_column(BigInteger)

    message: Mapped[ArchivedMessage] = relationship(back_populates="attachments")


class Category(Base):
    """One AI category the local model chooses from (D-021). The owner edits the list."""

    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Stable id used in rules and results: lowercase letters, digits and dashes.
    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    # Tells the model what belongs here.
    hint: Mapped[str] = mapped_column(String(300), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)


class Classification(Base):
    """The local model's category for one email (D-021). Never the email's text."""

    __tablename__ = "classifications"

    gmail_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # A category key, or "other" when nothing fits.
    category: Mapped[str] = mapped_column(String(40), index=True)
    confidence: Mapped[float] = mapped_column(Float)
    # The category list it was chosen from (a hash): a changed list means do it again.
    list_version: Mapped[str] = mapped_column(String(16), index=True)
    model: Mapped[str] = mapped_column(String(100), default="")
    classified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WorkerToken(Base):
    """The key the worker on the owner's PC uses (D-022). Only its hash is kept."""

    __tablename__ = "worker_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_ip: Mapped[str | None] = mapped_column(String(64))
    last_model: Mapped[str | None] = mapped_column(String(100))


class Unsubscribe(Base):
    """Unsubscribing from a sender (D-024): how, when, and whether mail kept coming."""

    __tablename__ = "unsubscribes"

    id: Mapped[int] = mapped_column(primary_key=True)
    from_email: Mapped[str] = mapped_column(String(320), unique=True)
    # one_click (the server asked the sender, RFC 8058) | link | mailto (opened by the owner)
    method: Mapped[str] = mapped_column(String(16))
    # done | failed (one-click refused) | opened (link or mailto: the owner finishes it)
    status: Mapped[str] = mapped_column(String(16))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SavedView(Base):
    """A named Gmail search or set of archive filters, to open again in one click (D-025)."""

    __tablename__ = "saved_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    # search (the Archive picker's Gmail search) | archive (the archive browser's filters)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    name: Mapped[str] = mapped_column(String(80))
    params: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=dict
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ActionJob(Base):
    """A one-off action on picked emails, or on all of a sender's or domain's (D-028)."""

    __tablename__ = "action_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_by: Mapped[str] = mapped_column(String(64))
    # trash | archive | label | mark_read | remove_inbox (the last two may go together)
    actions: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list
    )
    archive_mode: Mapped[str] = mapped_column(String(16), default="bin")
    label_name: Mapped[str] = mapped_column(String(100), default="")
    # What was chosen, for the record: "picked 12", "sender a@b.c", "domain b.c", "filter ...".
    scope: Mapped[str] = mapped_column(Text, default="")
    # Picked by hand: starred included. A sender, domain or filter: starred left alone.
    include_starred: Mapped[bool] = mapped_column(Boolean, default=False)
    gmail_ids: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list
    )
    # running | done | partial | stopped | error
    status: Mapped[str] = mapped_column(String(16), default="running")
    requested: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    # The owner pressed Stop (D-032): the job finishes the chunk it is on, then stops.
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Preferences(Base):
    """The owner's choices made in the site (one row, id 1): the queue, the sync frequency, the
    AI categories' pause and hours (D-034 to D-036)."""

    __tablename__ = "preferences"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Nothing new starts from the queue while paused; a running task finishes (D-034).
    queue_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    # Hours between scheduled syncs (each followed by the rules); 0 = off.
    # None: SYNC_INTERVAL_HOURS until the owner picks one.
    sync_interval_hours: Mapped[int | None] = mapped_column(Integer)
    # AI categories (D-036): paused until resumed, or until a moment.
    ai_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Only categorise between these local times (minutes after midnight) in this time zone.
    ai_window_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_window_start: Mapped[int] = mapped_column(Integer, default=22 * 60)
    ai_window_end: Mapped[int] = mapped_column(Integer, default=7 * 60)
    ai_window_tz: Mapped[str] = mapped_column(String(64), default="UTC")


class QueuedTask(Base):
    """A mailbox task waiting its turn (D-034): syncs, one-off actions, archive jobs, rule runs.

    One runs at a time, lowest position first. The work itself is recorded where it always was
    (gmail_accounts, action_jobs, archive_jobs, rule_runs); this row is only its place in line.
    """

    __tablename__ = "queued_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    # sync | action | archive | rule
    kind: Mapped[str] = mapped_column(String(16))
    # queued | running | done | cancelled | failed
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    position: Mapped[int] = mapped_column(Integer, index=True)
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str] = mapped_column(Text, default="")
    # sync: {full, run_rules}; action / archive: {job_id}; rule: {rule_id, allow_up_to}
    params: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=dict
    )
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
