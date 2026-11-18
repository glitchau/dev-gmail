"""The analysis (from synced metadata only), binning a sender's mail, and unsubscribing."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import Integer, case, delete, extract, func, select
from sqlalchemy.orm import Session

from app import unsubscribe
from app.config import get_settings
from app.db import get_db
from app.gmail import sync
from app.gmail.client import GmailApiError
from app.gmail.parse import unsubscribe_link
from app.models import AuthSession, GmailAccount, Message, Unsubscribe
from app.rules import coverage
from app.security.sessions import audit, require_admin

router = APIRouter(tags=["analysis"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]


class Bucket(BaseModel):
    key: str
    count: int
    bytes: int


class SummaryOut(BaseModel):
    messages: int
    bytes: int
    unread: int
    with_attachments: int
    oldest: datetime | None
    newest: datetime | None
    by_category: list[Bucket]
    by_year: list[Bucket]


class SenderRow(BaseModel):
    key: str
    name: str
    count: int
    bytes: int
    unread: int
    unread_share: float
    last_received: datetime
    last_read: datetime | None
    unsubscribe_url: str | None
    # Unsubscribing (D-024): done | failed | opened, when, and emails since (after 2 days).
    unsubscribe_status: str | None = None
    unsubscribed_at: datetime | None = None
    sent_since: int = 0


class LargeRow(BaseModel):
    gmail_id: str
    from_name: str
    from_email: str
    subject: str
    received_at: datetime
    size_bytes: int
    has_attachments: bool
    recipients: list[str] = []  # for sent emails


class SenderIn(BaseModel):
    from_email: str = Field(min_length=3, max_length=320)


class BinIn(SenderIn):
    expected_count: int = Field(ge=1)


class BinPreviewOut(BaseModel):
    count: int
    bytes: int
    starred_kept: int


class BinOut(BaseModel):
    binned: int
    bytes: int
    failed: int


def _sum(column) -> object:
    return func.coalesce(func.sum(column), 0)


@router.get("/analysis/summary", response_model=SummaryOut)
def summary(_: Admin, db: Db) -> SummaryOut:
    total = db.execute(
        select(
            func.count(),
            _sum(Message.size_bytes),
            _sum(case((Message.is_unread, 1), else_=0)),
            _sum(case((Message.has_attachments, 1), else_=0)),
            func.min(Message.received_at),
            func.max(Message.received_at),
        ).select_from(Message)
    ).one()
    categories = db.execute(
        select(Message.category, func.count(), _sum(Message.size_bytes))
        .group_by(Message.category)
        .order_by(func.sum(Message.size_bytes).desc())
    ).all()
    year = extract("year", Message.received_at).cast(Integer)
    years = db.execute(
        select(year, func.count(), _sum(Message.size_bytes)).group_by(year).order_by(year)
    ).all()
    return SummaryOut(
        messages=total[0],
        bytes=int(total[1]),
        unread=int(total[2]),
        with_attachments=int(total[3]),
        oldest=total[4],
        newest=total[5],
        by_category=[Bucket(key=c, count=n, bytes=int(b)) for c, n, b in categories],
        by_year=[Bucket(key=str(y), count=n, bytes=int(b)) for y, n, b in years],
    )


def _sender_rows(
    db: Session,
    group: Literal["sender", "domain"],
    sort: Literal["count", "bytes", "unread"],
    search: str,
    limit: int,
    min_count: int = 1,
    min_unread_share: float = 0.0,
    unsubscribe_only: bool = False,
) -> list[SenderRow]:
    key = Message.from_email if group == "sender" else Message.from_domain
    count = func.count()
    unread = _sum(case((Message.is_unread, 1), else_=0))
    size = _sum(Message.size_bytes)
    share = unread.cast(Integer) * 1.0 / count
    query = (
        select(
            key,
            func.max(Message.from_name),
            count,
            size,
            unread,
            func.max(Message.received_at),
            func.max(case((Message.is_unread.is_(False), Message.received_at))),
            func.max(Message.list_unsubscribe),
        )
        .where(key != "", Message.is_sent.is_(False))  # mail received (D-038)
        .group_by(key)
        .having(count >= min_count)
    )
    if search:
        like = f"%{search.lower()}%"
        query = query.where((Message.from_email.ilike(like)) | (Message.from_name.ilike(like)))
    if min_unread_share > 0:
        query = query.having(share >= min_unread_share)
    if unsubscribe_only:
        query = query.having(func.max(Message.list_unsubscribe).is_not(None))
    order = {"count": count, "bytes": size, "unread": unread}[sort]
    query = query.order_by(order.desc(), key).limit(limit)
    rows = [
        SenderRow(
            key=k,
            name=name or "",
            count=n,
            bytes=int(b),
            unread=int(u),
            unread_share=round(int(u) / n, 3) if n else 0.0,
            last_received=last,
            last_read=last_read,
            unsubscribe_url=unsubscribe_link(unsub) if group == "sender" else None,
        )
        for k, name, n, b, u, last, last_read, unsub in db.execute(query).all()
    ]
    if group == "sender":
        _add_unsubscribes(db, rows)
    return rows


GRACE = timedelta(days=2)  # senders may take a couple of days to stop (RFC 8058 asks for 2)


def _add_unsubscribes(db: Session, rows: list[SenderRow]) -> None:
    done = {
        u.from_email: u
        for u in db.scalars(
            select(Unsubscribe).where(Unsubscribe.from_email.in_([r.key for r in rows]))
        )
    }
    for row in rows:
        u = done.get(row.key)
        if u is None:
            continue
        row.unsubscribe_status = u.status
        row.unsubscribed_at = u.created_at
        row.sent_since = (
            db.scalar(
                select(func.count()).where(
                    Message.from_email == row.key, Message.received_at > u.created_at + GRACE
                )
            )
            or 0
        )


@router.get("/analysis/senders", response_model=list[SenderRow])
def senders(
    _: Admin,
    db: Db,
    group: Literal["sender", "domain"] = "sender",
    sort: Literal["count", "bytes", "unread"] = "count",
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
) -> list[SenderRow]:
    """Who sends the most (or the biggest), with how much of it is still unread."""
    return _sender_rows(db, group, sort, q.strip(), limit)


class UncoveredRow(BaseModel):
    key: str
    name: str
    domain: str
    count: int
    bytes: int
    unread_share: float
    last_received: datetime


class UncoveredOut(BaseModel):
    senders: int  # everyone who sent mail (received, not sent by the owner)
    covered: int  # of them, how many a rule names (address or domain)
    total: int  # without a rule, matching the search
    rows: list[UncoveredRow]


@router.get("/analysis/senders/without-rule", response_model=UncoveredOut)
def senders_without_rule(
    _: Admin,
    db: Db,
    q: str = Query("", max_length=100),
    sort: Literal["count", "bytes", "unread", "latest"] = "count",
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> UncoveredOut:
    """Every sender should have a rule, even one that keeps their mail (D-041): those without."""
    count = func.count()
    unread = _sum(case((Message.is_unread, 1), else_=0))
    rows = db.execute(
        select(
            Message.from_email, func.max(Message.from_name), func.max(Message.from_domain),
            count, _sum(Message.size_bytes), unread, func.max(Message.received_at),
        )
        .where(Message.from_email != "", Message.is_sent.is_(False))
        .group_by(Message.from_email)
    ).all()  # fmt: skip
    cover = coverage.of_rules(db)
    left = [r for r in rows if not cover.covers(r[0], r[2] or "")]
    needle = q.strip().lower()
    if needle:
        left = [r for r in left if needle in r[0] or needle in (r[1] or "").lower()]
    key = {
        "count": lambda r: r[3],
        "bytes": lambda r: int(r[4]),
        "unread": lambda r: int(r[5]),
        "latest": lambda r: r[6].timestamp(),
    }[sort]
    left.sort(key=lambda r: (-key(r), r[0]))
    return UncoveredOut(
        senders=len(rows),
        covered=len(rows) - sum(1 for r in rows if not cover.covers(r[0], r[2] or "")),
        total=len(left),
        rows=[
            UncoveredRow(
                key=k, name=name or "", domain=domain or "", count=n, bytes=int(b),
                unread_share=round(int(u) / n, 3) if n else 0.0, last_received=last,
            )
            for k, name, domain, n, b, u, last in left[offset : offset + limit]
        ],
    )  # fmt: skip


@router.get("/analysis/unsubscribe", response_model=list[SenderRow])
def unsubscribe_candidates(
    _: Admin,
    db: Db,
    min_count: int = Query(5, ge=1),
    min_unread_share: float = Query(0.8, ge=0, le=1),
    limit: int = Query(50, ge=1, le=200),
) -> list[SenderRow]:
    """Senders offering an unsubscribe link whose mail mostly stays unread (D-011)."""
    return _sender_rows(
        db, "sender", "count", "", limit, min_count, min_unread_share, unsubscribe_only=True
    )


@router.get("/analysis/largest", response_model=list[LargeRow])
def largest(
    _: Admin, db: Db, limit: int = Query(50, ge=1, le=200), sent: bool | None = None
) -> list[LargeRow]:
    """The biggest emails; sent=true only what the owner sent, false only what they received."""
    query = select(Message)
    if sent is not None:
        query = query.where(Message.is_sent.is_(sent))
    rows = db.scalars(query.order_by(Message.size_bytes.desc()).limit(limit)).all()
    return [
        LargeRow(
            gmail_id=m.gmail_id,
            from_name=m.from_name,
            from_email=m.from_email,
            subject=m.subject,
            received_at=m.received_at,
            size_bytes=m.size_bytes,
            has_attachments=m.has_attachments,
            recipients=m.recipients or [],
        )
        for m in rows
    ]


# --- sent mail (D-038) ------------------------------------------------------------------------


class SentSummaryOut(BaseModel):
    messages: int
    bytes: int
    with_attachments: int
    recipients: int  # different addresses written to
    oldest: datetime | None
    newest: datetime | None
    by_year: list[Bucket]
    # Sent emails synced before recipients were kept; the next sync reads them again.
    recipients_missing: int


class RecipientRow(BaseModel):
    key: str  # an address, or a domain
    count: int
    bytes: int
    first_sent: datetime
    last_sent: datetime


def _own_address(db: Session) -> str:
    return (db.scalar(select(GmailAccount.email)) or "").lower()


@router.get("/analysis/sent", response_model=SentSummaryOut)
def sent_summary(_: Admin, db: Db) -> SentSummaryOut:
    """What the owner sent: how much, when, and to how many people."""
    total = db.execute(
        select(
            func.count(),
            _sum(Message.size_bytes),
            _sum(case((Message.has_attachments, 1), else_=0)),
            func.min(Message.received_at),
            func.max(Message.received_at),
            _sum(case((Message.recipients.is_(None), 1), else_=0)),
        ).where(Message.is_sent)
    ).one()
    year = extract("year", Message.received_at).cast(Integer)
    years = db.execute(
        select(year, func.count(), _sum(Message.size_bytes))
        .where(Message.is_sent)
        .group_by(year)
        .order_by(year)
    ).all()
    addr = (
        select(func.jsonb_array_elements_text(Message.recipients).label("addr"))
        .where(Message.is_sent, Message.recipients.is_not(None))
        .subquery()
    )
    people = db.scalar(
        select(func.count(func.distinct(addr.c.addr))).where(addr.c.addr != _own_address(db))
    )
    return SentSummaryOut(
        messages=total[0],
        bytes=int(total[1]),
        with_attachments=int(total[2]),
        recipients=people or 0,
        oldest=total[3],
        newest=total[4],
        by_year=[Bucket(key=str(y), count=n, bytes=int(b)) for y, n, b in years],
        recipients_missing=int(total[5]),
    )


@router.get("/analysis/sent/recipients", response_model=list[RecipientRow])
def sent_recipients(
    _: Admin,
    db: Db,
    group: Literal["recipient", "domain"] = "recipient",
    sort: Literal["count", "bytes"] = "count",
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
) -> list[RecipientRow]:
    """Who the owner writes to most (or sends the most space to). An email to three people
    counts once for each of them; the owner's own address is left out."""
    column = Message.recipients if group == "recipient" else Message.recipient_domains
    each = (
        select(
            func.jsonb_array_elements_text(column).label("key"),
            Message.size_bytes.label("size"),
            Message.received_at.label("at"),
        )
        .where(Message.is_sent, column.is_not(None))
        .subquery()
    )
    count = func.count()
    size = _sum(each.c.size)
    query = select(each.c.key, count, size, func.min(each.c.at), func.max(each.c.at)).group_by(
        each.c.key
    )
    own = _own_address(db)
    if group == "recipient" and own:
        query = query.where(each.c.key != own)
    if q.strip():
        query = query.where(each.c.key.ilike(f"%{q.strip().lower()}%"))
    order = count if sort == "count" else size
    query = query.order_by(order.desc(), each.c.key).limit(limit)
    return [
        RecipientRow(key=k, count=n, bytes=int(b), first_sent=first, last_sent=last)
        for k, n, b, first, last in db.execute(query).all()
    ]


