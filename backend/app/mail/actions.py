"""One-off actions (D-028): on picked emails, or on everything from a sender or domain.

A background mailbox job (one at a time with syncs, rules and archiving), in chunks so progress
is saved: each email's labels are read again first (gone or binned ones are skipped; starred
ones too unless the owner picked them by hand), then Bin, archive, label, mark read or take out
of the Inbox. Never a permanent delete (D-004). The owner can stop a job (D-032): it is
checked before each chunk, so what was done stays done and the rest is left alone.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import delete, select

from app.archive import store
from app.config import get_settings
from app.db import get_sessionmaker
from app.gmail import sync
from app.gmail.client import GmailApiError
from app.gmail.parse import parse_metadata
from app.models import ActionJob, AuditEvent, GmailAccount, Message
from app.rules.engine import _update_local

log = logging.getLogger(__name__)
CHUNK = 200
ACTIONS = ("trash", "archive", "label", "mark_read", "remove_inbox")


def run_job(job_id: int) -> None:
    with get_sessionmaker()() as db:
        job = db.get(ActionJob, job_id)
        account = db.scalar(select(GmailAccount))
        if job is None or job.status not in ("queued", "running"):
            return  # cancelled while it waited in the queue (D-034)
        job.status, job.started_at = "running", datetime.now(UTC)
        db.commit()
        try:
            if account is None:
                raise store.ArchiveError("Gmail isn't connected.")
            client = sync.make_client(account)
            workers = max(1, get_settings().gmail_concurrency)
            label = store.label_id(client, job.label_name) if "label" in job.actions else None
            if "archive" in job.actions:
                store.clean_tmp()
            stopped_by_owner = False
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for start in range(0, len(job.gmail_ids), CHUNK):
                    db.refresh(job, ["stop_requested"])
                    if job.stop_requested:
                        stopped_by_owner = True
                        break
                    chunk = job.gmail_ids[start : start + CHUNK]
                    rows = []
                    for message in pool.map(client.get_metadata, chunk):
                        row = parse_metadata(message) if message else None
                        if row is None or (row["is_starred"] and not job.include_starred):
                            job.skipped += 1
                        else:
                            rows.append(row)
                    stopped = _act(db, client, pool, job, rows, label)
                    db.commit()
                    if stopped:
                        job.error = stopped
                        break
            job.status = "partial" if (job.failed or job.error) else "done"
            if job.error and not job.done:
                job.status = "error"
            if stopped_by_owner:
                job.status = "stopped"
        except Exception as exc:  # noqa: BLE001 - recorded on the job for the owner
            log.exception("Action job %s failed", job_id)
            db.rollback()
            job = db.get(ActionJob, job_id)
            assert job is not None
            job.status = "error"
            job.error = str(exc)[:500] or exc.__class__.__name__
        job.finished_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                actor=job.created_by,
                action="mail.action",
                detail={
                    "job_id": job.id,
                    "actions": job.actions,
                    "archive_mode": job.archive_mode,
                    "label": job.label_name,
                    "scope": job.scope,
                    "status": job.status,
                    "requested": job.requested,
                    "done": job.done,
                    "failed": job.failed,
                    "skipped": job.skipped,
                    "bytes": job.bytes,
                },
            )
        )
        db.commit()


def _act(db, client, pool, job: ActionJob, rows: list[dict], label: str | None) -> str | None:
    """Do the job's action on one chunk. Returns why it stopped early, if it did."""
    if not rows:
        return None
    if "archive" in job.actions:
        result = store.archive_many(
            db, client, rows, job.archive_mode, job.label_name, source="manual"
        )
        job.done += len(result.done)
        job.failed += len(result.failed)
        job.skipped += len(result.gone)
        job.bytes += sum(o.row["size_bytes"] for o in result.done)
        return result.stopped

    if "trash" in job.actions:

        def trash(row: dict) -> tuple[dict, bool]:
            try:
                client.trash(row["gmail_id"])
                return row, True
            except GmailApiError as exc:
                return row, exc.status == 404

        done = [row for row, ok in pool.map(trash, rows) if ok]
        job.failed += len(rows) - len(done)
        gone = [r["gmail_id"] for r in done]
        if gone:
            db.execute(delete(Message).where(Message.gmail_id.in_(gone)))
    else:
        add = [label] if label else []
        remove = [
            a for k, a in (("mark_read", "UNREAD"), ("remove_inbox", "INBOX")) if k in job.actions
        ]
        try:
            client.batch_modify([r["gmail_id"] for r in rows], add, remove)
            done = rows
        except GmailApiError:
            done = []
            job.failed += len(rows)
        _update_local(db, done, add, remove)
    job.done += len(done)
    job.bytes += sum(r["size_bytes"] for r in done)
    return None


def reset_interrupted() -> None:
    with get_sessionmaker()() as db:
        # Queued ones stay queued: the task queue starts them again (D-034).
        for job in db.scalars(select(ActionJob).where(ActionJob.status == "running")):
            job.status = "error"
            job.error = "Interrupted by a restart. Run it again; what was done stays done."
            job.finished_at = datetime.now(UTC)
        db.commit()
