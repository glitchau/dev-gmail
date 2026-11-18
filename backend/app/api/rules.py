"""Rules: create, edit, preview, approve, run (D-006, D-013, D-014) and the activity log."""

import threading
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import preferences, tasks
from app.db import get_db
from app.gmail import sync
from app.models import (
    AuditEvent,
    AuthSession,
    GmailAccount,
    QueuedTask,
    Rule,
    RuleRun,
    RuleRunItem,
)
from app.rules import coverage, engine
from app.rules.definition import (
    MAX_KEEP_SENDERS,
    TEMPLATES,
    RuleDefinition,
    build_query,
    definition_hash,
    keeps,
)
from app.security.sessions import audit, require_admin

router = APIRouter(tags=["rules"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]
PREVIEW_VALID = timedelta(hours=1)


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    definition: RuleDefinition


class RuleStats(BaseModel):
    runs: int
    acted: int
    bytes: int


class RuleOut(BaseModel):
    id: int
    name: str
    enabled: bool
    definition: RuleDefinition
    query: str
    approved: bool
    approved_at: datetime | None
    pending_count: int | None
    created_at: datetime
    updated_at: datetime
    last_run_at: datetime | None
    last_run_status: str | None
    stats: RuleStats
    # When it next runs on its own: after the next scheduled sync (D-035). None: it won't
    # (paused, not approved, or scheduled syncs are off).
    next_run_at: datetime | None = None
    # A Run now is waiting in the queue (D-034).
    run_queued: bool = False


class ItemOut(BaseModel):
    gmail_id: str
    from_email: str
    subject: str
    received_at: datetime | None
    size_bytes: int
    outcome: str


class RunOut(BaseModel):
    id: int
    rule_id: int
    trigger: str
    status: str
    query: str
    started_at: datetime
    finished_at: datetime | None
    matched: int
    acted: int
    failed: int
    skipped: int
    bytes: int
    error: str | None
    current: bool  # made with the rule's current definition
    cap: int


class RunDetailOut(RunOut):
    items: list[ItemOut]


class RuleDetailOut(RuleOut):
    runs: list[RunOut]


class QueryIn(BaseModel):
    definition: dict


class QueryOut(BaseModel):
    query: str | None
    error: str | None


class ApproveIn(BaseModel):
    preview_run_id: int


class RunIn(BaseModel):
    # Set after the owner confirmed a run larger than the cap: act on at most this many.
    allow_up_to: int | None = Field(None, ge=1, le=100_000)


class RunStartOut(BaseModel):
    started: bool
    # It joined the queue (D-034): how many tasks run before it.
    queued: bool = False
    ahead: int | None = None
    over_cap: bool = False
    matched: int | None = None
    cap: int = engine.CAP


class TemplateOut(BaseModel):
    id: str
    name: str
    definition: RuleDefinition


class ActivityOut(BaseModel):
    id: int
    created_at: datetime
    actor: str | None
    action: str
    detail: dict


def _stats(db: Session, rule_id: int) -> RuleStats:
    runs, acted, size = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(RuleRun.acted), 0),
            func.coalesce(func.sum(RuleRun.bytes), 0),
        ).where(RuleRun.rule_id == rule_id, RuleRun.trigger != "preview")
    ).one()
    return RuleStats(runs=runs, acted=int(acted), bytes=int(size))


def _run_out(run: RuleRun, rule: Rule) -> RunOut:
    return RunOut(
        id=run.id,
        rule_id=run.rule_id,
        trigger=run.trigger,
        status=run.status,
        query=run.query,
        started_at=run.started_at,
        finished_at=run.finished_at,
        matched=run.matched,
        acted=run.acted,
        failed=run.failed,
        skipped=run.skipped,
        bytes=run.bytes,
        error=run.error,
        current=run.definition_hash == rule.definition_hash,
        cap=engine.CAP,
    )


