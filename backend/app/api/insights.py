"""Charts of the mailbox and rule ideas (D-029, D-030), from the synced metadata only."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import Integer, case, extract, func, select
from sqlalchemy.orm import Session

from app.api.mail import Idea, MailFilter, _count, _where, subject_words
from app.categories import service as categories
from app.db import get_db
from app.models import AuthSession, Classification, Message, Rule
from app.security.sessions import require_admin

router = APIRouter(tags=["insights"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]
NONE = "__none__"
GMAIL_NAMES = {
    "primary": "Primary",
    "social": "Social",
    "promotions": "Promotions",
    "updates": "Updates",
    "forums": "Forums",
}
# Categories it is usually safe to suggest binning when old (D-030).
DISPOSABLE = {"job-advert", "newsletter", "notification", "promotion"}


def _tz(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown time zone.") from exc
    return name


def _local(tz: str):
    """received_at in the owner's own time zone (the browser sends it)."""
    return func.timezone(tz, Message.received_at)


def _ai_key(version: str):
    return case((Classification.list_version == version, Classification.category), else_=NONE)


def _names(db: Session) -> dict[str, str]:
    return {c.key: c.name for c in categories.categories(db)} | {
        categories.OTHER: "Other",
        NONE: "Not sorted yet",
    }


class Point(BaseModel):
    period: str
    key: str
    count: int
    bytes: int


class Series(BaseModel):
    keys: list[str]
    names: dict[str, str]
    points: list[Point]


@router.get("/analysis/timeline", response_model=Series)
def timeline(
    _: Admin,
    db: Db,
    by: Literal["week", "month"] = "month",
    group: Literal["ai", "category"] = "category",
    months: int = Query(24, ge=1, le=240),
    tz: str = Query("UTC", max_length=64),
) -> Series:
    """Emails and space per week or month, split by AI or Gmail category."""
    zone = _tz(tz)
    period = func.date_trunc(by, _local(zone))
    since = datetime.now(UTC) - timedelta(days=31 * months)
    if group == "ai":
        version = categories.current_version(db)
        key = _ai_key(version)
        base = select(
            period, key, func.count(), func.coalesce(func.sum(Message.size_bytes), 0)
        ).outerjoin(Classification, Classification.gmail_id == Message.gmail_id)
        names = _names(db)
    else:
        key = Message.category
        base = select(period, key, func.count(), func.coalesce(func.sum(Message.size_bytes), 0))
        names = dict(GMAIL_NAMES)
    rows = db.execute(
        base.select_from(Message)
        .where(Message.received_at >= since)
        .group_by(period, key)
        .order_by(period)
    ).all()
    points = [
        Point(period=p.date().isoformat(), key=k or NONE, count=n, bytes=int(b))
        for p, k, n, b in rows
    ]
    totals = Counter()
    for point in points:
        totals[point.key] += point.count
    return Series(keys=[k for k, _ in totals.most_common()], names=names, points=points)


class Box(BaseModel):
    key: str
    name: str
    count: int
    bytes: int


@router.get("/analysis/treemap", response_model=list[Box])
def treemap(
    _: Admin,
    db: Db,
    by: Literal["sender", "domain", "ai", "category"] = "domain",
    limit: int = Query(40, ge=5, le=100),
) -> list[Box]:
    """The biggest senders, domains or categories by space, and everything else as one box."""
    size = func.coalesce(func.sum(Message.size_bytes), 0)
    if by == "ai":
        version = categories.current_version(db)
        key = _ai_key(version)
        query = (
            select(key, func.count(), size)
            .select_from(Message)
            .outerjoin(Classification, Classification.gmail_id == Message.gmail_id)
        )
        names = _names(db)
    else:
        key = {
            "sender": Message.from_email,
            "domain": Message.from_domain,
            "category": Message.category,
        }[by]
        query = select(key, func.count(), size).select_from(Message)
        names = dict(GMAIL_NAMES) if by == "category" else {}
    rows = db.execute(query.group_by(key).order_by(size.desc())).all()
    boxes = [
        Box(key=k or NONE, name=names.get(k or NONE, k or "(none)"), count=n, bytes=int(b))
        for k, n, b in rows
    ]
    if len(boxes) > limit:
        rest = boxes[limit - 1 :]
        boxes = boxes[: limit - 1] + [
            Box(
                key="__rest__",
                name=f"{len(rest)} others",
                count=sum(b.count for b in rest),
                bytes=sum(b.bytes for b in rest),
            )
        ]
    return boxes


