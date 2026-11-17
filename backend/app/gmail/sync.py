"""Keeping `messages` in step with Gmail (D-010): metadata only, never bodies.

- Full sync: every message id (without Spam and Bin), then each one's metadata. Rows for
  messages that are gone are removed. Used for the first sync, on request, and when Gmail's
  history no longer reaches back far enough.
- Incremental sync: Gmail's history since the last sync; only changed messages are fetched.

Only one sync runs at a time, in a background thread of this process (D-003). The scheduler
starts an incremental sync once SYNC_INTERVAL_HOURS have passed since the last one.
"""

import logging
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_sessionmaker
from app.gmail.client import GmailClient, HistoryExpired
from app.gmail.parse import parse_metadata
from app.models import GmailAccount, Message
from app.security import crypto

log = logging.getLogger(__name__)
CHUNK = 200
_running = threading.Lock()


def make_client(account: GmailAccount) -> GmailClient:
    """The Gmail client for the connected account (tests replace this)."""
    return GmailClient(crypto.decrypt(account.refresh_token_enc))


def _upsert(db: Session, rows: list[dict]) -> None:
    if not rows:
        return
    now = datetime.now(UTC)
    for row in rows:
        row["synced_at"] = now
    statement = insert(Message).values(rows)
    updates = {c: statement.excluded[c] for c in rows[0] if c != "gmail_id"}
    db.execute(statement.on_conflict_do_update(index_elements=["gmail_id"], set_=updates))


def _fetch(
    db: Session,
    account: GmailAccount,
    client: GmailClient,
    ids: Iterable[str],
    attachment_ids: set[str] | None,
) -> None:
    """Fetch metadata for `ids` in chunks, store it, and drop rows for what is gone or excluded."""
    ids = list(ids)
    workers = max(1, get_settings().gmail_concurrency)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(ids), CHUNK):
            chunk = ids[start : start + CHUNK]
            results = list(pool.map(client.get_metadata, chunk))
            rows, gone = [], []
            for message_id, message in zip(chunk, results, strict=True):
                row = parse_metadata(message, attachment_ids) if message else None
                if row is None:
                    gone.append(message_id)
                else:
                    rows.append(row)
            _upsert(db, rows)
            if gone:
                db.execute(delete(Message).where(Message.gmail_id.in_(gone)))
            account.sync_done += len(chunk)
            db.commit()


def full_sync(db: Session, account: GmailAccount, client: GmailClient) -> None:
    """Every message. Until a first full sync has finished (no historyId yet), it resumes: emails
    already stored by an earlier, interrupted attempt are not fetched again (D-015). A requested
    re-sync of a finished mailbox fetches everything, to refresh every label."""
    resuming = account.history_id is None
    profile = client.profile()
    start_history = str(profile["historyId"])
    ids = list(client.list_ids())
    attachment_ids = set(client.list_ids("has:attachment"))
    present = set(ids)
    known = set(db.scalars(select(Message.gmail_id)))
    stale = list(known - present)
    for start in range(0, len(stale), 1000):
        db.execute(delete(Message).where(Message.gmail_id.in_(stale[start : start + 1000])))
    to_fetch = [i for i in ids if i not in known] if resuming else ids
    account.sync_total = len(ids)
    account.sync_done = len(ids) - len(to_fetch)
    db.commit()
    _fetch(db, account, client, to_fetch, attachment_ids)
    account.history_id = start_history
    account.last_full_sync_at = datetime.now(UTC)


def incremental_sync(db: Session, account: GmailAccount, client: GmailClient) -> None:
    assert account.history_id
    changed: set[str] = set()
    deleted: set[str] = set()
    latest = account.history_id
    for page in client.history(account.history_id):
        latest = str(page.get("historyId", latest))
        for entry in page.get("history", []):
            for key in ("messagesAdded", "labelsAdded", "labelsRemoved"):
                for item in entry.get(key, []):
                    changed.add(item["message"]["id"])
            for item in entry.get("messagesDeleted", []):
                deleted.add(item["message"]["id"])
    changed -= deleted
    if deleted:
        db.execute(delete(Message).where(Message.gmail_id.in_(list(deleted))))
    account.sync_total = len(changed)
    account.sync_done = 0
    db.commit()
    _fetch(db, account, client, sorted(changed), attachment_ids=None)
    account.history_id = latest