def _rule_out(db: Session, rule: Rule) -> RuleOut:
    last = db.scalar(
        select(RuleRun.status)
        .where(RuleRun.rule_id == rule.id, RuleRun.trigger != "preview")
        .order_by(RuleRun.id.desc())
        .limit(1)
    )
    return RuleOut(
        id=rule.id,
        name=rule.name,
        enabled=rule.enabled,
        definition=RuleDefinition.model_validate(rule.definition),
        query=rule.query,
        approved=rule.approved,
        approved_at=rule.approved_at if rule.approved else None,
        pending_count=rule.pending_count,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
        last_run_at=rule.last_run_at,
        last_run_status=last,
        stats=_stats(db, rule.id),
        next_run_at=_next_run(db, rule),
        run_queued=any(
            t.kind == "rule" and t.params.get("rule_id") == rule.id for t in tasks.waiting(db)
        ),
    )


def _next_run(db: Session, rule: Rule) -> datetime | None:
    if not (rule.enabled and rule.approved) or (rule.definition or {}).get("actions") == ["keep"]:
        return None
    account = db.scalar(select(GmailAccount))
    if account is None:
        return None
    soon = account.sync_state == "running" or any(
        t.kind == "sync" and t.params.get("run_rules") for t in tasks.waiting(db)
    )
    return datetime.now(UTC) if soon else preferences.next_sync_at(db, account)


def _get(db: Session, rule_id: int) -> Rule:
    rule = db.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such rule.")
    return rule


def _account(db: Session) -> GmailAccount:
    account = db.scalar(select(GmailAccount))
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Gmail first.")
    return account


def _refuse_keep_clashes(db: Session, rule_id: int | None, definition: RuleDefinition) -> None:
    """A sender in a Keep rule can't be in any other rule, nor the other way round (D-042)."""
    clashes = coverage.keep_clashes(db, rule_id, definition.conditions.senders, keeps(definition))
    if not clashes:
        return
    mine, theirs, name = clashes[0]
    same = mine if mine == theirs else f"{mine} (overlaps {theirs})"
    more = f" And {len(clashes) - 1} more." if len(clashes) > 1 else ""
    if keeps(definition):
        why = f"{same} is in the rule “{name}”: a sender can't be kept and acted on."
    else:
        why = f"{same} is kept as it is by “{name}”: it can't be in another rule."
    raise HTTPException(
        status.HTTP_409_CONFLICT, f"{why} Take it out of one of the rules first.{more}"
    )


def _apply(rule: Rule, body: RuleIn) -> bool:
    """Copy the form onto the rule. True if what the rule does changed (approval lapses)."""
    new_hash = definition_hash(body.definition)
    changed = new_hash != rule.definition_hash
    rule.name = body.name.strip()
    rule.enabled = body.enabled
    rule.definition = body.definition.model_dump(mode="json")
    rule.definition_hash = new_hash
    rule.query = build_query(body.definition)
    rule.updated_at = datetime.now(UTC)
    if keeps(body.definition):  # never acts: nothing to preview or approve (D-041)
        if changed or not rule.approved_hash:
            rule.approved_at = datetime.now(UTC)
        rule.approved_hash = new_hash
        rule.pending_count = None
    elif changed:
        rule.approved_at = None
        rule.approved_hash = None
        rule.pending_count = None
    return changed


@router.get("/rules", response_model=list[RuleOut])
def list_rules(_: Admin, db: Db) -> list[RuleOut]:
    return [_rule_out(db, r) for r in db.scalars(select(Rule).order_by(Rule.id)).all()]


@router.get("/rules/templates", response_model=list[TemplateOut])
def templates(_: Admin) -> list[TemplateOut]:
    return [
        TemplateOut(
            id=key, name=t["name"], definition=RuleDefinition.model_validate(t["definition"])
        )
        for key, t in TEMPLATES.items()
    ]


