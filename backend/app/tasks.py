"""The task queue (D-034): syncs, one-off actions, archive jobs and rule runs wait their turn.

Asking for a mailbox task while another runs used to be refused; now it joins the queue and
runs when its turn comes, one at a time (the lock in app.gmail.sync, which a few short
synchronous jobs still take directly). A dispatcher thread in this process starts the next
task whenever the queue changes, and checks every few seconds anyway. The queue lives in the
database, so what is waiting survives a restart; a task cut short by one is marked failed and
its own record says so, as before.
"""

import logging
import threading
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import preferences
from app.db import get_sessionmaker
from app.gmail import sync
from app.models import ActionJob, ArchiveJob, GmailAccount, QueuedTask, Rule

log = logging.getLogger(__name__)
KINDS = ("sync", "action", "archive", "rule")
# Tests run each task as soon as it is queued, in the request.
INLINE = False
_wake = threading.Event()


def _now() -> datetime:
    return datetime.now(UTC)


def waiting(db: Session) -> list[QueuedTask]:
    return list(
        db.scalars(
            select(QueuedTask).where(QueuedTask.status == "queued").order_by(QueuedTask.position)
        )
    )


def enqueue(
    db: Session, kind: str, title: str, detail: str, params: dict[str, Any], created_by: str
) -> QueuedTask:
    """Put a task at the back of the queue (the caller commits, then calls kick)."""
    assert kind in KINDS
    last = db.scalar(select(func.max(QueuedTask.position))) or 0
    task = QueuedTask(
        kind=kind, title=title[:200], detail=detail, params=params, created_by=created_by,
        position=last + 1, status="queued",
    )  # fmt: skip
    db.add(task)
    db.flush()
    return task


def enqueue_sync(db: Session, full: bool, run_rules: bool, created_by: str) -> QueuedTask:
    """A sync, unless one is already waiting: then that one is widened (full, rules after)."""
    for task in waiting(db):
        if task.kind == "sync":
            params = dict(task.params)
            params["full"] = bool(params.get("full")) or full
            params["run_rules"] = bool(params.get("run_rules")) or run_rules
            task.params = params
            task.title = _sync_title(params["full"], params["run_rules"])
            return task
    return enqueue(
        db, "sync", _sync_title(full, run_rules), "", {"full": full, "run_rules": run_rules},
        created_by,
    )  # fmt: skip


def _sync_title(full: bool, run_rules: bool) -> str:
    title = "Full sync" if full else "Sync"
    return f"{title}, then the rules" if run_rules else title


def ahead_of(db: Session, task: QueuedTask) -> int:
    """How many tasks run before this one (the running one included)."""
    before = db.scalar(
        select(func.count())
        .select_from(QueuedTask)
        .where(QueuedTask.status == "queued", QueuedTask.position < task.position)
    )
    return (before or 0) + (1 if sync.is_running() else 0)


def kick() -> None:
    """Something changed: start the next task (in tests, right now in this thread)."""
    if INLINE:
        run_pending()
    else:
        _wake.set()


def cancel(db: Session, task: QueuedTask) -> None:
    """Take a waiting task out of the queue; its job record says it was cancelled."""
    task.status = "cancelled"
    task.finished_at = _now()
    job_id = task.params.get("job_id")
    model = {"action": ActionJob, "archive": ArchiveJob}.get(task.kind)
    if model is not None and job_id is not None:
        job = db.get(model, job_id)
        if job is not None and job.status == "queued":
            job.status = "cancelled"
            job.finished_at = _now()


def move(db: Session, task: QueuedTask, to: str) -> None:
    """up / down (swap with the neighbour) or top (front of the queue)."""
    line = waiting(db)
    at = next(i for i, t in enumerate(line) if t.id == task.id)
    if to == "top" and at > 0:
        task.position = line[0].position - 1
    elif to == "up" and at > 0:
        task.position, line[at - 1].position = line[at - 1].position, task.position
    elif to == "down" and at < len(line) - 1:
        task.position, line[at + 1].position = line[at + 1].position, task.position


def _next(db: Session) -> QueuedTask | None:
    if preferences.get(db).queue_paused:
        db.commit()
        return None
    line = waiting(db)
    db.commit()
    return line[0] if line else None


