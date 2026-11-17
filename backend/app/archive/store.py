"""Saving emails to the server's archive, then doing what the mode says (D-007, D-016, D-017).

For each email: stream the original from Gmail straight to a file in DATA_DIR/tmp (decoding it on
the way and hashing it), move it into DATA_DIR/archive/<yyyy>/<mm>/<gmail id>.eml, read it back and
check the hash, record where its parts are, make it read-only. Only then is the Gmail copy moved
to the Bin, labelled, or left. A file already in the archive is never written again: it is
checked against its recorded hash instead, and nothing happens to Gmail if it doesn't match.

Downloads run a few at a time in worker threads (no database there); the database and Gmail
changes happen in the calling thread, a chunk at a time, so progress is saved as it goes.
"""

import base64
import hashlib
import logging
import os
import re
import secrets
import shutil
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.archive import mime
from app.config import get_settings
from app.gmail.client import GmailApiError, GmailClient
from app.models import ArchivedAttachment, ArchivedMessage, Message

log = logging.getLogger(__name__)
MODES = ("bin", "keep", "label")
_RAW = re.compile(rb'"raw"\s*:\s*"')
_RELATIVE = re.compile(r"^\d{4}/\d{2}/[A-Za-z0-9]{1,32}\.eml$")
SYSTEM_LABELS = {
    "INBOX": "Inbox",
    "STARRED": "Starred",
    "IMPORTANT": "Important",
    "SENT": "Sent",
    "DRAFT": "Draft",
    "CATEGORY_PERSONAL": "Primary",
    "CATEGORY_SOCIAL": "Social",
    "CATEGORY_PROMOTIONS": "Promotions",
    "CATEGORY_UPDATES": "Updates",
    "CATEGORY_FORUMS": "Forums",
}
# Labels an email put back into Gmail may get again (D-019); others are left to Gmail.
RESTORABLE_SYSTEM = {"INBOX", "UNREAD", "STARRED", "IMPORTANT"} | {
    k for k in SYSTEM_LABELS if k.startswith("CATEGORY_")
}


class DiskFull(Exception):
    """Less than ARCHIVE_MIN_FREE_MB would be left: archiving stops (D-017)."""


class ArchiveError(Exception):
    """This one email could not be archived (the reason is shown to the owner)."""


def _now() -> datetime:
    return datetime.now(UTC)


