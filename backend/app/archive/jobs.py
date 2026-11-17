"""Archiving emails picked by hand (D-016), as one background mailbox job at a time."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import select

from app.archive import store
from app.config import get_settings
from app.db import get_sessionmaker
from app.gmail import sync
from app.gmail.parse import parse_metadata
from app.models import ArchiveJob, AuditEvent, GmailAccount

log = logging.getLogger(__name__)
CAP = 500  # emails in one job, as for rule runs (D-014)


def run_job(job_id: int) -> None:
    """Archive the job's emails, recording progress after every chunk."""
    with get_sessionmaker()() as db:
        job = db.get(ArchiveJob, job_id)
        account = db.scalar(select(GmailAccount))
        if job is None or job.status not in ("queued", "running"):
            return  # cancelled while it waited in the queue (D-034)
        job.status, job.started_at = "running", datetime.now(UTC)
        db.commit()
        try:
            if account is None:
                raise store.ArchiveError("Gmail isn't connected.")
            client = sync.make_client(account)
            store.clean_tmp()
            workers = max(1, get_settings().gmail_concurrency)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                found = list(pool.map(client.get_metadata, job.gmail_ids))
            rows = []
            for message in found:
                row = parse_metadata(message) if message else None
                if row is None:
                    job.skipped += 1  # gone, or already in Spam or the Bin
                else:
                    rows.append(row)
            db.commit()

            def progress(result: store.Result) -> None:
                job.done = len(result.done)
                job.failed = len(result.failed)
                job.bytes = sum(o.row["size_bytes"] for o in result.done)
                db.commit()

            result = store.archive_many(
                db, client, rows, job.mode, job.label_name, source="manual", job_id=job.id,
                progress=progress,
            )  # fmt: skip
            job.done = len(result.done)
            job.failed = len(result.failed)
            job.skipped += len(result.gone)
            job.bytes = sum(o.row["size_bytes"] for o in result.done)
            job.failures = [
                {"gmail_id": o.row["gmail_id"], "error": o.error or ""} for o in result.failed
            ][:100]
            job.error = result.stopped
            job.status = "partial" if (result.failed or result.stopped) else "done"
            if result.stopped and not result.done:
                job.status = "error"
        except Exception as exc:  # noqa: BLE001 - recorded on the job for the owner
            log.exception("Archive job %s failed", job_id)
            db.rollback()
            job = db.get(ArchiveJob, job_id)
            assert job is not None
            job.status = "error"
            job.error = str(exc)[:500] or exc.__class__.__name__
        job.finished_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                actor=job.created_by,
                action="archive.job",
                detail={
                    "job_id": job.id,
                    "status": job.status,
                    "mode": job.mode,
                    "label": job.label_name,
                    "requested": job.requested,
                    "archived": job.done,
                    "failed": job.failed,
                    "skipped": job.skipped,
                    "bytes": job.bytes,
                    "query": job.query,
                },
            )
        )
        db.commit()


def reset_interrupted() -> None:
    """A job cut short by a restart is recorded as an error, not left running for ever."""
    with get_sessionmaker()() as db:
        for job in db.scalars(select(ArchiveJob).where(ArchiveJob.status == "running")):
            job.status = "error"
            job.error = "Interrupted by a restart. Archive the rest again; saved ones are kept."
            job.finished_at = datetime.now(UTC)
        db.commit()
    store.clean_tmp()