@router.post("/rules/query", response_model=QueryOut)
def query_for(body: QueryIn, _: Admin) -> QueryOut:
    """The Gmail search a definition builds, for the editor (or why it isn't valid yet)."""
    try:
        return QueryOut(
            query=build_query(RuleDefinition.model_validate(body.definition)), error=None
        )
    except ValidationError as exc:
        first = exc.errors()[0]
        return QueryOut(
            query=None, error=str(first.get("msg", "Not valid yet.")).removeprefix("Value error, ")
        )


@router.post("/rules", response_model=RuleOut, status_code=status.HTTP_201_CREATED)
def create_rule(body: RuleIn, request: Request, session: Admin, db: Db) -> RuleOut:
    _refuse_keep_clashes(db, None, body.definition)
    rule = Rule(definition_hash="")
    _apply(rule, body)
    db.add(rule)
    db.flush()
    audit(db, "rule.created", request, session.user.username, rule_id=rule.id, name=rule.name)
    db.commit()
    return _rule_out(db, rule)


@router.get("/rules/{rule_id}", response_model=RuleDetailOut)
def get_rule(rule_id: int, _: Admin, db: Db) -> RuleDetailOut:
    rule = _get(db, rule_id)
    runs = db.scalars(
        select(RuleRun).where(RuleRun.rule_id == rule.id).order_by(RuleRun.id.desc()).limit(30)
    ).all()
    return RuleDetailOut(**_rule_out(db, rule).model_dump(), runs=[_run_out(r, rule) for r in runs])


@router.put("/rules/{rule_id}", response_model=RuleOut)
def update_rule(rule_id: int, body: RuleIn, request: Request, session: Admin, db: Db) -> RuleOut:
    rule = _get(db, rule_id)
    _refuse_keep_clashes(db, rule.id, body.definition)
    changed = _apply(rule, body)
    audit(
        db, "rule.updated", request, session.user.username, rule_id=rule.id, approval_reset=changed
    )
    db.commit()
    return _rule_out(db, rule)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: int, request: Request, session: Admin, db: Db) -> None:
    rule = _get(db, rule_id)
    audit(db, "rule.deleted", request, session.user.username, rule_id=rule.id, name=rule.name)
    db.delete(rule)
    db.commit()


class SendersIn(BaseModel):
    senders: list[str] = Field(min_length=1, max_length=500)


def _with_senders(rule: Rule, senders: list[str]) -> RuleIn:
    """The rule as it is, with these senders added (validated as any edit is)."""
    definition = dict(rule.definition)
    conditions = dict(definition.get("conditions", {}))
    conditions["senders"] = list(conditions.get("senders", [])) + senders
    definition["conditions"] = conditions
    try:
        return RuleIn(
            name=rule.name, enabled=rule.enabled,
            definition=RuleDefinition.model_validate(definition),
        )  # fmt: skip
    except ValidationError as exc:
        message = str(exc.errors()[0].get("msg", "Not valid.")).removeprefix("Value error, ")
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message) from exc


@router.post("/rules/{rule_id}/senders", response_model=RuleOut)
def add_senders(rule_id: int, body: SendersIn, request: Request, session: Admin, db: Db) -> RuleOut:
    """Add senders to a rule (D-041). A rule that acts then needs a new preview and approval."""
    rule = _get(db, rule_id)
    updated = _with_senders(rule, body.senders)
    _refuse_keep_clashes(db, rule.id, updated.definition)
    changed = _apply(rule, updated)
    audit(
        db, "rule.senders_added", request, session.user.username, rule_id=rule.id,
        senders=body.senders, approval_reset=changed and not rule.approved,
    )  # fmt: skip
    db.commit()
    return _rule_out(db, rule)


KEEP_NAME = "Keep (do nothing)"


