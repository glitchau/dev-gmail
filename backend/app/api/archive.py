"""The archive (D-007, D-016 to D-019): pick, archive, browse, read, download, put back."""

import re
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import Select, cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.archive import jobs, render, store
from app.config import get_settings
from app.db import get_db
from app.gmail import sync
from app.gmail.parse import parse_metadata
from app.models import (
    ArchivedAttachment,
    ArchivedMessage,
    ArchiveJob,
    AuthSession,
    GmailAccount,
    Message,
)
from app.rules.definition import Conditions, RuleDefinition, condition_terms
from app.security.sessions import audit, require_admin

router = APIRouter(tags=["archive"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]
COUNT_LIMIT = 5000  # a search counts this many matches at most
EXPORT_LIMIT = 20_000
PAGE_SIZE = 50
_GMAIL_ID = re.compile(r"^[A-Za-z0-9]{1,32}$")
_BAD_LABEL = re.compile(r"[(){}\"]")


class SummaryOut(BaseModel):
    messages: int
    bytes: int
    attachments: int
    oldest: datetime | None
    newest: datetime | None
    disk_free: int
    min_free: int
    running_job: int | None


class QueryIn(BaseModel):
    conditions: dict
    extra_query: str = ""


class QueryOut(BaseModel):
    query: str | None
    error: str | None


class SearchIn(BaseModel):
    query: str = Field("", max_length=1000)
    ids: list[str] = Field(default_factory=list, max_length=jobs.CAP)

    @field_validator("ids")
    @classmethod
    def _ids(cls, value: list[str]) -> list[str]:
        if any(not _GMAIL_ID.match(i) for i in value):
            raise ValueError("not a Gmail id")
        return list(dict.fromkeys(value))


class FoundOut(BaseModel):
    gmail_id: str
    from_name: str
    from_email: str
    subject: str
    received_at: datetime
    size_bytes: int
    has_attachments: bool
    is_starred: bool
    archived: bool
    gmail_action: str | None


class SearchOut(BaseModel):
    query: str
    total: int
    more: bool  # more than COUNT_LIMIT match
    cap: int
    items: list[FoundOut]


class JobIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=jobs.CAP)
    mode: Literal["bin", "keep", "label"] = "bin"
    label_name: str = Field("", max_length=100)
    query: str = Field("", max_length=1000)

    @field_validator("ids")
    @classmethod
    def _ids(cls, value: list[str]) -> list[str]:
        if any(not _GMAIL_ID.match(i) for i in value):
            raise ValueError("not a Gmail id")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _label(self) -> "JobIn":
        self.label_name = self.label_name.strip() if self.mode == "label" else ""
        if self.mode == "label" and not self.label_name:
            raise ValueError("Label the Gmail copy needs the label's name")
        if _BAD_LABEL.search(self.label_name):
            raise ValueError("label names can't contain brackets or quotes")
        return self


class JobOut(BaseModel):
    id: int
    status: str
    mode: str
    label_name: str
    query: str
    requested: int
    done: int
    skipped: int
    failed: int
    bytes: int
    failures: list[dict]
    error: str | None
    started_at: datetime
    finished_at: datetime | None


class ArchivedOut(BaseModel):
    id: int
    gmail_id: str
    from_name: str
    from_email: str
    subject: str
    received_at: datetime
    size_bytes: int
    has_attachments: bool
    label_names: list[str]
    archived_at: datetime
    source: str
    gmail_action: str
    restored_at: datetime | None