class RawSink:
    """Receives Gmail's {"raw": "<base64url>"} answer in pieces and writes the decoded message
    to `path`, hashing it on the way. Called afresh (truncating) if the download is retried."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.sha256 = ""
        self.size = 0

    def __call__(self, chunks: Iterator[bytes]) -> None:
        digest = hashlib.sha256()
        size = 0
        head = b""
        carry = b""
        inside = finished = False
        with self.path.open("wb") as out:

            def write(data: bytes) -> None:
                nonlocal size
                out.write(data)
                digest.update(data)
                size += len(data)

            for chunk in chunks:
                if finished:
                    continue
                if not inside:
                    head += chunk
                    found = _RAW.search(head)
                    if not found:
                        if len(head) > 65536:
                            raise ArchiveError("Gmail's answer didn't contain the email.")
                        continue
                    chunk, head, inside = head[found.end() :], b"", True
                quote = chunk.find(b'"')
                if quote >= 0:
                    chunk, finished = chunk[:quote], True
                data = carry + chunk
                cut = len(data) - len(data) % 4
                carry = data[cut:]
                if cut:
                    write(base64.urlsafe_b64decode(data[:cut]))
            if not finished:
                raise ArchiveError("The download from Gmail was cut short.")
            if carry:
                write(base64.urlsafe_b64decode(carry + b"=" * (-len(carry) % 4)))
            out.flush()
            os.fsync(out.fileno())
        self.sha256 = digest.hexdigest()
        self.size = size


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:  # Windows can't open a folder; fine in development
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def relative_path(gmail_id: str, received_at: datetime) -> str:
    when = received_at.astimezone(UTC)
    return f"{when:%Y}/{when:%m}/{gmail_id}.eml"


def full_path(relative: str) -> Path:
    """The file for a recorded path. Only the shape relative_path makes is accepted, so nothing
    outside the archive folder can be named (checked by shape, not by resolving, which races
    with folders being created on Windows)."""
    if not _RELATIVE.match(relative):
        raise ArchiveError("Not a path inside the archive.")
    return get_settings().archive_dir / relative


def check_disk(expected_bytes: int) -> None:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(settings.data_dir).free
    if free - expected_bytes < settings.archive_min_free_mb * 1024 * 1024:
        raise DiskFull(
            f"The server's disk is nearly full ({free // (1024 * 1024):,} MB free; archiving "
            f"keeps {settings.archive_min_free_mb:,} MB free). Nothing more was archived."
        )


def disk_free() -> int:
    data = get_settings().data_dir
    data.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(data).free


@dataclass
class Saved:
    path: str
    sha256: str
    size: int
    structure: mime.Structure


def download(client: GmailClient, row: dict) -> Saved | None:
    """Save one email to the archive and check it (thread-safe: no database). None if gone."""
    settings = get_settings()
    check_disk(int(row["size_bytes"] * 1.1))
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = settings.tmp_dir / f"{row['gmail_id']}.{secrets.token_hex(4)}.part"
    try:
        sink = RawSink(tmp)
        if not client.download_raw(row["gmail_id"], sink):
            return None
        relative = relative_path(row["gmail_id"], row["received_at"])
        final = full_path(relative)
        final.parent.mkdir(parents=True, exist_ok=True)
        if final.exists():
            # Saved before but not recorded (a restart in between): it must be the same email.
            if file_sha256(final) != sink.sha256:
                raise ArchiveError(f"A different file is already saved as {relative}; left as is.")
        else:
            os.replace(tmp, final)
            _fsync_dir(final.parent)
        if file_sha256(final) != sink.sha256 or final.stat().st_size != sink.size:
            raise ArchiveError("The saved copy didn't match what Gmail sent.")
        final.chmod(0o444)
        return Saved(relative, sink.sha256, sink.size, mime.scan(final))
    finally:
        tmp.unlink(missing_ok=True)


def verify(archived: ArchivedMessage) -> bool:
    """Is the saved file still exactly what was archived?"""
    try:
        path = full_path(archived.path)
        return path.is_file() and file_sha256(path) == archived.sha256
    except (OSError, ArchiveError):
        return False


def clean_tmp() -> None:
    """Downloads left over from a restart."""
    tmp = get_settings().tmp_dir
    if tmp.is_dir():
        for leftover in tmp.glob("*.part"):
            leftover.unlink(missing_ok=True)


def label_id(client: GmailClient, name: str) -> str:
    """The id of the user label called `name`, created if missing."""
    for label in client.labels():
        if label["name"].lower() == name.lower():
            return label["id"]
    return client.create_label(name)["id"]


def label_names(label_ids: list[str], user_labels: dict[str, str]) -> list[str]:
    names = []
    for label in label_ids:
        name = SYSTEM_LABELS.get(label) or user_labels.get(label)
        if name and name not in names:
            names.append(name)
    return names


def _record(
    db: Session, row: dict, saved: Saved, user_labels: dict[str, str], **source
) -> ArchivedMessage:
    s = saved.structure
    archived = ArchivedMessage(
        gmail_id=row["gmail_id"],
        thread_id=row.get("thread_id") or row["gmail_id"],
        path=saved.path,
        sha256=saved.sha256,
        size_bytes=saved.size,
        from_name=(row.get("from_name") or s.from_name)[:300],
        from_email=row.get("from_email") or s.from_email,
        from_domain=row.get("from_domain", ""),
        to_addrs=s.to,
        cc_addrs=s.cc,
        subject=row.get("subject") or s.subject,
        received_at=row["received_at"],
        label_ids=list(row.get("label_ids", [])),
        label_names=label_names(row.get("label_ids", []), user_labels),
        has_attachments=any(
            not p.content_id or p.disposition == "attachment" for p in s.attachments
        ),
        body_parts=[
            {
                "type": kind,
                "start": part.start,
                "end": part.end,
                "encoding": part.encoding,
                "charset": part.charset,
            }
            for kind in ("text", "html")
            if (part := s.body(kind)) is not None
        ],
        gmail_action="kept",
        **source,
    )
    for position, part in enumerate(s.attachments):
        archived.attachments.append(
            ArchivedAttachment(
                position=position,
                filename=part.filename,
                content_type=part.content_type,
                content_id=part.content_id,
                inline=bool(part.content_id) and part.disposition != "attachment",
                encoding=part.encoding,
                offset_start=part.start,
                offset_end=part.end,
                size_bytes=part.estimated_size,
            )
        )
    db.add(archived)
    db.flush()
    return archived


@dataclass
class Outcome:
    row: dict
    ok: bool
    error: str | None = None
    archived_id: int | None = None
    gmail_action: str | None = None


@dataclass
class Result:
    outcomes: list[Outcome] = field(default_factory=list)
    # Why archiving stopped before the end (the disk is nearly full), if it did.
    stopped: str | None = None

    @property
    def done(self) -> list[Outcome]:
        return [o for o in self.outcomes if o.ok]

    @property
    def failed(self) -> list[Outcome]:
        return [o for o in self.outcomes if not o.ok and o.error != "gone"]

    @property
    def gone(self) -> list[Outcome]:
        return [o for o in self.outcomes if o.error == "gone"]


def archive_many(
    db: Session,
    client: GmailClient,
    rows: list[dict],
    mode: str,
    label_name: str = "",
    *,
    source: str,
    job_id: int | None = None,
    rule_run_id: int | None = None,
    progress: Callable[[Result], None] | None = None,
) -> Result:
    """Archive `rows` (parsed metadata, app.gmail.parse) and apply `mode` to each Gmail copy.

    Starred emails are archived but never binned. Commits after every chunk.
    """
    if mode not in MODES:
        raise ValueError(f"Unknown mode {mode!r}")
    result = Result()
    if not rows:
        return result
    get_settings().archive_dir.mkdir(parents=True, exist_ok=True)
    user_labels = {label["id"]: label["name"] for label in client.labels()}
    label = label_id(client, label_name) if mode == "label" else None
    workers = max(1, get_settings().gmail_concurrency)
    chunk_size = workers * 3

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(rows), chunk_size):
            chunk = rows[start : start + chunk_size]
            existing = {
                a.gmail_id: a
                for a in db.scalars(
                    select(ArchivedMessage).where(
                        ArchivedMessage.gmail_id.in_([r["gmail_id"] for r in chunk])
                    )
                )
            }
            checks = {gmail_id: (a.path, a.sha256) for gmail_id, a in existing.items()}

            def prepare(
                row: dict, checks: dict[str, tuple[str, str]] = checks
            ) -> tuple[dict, Saved | None, str | None, bool]:
                """(row, saved, error, disk_full). Runs in a worker thread."""
                known = checks.get(row["gmail_id"])
                try:
                    if known:
                        path = full_path(known[0])
                        if not path.is_file() or file_sha256(path) != known[1]:
                            return row, None, "The saved copy no longer matches its hash.", False
                        return row, None, None, False
                    saved = download(client, row)
                    return row, saved, None if saved else "gone", False
                except DiskFull as exc:
                    return row, None, str(exc), True
                except (ArchiveError, GmailApiError, OSError, ValueError) as exc:
                    log.warning("Archiving %s failed: %s", row["gmail_id"], exc)
                    return row, None, str(exc)[:300] or exc.__class__.__name__, False

            prepared = list(pool.map(prepare, chunk))
            ready: list[tuple[dict, ArchivedMessage]] = []
            for row, saved, error, disk_full in prepared:
                if disk_full:
                    result.stopped = error
                    continue
                if error:
                    result.outcomes.append(Outcome(row, False, error))
                    continue
                archived = existing.get(row["gmail_id"])
                if archived is None and saved is not None:
                    archived = _record(
                        db, row, saved, user_labels, source=source, job_id=job_id,
                        rule_run_id=rule_run_id,
                    )  # fmt: skip
                if archived is not None:
                    ready.append((row, archived))

            _apply_mode(db, client, pool, ready, mode, label, result)
            db.commit()
            if progress:
                progress(result)
            if result.stopped:
                break
    return result


def _apply_mode(
    db: Session,
    client: GmailClient,
    pool: ThreadPoolExecutor,
    ready: list[tuple[dict, ArchivedMessage]],
    mode: str,
    label: str | None,
    result: Result,
) -> None:
    now = _now()
    if mode == "keep" or not ready:
        for row, archived in ready:
            if archived.gmail_action not in ("binned", "labelled"):
                archived.gmail_action = "kept"
            result.outcomes.append(Outcome(row, True, None, archived.id, archived.gmail_action))
        return

    if mode == "bin":
        to_bin = [(r, a) for r, a in ready if not r.get("is_starred")]
        for row, archived in ready:
            if row.get("is_starred"):
                archived.gmail_action, archived.gmail_action_at = "kept_starred", now
                result.outcomes.append(Outcome(row, True, None, archived.id, "kept_starred"))

        def trash(item: tuple[dict, ArchivedMessage]) -> tuple[dict, ArchivedMessage, str | None]:
            try:
                client.trash(item[0]["gmail_id"])
                return item[0], item[1], None
            except GmailApiError as exc:
                if exc.status == 404:
                    return item[0], item[1], None  # already gone from Gmail
                return item[0], item[1], f"Saved, but not moved to the Bin: {exc}"[:300]

        binned = []
        for row, archived, error in pool.map(trash, to_bin):
            if error:
                result.outcomes.append(Outcome(row, False, error, archived.id))
                continue
            archived.gmail_action, archived.gmail_action_at = "binned", now
            binned.append(row["gmail_id"])
            result.outcomes.append(Outcome(row, True, None, archived.id, "binned"))
        if binned:
            db.execute(delete(Message).where(Message.gmail_id.in_(binned)))
        return

    assert label is not None
    ids = [r["gmail_id"] for r, _ in ready]
    try:
        client.batch_modify(ids, [label], [])
    except GmailApiError as exc:
        for row, archived in ready:
            result.outcomes.append(
                Outcome(row, False, f"Saved, but not labelled: {exc}"[:300], archived.id)
            )
        return
    local = {m.gmail_id: m for m in db.scalars(select(Message).where(Message.gmail_id.in_(ids)))}
    for row, archived in ready:
        archived.gmail_action, archived.gmail_action_at = "labelled", now
        message = local.get(row["gmail_id"])
        if message is not None and label not in message.label_ids:
            message.label_ids = [*message.label_ids, label]
        result.outcomes.append(Outcome(row, True, None, archived.id, "labelled"))


class StillInGmail(Exception):
    """Putting it back would make a second copy."""


def restore(db: Session, client: GmailClient, archived: ArchivedMessage) -> tuple[str, str]:
    """Put an archived email back into Gmail (D-019). Returns (how, gmail id).

    In the Bin: taken out of it (the original, as it was). Gone from Gmail: the saved file is
    uploaded again with the labels it had that still exist. Still in Gmail: refused.
    """
    for gmail_id in filter(None, (archived.restored_gmail_id, archived.gmail_id)):
        current = client.get_metadata(gmail_id)
        if current is None:
            continue
        if "TRASH" not in current.get("labelIds", []):
            raise StillInGmail("It's still in Gmail, so putting it back would make a second copy.")
        client.untrash(gmail_id)
        how, new_id = "untrash", gmail_id
        break
    else:
        if not verify(archived):
            raise ArchiveError("The saved copy no longer matches its hash, so it wasn't uploaded.")
        path = full_path(archived.path)

        def chunks(path: Path = path) -> Iterator[bytes]:
            with path.open("rb") as f:
                while chunk := f.read(1024 * 1024):
                    yield chunk

        new_id = client.insert_raw(chunks, path.stat().st_size)
        existing = {label["id"] for label in client.labels()}
        labels = [
            label for label in archived.label_ids if label in RESTORABLE_SYSTEM or label in existing
        ]
        if labels:
            client.batch_modify([new_id], labels, [])
        how = "insert"
    archived.restored_at = _now()
    archived.restored_gmail_id = new_id
    archived.restored_how = how
    if how == "untrash" and archived.gmail_action == "binned":
        archived.gmail_action = "kept"
    db.flush()
    return how, new_id