@router.post("/rules/keep", response_model=RuleOut)
def keep_senders(body: SendersIn, request: Request, session: Admin, db: Db) -> RuleOut:
    """Put senders in a Keep rule in one go (D-041): the first Keep rule with room, or a new
    one. Their mail is left alone, and they count as having a rule."""
    _refuse_keep_clashes(
        db, None,
        RuleDefinition.model_validate(
            {"conditions": {"senders": body.senders}, "actions": ["keep"]}
        ),
    )  # fmt: skip
    keep_rules = [
        r for r in db.scalars(select(Rule).order_by(Rule.id))
        if (r.definition or {}).get("actions") == ["keep"]
    ]  # fmt: skip
    for rule in keep_rules:
        senders = rule.definition.get("conditions", {}).get("senders", [])
        if len(senders) + len(body.senders) <= MAX_KEEP_SENDERS:
            _apply(rule, _with_senders(rule, body.senders))
            break
    else:
        name = KEEP_NAME if not keep_rules else f"{KEEP_NAME} {len(keep_rules) + 1}"
        rule = Rule(definition_hash="")
        _apply(
            rule,
            RuleIn(
                name=name,
                definition=RuleDefinition.model_validate(
                    {"conditions": {"senders": body.senders}, "actions": ["keep"]}
                ),
            ),
        )
        db.add(rule)
        db.flush()
        audit(db, "rule.created", request, session.user.username, rule_id=rule.id, name=name)
    audit(
        db, "rule.senders_added", request, session.user.username, rule_id=rule.id,
        senders=body.senders, approval_reset=False,
    )  # fmt: skip
    db.commit()
    return _rule_out(db, rule)


@router.post("/rules/{rule_id}/preview", response_model=RunDetailOut)
def preview_rule(rule_id: int, _: Admin, db: Db) -> RunDetailOut:
    """Start a preview of what the rule matches in Gmail right now (changes nothing). It runs
    in the background: follow it with GET /rules/runs/{id} until it is no longer "previewing"
    (D-039; a broad search can take longer than nginx waits for a request)."""
    rule = _get(db, rule_id)
    _account(db)  # Gmail must be connected
    run = engine.start_preview(db, rule)
    run_id = run.id

    def client(session: Session):  # in the preview's own session, not this request's
        return sync.make_client(session.scalar(select(GmailAccount)))

    if tasks.INLINE:
        engine.preview(run_id, client)
    else:
        threading.Thread(
            target=engine.preview, args=(run_id, client), name=f"preview-{run_id}", daemon=True
        ).start()
    db.expire_all()
    return _detail(db, db.get(RuleRun, run_id), rule)


@router.post("/rules/{rule_id}/approve", response_model=RuleOut)
def approve_rule(
    rule_id: int, body: ApproveIn, request: Request, session: Admin, db: Db
) -> RuleOut:
    """Approve the rule as previewed: the preview must be of this exact definition, and recent."""
    rule = _get(db, rule_id)
    run = db.get(RuleRun, body.preview_run_id)
    if run is None or run.rule_id != rule.id or run.trigger != "preview":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Preview the rule first.")
    if run.status != "preview":
        raise HTTPException(status.HTTP_409_CONFLICT, "Wait for the preview to finish.")
    if run.definition_hash != rule.definition_hash:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The rule changed since that preview. Preview it again."
        )
    if datetime.now(UTC) - run.started_at > PREVIEW_VALID:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That preview is over an hour old. Preview it again."
        )
    rule.approved_at = datetime.now(UTC)
    rule.approved_hash = rule.definition_hash
    audit(
        db,
        "rule.approved",
        request,
        session.user.username,
        rule_id=rule.id,
        query=rule.query,
        matched=run.matched,
    )
    db.commit()
    return _rule_out(db, rule)