class PageOut(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[ArchivedOut]


class AttachmentOut(BaseModel):
    id: int
    filename: str
    content_type: str
    size_bytes: int
    inline: bool


class DetailOut(ArchivedOut):
    to_addrs: str
    cc_addrs: str
    label_ids: list[str]
    sha256: str
    path: str
    has_html: bool
    text: str | None
    text_cut: bool
    attachments: list[AttachmentOut]
    restored_gmail_id: str | None
    restored_how: str | None
    job_id: int | None
    rule_run_id: int | None


class RestoreOut(BaseModel):
    how: Literal["untrash", "insert"]
    gmail_id: str


def _account(db: Session) -> GmailAccount:
    account = db.scalar(select(GmailAccount))
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Gmail first.")
    return account


def _job_out(job: ArchiveJob) -> JobOut:
    return JobOut(
        id=job.id,
        status=job.status,
        mode=job.mode,
        label_name=job.label_name,
        query=job.query,
        requested=job.requested,
        done=job.done,
        skipped=job.skipped,
        failed=job.failed,
        bytes=job.bytes,
        failures=job.failures or [],
        error=job.error,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _archived_out(a: ArchivedMessage) -> dict:
    return {
        "id": a.id,
        "gmail_id": a.gmail_id,
        "from_name": a.from_name,
        "from_email": a.from_email,
        "subject": a.subject,
        "received_at": a.received_at,
        "size_bytes": a.size_bytes,
        "has_attachments": a.has_attachments,
        "label_names": a.label_names or [],
        "archived_at": a.archived_at,
        "source": a.source,
        "gmail_action": a.gmail_action,
        "restored_at": a.restored_at,
    }


def _background() -> bool:
    """Archive jobs go to a background thread (tests run them inline)."""
    return True


# --- summary and picking ----------------------------------------------------------------------


@router.get("/archive/summary", response_model=SummaryOut)
def summary(_: Admin, db: Db) -> SummaryOut:
    count, size, oldest, newest = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(ArchivedMessage.size_bytes), 0),
            func.min(ArchivedMessage.received_at),
            func.max(ArchivedMessage.received_at),
        )
    ).one()
    attachments = db.scalar(
        select(func.count()).select_from(ArchivedAttachment).where(~ArchivedAttachment.inline)
    )
    running = db.scalar(
        select(ArchiveJob.id).where(ArchiveJob.status == "running").order_by(ArchiveJob.id.desc())
    )
    return SummaryOut(
        messages=count,
        bytes=int(size),
        attachments=attachments or 0,
        oldest=oldest,
        newest=newest,
        disk_free=store.disk_free(),
        min_free=get_settings().archive_min_free_mb * 1024 * 1024,
        running_job=running,
    )


@router.post("/archive/query", response_model=QueryOut)
def query_for(body: QueryIn, _: Admin) -> QueryOut:
    """The Gmail search a set of rule conditions makes (without the rules' safety terms)."""
    try:
        conditions = Conditions.model_validate(body.conditions)
        defn = RuleDefinition(
            conditions=conditions, extra_query=body.extra_query, actions=["archive"]
        )
        return QueryOut(query=" ".join(condition_terms(defn)), error=None)
    except ValidationError as exc:
        first = exc.errors()[0]
        return QueryOut(
            query=None, error=str(first.get("msg", "Not valid yet.")).removeprefix("Value error, ")
        )