class Day(BaseModel):
    day: str
    count: int
    bytes: int


class Calendar(BaseModel):
    year: int
    years: list[int]
    days: list[Day]


@router.get("/analysis/calendar", response_model=Calendar)
def calendar(
    _: Admin,
    db: Db,
    year: int | None = Query(None, ge=1990, le=2100),
    tz: str = Query("UTC", max_length=64),
) -> Calendar:
    """Mail per day for one year (the latest with mail by default)."""
    zone = _tz(tz)
    local = _local(zone)
    years = sorted(
        int(y) for y in db.scalars(select(extract("year", local).cast(Integer)).distinct()) if y
    )
    if not years:
        return Calendar(year=year or datetime.now(UTC).year, years=[], days=[])
    chosen = year if year in years else years[-1]
    day = func.date_trunc("day", local)
    rows = db.execute(
        select(day, func.count(), func.coalesce(func.sum(Message.size_bytes), 0))
        .where(extract("year", local) == chosen)
        .group_by(day)
        .order_by(day)
    ).all()
    return Calendar(
        year=chosen,
        years=years,
        days=[Day(day=d.date().isoformat(), count=n, bytes=int(b)) for d, n, b in rows],
    )


# --- rule ideas (D-030) -----------------------------------------------------------------------


class SenderCount(BaseModel):
    key: str
    name: str
    count: int
    bytes: int
    unread_share: float


class WordCount(BaseModel):
    word: str
    count: int


class CategoryDetail(BaseModel):
    key: str
    name: str
    count: int
    bytes: int
    senders: list[SenderCount]
    words: list[WordCount]
    ideas: list[Idea]