@router.post(
    "/rules/{rule_id}/run", response_model=RunStartOut, status_code=status.HTTP_202_ACCEPTED
)
def run_rule(rule_id: int, body: RunIn, request: Request, session: Admin, db: Db) -> RunStartOut:
    """Run now, in the background. Above the cap it first answers over_cap with the count; the
    owner then confirms with allow_up_to (D-014)."""
    rule = _get(db, rule_id)
    if (rule.definition or {}).get("actions") == ["keep"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This rule keeps mail as it is: there is nothing to run."
        )
    if not rule.approved:
        raise HTTPException(status.HTTP_409_CONFLICT, "Preview and approve the rule first.")
    account = _account(db)
    for task in tasks.waiting(db):
        if task.kind == "rule" and task.params.get("rule_id") == rule.id:
            return RunStartOut(started=False, queued=True, ahead=tasks.ahead_of(db, task))
    if body.allow_up_to is None:
        matched = sum(1 for _ in sync.make_client(account).list_ids(rule.query))
        if matched > engine.CAP:
            return RunStartOut(started=False, over_cap=True, matched=matched)

    audit(
        db,
        "rule.run_requested",
        request,
        session.user.username,
        rule_id=rule.id,
        allow_up_to=body.allow_up_to,
    )
    task = tasks.enqueue(
        db, "rule", f"Rule “{rule.name}”", "run now",
        {"rule_id": rule.id, "allow_up_to": body.allow_up_to}, session.user.username,
    )  # fmt: skip
    db.commit()
    task_id = task.id
    tasks.kick()
    db.expire_all()
    task = db.get(QueuedTask, task_id)
    if task is not None and task.status == "queued":
        return RunStartOut(started=True, queued=True, ahead=tasks.ahead_of(db, task))
    return RunStartOut(started=True)


def _detail(db: Session, run: RuleRun, rule: Rule) -> RunDetailOut:
    items = db.scalars(
        select(RuleRunItem).where(RuleRunItem.run_id == run.id).order_by(RuleRunItem.id)
    ).all()
    return RunDetailOut(
        **_run_out(run, rule).model_dump(),
        items=[
            ItemOut(
                gmail_id=i.gmail_id,
                from_email=i.from_email,
                subject=i.subject,
                received_at=i.received_at,
                size_bytes=i.size_bytes,
                outcome=i.outcome,
            )
            for i in items
        ],
    )


@router.get("/rules/runs/{run_id}", response_model=RunDetailOut)
def get_run(run_id: int, _: Admin, db: Db) -> RunDetailOut:
    run = db.get(RuleRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such run.")
    return _detail(db, run, _get(db, run.rule_id))


class EnabledIn(BaseModel):
    enabled: bool


@router.post("/rules/{rule_id}/enabled", response_model=RuleOut)
def set_enabled(rule_id: int, body: EnabledIn, request: Request, session: Admin, db: Db) -> RuleOut:
    """Pause or resume the daily run. Doesn't change the approval."""
    rule = _get(db, rule_id)
    rule.enabled = body.enabled
    audit(
        db,
        "rule.enabled" if rule.enabled else "rule.paused",
        request,
        session.user.username,
        rule_id=rule.id,
    )
    db.commit()
    return _rule_out(db, rule)


ActivityKind = Literal["all", "actions", "security"]


@router.get("/activity", response_model=list[ActivityOut])
def activity(
    _: Admin,
    db: Db,
    kind: ActivityKind = "all",
    limit: int = Query(100, ge=1, le=500),
    before: int | None = None,
) -> list[ActivityOut]:
    """Everything the app did, newest first (D-014): rule runs, bins, archiving, Gmail, sign-ins."""
    query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if before:
        query = query.where(AuditEvent.id < before)
    if kind == "security":
        query = query.where(
            AuditEvent.action.startswith("login.")
            | (AuditEvent.action == "logout")
            | AuditEvent.action.startswith("totp.")
            | AuditEvent.action.startswith("password.")
        )
    elif kind == "actions":
        query = query.where(
            AuditEvent.action.startswith("rule.")
            | AuditEvent.action.startswith("gmail.")
            | AuditEvent.action.startswith("archive.")
            | AuditEvent.action.startswith("mail.")
        )
    events = db.scalars(query).all()
    out = []
    for e in events:
        detail = dict(e.detail or {})
        detail.pop("gmail_ids", None)  # can be thousands; the run's items have them
        out.append(
            ActivityOut(
                id=e.id, created_at=e.created_at, actor=e.actor, action=e.action, detail=detail
            )
        )
    return out
