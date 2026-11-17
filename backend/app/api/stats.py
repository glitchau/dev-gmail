"""What the app has done to the mailbox so far (D-033): binned, archived, tidied, space freed.

Counted from the record the app already keeps: the audit log of every rule run and one-off
action (each with how many emails and bytes it did), and the archive's own table. Archiving is
counted once, from the archive, whatever started it.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    ArchivedAttachment,
    ArchivedMessage,
    AuditEvent,
    AuthSession,
    Message,
    Rule,
    RuleRun,
    Unsubscribe,
)
from app.security.sessions import require_admin

router = APIRouter(tags=["stats"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]
MONTHS = 12
BIN_DAYS = 30  # Gmail empties the Bin after 30 days; until then the space still counts
EVENTS = ("rule.run", "mail.action", "gmail.bin_sender", "archive.job")


class Amount(BaseModel):
    emails: int = 0
    bytes: int = 0


class BinnedBy(BaseModel):
    rules: Amount
    one_off: Amount
    archived: Amount


class ArchiveStats(BaseModel):
    emails: int
    bytes: int
    attachments: int
    attachment_bytes: int
    by_rules: int
    restored: int


class Tidied(BaseModel):
    labelled: int
    marked_read: int
    out_of_inbox: int


class TopRule(BaseModel):
    id: int
    name: str
    runs: int
    emails: int
    bytes: int


class RuleStats(BaseModel):
    runs: int
    automatic_runs: int
    top: list[TopRule]


class Biggest(BaseModel):
    what: str
    emails: int
    bytes: int
    at: datetime


class Month(BaseModel):
    month: str  # yyyy-mm, UTC
    binned: int
    archived: int
    freed_bytes: int


class StatsOut(BaseModel):
    since: datetime | None
    # Moved to the Bin directly (rules and one-off actions).
    binned: Amount
    binned_by: BinnedBy
    # Everything that left Gmail: binned, plus archived then binned (not put back).
    freed: Amount
    # Freed in the last 30 days: still in Gmail's Bin, so Google still counts it until it empties.
    in_bin_bytes: int
    archive: ArchiveStats
    tidied: Tidied
    rules: RuleStats
    unsubscribed: int
    biggest: Biggest | None
    mailbox: Amount
    # Freed space as a share of (what is left + what was freed).
    cleared_share: float
    months: list[Month]


def _n(detail: dict[str, Any], key: str) -> int:
    value = detail.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _month_keys(now: datetime) -> list[str]:
    year, month = now.year, now.month
    keys = []
    for _ in range(MONTHS):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return list(reversed(keys))


def _what(action: str, d: dict[str, Any]) -> str:
    if action == "rule.run":
        return f"Rule “{d.get('rule', '')}”"
    if action == "gmail.bin_sender":
        return f"Everything from {d.get('sender', '')}"
    if action == "archive.job":
        return "Archiving picked emails"
    return f"One-off action on {d.get('scope', '')}"


def _event(action: str, d: dict[str, Any]) -> tuple[list[str], int, bool]:
    """(the actions, how many emails it did, whether those left Gmail)."""
    if action == "gmail.bin_sender":
        return ["trash"], _n(d, "binned"), True
    if action == "archive.job":
        return ["archive"], _n(d, "archived"), d.get("mode") == "bin"
    acts = [a for a in d.get("actions") or [] if isinstance(a, str)]
    count = _n(d, "acted") if action == "rule.run" else _n(d, "done")
    frees = "trash" in acts or ("archive" in acts and d.get("archive_mode") == "bin")
    return acts, count, frees


@router.get("/stats", response_model=StatsOut)
def stats(_: Admin, db: Db) -> StatsOut:
    now = datetime.now(UTC)
    recent = now - timedelta(days=BIN_DAYS)
    months = {k: Month(month=k, binned=0, archived=0, freed_bytes=0) for k in _month_keys(now)}

    def month_of(when: datetime) -> Month | None:
        return months.get(f"{when.year:04d}-{when.month:02d}")

    by_rules, one_off = Amount(), Amount()
    labelled = marked_read = out_of_inbox = in_bin = 0
    since: datetime | None = None
    biggest: Biggest | None = None
    events = db.execute(
        select(AuditEvent.created_at, AuditEvent.action, AuditEvent.detail).where(
            AuditEvent.action.in_(EVENTS)
        )
    ).all()
    for created_at, action, detail in events:
        d = detail or {}
        acts, count, frees = _event(action, d)
        size = _n(d, "bytes")
        if count and (since is None or created_at < since):
            since = created_at
        if frees and size and (biggest is None or size > biggest.bytes):
            biggest = Biggest(what=_what(action, d), emails=count, bytes=size, at=created_at)
        if "trash" in acts:
            target = by_rules if action == "rule.run" else one_off
            target.emails += count
            target.bytes += size
            if (m := month_of(created_at)) is not None:
                m.binned += count
                m.freed_bytes += size
            if created_at >= recent:
                in_bin += size
        labelled += count if "label" in acts else 0
        marked_read += count if "mark_read" in acts else 0
        out_of_inbox += count if "remove_inbox" in acts else 0

    # Archiving, once, from the archive itself (whatever started it).
    a_count, a_size, a_rules, a_restored = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(ArchivedMessage.size_bytes), 0),
            func.count().filter(ArchivedMessage.source == "rule"),
            func.count().filter(ArchivedMessage.restored_at.is_not(None)),
        ).select_from(ArchivedMessage)
    ).one()
    att_count, att_size = db.execute(
        select(func.count(), func.coalesce(func.sum(ArchivedAttachment.size_bytes), 0)).where(
            ArchivedAttachment.inline.is_(False)
        )
    ).one()
    archived_binned = Amount()
    rows = db.execute(
        select(
            ArchivedMessage.archived_at,
            ArchivedMessage.gmail_action_at,
            ArchivedMessage.size_bytes,
            ArchivedMessage.gmail_action,
            ArchivedMessage.restored_at,
        )  # fmt: skip
    ).all()
    for archived_at, binned_at, size, gmail_action, restored_at in rows:
        if since is None or archived_at < since:
            since = archived_at
        if (m := month_of(archived_at)) is not None:
            m.archived += 1
        if gmail_action != "binned" or restored_at is not None:
            continue
        archived_binned.emails += 1
        archived_binned.bytes += size
        when = binned_at or archived_at
        if (m := month_of(when)) is not None:
            m.freed_bytes += size
        if when >= recent:
            in_bin += size

    rule_rows = db.execute(
        select(
            Rule.id,
            Rule.name,
            func.count(RuleRun.id),
            func.coalesce(func.sum(RuleRun.acted), 0),
            func.coalesce(func.sum(RuleRun.bytes), 0),
        )  # fmt: skip
        .join(RuleRun, RuleRun.rule_id == Rule.id)
        .where(RuleRun.trigger != "preview")
        .group_by(Rule.id, Rule.name)
    ).all()
    top = sorted(
        (TopRule(id=i, name=n, runs=r, emails=int(e), bytes=int(b)) for i, n, r, e, b in rule_rows),
        key=lambda t: (t.bytes, t.emails),
        reverse=True,
    )[:5]
    runs, automatic = db.execute(
        select(func.count(), func.count().filter(RuleRun.trigger == "schedule")).where(
            RuleRun.trigger != "preview"
        )
    ).one()

    m_count, m_size = db.execute(
        select(func.count(), func.coalesce(func.sum(Message.size_bytes), 0)).select_from(Message)
    ).one()
    binned = Amount(emails=by_rules.emails + one_off.emails, bytes=by_rules.bytes + one_off.bytes)
    freed = Amount(
        emails=binned.emails + archived_binned.emails, bytes=binned.bytes + archived_binned.bytes
    )
    unsubscribed = db.scalar(
        select(func.count()).select_from(Unsubscribe).where(Unsubscribe.status != "failed")
    )
    return StatsOut(
        since=since,
        binned=binned,
        binned_by=BinnedBy(rules=by_rules, one_off=one_off, archived=archived_binned),
        freed=freed,
        in_bin_bytes=in_bin,
        archive=ArchiveStats(
            emails=a_count,
            bytes=int(a_size),
            attachments=att_count,
            attachment_bytes=int(att_size),
            by_rules=a_rules,
            restored=a_restored,
        ),  # fmt: skip
        tidied=Tidied(labelled=labelled, marked_read=marked_read, out_of_inbox=out_of_inbox),
        rules=RuleStats(runs=runs, automatic_runs=automatic, top=top),
        unsubscribed=unsubscribed or 0,
        biggest=biggest,
        mailbox=Amount(emails=m_count, bytes=int(m_size)),
        cleared_share=freed.bytes / (freed.bytes + int(m_size)) if freed.bytes else 0.0,
        months=list(months.values()),
    )
