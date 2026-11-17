"""Background jobs in one list (D-032): one-off actions, archiving, rule runs and the sync,
and the queue of tasks waiting their turn (D-034) with its controls.

Each kind keeps its own table; this reads them, newest first, with what is running on top, then
what is waiting in queue order, so the owner can watch a job they started and closed, or one
the schedule started.
"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import preferences, tasks
from app.db import get_db
from app.models import (
    ActionJob,
    ArchiveJob,
    AuthSession,
    GmailAccount,
    QueuedTask,
    Rule,
    RuleRun,
)
from app.security.sessions import audit, require_admin

router = APIRouter(tags=["jobs"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]

JobKind = Literal["action", "archive", "rule", "sync"]
ACTION_TITLES = {
    "trash": "Move to Bin",
    "archive": "Archive",
    "label": "Add a label",
    "mark_read": "Mark read",
    "remove_inbox": "Out of the Inbox",
}
MODE_TITLES = {"bin": "then bin", "keep": "keep in Gmail", "label": "then label"}


class JobItem(BaseModel):
    kind: JobKind
    id: int
    title: str
    # What it was run on: "sender a@b.c", a rule's search, "daily run".
    detail: str
    # queued | running | done | partial | stopped | cancelled | needs_approval | error
    status: str
    # How many it will handle, when known (a rule run knows only once its search is done).
    total: int | None
    done: int
    skipped: int
    failed: int
    bytes: int
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    # Only one-off actions can be stopped part way.
    can_stop: bool
    stop_requested: bool
    # Whether "bytes" left Gmail (binned, or archived then binned).
    frees_space: bool
    # While it waits (D-034): its queue entry, place (1 = next) and how many run before it.
    queue_id: int | None = None
    place: int | None = None
    ahead: int | None = None


class JobsOut(BaseModel):
    running: bool
    queue_paused: bool
    queued: int
    jobs: list[JobItem]


class MoveIn(BaseModel):
    to: Literal["up", "down", "top"]


def _action(job: ActionJob) -> JobItem:
    title = " + ".join(ACTION_TITLES.get(a, a) for a in job.actions)
    if "archive" in job.actions:
        title += f", {MODE_TITLES.get(job.archive_mode, job.archive_mode)}"
    if job.label_name:
        title += f" “{job.label_name}”"
    return JobItem(
        kind="action", id=job.id, title=title, detail=job.scope, status=job.status,
        total=job.requested, done=job.done, skipped=job.skipped, failed=job.failed,
        bytes=job.bytes, error=job.error, started_at=job.started_at,
        finished_at=job.finished_at, can_stop=job.status == "running",
        stop_requested=job.stop_requested,
        frees_space="trash" in job.actions
        or ("archive" in job.actions and job.archive_mode == "bin"),
    )  # fmt: skip


def _archive(job: ArchiveJob) -> JobItem:
    return JobItem(
        kind="archive", id=job.id, title=f"Archive, {MODE_TITLES.get(job.mode, job.mode)}",
        detail=job.query or f"{job.requested} picked", status=job.status, total=job.requested,
        done=job.done, skipped=job.skipped, failed=job.failed, bytes=job.bytes, error=job.error,
        started_at=job.started_at, finished_at=job.finished_at, can_stop=False,
        stop_requested=False, frees_space=job.mode == "bin",
    )  # fmt: skip


def _rule(run: RuleRun, rule: Rule) -> JobItem:
    actions = (rule.definition or {}).get("actions", [])
    mode = (rule.definition or {}).get("archive_mode", "bin")
    how = "scheduled run" if run.trigger == "schedule" else "run now"
    return JobItem(
        kind="rule", id=run.id, title=f"Rule “{rule.name}”", detail=how, status=run.status,
        # matched is saved once the search is done (D-037); 0 until then.
        total=run.matched if run.status != "running" or run.matched else None, done=run.acted,
        skipped=run.skipped, failed=run.failed, bytes=run.bytes, error=run.error,
        started_at=run.started_at, finished_at=run.finished_at, can_stop=False,
        stop_requested=False,
        frees_space="trash" in actions or ("archive" in actions and mode == "bin"),
    )  # fmt: skip


def _sync(account: GmailAccount) -> JobItem | None:
    if account.sync_started_at is None:
        return None
    running = account.sync_state == "running"
    return JobItem(
        kind="sync", id=account.id,
        title="Full sync" if account.sync_kind == "full" else "Sync",
        detail=account.email,
        status="running" if running else ("error" if account.sync_state == "error" else "done"),
        total=account.sync_total, done=account.sync_done, skipped=0, failed=0, bytes=0,
        error=account.sync_error if account.sync_state == "error" else None,
        started_at=account.sync_started_at,
        finished_at=None if running else account.last_sync_at, can_stop=False,
        stop_requested=False, frees_space=False,
    )  # fmt: skip


def _waiting(task: QueuedTask, place: int, ahead: int) -> JobItem:
    params = task.params or {}
    return JobItem(
        kind=task.kind, id=int(params.get("job_id") or params.get("rule_id") or task.id),  # type: ignore[arg-type]
        title=task.title, detail=task.detail, status="queued", total=None, done=0, skipped=0,
        failed=0, bytes=0, error=None, started_at=task.created_at, finished_at=None,
        can_stop=False, stop_requested=False, frees_space=False, queue_id=task.id, place=place,
        ahead=ahead,
    )  # fmt: skip


@router.get("/jobs", response_model=JobsOut)
def list_jobs(_: Admin, db: Db, limit: int = Query(20, ge=1, le=100)) -> JobsOut:
    """Running jobs first, then the queue in order, then the most recent, newest first."""
    paused = preferences.get(db).queue_paused
    line = tasks.waiting(db)
    busy = 1 if tasks.sync.is_running() else 0
    queued = [_waiting(t, i + 1, i + busy) for i, t in enumerate(line)]
    items = [_action(j) for j in db.scalars(
        select(ActionJob).where(ActionJob.status != "queued")
        .order_by(ActionJob.id.desc()).limit(limit))]  # fmt: skip
    items += [_archive(j) for j in db.scalars(
        select(ArchiveJob).where(ArchiveJob.status != "queued")
        .order_by(ArchiveJob.id.desc()).limit(limit))]  # fmt: skip
    runs = db.execute(
        select(RuleRun, Rule)
        .join(Rule, Rule.id == RuleRun.rule_id)
        .where(RuleRun.trigger != "preview")
        .order_by(RuleRun.id.desc())
        .limit(limit)
    ).all()
    items += [_rule(run, rule) for run, rule in runs]
    account = db.scalar(select(GmailAccount))
    if account is not None and (item := _sync(account)) is not None:
        items.append(item)
    items.sort(
        key=lambda i: (i.status == "running", i.started_at.timestamp() if i.started_at else 0),
        reverse=True,
    )
    running = [i for i in items if i.status == "running"]
    rest = [i for i in items if i.status != "running"]
    return JobsOut(
        running=bool(running), queue_paused=paused, queued=len(queued),
        jobs=running + queued + rest[: max(0, limit - len(running))],
    )  # fmt: skip


def _task(db: Session, queue_id: int) -> QueuedTask:
    task = db.get(QueuedTask, queue_id)
    if task is None or task.status != "queued":
        raise HTTPException(status.HTTP_409_CONFLICT, "That task is no longer waiting.")
    return task


@router.post("/queue/{queue_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
def cancel(queue_id: int, request: Request, session: Admin, db: Db) -> None:
    """Take a waiting task out of the queue (D-034). Running ones have Stop instead."""
    task = _task(db, queue_id)
    tasks.cancel(db, task)
    audit(db, "queue.cancelled", request, session.user.username, kind=task.kind,
          title=task.title)  # fmt: skip
    db.commit()


@router.post("/queue/{queue_id}/move", status_code=status.HTTP_204_NO_CONTENT)
def move(queue_id: int, body: MoveIn, _: Admin, db: Db) -> None:
    tasks.move(db, _task(db, queue_id), body.to)
    db.commit()


@router.post("/queue/pause", status_code=status.HTTP_204_NO_CONTENT)
def pause(request: Request, session: Admin, db: Db) -> None:
    """Nothing new starts until resumed; a running task finishes."""
    preferences.get(db).queue_paused = True
    audit(db, "queue.paused", request, session.user.username)
    db.commit()


@router.post("/queue/resume", status_code=status.HTTP_204_NO_CONTENT)
def resume(request: Request, session: Admin, db: Db) -> None:
    preferences.get(db).queue_paused = False
    audit(db, "queue.resumed", request, session.user.username)
    db.commit()
    tasks.kick()
