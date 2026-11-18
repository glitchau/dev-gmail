"""Mail still in Gmail (D-026 to D-028): list, conversations, reading, one-off actions."""

import re
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import Select, and_, cast, func, not_, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app import tasks
from app.api.archive import _disposition, _like
from app.archive import mime, render, store
from app.categories import service as categories
from app.db import get_db
from app.gmail import sync
from app.mail import reader
from app.models import (
    ActionJob,
    ArchivedMessage,
    AuthSession,
    Classification,
    GmailAccount,
    Message,
)
from app.rules.engine import _update_local
from app.security.sessions import audit, require_admin

router = APIRouter(tags=["mail"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]
PAGE_SIZE = 50
CAP = 500  # picked by hand at once, as for rules (D-014)
_GMAIL_ID = re.compile(r"^[A-Za-z0-9]{1,32}$")
_BAD_LABEL = re.compile(r"[(){}\"]")
GmailCategory = Literal["primary", "social", "promotions", "updates", "forums"]


def _account(db: Session) -> GmailAccount:
    account = db.scalar(select(GmailAccount))
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Gmail first.")
    return account


# --- the list ---------------------------------------------------------------------------------


class MailFilter(BaseModel):
    q: str = Field("", max_length=200)
    # Every one of these words in the subject (as Gmail's subject:(...) matches).
    subject: str = Field("", max_length=200)
    sender: str = Field("", max_length=320)
    domain: str = Field("", max_length=255)
    # Sent mail (D-038): sent by the owner, to an address (To, Cc or Bcc), to a domain.
    sent: bool | None = None
    to: str = Field("", max_length=320)
    to_domain: str = Field("", max_length=255)
    category: GmailCategory | None = None
    ai: str = Field("", max_length=40)
    label: str = Field("", max_length=100)  # a label id (INBOX, Label_12...)
    unread: bool | None = None
    starred: bool | None = None
    attachments: bool | None = None
    after: datetime | None = None
    before: datetime | None = None

    @model_validator(mode="after")
    def _clean(self) -> "MailFilter":
        self.sender = self.sender.strip().lower()
        self.domain = self.domain.strip().lower().lstrip("@")
        self.to = self.to.strip().lower()
        self.to_domain = self.to_domain.strip().lower().lstrip("@")
        for name in ("after", "before"):
            value = getattr(self, name)
            if value is not None and value.tzinfo is None:
                setattr(self, name, value.replace(tzinfo=UTC))
        return self


def _filter_dep(
    q: str = Query("", max_length=200),
    subject: str = Query("", max_length=200),
    sender: str = Query("", max_length=320),
    domain: str = Query("", max_length=255),
    sent: bool | None = None,
    to: str = Query("", max_length=320),
    to_domain: str = Query("", max_length=255),
    category: GmailCategory | None = None,
    ai: str = Query("", max_length=40),
    label: str = Query("", max_length=100),
    unread: bool | None = None,
    starred: bool | None = None,
    attachments: bool | None = None,
    after: datetime | None = None,
    before: datetime | None = None,
) -> MailFilter:
    return MailFilter(
        q=q, subject=subject, sender=sender, domain=domain, sent=sent, to=to,
        to_domain=to_domain, category=category, ai=ai,
        label=label, unread=unread, starred=starred, attachments=attachments, after=after,
        before=before,
    )  # fmt: skip


FilterDep = Annotated[MailFilter, Depends(_filter_dep)]


def _where(query: Select, f: MailFilter, version: str) -> Select:
    if f.q.strip():
        pattern = _like(f.q.strip())
        query = query.where(
            or_(
                Message.from_email.ilike(pattern, escape="\\"),
                Message.from_name.ilike(pattern, escape="\\"),
                Message.subject.ilike(pattern, escape="\\"),
            )
        )
    for word in f.subject.split():
        query = query.where(Message.subject.ilike(_like(word), escape="\\"))
    if f.sender:
        query = query.where(Message.from_email == f.sender)
    if f.domain:
        query = query.where(Message.from_domain == f.domain)
    if f.sent is not None:
        query = query.where(Message.is_sent.is_(f.sent))
    if f.to:
        query = query.where(cast(Message.recipients, JSONB).contains([f.to]))
    if f.to_domain:
        query = query.where(cast(Message.recipient_domains, JSONB).contains([f.to_domain]))
    if f.category:
        query = query.where(Message.category == f.category)
    if f.ai:
        query = query.where(
            Message.gmail_id.in_(
                select(Classification.gmail_id).where(
                    Classification.category == f.ai, Classification.list_version == version
                )
            )
        )
    if f.label:
        query = query.where(cast(Message.label_ids, JSONB).contains([f.label]))
    if f.unread is not None:
        query = query.where(Message.is_unread.is_(f.unread))
    if f.starred is not None:
        query = query.where(Message.is_starred.is_(f.starred))
    if f.attachments is not None:
        query = query.where(Message.has_attachments.is_(f.attachments))
    if f.after:
        query = query.where(Message.received_at >= f.after)
    if f.before:
        query = query.where(Message.received_at < f.before)
    return query


class MailRow(BaseModel):
    gmail_id: str
    thread_id: str
    from_name: str
    from_email: str
    subject: str
    received_at: datetime
    size_bytes: int
    is_unread: bool
    is_starred: bool
    has_attachments: bool
    category: str
    ai_category: str | None
    archived: bool
    is_sent: bool = False
    recipients: list[str] = []
    # Conversations: how many of the thread's emails match, and their size together.
    thread_count: int = 1


class MailPage(BaseModel):
    total: int
    page: int
    page_size: int
    threads: bool
    items: list[MailRow]


def _rows(db: Session, messages: list[Message], version: str) -> list[MailRow]:
    ids = [m.gmail_id for m in messages]
    ai = dict(
        db.execute(
            select(Classification.gmail_id, Classification.category).where(
                Classification.gmail_id.in_(ids), Classification.list_version == version
            )
        ).all()
    )
    archived = set(
        db.scalars(select(ArchivedMessage.gmail_id).where(ArchivedMessage.gmail_id.in_(ids)))
    )
    return [
        MailRow(
            gmail_id=m.gmail_id,
            thread_id=m.thread_id,
            from_name=m.from_name,
            from_email=m.from_email,
            subject=m.subject,
            received_at=m.received_at,
            size_bytes=m.size_bytes,
            is_unread=m.is_unread,
            is_starred=m.is_starred,
            has_attachments=m.has_attachments,
            category=m.category,
            ai_category=ai.get(m.gmail_id),
            archived=m.gmail_id in archived,
            is_sent=m.is_sent,
            recipients=m.recipients or [],
        )
        for m in messages
    ]


@router.get("/mail", response_model=MailPage)
def list_mail(
    _: Admin,
    db: Db,
    f: FilterDep,
    page: int = Query(1, ge=1, le=100_000),
    threads: bool = False,
    sort: Literal["newest", "oldest", "largest"] = "newest",
) -> MailPage:
    """Synced emails (or conversations) matching the filters (D-026)."""
    version = categories.current_version(db)
    order = {
        "newest": Message.received_at.desc(),
        "oldest": Message.received_at.asc(),
        "largest": Message.size_bytes.desc(),
    }[sort]
    if not threads:
        total = db.scalar(_where(select(func.count()).select_from(Message), f, version)) or 0
        messages = list(
            db.scalars(
                _where(select(Message), f, version)
                .order_by(order, Message.gmail_id)
                .offset((page - 1) * PAGE_SIZE)
                .limit(PAGE_SIZE)
            )
        )
        return MailPage(
            total=total, page=page, page_size=PAGE_SIZE, threads=False,
            items=_rows(db, messages, version),
        )  # fmt: skip

    grouped = (
        _where(
            select(
                Message.thread_id,
                func.count().label("n"),
                func.sum(Message.size_bytes).label("size"),
                func.max(Message.received_at).label("latest"),
                func.min(Message.received_at).label("first"),
            ),
            f,
            version,
        )
        .group_by(Message.thread_id)
        .subquery()
    )
    total = db.scalar(select(func.count()).select_from(grouped)) or 0
    thread_order = {
        "newest": grouped.c.latest.desc(),
        "oldest": grouped.c.first.asc(),
        "largest": grouped.c.size.desc(),
    }[sort]
    picked = db.execute(
        select(grouped.c.thread_id, grouped.c.n, grouped.c.size, grouped.c.latest)
        .order_by(thread_order, grouped.c.thread_id)
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    ).all()
    latest = {
        m.thread_id: m
        for m in db.scalars(
            _where(select(Message), f, version)
            .where(Message.thread_id.in_([t for t, *_ in picked]))
            .order_by(Message.thread_id, Message.received_at.desc())
            .distinct(Message.thread_id)
        )
    }
    rows = {r.thread_id: r for r in _rows(db, list(latest.values()), version)}
    items = []
    for thread_id, n, size, _latest in picked:
        row = rows.get(thread_id)
        if row:
            row.thread_count = n
            row.size_bytes = int(size or 0)
            items.append(row)
    return MailPage(total=total, page=page, page_size=PAGE_SIZE, threads=True, items=items)


class LabelOut(BaseModel):
    id: str
    name: str


@router.get("/mail/labels", response_model=list[LabelOut])
def mail_labels(_: Admin, db: Db) -> list[LabelOut]:
    """Gmail's labels, for the filter."""
    client = sync.make_client(_account(db))
    names = {label["id"]: label["name"] for label in client.labels()}
    out = [
        LabelOut(id=k, name=v)
        for k, v in store.SYSTEM_LABELS.items()
        if k in names or k in ("INBOX", "STARRED", "IMPORTANT", "SENT")
    ]
    out += sorted(
        (LabelOut(id=k, name=v) for k, v in names.items() if k.startswith("Label_")),
        key=lambda label: label.name.lower(),
    )
    return out


# --- reading ----------------------------------------------------------------------------------


class AttachmentOut(BaseModel):
    id: int
    filename: str
    content_type: str
    size_bytes: int
    inline: bool


class ReadOut(BaseModel):
    gmail_id: str
    thread_id: str
    from_name: str
    from_email: str
    to_addrs: str
    cc_addrs: str
    subject: str
    received_at: datetime | None
    size_bytes: int
    label_ids: list[str]
    label_names: list[str]
    is_unread: bool
    is_starred: bool
    ai_category: str | None
    ai_confidence: float | None
    archived_id: int | None
    has_html: bool
    text: str | None
    text_cut: bool
    attachments: list[AttachmentOut]
    thread: list[str]  # the conversation's emails we know of, oldest first


def _opened(db: Session, gmail_id: str) -> reader.Opened:
    if not _GMAIL_ID.match(gmail_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such email.")
    opened = reader.open_email(sync.make_client(_account(db)), gmail_id)
    if opened is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Gmail no longer has this email.")
    return opened


@router.get("/mail/{gmail_id}", response_model=ReadOut)
def read(
    gmail_id: str, request: Request, session: Admin, db: Db, mark_read: bool = True
) -> ReadOut:
    """Open an email: its text and parts from Gmail now (kept only briefly, D-027). Opening an
    unread email marks it read in Gmail, as Gmail does."""
    client = sync.make_client(_account(db))
    opened = _opened(db, gmail_id)
    message = db.get(Message, gmail_id)
    meta = client.get_metadata(gmail_id) or {}
    label_ids = list(meta.get("labelIds", message.label_ids if message else []))
    if mark_read and "UNREAD" in label_ids:
        client.batch_modify([gmail_id], [], ["UNREAD"])
        label_ids.remove("UNREAD")
        if message:
            _update_local(db, [{"gmail_id": gmail_id}], [], ["UNREAD"])
        db.commit()
    user_labels = {label["id"]: label["name"] for label in client.labels()}
    version = categories.current_version(db)
    ai = db.scalar(
        select(Classification).where(
            Classification.gmail_id == gmail_id, Classification.list_version == version
        )
    )
    s = opened.structure
    text = render.body(opened.path, opened, "text", render.TEXT_LIMIT)
    thread_id = (message.thread_id if message else None) or meta.get("threadId") or gmail_id
    return ReadOut(
        gmail_id=gmail_id,
        thread_id=thread_id,
        from_name=s.from_name or (message.from_name if message else ""),
        from_email=s.from_email or (message.from_email if message else ""),
        to_addrs=s.to,
        cc_addrs=s.cc,
        subject=s.subject or (message.subject if message else ""),
        received_at=message.received_at if message else None,
        size_bytes=opened.path.stat().st_size,
        label_ids=label_ids,
        label_names=store.label_names(label_ids, user_labels),
        is_unread="UNREAD" in label_ids,
        is_starred="STARRED" in label_ids,
        ai_category=ai.category if ai else None,
        ai_confidence=ai.confidence if ai else None,
        archived_id=db.scalar(
            select(ArchivedMessage.id).where(ArchivedMessage.gmail_id == gmail_id)
        ),
        has_html=any(p["type"] == "html" for p in opened.body_parts),
        text=text[0] if text else None,
        text_cut=bool(text and text[1]),
        attachments=[
            AttachmentOut(
                id=a.id,
                filename=a.filename,
                content_type=a.content_type,
                size_bytes=a.size_bytes,
                inline=a.inline,
            )
            for a in opened.attachments
        ],  # fmt: skip
        thread=list(
            db.scalars(
                select(Message.gmail_id)
                .where(Message.thread_id == thread_id)
                .order_by(Message.received_at)
            )
        ),
    )


@router.get("/mail/{gmail_id}/html", response_class=HTMLResponse)
def read_html(gmail_id: str, _: Admin, db: Db, images: bool = False) -> HTMLResponse:
    """The HTML for the sandboxed frame (D-018); images=true allows remote https images for this
    one email (D-027)."""
    opened = _opened(db, gmail_id)
    headers = render.HEADERS_IMAGES if images else render.HEADERS
    return HTMLResponse(render.html_document(opened.path, opened), headers=headers)


@router.get("/mail/{gmail_id}/attachments/{part}")
def read_attachment(gmail_id: str, part: int, _: Admin, db: Db) -> StreamingResponse:
    opened = _opened(db, gmail_id)
    attachment = next((a for a in opened.attachments if a.id == part), None)
    if attachment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such attachment.")
    name = attachment.filename or f"attachment-{part + 1}"
    return StreamingResponse(
        mime.decoded(
            opened.path, attachment.offset_start, attachment.offset_end, attachment.encoding
        ),
        media_type="application/octet-stream",
        headers={"Content-Disposition": _disposition(name)},
    )


@router.post("/mail/{gmail_id}/unread", status_code=status.HTTP_204_NO_CONTENT)
def mark_unread(gmail_id: str, _: Admin, db: Db) -> None:
    if not _GMAIL_ID.match(gmail_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such email.")
    sync.make_client(_account(db)).batch_modify([gmail_id], ["UNREAD"], [])
    if db.get(Message, gmail_id):
        _update_local(db, [{"gmail_id": gmail_id}], ["UNREAD"], [])
    db.commit()


# --- more like this (D-029) -------------------------------------------------------------------

_WORD = re.compile(r"[a-z][a-z'&-]{2,}")
STOP = {
    "the",
    "and",
    "for",
    "you",
    "your",
    "our",
    "are",
    "with",
    "from",
    "this",
    "that",
    "have",
    "has",
    "was",
    "will",
    "new",
    "now",
    "just",
    "get",
    "all",
    "not",
    "can",
    "more",
    "out",
    "about",
    "here",
    "what",
    "when",
    "how",
    "its",
    "it's",
    "into",
    "off",
    "one",
    "two",
    "per",
    "via",
    "re",
    "fwd",
    "fw",
}


def subject_words(subject: str, limit: int = 3) -> list[str]:
    """The first few meaningful words, without numbers, dates or names in brackets."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\d+", " ", subject.lower())
    return [w for w in _WORD.findall(text) if w not in STOP][:limit]


class Idea(BaseModel):
    title: str
    count: int
    bytes: int
    # Rule conditions to start a rule from, and the Mail page filter showing these emails.
    conditions: dict
    mail_filter: dict
    # What the rule would do (the editor starts with it), and why it is suggested.
    actions: list[str] = ["trash"]
    reason: str = ""


def _count(db: Session, f: MailFilter, version: str) -> tuple[int, int]:
    n, size = db.execute(
        _where(select(func.count(), func.coalesce(func.sum(Message.size_bytes), 0)), f, version)
    ).one()
    return n, int(size)


@router.get("/mail/{gmail_id}/similar", response_model=list[Idea])
def similar(gmail_id: str, _: Admin, db: Db) -> list[Idea]:
    """Groups of emails like this one, each ready to become a rule."""
    m = db.get(Message, gmail_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not synced yet.")
    version = categories.current_version(db)
    ideas: list[Idea] = []

    def add(title: str, f: MailFilter, conditions: dict) -> None:
        n, size = _count(db, f, version)
        if n > 1 and all(i.count != n or i.conditions != conditions for i in ideas):
            ideas.append(
                Idea(title=title, count=n, bytes=size, conditions=conditions,
                     mail_filter=f.model_dump(mode="json", exclude_defaults=True))
            )  # fmt: skip

    add(f"From {m.from_email}", MailFilter(sender=m.from_email), {"senders": [m.from_email]})
    if m.from_domain:
        add(f"From anyone at {m.from_domain}", MailFilter(domain=m.from_domain),
            {"senders": [m.from_domain]})  # fmt: skip
    words = subject_words(m.subject)
    if words and m.from_domain:
        phrase = " ".join(words)
        add(
            f'From {m.from_domain}, subject with "{phrase}"',
            MailFilter(domain=m.from_domain, subject=phrase),
            {"senders": [m.from_domain], "subject": phrase},
        )
    ai = db.scalar(
        select(Classification).where(
            Classification.gmail_id == gmail_id, Classification.list_version == version
        )
    )
    if ai and ai.category != categories.OTHER:
        name = next(
            (c.name for c in categories.categories(db) if c.key == ai.category), ai.category
        )
        add(f"AI category: {name}", MailFilter(ai=ai.category), {"ai_category": ai.category})
        if m.from_domain:
            add(
                f"{name} from {m.from_domain}",
                MailFilter(ai=ai.category, domain=m.from_domain),
                {"ai_category": ai.category, "senders": [m.from_domain]},
            )
    return ideas


# --- one sender's mail, for "All except" (D-040) ---------------------------------------------


class Count(BaseModel):
    key: str
    name: str
    count: int
    bytes: int


class SenderBreakdown(BaseModel):
    sender: str
    count: int
    bytes: int
    starred: int
    oldest: datetime | None
    newest: datetime | None
    categories: list[Count]  # Gmail's tabs
    ai: list[Count]  # AI categories (current list)
    unclassified: int  # no AI category yet


# Under /analysis: /mail/{gmail_id}, defined above, would catch a /mail/... path.
@router.get("/analysis/sender-breakdown", response_model=SenderBreakdown)
def sender_breakdown(
    _: Admin, db: Db, sender: str = Query(min_length=3, max_length=320)
) -> SenderBreakdown:
    """One sender's mail by Gmail tab and AI category, and its date range."""
    address = sender.strip().lower()
    mine = Message.from_email == address
    size = func.coalesce(func.sum(Message.size_bytes), 0)
    n, total, starred, oldest, newest = db.execute(
        select(
            func.count(), size, func.count().filter(Message.is_starred),
            func.min(Message.received_at), func.max(Message.received_at),
        ).where(mine)
    ).one()  # fmt: skip
    tabs = db.execute(
        select(Message.category, func.count(), size)
        .where(mine)
        .group_by(Message.category)
        .order_by(func.count().desc())
    ).all()
    version = categories.current_version(db)
    names = {c.key: c.name for c in categories.categories(db)}
    names.setdefault(categories.OTHER, "Other")
    ai = db.execute(
        select(Classification.category, func.count(), size)
        .join(Classification, Classification.gmail_id == Message.gmail_id)
        .where(mine, Classification.list_version == version)
        .group_by(Classification.category)
        .order_by(func.count().desc())
    ).all()
    return SenderBreakdown(
        sender=address, count=n, bytes=int(total), starred=starred, oldest=oldest, newest=newest,
        categories=[Count(key=k, name=k.capitalize(), count=c, bytes=int(b)) for k, c, b in tabs],
        ai=[Count(key=k, name=names.get(k, k), count=c, bytes=int(b)) for k, c, b in ai],
        unclassified=n - sum(c for _, c, _ in ai),
    )  # fmt: skip


# --- one-off actions (D-028) ------------------------------------------------------------------


class Keep(BaseModel):
    """ "All except" for a sender (D-040): what to leave alone. An email is kept when it matches
    any of these: one of the Gmail tabs, one of the AI categories (or, with `unclassified`, no
    AI category yet), or a date inside the range."""

    categories: list[GmailCategory] = Field(default_factory=list, max_length=5)
    ai: list[str] = Field(default_factory=list, max_length=40)
    unclassified: bool = False
    after: datetime | None = None  # kept: received on or after this moment...
    before: datetime | None = None  # ...and before this one

    @model_validator(mode="after")
    def _clean(self) -> "Keep":
        for name in ("after", "before"):
            value = getattr(self, name)
            if value is not None and value.tzinfo is None:
                setattr(self, name, value.replace(tzinfo=UTC))
        if any(len(a) > 40 for a in self.ai):
            raise ValueError("not an AI category")
        if not (self.categories or self.ai or self.unclassified or self.after or self.before):
            raise ValueError("choose something to keep")
        if self.after and self.before and self.after >= self.before:
            raise ValueError("the date range ends before it starts")
        return self

    def condition(self, version: str):
        """SQL: the emails to keep."""
        parts = []
        if self.categories:
            parts.append(Message.category.in_(self.categories))
        if self.ai:
            parts.append(
                Message.gmail_id.in_(
                    select(Classification.gmail_id).where(
                        Classification.category.in_(self.ai),
                        Classification.list_version == version,
                    )
                )
            )
        if self.unclassified:
            parts.append(
                Message.gmail_id.not_in(
                    select(Classification.gmail_id).where(Classification.list_version == version)
                )
            )
        dates = []
        if self.after:
            dates.append(Message.received_at >= self.after)
        if self.before:
            dates.append(Message.received_at < self.before)
        if dates:
            parts.append(and_(*dates))
        return or_(*parts)

    def text(self) -> str:
        bits = list(self.categories) + [f"AI {a}" for a in self.ai]
        if self.unclassified:
            bits.append("not categorised yet")
        if self.after or self.before:
            start = self.after.date().isoformat() if self.after else "the start"
            end = self.before.date().isoformat() if self.before else "now"
            bits.append(f"{start} to {end}")
        return ", ".join(bits)


class Selection(BaseModel):
    """Picked emails or conversations (starred included), or everything from a sender, a
    domain, or matching a filter (starred left alone). With a sender, `keep` leaves some of
    their mail alone ("All except", D-040)."""

    ids: list[str] = Field(default_factory=list, max_length=CAP)
    threads: list[str] = Field(default_factory=list, max_length=CAP)
    sender: str | None = Field(None, max_length=320)
    domain: str | None = Field(None, max_length=255)
    filter: MailFilter | None = None
    keep: Keep | None = None

    @field_validator("ids", "threads")
    @classmethod
    def _ids(cls, value: list[str]) -> list[str]:
        if any(not _GMAIL_ID.match(i) for i in value):
            raise ValueError("not a Gmail id")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _one(self) -> "Selection":
        chosen = [bool(self.ids), bool(self.threads), bool(self.sender), bool(self.domain),
                  self.filter is not None]  # fmt: skip
        if sum(chosen) != 1:
            raise ValueError("choose emails, conversations, a sender, a domain or a filter")
        if self.keep is not None and not self.sender:
            raise ValueError("keep goes only with a sender")
        return self

    @property
    def picked(self) -> bool:
        return bool(self.ids or self.threads)


def _resolve(db: Session, sel: Selection) -> tuple[list[str], int, int, str]:
    """(gmail ids, their size, starred left out, a description)."""
    version = categories.current_version(db)
    query = select(Message.gmail_id, Message.size_bytes, Message.is_starred)
    if sel.ids:
        rows = db.execute(query.where(Message.gmail_id.in_(sel.ids))).all()
        scope = f"{len(sel.ids)} picked"
    elif sel.threads:
        rows = db.execute(query.where(Message.thread_id.in_(sel.threads))).all()
        scope = f"{len(sel.threads)} conversations picked"
    elif sel.sender:
        address = sel.sender.strip().lower()
        query = query.where(Message.from_email == address)
        scope = f"sender {address}"
        if sel.keep is not None:
            query = query.where(not_(sel.keep.condition(version)))
            scope += f" except {sel.keep.text()}"
        rows = db.execute(query).all()
    elif sel.domain:
        domain = sel.domain.strip().lower().lstrip("@")
        rows = db.execute(query.where(Message.from_domain == domain)).all()
        scope = f"domain {domain}"
    else:
        assert sel.filter is not None
        rows = db.execute(_where(query, sel.filter, version)).all()
        scope = "filter " + str(sel.filter.model_dump(mode="json", exclude_defaults=True))
    if sel.picked:
        return [i for i, _, _ in rows], sum(s for _, s, _ in rows), 0, scope
    kept = [i for i, _, starred in rows if not starred]
    return kept, sum(s for _, s, starred in rows if not starred), len(rows) - len(kept), scope


class PreviewOut(BaseModel):
    count: int
    bytes: int
    starred_kept: int


class ActionIn(BaseModel):
    selection: Selection
    actions: list[Literal["trash", "archive", "label", "mark_read", "remove_inbox"]] = Field(
        min_length=1
    )
    archive_mode: Literal["bin", "keep", "label"] = "bin"
    label_name: str = Field("", max_length=100)
    # The count the owner saw in the preview: anything else means the mailbox changed.
    expected_count: int = Field(ge=0)

    @model_validator(mode="after")
    def _check(self) -> "ActionIn":
        a = list(dict.fromkeys(self.actions))
        for only in ("trash", "archive"):
            if only in a and len(a) > 1:
                raise ValueError(f"{only} can't be combined with other actions")
        needs_label = "label" in a or ("archive" in a and self.archive_mode == "label")
        self.label_name = self.label_name.strip() if needs_label else ""
        if needs_label and not self.label_name:
            raise ValueError("adding a label needs the label's name")
        if _BAD_LABEL.search(self.label_name):
            raise ValueError("label names can't contain brackets or quotes")
        self.actions = a
        return self


class JobOut(BaseModel):
    id: int
    status: str
    actions: list[str]
    archive_mode: str
    label_name: str
    scope: str
    requested: int
    done: int
    skipped: int
    failed: int
    bytes: int
    error: str | None
    stop_requested: bool
    started_at: datetime
    finished_at: datetime | None
    # While it waits in the queue (D-034): how many tasks run before it.
    ahead: int | None = None


def _job_out(job: ActionJob, db: Session | None = None) -> JobOut:
    ahead = (
        tasks.place(db, "action", job.id)[1] if db is not None and job.status == "queued" else None
    )
    return JobOut(
        ahead=ahead,
        id=job.id, status=job.status, actions=job.actions, archive_mode=job.archive_mode,
        label_name=job.label_name, scope=job.scope, requested=job.requested, done=job.done,
        skipped=job.skipped, failed=job.failed, bytes=job.bytes, error=job.error,
        stop_requested=job.stop_requested, started_at=job.started_at, finished_at=job.finished_at,
    )  # fmt: skip


@router.post("/mail/actions/preview", response_model=PreviewOut)
def preview_action(body: Selection, _: Admin, db: Db) -> PreviewOut:
    ids, size, kept, _scope = _resolve(db, body)
    return PreviewOut(count=len(ids), bytes=size, starred_kept=kept)


@router.post("/mail/actions", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def start_action(body: ActionIn, request: Request, session: Admin, db: Db) -> JobOut:
    """Do it, in the background: after a preview whose count must still be right (D-012)."""
    _account(db)
    ids, _size, _kept, scope = _resolve(db, body.selection)
    if len(ids) != body.expected_count:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The count changed since the preview. Look again, then confirm.",
        )
    if not ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nothing to do.")
    job = ActionJob(
        created_by=session.user.username, actions=body.actions, archive_mode=body.archive_mode,
        label_name=body.label_name, scope=scope, include_starred=body.selection.picked,
        gmail_ids=ids, requested=len(ids), status="queued",
    )  # fmt: skip
    db.add(job)
    db.flush()
    tasks.enqueue(db, "action", _title(body), scope, {"job_id": job.id}, session.user.username)
    audit(db, "mail.action_requested", request, session.user.username, job_id=job.id,
          actions=body.actions, scope=scope, count=len(ids))  # fmt: skip
    db.commit()
    tasks.kick()
    db.refresh(job)
    return _job_out(job, db)


def _title(body: ActionIn) -> str:
    names = {"trash": "Move to Bin", "archive": "Archive", "label": "Add a label",
             "mark_read": "Mark read", "remove_inbox": "Out of the Inbox"}  # fmt: skip
    title = " + ".join(names[a] for a in body.actions)
    if "archive" in body.actions:
        title += {"bin": ", then bin", "keep": ", keep in Gmail", "label": ", then label"}[
            body.archive_mode
        ]
    return title + (f" “{body.label_name}”" if body.label_name else "")


@router.get("/mail/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: int, _: Admin, db: Db) -> JobOut:
    job = db.get(ActionJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such job.")
    return _job_out(job, db)


@router.post("/mail/jobs/{job_id}/stop", response_model=JobOut)
def stop_job(job_id: int, request: Request, session: Admin, db: Db) -> JobOut:
    """Ask a running job to stop after the chunk it is on (D-032). Done emails stay done."""
    job = db.get(ActionJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such job.")
    if job.status == "queued":  # not started yet: it leaves the queue (D-034)
        task, _ahead = tasks.place(db, "action", job.id)
        if task is not None:
            tasks.cancel(db, task)
        else:
            job.status, job.finished_at = "cancelled", datetime.now(UTC)
        audit(db, "queue.cancelled", request, session.user.username, kind="action", job_id=job.id)
        db.commit()
        return _job_out(job, db)
    if job.status != "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "That job has already finished.")
    if not job.stop_requested:
        job.stop_requested = True
        audit(db, "mail.action_stop", request, session.user.username, job_id=job.id,
              done=job.done, requested=job.requested)  # fmt: skip
        db.commit()
    return _job_out(job)
