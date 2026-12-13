"""Previews and runs (D-006, D-014).

A preview lists what the rule's Gmail search matches now and keeps a sample; approving that
preview approves exactly that definition. A run searches again, stops without acting if more
than the cap match (the owner then approves that larger run), re-checks each email's labels
(starred never, Important only if allowed), acts, records every email it touched, and updates
the local metadata so the analysis stays right until the next sync.
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.archive import store
from app.categories import service as categories
from app.config import get_settings
from app.gmail.client import GmailApiError, GmailClient
from app.gmail.oauth import OAuthError
from app.gmail.parse import parse_metadata
from app.models import ArchivedMessage, AuditEvent, Message, Rule, RuleRun, RuleRunItem
from app.rules.definition import RuleDefinition, build_query

log = logging.getLogger(__name__)
CAP = 500
SAMPLE = 25
CHUNK = 200  # emails acted on between progress saves


def _now() -> datetime:
    return datetime.now(UTC)


def _definition(rule: Rule) -> RuleDefinition:
    return RuleDefinition.model_validate(rule.definition)


def _fetch(client: GmailClient, ids: list[str]) -> list[dict | None]:
    with ThreadPoolExecutor(max_workers=max(1, get_settings().gmail_concurrency)) as pool:
        return list(pool.map(client.get_metadata, ids))


def _item(run: RuleRun, row: dict, outcome: str) -> RuleRunItem:
    return RuleRunItem(
        run_id=run.id,
        gmail_id=row["gmail_id"],
        from_email=row["from_email"],
        subject=row["subject"][:500],
        received_at=row["received_at"],
        size_bytes=row["size_bytes"],
        outcome=outcome,
    )


def _audit(db: Session, rule: Rule, run: RuleRun) -> None:
    db.add(
        AuditEvent(
            actor="rule",
            action=f"rule.{run.status}" if run.trigger == "preview" else "rule.run",
            detail={
                "rule_id": rule.id,
                "rule": rule.name,
                "run_id": run.id,
                "trigger": run.trigger,
                "status": run.status,
                "matched": run.matched,
                "acted": run.acted,
                "failed": run.failed,
                "bytes": run.bytes,
                "actions": _definition(rule).actions,
                "archive_mode": _definition(rule).archive_mode,
                "error": run.error,
            },
        )
    )


def _still_to_do(db: Session, defn: RuleDefinition, ids: list[str]) -> list[str]:
    """What Gmail's search can't decide: the AI category (D-023), and for archive-and-keep rules
    what is already in the archive."""
    c = defn.conditions
    if c.ai_category:
        sure = categories.matching(db, ids, c.ai_category, c.ai_min_confidence)
        ids = [i for i in ids if i in sure]
    if "archive" not in defn.actions or defn.archive_mode != "keep":
        return ids
    archived: set[str] = set()
    for start in range(0, len(ids), 1000):
        archived.update(
            db.scalars(
                select(ArchivedMessage.gmail_id).where(
                    ArchivedMessage.gmail_id.in_(ids[start : start + 1000])
                )
            )
        )
    return [i for i in ids if i not in archived]


def start_preview(db: Session, rule: Rule) -> RuleRun:
    """A preview, recorded as "previewing"; `preview` fills it in (in the background, D-039)."""
    run = RuleRun(
        rule_id=rule.id,
        trigger="preview",
        status="previewing",
        definition_hash=rule.definition_hash,
        query=build_query(_definition(rule)),
    )
    db.add(run)
    db.commit()
    return run


PREVIEW_SAVE_EVERY = 500  # ids counted between saves of the running total


def preview(run_id: int, client_factory: Callable[[Session], GmailClient]) -> None:
    """What the rule matches right now, with a sample. Changes nothing in Gmail.

    Gmail's search is read page by page and the count saved as it goes, so the editor can show
    it; a broad rule can take minutes, far longer than a web request may (D-039).
    """
    from app.db import get_sessionmaker  # noqa: PLC0415

    with get_sessionmaker()() as db:
        run = db.get(RuleRun, run_id)
        rule = db.get(Rule, run.rule_id) if run else None
        if run is None or rule is None:
            return
        try:
            defn = _definition(rule)
            client = client_factory(db)
            ids: list[str] = []
            for message_id in client.list_ids(run.query):
                ids.append(message_id)
                if len(ids) % PREVIEW_SAVE_EVERY == 0:
                    run.matched = len(ids)
                    db.commit()
            ids = _still_to_do(db, defn, ids)
            run.matched = len(ids)
            for message in _fetch(client, ids[:SAMPLE]):
                row = parse_metadata(message) if message else None
                if row:
                    db.add(_item(run, row, "sample"))
            run.status = "preview"
        except Exception as exc:  # noqa: BLE001 - shown to the owner in the editor
            log.exception("Preview of rule %s failed", rule.id)
            db.rollback()
            run = db.get(RuleRun, run_id)
            run.status = "error"
            text = str(exc) or exc.__class__.__name__
            if isinstance(exc, OAuthError):
                text += (
                    " Google no longer accepts this app's access: connect Gmail again in Settings."
                )
            run.error = text[:500]
        run.finished_at = _now()
        db.commit()


def execute(
    db: Session, rule: Rule, client: GmailClient, trigger: str, allow_up_to: int | None = None
) -> RuleRun:
    """Run an approved rule. allow_up_to: the owner approved a run this large (else CAP).

    Progress is saved as it goes (D-037): the number matched once the search is done, then
    what was done, skipped and failed after every chunk, so the jobs list can show it.
    """
    if not rule.approved:
        raise ValueError("The rule needs a preview and approval first.")
    if (rule.definition or {}).get("actions") == ["keep"]:
        raise ValueError("A Keep rule never acts on mail.")
    defn = _definition(rule)
    query = build_query(defn)
    run = RuleRun(
        rule_id=rule.id,
        trigger=trigger,
        status="running",
        definition_hash=rule.definition_hash,
        query=query,
    )
    db.add(run)
    db.commit()
    try:
        ids = _still_to_do(db, defn, list(client.list_ids(query)))
        run.matched = len(ids)
        db.commit()
        limit = max(allow_up_to or CAP, CAP)
        if len(ids) > limit:
            run.status = "needs_approval"
            rule.pending_count = len(ids)
        else:
            _act(db, run, defn, client, ids)
            rule.pending_count = None
        rule.last_run_at = _now()
    except Exception as exc:  # noqa: BLE001 - recorded on the run, shown to the owner
        log.exception("Rule %s failed", rule.id)
        db.rollback()
        run = db.get(RuleRun, run.id)
        rule = db.get(Rule, rule.id)
        run.status = "error"
        run.error = str(exc)[:500] or exc.__class__.__name__
        rule.last_run_at = _now()
    run.finished_at = _now()
    _audit(db, rule, run)
    db.commit()
    return run


def _act(
    db: Session, run: RuleRun, defn: RuleDefinition, client: GmailClient, ids: list[str]
) -> None:
    """Act on `ids` a chunk at a time, saving the run's counts after each chunk."""
    label = store.label_id(client, defn.label_name) if ids and "label" in defn.actions else None
    for start in range(0, len(ids), CHUNK):
        stopped = _act_chunk(db, run, defn, client, ids[start : start + CHUNK], label)
        db.commit()
        if stopped:  # the disk is nearly full: the rest wait for the next run
            run.error = stopped
            run.skipped += len(ids) - min(len(ids), start + CHUNK)
            break
    run.status = "partial" if run.failed or run.error else "done"