def run_sync(
    kind: str = "auto",
    client_factory: Callable[[GmailAccount], GmailClient] | None = None,
    run_rules: bool = False,
) -> None:
    """One sync, start to end, in this thread. kind: auto (incremental if it can) or full.

    run_rules: afterwards, run every approved rule (the daily scheduled sync, D-014).
    """
    factory = client_factory or make_client
    with get_sessionmaker()() as db:
        account = db.scalar(select(GmailAccount))
        if account is None:
            return
        full = kind == "full" or account.history_id is None
        account.sync_state = "running"
        account.sync_kind = "full" if full else "incremental"
        account.sync_started_at = datetime.now(UTC)
        account.sync_error = None
        account.sync_done = 0
        account.sync_total = None
        db.commit()
        try:
            client = factory(account)
            if full:
                full_sync(db, account, client)
            else:
                try:
                    incremental_sync(db, account, client)
                except HistoryExpired:
                    account.sync_kind = "full"
                    db.commit()
                    full_sync(db, account, client)
            account.sync_state = "idle"
            account.last_sync_at = datetime.now(UTC)
            db.commit()
            if run_rules:
                from app.rules.engine import run_scheduled  # noqa: PLC0415 - avoids a cycle

                run_scheduled(db, client)
        except Exception as exc:  # noqa: BLE001 - recorded for the owner, then the thread ends
            log.exception("Gmail sync failed")
            db.rollback()
            account = db.scalar(select(GmailAccount))
            if account is not None:
                account.sync_state = "error"
                account.sync_error = str(exc)[:500] or exc.__class__.__name__
                db.commit()


def run_exclusive(
    job: Callable[[], None], background: bool = True, name: str = "gmail-job"
) -> bool:
    """Run one mailbox job (a sync or a rule run) unless another is running. False if one is.

    One job at a time keeps Gmail's rate limits and the local metadata simple.
    """
    if not _running.acquire(blocking=False):
        return False

    def work() -> None:
        try:
            job()
        finally:
            _running.release()

    if background:
        threading.Thread(target=work, name=name, daemon=True).start()
    else:
        work()
    return True


def start_sync(kind: str = "auto", background: bool = True, run_rules: bool = False) -> bool:
    """Start a sync unless a mailbox job is running. False if one already is."""
    return run_exclusive(lambda: run_sync(kind, run_rules=run_rules), background, "gmail-sync")


def is_running() -> bool:
    return _running.locked()


def reset_interrupted() -> None:
    """A sync cut short by a restart is recorded as an error, not left 'running' for ever."""
    with get_sessionmaker()() as db:
        account = db.scalar(select(GmailAccount))
        if account is not None and account.sync_state == "running":
            account.sync_state = "error"
            account.sync_error = "Interrupted by a restart. It runs again on the next sync."
            db.commit()


def scheduler_loop(stop: threading.Event, check_every: float = 600) -> None:
    """Every 10 minutes: if the last sync is SYNC_INTERVAL_HOURS old, sync, then run the rules."""
    interval = timedelta(hours=get_settings().sync_interval_hours)
    while not stop.wait(check_every):
        try:
            with get_sessionmaker()() as db:
                account = db.scalar(select(GmailAccount))
                due = account is not None and (
                    account.last_sync_at is None
                    or datetime.now(UTC) - account.last_sync_at >= interval
                )
            if due:
                start_sync("auto", run_rules=True)
        except Exception:  # noqa: BLE001 - try again next time
            log.exception("Sync scheduler check failed")