def _sender_messages(db: Session, from_email: str) -> tuple[list[tuple[str, int]], int]:
    """(gmail_id, size) of the sender's mail that may be binned, and how many starred are kept."""
    address = from_email.strip().lower()
    rows = db.execute(
        select(Message.gmail_id, Message.size_bytes, Message.is_starred).where(
            Message.from_email == address
        )
    ).all()
    keep = sum(1 for _, _, starred in rows if starred)
    return [(i, s) for i, s, starred in rows if not starred], keep


@router.post("/actions/bin-sender/preview", response_model=BinPreviewOut)
def bin_sender_preview(body: SenderIn, _: Admin, db: Db) -> BinPreviewOut:
    targets, kept = _sender_messages(db, body.from_email)
    return BinPreviewOut(count=len(targets), bytes=sum(s for _, s in targets), starred_kept=kept)


@router.post("/actions/bin-sender", response_model=BinOut)
def bin_sender(body: BinIn, request: Request, session: Admin, db: Db) -> BinOut:
    """Move every (unstarred) email from one sender to Gmail's Bin (D-004, D-012)."""
    account = db.scalar(select(GmailAccount))
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Gmail first.")
    if sync.is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "Wait for the sync to finish.")
    targets, _ = _sender_messages(db, body.from_email)
    if len(targets) != body.expected_count:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The count changed since the preview. Look again, then confirm.",
        )
    client = sync.make_client(account)

    def trash(item: tuple[str, int]) -> tuple[str, int, bool]:
        try:
            client.trash(item[0])
            return item[0], item[1], True
        except GmailApiError as exc:
            return item[0], item[1], exc.status == 404  # already gone counts as done

    with ThreadPoolExecutor(max_workers=max(1, get_settings().gmail_concurrency)) as pool:
        results = list(pool.map(trash, targets))
    done = [(i, s) for i, s, ok in results if ok]
    for start in range(0, len(done), 1000):
        db.execute(
            delete(Message).where(Message.gmail_id.in_([i for i, _ in done[start : start + 1000]]))
        )
    freed = sum(s for _, s in done)
    audit(
        db,
        "gmail.bin_sender",
        request,
        session.user.username,
        sender=body.from_email.strip().lower(),
        binned=len(done),
        failed=len(results) - len(done),
        bytes=freed,
        gmail_ids=[i for i, _ in done],
    )
    db.commit()
    return BinOut(binned=len(done), bytes=freed, failed=len(results) - len(done))