@router.post("/archive/search", response_model=SearchOut)
def search(body: SearchIn, _: Admin, db: Db) -> SearchOut:
    """Emails matching a Gmail search (or the given ids), newest first, up to the cap of one job;
    with what the archive already has of them."""
    account = _account(db)
    client = sync.make_client(account)
    query = body.query.strip()
    more = False
    if body.ids:
        ids = body.ids[: jobs.CAP]
        total = len(ids)
    elif query:
        ids, total = [], 0
        for total, gmail_id in enumerate(client.list_ids(query), start=1):
            if len(ids) < jobs.CAP:
                ids.append(gmail_id)
            if total >= COUNT_LIMIT:
                more = True
                break
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Type a Gmail search.")

    local: dict[str, dict] = {}
    for m in db.scalars(select(Message).where(Message.gmail_id.in_(ids))):
        local[m.gmail_id] = {
            "gmail_id": m.gmail_id,
            "from_name": m.from_name,
            "from_email": m.from_email,
            "subject": m.subject,
            "received_at": m.received_at,
            "size_bytes": m.size_bytes,
            "has_attachments": m.has_attachments,
            "is_starred": m.is_starred,
        }
    missing = [i for i in ids if i not in local]
    if missing:  # new since the last sync
        with ThreadPoolExecutor(max_workers=max(1, get_settings().gmail_concurrency)) as pool:
            for message in pool.map(client.get_metadata, missing):
                row = parse_metadata(message) if message else None
                if row:
                    local[row["gmail_id"]] = row
    archived = dict(
        db.execute(
            select(ArchivedMessage.gmail_id, ArchivedMessage.gmail_action).where(
                ArchivedMessage.gmail_id.in_(ids)
            )
        ).all()
    )
    items = [
        FoundOut(
            gmail_id=row["gmail_id"],
            from_name=row["from_name"],
            from_email=row["from_email"],
            subject=row["subject"],
            received_at=row["received_at"],
            size_bytes=row["size_bytes"],
            has_attachments=row["has_attachments"],
            is_starred=row["is_starred"],
            archived=row["gmail_id"] in archived,
            gmail_action=archived.get(row["gmail_id"]),
        )
        for gmail_id in ids
        if (row := local.get(gmail_id))
    ]
    if body.ids:
        total = len(items)
    return SearchOut(query=query, total=total, more=more, cap=jobs.CAP, items=items)


@router.post("/archive/jobs", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def start_job(body: JobIn, request: Request, session: Admin, db: Db) -> JobOut:
    """Archive the picked emails in the background, then apply the mode to each Gmail copy."""
    _account(db)
    if sync.is_running():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A sync, rule or archive job is running. Try again shortly."
        )
    job = ArchiveJob(
        created_by=session.user.username,
        query=body.query.strip(),
        mode=body.mode,
        label_name=body.label_name,
        gmail_ids=body.ids,
        requested=len(body.ids),
        status="running",
    )
    db.add(job)
    db.flush()
    audit(
        db,
        "archive.requested",
        request,
        session.user.username,
        job_id=job.id,
        count=len(body.ids),
        mode=body.mode,
    )
    db.commit()
    job_id = job.id
    if not sync.run_exclusive(lambda: jobs.run_job(job_id), _background(), "archive-job"):
        job.status = "error"
        job.error = "Another mailbox job was running."
        db.commit()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A sync, rule or archive job is running. Try again shortly."
        )
    db.refresh(job)
    return _job_out(job)


@router.get("/archive/jobs", response_model=list[JobOut])
def list_jobs(_: Admin, db: Db, limit: int = Query(10, ge=1, le=50)) -> list[JobOut]:
    return [
        _job_out(j)
        for j in db.scalars(select(ArchiveJob).order_by(ArchiveJob.id.desc()).limit(limit))
    ]