def _act_chunk(
    db: Session,
    run: RuleRun,
    defn: RuleDefinition,
    client: GmailClient,
    ids: list[str],
    label: str | None,
) -> str | None:
    """One chunk: re-read labels, skip what must be left alone, act, record. Returns why the
    run must stop early, if it must."""
    rows: list[dict] = []
    for message in _fetch(client, ids):
        row = parse_metadata(message) if message else None
        if row is None:
            continue  # gone, or in Spam / the Bin since the search
        if row["is_starred"] or (row["is_important"] and not defn.include_important):
            run.skipped += 1
            db.add(_item(run, row, "skipped"))
            continue
        rows.append(row)

    done: list[dict] = []
    failed: list[dict] = []
    stopped = None
    if not rows:
        pass
    elif "archive" in defn.actions:
        result = store.archive_many(
            db, client, rows, defn.archive_mode, defn.label_name, source="rule",
            rule_run_id=run.id,
        )  # fmt: skip
        done = [o.row for o in result.done]
        failed = [o.row for o in result.failed]
        run.skipped += len(result.gone)
        stopped = result.stopped
        if stopped:
            handled = {o.row["gmail_id"] for o in result.outcomes}
            run.skipped += sum(1 for r in rows if r["gmail_id"] not in handled)
    elif "trash" in defn.actions:

        def trash(row: dict) -> tuple[dict, bool]:
            try:
                client.trash(row["gmail_id"])
                return row, True
            except GmailApiError as exc:
                return row, exc.status == 404

        with ThreadPoolExecutor(max_workers=max(1, get_settings().gmail_concurrency)) as pool:
            for row, ok in pool.map(trash, rows):
                (done if ok else failed).append(row)
        gone = [r["gmail_id"] for r in done]
        if gone:
            db.execute(delete(Message).where(Message.gmail_id.in_(gone)))
    else:
        add = [label] if label else []
        remove = [a for k, a in (("mark_read", "UNREAD"), ("remove_inbox", "INBOX"))
                  if k in defn.actions]  # fmt: skip
        try:
            client.batch_modify([r["gmail_id"] for r in rows], add, remove)
            done = rows
        except GmailApiError:
            failed = rows
        _update_local(db, done, add, remove)

    for row in done:
        db.add(_item(run, row, "done"))
    for row in failed:
        db.add(_item(run, row, "failed"))
    run.acted += len(done)
    run.failed += len(failed)
    run.bytes += sum(r["size_bytes"] for r in done)
    return stopped