class UnsubscribeIn(BaseModel):
    from_email: str = Field(min_length=3, max_length=320)


class UnsubscribeOut(BaseModel):
    method: Literal["one_click", "link", "mailto"]
    status: Literal["done", "failed", "opened"]
    # For link and mailto: what the browser should open.
    url: str | None = None
    detail: str = ""


@router.post("/actions/unsubscribe", response_model=UnsubscribeOut)
def unsubscribe_sender(
    body: UnsubscribeIn, request: Request, session: Admin, db: Db
) -> UnsubscribeOut:
    """Unsubscribe from a sender (D-024): one-click from the server if they offer it (RFC
    8058), else their link for the owner's browser. Either way it is remembered."""
    account = db.scalar(select(GmailAccount))
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Gmail first.")
    address = body.from_email.strip().lower()
    newest = db.scalar(
        select(Message.gmail_id)
        .where(Message.from_email == address, Message.list_unsubscribe.is_not(None))
        .order_by(Message.received_at.desc())
        .limit(1)
    )
    if newest is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No email from them offers unsubscribing.")
    message = sync.make_client(account).get_metadata(newest) or {}
    headers = unsubscribe.headers_of(message)
    target = unsubscribe.one_click_url(headers)
    if target:
        try:
            code = unsubscribe.post_one_click(target)
            ok = 200 <= code < 300
            out = UnsubscribeOut(
                method="one_click",
                status="done" if ok else "failed",
                detail="" if ok else f"The sender answered {code}. Try their link instead.",
            )
        except (unsubscribe.NotAllowed, httpx.HTTPError) as exc:
            out = UnsubscribeOut(
                method="one_click", status="failed", detail=f"{exc} Try their link instead."[:300]
            )
        if out.status == "failed":
            link = unsubscribe_link(headers.get("list-unsubscribe"))
            out.url = link
    else:
        link = unsubscribe_link(headers.get("list-unsubscribe"))
        if not link:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Their unsubscribe link has gone.")
        out = UnsubscribeOut(
            method="mailto" if link.lower().startswith("mailto:") else "link",
            status="opened",
            url=link,
        )
    row = db.scalar(select(Unsubscribe).where(Unsubscribe.from_email == address))
    if row is None:
        row = Unsubscribe(from_email=address)
        db.add(row)
    if not (row.status == "done" and out.status != "done"):
        row.method, row.status, row.detail = out.method, out.status, out.detail
        row.created_at = datetime.now(UTC)
    audit(
        db,
        "gmail.unsubscribe",
        request,
        session.user.username,
        sender=address,
        method=out.method,
        status=out.status,
    )
    db.commit()
    return out