def run_pending() -> None:
    """Run waiting tasks one after another until the queue is empty, paused, or busy."""
    while True:
        with get_sessionmaker()() as db:
            task = _next(db)
            if task is None:
                return
            task_id = task.id
        if not sync._running.acquire(blocking=False):
            return  # a short job holds the lock; the dispatcher tries again shortly
        try:
            _run(task_id)
        finally:
            sync._running.release()


def _run(task_id: int) -> None:
    with get_sessionmaker()() as db:
        task = db.get(QueuedTask, task_id)
        if task is None or task.status != "queued":
            return
        task.status, task.started_at = "running", _now()
        db.commit()
        kind, params, created_by = task.kind, dict(task.params), task.created_by
    error = None
    try:
        if kind == "sync":
            sync.run_sync(
                "full" if params.get("full") else "auto",
                run_rules=bool(params.get("run_rules")),
                rules_trigger="schedule" if created_by == "schedule" else "manual",
            )
        elif kind == "action":
            from app.mail import actions  # noqa: PLC0415 - avoids an import cycle

            actions.run_job(params["job_id"])
        elif kind == "archive":
            from app.archive import jobs  # noqa: PLC0415

            jobs.run_job(params["job_id"])
        elif kind == "rule":
            _run_rule(params["rule_id"], params.get("allow_up_to"))
    except Exception as exc:  # noqa: BLE001 - recorded on the task; the queue goes on
        log.exception("Queued task %s failed", task_id)
        error = str(exc)[:500] or exc.__class__.__name__
    with get_sessionmaker()() as db:
        task = db.get(QueuedTask, task_id)
        if task is not None:
            task.status = "failed" if error else "done"
            task.error = error
            task.finished_at = _now()
            db.commit()


def _run_rule(rule_id: int, allow_up_to: int | None) -> None:
    from app.rules import engine  # noqa: PLC0415

    with get_sessionmaker()() as db:
        rule = db.get(Rule, rule_id)
        account = db.scalar(select(GmailAccount))
        if rule is None or account is None:
            return
        if not rule.approved:
            raise ValueError("The rule was changed after it was queued: approve it again.")
        engine.execute(db, rule, sync.make_client(account), "manual", allow_up_to)


def dispatcher_loop(stop: threading.Event, check_every: float = 5) -> None:
    """Start queued tasks as they come (and every few seconds, for a paused or busy queue)."""
    while not stop.is_set():
        _wake.wait(check_every)
        _wake.clear()
        if stop.is_set():
            return
        try:
            run_pending()
        except Exception:  # noqa: BLE001 - try again next time
            log.exception("The task queue failed")


def reset_interrupted() -> None:
    """At start: a task that was running when the process stopped didn't finish."""
    with get_sessionmaker()() as db:
        for task in db.scalars(select(QueuedTask).where(QueuedTask.status == "running")):
            task.status = "failed"
            task.error = "Interrupted by a restart."
            task.finished_at = _now()
        db.commit()


def cancel_all(db: Session) -> int:
    """Gmail was disconnected: nothing waiting can run."""
    line = waiting(db)
    for task in line:
        cancel(db, task)
    return len(line)


def queue_scheduled_sync(db: Session) -> bool:
    """Queue a sync and the rules after it if the chosen frequency says one is due (D-035)."""
    account = db.scalar(select(GmailAccount))
    due_at = preferences.next_sync_at(db, account)
    if account is None or due_at is None or due_at > _now():
        return False
    if account.sync_state == "running" or any(t.kind == "sync" for t in waiting(db)):
        return False
    enqueue_sync(db, full=False, run_rules=True, created_by="schedule")
    db.commit()
    return True


def scheduler_loop(stop: threading.Event, check_every: float = 60) -> None:
    """Every minute: queue the scheduled sync when it is due."""
    while not stop.wait(check_every):
        try:
            with get_sessionmaker()() as db:
                queued = queue_scheduled_sync(db)
            if queued:
                kick()
        except Exception:  # noqa: BLE001 - try again next time
            log.exception("Sync scheduler check failed")


def place(db: Session, kind: str, job_id: int) -> tuple[QueuedTask | None, int | None]:
    """The waiting task for an action or archive job, and how many run before it."""
    for task in waiting(db):
        if task.kind == kind and task.params.get("job_id") == job_id:
            return task, ahead_of(db, task)
    return None, None