def _older(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


@router.get("/analysis/categories/{key}", response_model=CategoryDetail)
def category_detail(key: str, _: Admin, db: Db) -> CategoryDetail:
    """One AI category: who sends it, its common subject words, and rules it suggests."""
    names = _names(db)
    if key not in names or key == NONE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such category.")
    version = categories.current_version(db)
    f = MailFilter(ai=key)
    count, size = _count(db, f, version)
    unread = func.sum(case((Message.is_unread, 1), else_=0))
    top = db.execute(
        _where(
            select(
                Message.from_email,
                func.max(Message.from_name),
                func.count(),
                func.coalesce(func.sum(Message.size_bytes), 0),
                unread,
            ),
            f,
            version,
        )
        .group_by(Message.from_email)
        .order_by(func.count().desc())
        .limit(12)
    ).all()
    senders = [
        SenderCount(key=k, name=n or "", count=c, bytes=int(b), unread_share=round(int(u) / c, 3))
        for k, n, c, b, u in top
    ]
    words: Counter[str] = Counter()
    for subject in db.scalars(_where(select(Message.subject), f, version).limit(5000)):
        words.update(set(subject_words(subject, limit=8)))
    ideas: list[Idea] = []
    if key != categories.OTHER:
        old = MailFilter(ai=key, before=_older(30))
        n, b = _count(db, old, version)
        if n:
            ideas.append(
                Idea(
                    title=f"{names[key]} older than 30 days",
                    count=n, bytes=b,
                    conditions={"ai_category": key, "older_than_days": 30},
                    mail_filter=old.model_dump(mode="json", exclude_defaults=True),
                    actions=["trash"] if key in DISPOSABLE else ["archive"],
                )
            )  # fmt: skip
    if senders:
        main = [s.key for s in senders[:5]]
        covered = sum(s.count for s in senders[:5])
        ideas.append(
            Idea(
                title=f"{names[key]} from its top {len(main)} senders, older than 30 days",
                count=covered, bytes=sum(s.bytes for s in senders[:5]),
                conditions={"senders": main, "older_than_days": 30},
                mail_filter={"ai": key},
                actions=["trash"] if key in DISPOSABLE else ["archive"],
            )
        )  # fmt: skip
    attached = MailFilter(ai=key, attachments=True)
    n, b = _count(db, attached, version)
    if n and key != categories.OTHER:
        ideas.append(
            Idea(
                title=f"Archive {names[key].lower()} with attachments",
                count=n, bytes=b,
                conditions={"ai_category": key, "has_attachment": True},
                mail_filter=attached.model_dump(mode="json", exclude_defaults=True),
                actions=["archive"],
            )
        )  # fmt: skip
    return CategoryDetail(
        key=key, name=names[key], count=count, bytes=size, senders=senders,
        words=[WordCount(word=w, count=c) for w, c in words.most_common(15)], ideas=ideas,
    )  # fmt: skip


def _covered(rules: list[Rule]) -> tuple[set[str], set[str]]:
    """Senders/domains and AI categories some rule already handles."""
    senders: set[str] = set()
    ai: set[str] = set()
    for rule in rules:
        c = (rule.definition or {}).get("conditions", {})
        senders.update(s.lstrip("@") for s in c.get("senders", []))
        if c.get("ai_category"):
            ai.add(c["ai_category"])
    return senders, ai


@router.get("/rules/suggestions", response_model=list[Idea])
def suggestions(_: Admin, db: Db, limit: int = Query(6, ge=1, le=20)) -> list[Idea]:
    """Rules that would help most (D-030): senders you never read, categories that pile up, big
    attachments; leaving out what a rule already covers. Biggest space first."""
    covered, covered_ai = _covered(list(db.scalars(select(Rule))))
    version = categories.current_version(db)
    names = _names(db)
    ideas: list[Idea] = []
    unread = func.sum(case((Message.is_unread, 1), else_=0))
    size = func.coalesce(func.sum(Message.size_bytes), 0)
    ignored = db.execute(
        select(Message.from_email, Message.from_domain, func.count(), size, unread)
        .where(Message.received_at < _older(30))
        .group_by(Message.from_email, Message.from_domain)
        .having(func.count() >= 20)
        .having(unread * 1.0 / func.count() >= 0.9)
        .order_by(size.desc())
        .limit(30)
    ).all()
    for sender, domain, n, b, u in ignored:
        if sender in covered or domain in covered:
            continue
        ideas.append(
            Idea(
                title=f"Bin mail from {sender} older than 30 days",
                reason=f"{n} emails, {round(100 * int(u) / n)}% never opened",
                count=n, bytes=int(b),
                conditions={"senders": [sender], "older_than_days": 30},
                mail_filter={"sender": sender, "before": _older(30).isoformat()},
                actions=["trash"],
            )
        )  # fmt: skip
    for key in sorted(DISPOSABLE - covered_ai):
        if key not in names:
            continue
        f = MailFilter(ai=key, before=_older(30))
        n, b = _count(db, f, version)
        if n >= 50:
            ideas.append(
                Idea(
                    title=f"Bin {names[key].lower()} older than 30 days",
                    reason=f"{n} emails the model put in {names[key]}",
                    count=n, bytes=b,
                    conditions={"ai_category": key, "older_than_days": 30},
                    mail_filter=f.model_dump(mode="json", exclude_defaults=True),
                    actions=["trash"],
                )
            )  # fmt: skip
    heavy = db.execute(
        select(Message.from_domain, func.count(), size)
        .where(
            Message.has_attachments, Message.size_bytes > 5 * 1024 * 1024, Message.from_domain != ""
        )
        .group_by(Message.from_domain)
        .having(size > 50 * 1024 * 1024)
        .order_by(size.desc())
        .limit(10)
    ).all()
    for domain, n, b in heavy:
        if domain in covered:
            continue
        ideas.append(
            Idea(
                title=f"Archive emails over 5 MB from {domain}",
                reason=f"{n} big emails with attachments",
                count=n, bytes=int(b),
                conditions={"senders": [domain], "larger_than_mb": 5, "has_attachment": True},
                mail_filter={"domain": domain, "attachments": True},
                actions=["archive"],
            )
        )  # fmt: skip
    ideas.sort(key=lambda i: i.bytes, reverse=True)
    return ideas[:limit]