def _update_local(db: Session, rows: list[dict], add: list[str], remove: list[str]) -> None:
    """Keep the synced metadata in step with what the run changed (until the next sync)."""
    if not rows:
        return
    by_id = {
        m.gmail_id: m
        for m in db.scalars(
            select(Message).where(Message.gmail_id.in_([r["gmail_id"] for r in rows]))
        )
    }
    for row in rows:
        message = by_id.get(row["gmail_id"])
        if message is None:
            continue
        labels = [label for label in message.label_ids if label not in remove]
        labels += [label for label in add if label not in labels]
        message.label_ids = labels
        message.is_unread = "UNREAD" in labels


def runnable(db: Session) -> list[Rule]:
    """The rules a sync runs after it: enabled, approved, and not Keep (D-041)."""
    return [
        rule
        for rule in db.scalars(select(Rule).where(Rule.enabled).order_by(Rule.id)).all()
        if rule.approved and (rule.definition or {}).get("actions") != ["keep"]
    ]


def run_scheduled(db: Session, client: GmailClient, trigger: str = "schedule") -> list[RuleRun]:
    """Every runnable rule, after a sync (D-014, D-046). Each in its own run.

    trigger: "schedule" after an automatic sync, "manual" after Sync and run rules.
    """
    return [execute(db, rule, client, trigger) for rule in runnable(db)]


def reset_interrupted() -> None:
    """At start: a run that was going when the process stopped is recorded as interrupted."""
    from app.db import get_sessionmaker  # noqa: PLC0415

    with get_sessionmaker()() as db:
        for run in db.scalars(select(RuleRun).where(RuleRun.status.in_(("running", "previewing")))):
            run.status = "error"
            run.error = "Interrupted by a restart. What was done stays done; run it again."
            run.finished_at = _now()
        db.commit()