@router.get("/archive/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: int, _: Admin, db: Db) -> JobOut:
    job = db.get(ArchiveJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such job.")
    return _job_out(job)


# --- browsing ---------------------------------------------------------------------------------


class Filters(BaseModel):
    q: str = Field("", max_length=200)
    label: str = Field("", max_length=100)
    # Received at or after / before these moments (the browser sends its own midnights, so
    # dates follow the owner's time zone).
    after: datetime | None = None
    before: datetime | None = None
    attachments: bool | None = None


def _filters(
    q: str = Query("", max_length=200),
    label: str = Query("", max_length=100),
    after: datetime | None = None,
    before: datetime | None = None,
    attachments: bool | None = None,
) -> Filters:
    def aware(value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value

    return Filters(
        q=q, label=label, after=aware(after), before=aware(before), attachments=attachments
    )


FiltersDep = Annotated[Filters, Depends(_filters)]


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _where(query: Select, f: Filters) -> Select:
    """Search sender and subject; filter by label, date and attachments (D-007)."""
    if f.q.strip():
        pattern = _like(f.q.strip())
        query = query.where(
            or_(
                ArchivedMessage.from_email.ilike(pattern, escape="\\"),
                ArchivedMessage.from_name.ilike(pattern, escape="\\"),
                ArchivedMessage.subject.ilike(pattern, escape="\\"),
            )
        )
    if f.label:
        query = query.where(cast(ArchivedMessage.label_names, JSONB).contains([f.label]))
    if f.after:
        query = query.where(ArchivedMessage.received_at >= f.after)
    if f.before:
        query = query.where(ArchivedMessage.received_at < f.before)
    if f.attachments is not None:
        query = query.where(ArchivedMessage.has_attachments.is_(f.attachments))
    return query


@router.get("/archive/messages", response_model=PageOut)
def list_archived(
    _: Admin, db: Db, f: FiltersDep, page: int = Query(1, ge=1, le=100_000)
) -> PageOut:
    total = db.scalar(_where(select(func.count()).select_from(ArchivedMessage), f)) or 0
    rows = db.scalars(
        _where(select(ArchivedMessage), f)
        .order_by(ArchivedMessage.received_at.desc(), ArchivedMessage.id.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    ).all()
    return PageOut(
        total=total,
        page=page,
        page_size=PAGE_SIZE,
        items=[ArchivedOut(**_archived_out(a)) for a in rows],
    )


@router.get("/archive/labels", response_model=list[str])
def labels(_: Admin, db: Db) -> list[str]:
    names = db.scalars(
        select(func.jsonb_array_elements_text(cast(ArchivedMessage.label_names, JSONB))).distinct()
    ).all()
    return sorted(names, key=str.lower)


def _get(db: Session, archived_id: int) -> ArchivedMessage:
    archived = db.get(ArchivedMessage, archived_id)
    if archived is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such archived email.")
    return archived


def _file(archived: ArchivedMessage):
    try:
        path = store.full_path(archived.path)
    except store.ArchiveError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The archive file is missing.")
    return path


@router.get("/archive/messages/{archived_id}", response_model=DetailOut)
def detail(archived_id: int, _: Admin, db: Db) -> DetailOut:
    archived = _get(db, archived_id)
    path = _file(archived)
    text = render.body(path, archived, "text", render.TEXT_LIMIT)
    return DetailOut(
        **_archived_out(archived),
        to_addrs=archived.to_addrs,
        cc_addrs=archived.cc_addrs,
        label_ids=archived.label_ids or [],
        sha256=archived.sha256,
        path=archived.path,
        has_html=any(p["type"] == "html" for p in archived.body_parts),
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
            for a in archived.attachments
        ],
        restored_gmail_id=archived.restored_gmail_id,
        restored_how=archived.restored_how,
        job_id=archived.job_id,
        rule_run_id=archived.rule_run_id,
    )


@router.get("/archive/messages/{archived_id}/html", response_class=HTMLResponse)
def show_html(archived_id: int, _: Admin, db: Db) -> HTMLResponse:
    """The email's HTML for the app's sandboxed frame: no scripts, nothing loaded (D-018)."""
    archived = _get(db, archived_id)
    return HTMLResponse(render.html_document(_file(archived), archived), headers=render.HEADERS)


def _disposition(name: str) -> str:
    fallback = re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:150].strip() or "download"
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name[:200])}"


def _safe_name(text: str, limit: int) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", text).strip(" .")
    return cleaned[:limit].strip(" .")


def _eml_name(archived: ArchivedMessage) -> str:
    when = archived.received_at
    subject = _safe_name(archived.subject or "no subject", 80)
    sender = _safe_name(archived.from_email or "unknown", 60)
    return f"{when:%Y-%m-%d} {sender} - {subject} [{archived.gmail_id}].eml"


@router.get("/archive/messages/{archived_id}/eml")
def download_eml(archived_id: int, _: Admin, db: Db) -> FileResponse:
    archived = _get(db, archived_id)
    return FileResponse(
        _file(archived),
        media_type="message/rfc822",
        headers={"Content-Disposition": _disposition(_eml_name(archived))},
    )


@router.get("/archive/messages/{archived_id}/attachments/{attachment_id}")
def download_attachment(
    archived_id: int, attachment_id: int, _: Admin, db: Db
) -> StreamingResponse:
    """One attachment, decoded from the .eml as it downloads (D-017). Always a download, never
    shown in the page."""
    archived = _get(db, archived_id)
    attachment = db.get(ArchivedAttachment, attachment_id)
    if attachment is None or attachment.message_id != archived.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such attachment.")
    path = _file(archived)
    name = attachment.filename or f"attachment-{attachment.position + 1}"
    return StreamingResponse(
        store.mime.decoded(
            path, attachment.offset_start, attachment.offset_end, attachment.encoding
        ),
        media_type="application/octet-stream",
        headers={"Content-Disposition": _disposition(name)},
    )


class _ZipSink:
    """A write-only stream that hands what zipfile wrote to the response, piece by piece."""

    def __init__(self) -> None:
        self._chunks: list[bytes] = []
        self._pos = 0

    def write(self, data: bytes) -> int:
        self._chunks.append(bytes(data))
        self._pos += len(data)
        return len(data)

    def tell(self) -> int:
        return self._pos

    def flush(self) -> None:
        pass

    def drain(self) -> bytes:
        data = b"".join(self._chunks)
        self._chunks.clear()
        return data


def _zip(files: list[tuple[str, str, datetime]]) -> Iterator[bytes]:
    sink = _ZipSink()
    # Not seekable, so zipfile writes each file's sizes after it (data descriptors).
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:  # type: ignore[arg-type]
        seen: set[str] = set()
        for relative, name, when in files:
            try:
                path = store.full_path(relative)
            except store.ArchiveError:
                continue
            if not path.is_file() or name in seen:
                continue
            seen.add(name)
            info = zipfile.ZipInfo(f"{when:%Y}/{when:%m}/{name}", date_time=when.timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            with path.open("rb") as src, archive.open(info, "w", force_zip64=True) as dest:
                while chunk := src.read(1024 * 1024):
                    dest.write(chunk)
                    yield sink.drain()
            yield sink.drain()
    yield sink.drain()


@router.get("/archive/export")
def export(request: Request, session: Admin, db: Db, f: FiltersDep) -> StreamingResponse:
    """Every archived email matching the filters, as .eml files in one zip, streamed."""
    rows = db.scalars(
        _where(select(ArchivedMessage), f).order_by(ArchivedMessage.received_at)
    ).all()
    if len(rows) > EXPORT_LIMIT:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{len(rows):,} emails match; narrow the filter to {EXPORT_LIMIT:,} or fewer.",
        )
    files = [(a.path, _eml_name(a), a.received_at) for a in rows]
    audit(
        db,
        "archive.exported",
        request,
        session.user.username,
        count=len(files),
        bytes=sum(a.size_bytes for a in rows),
        filters=f.model_dump(mode="json"),
    )
    db.commit()
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    return StreamingResponse(
        _zip(files),
        media_type="application/zip",
        headers={"Content-Disposition": _disposition(f"mail-archive-{stamp}.zip")},
    )


@router.post("/archive/messages/{archived_id}/restore", response_model=RestoreOut)
def restore(archived_id: int, request: Request, session: Admin, db: Db) -> RestoreOut:
    """Put an archived email back into Gmail: out of the Bin if it is there, else uploaded
    again; never a second copy (D-019)."""
    archived = _get(db, archived_id)
    account = _account(db)
    answer: dict[str, tuple[str, str]] = {}

    def job() -> None:
        answer["result"] = store.restore(db, sync.make_client(account), archived)

    try:
        started = sync.run_exclusive(job, background=False, name="archive-restore")
    except store.StillInGmail as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except store.ArchiveError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if not started:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A sync, rule or archive job is running. Try again shortly."
        )
    how, gmail_id = answer["result"]
    audit(
        db,
        "archive.restored",
        request,
        session.user.username,
        archived_id=archived.id,
        gmail_id=archived.gmail_id,
        new_gmail_id=gmail_id,
        how=how,
        subject=archived.subject[:200],
    )
    db.commit()
    return RestoreOut(how=how, gmail_id=gmail_id)  # type: ignore[arg-type]
