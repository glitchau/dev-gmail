"""Reading an email that is still in Gmail (D-027).

Opening an email downloads its original (the archive's streaming path: never whole in memory) to
DATA_DIR/tmp/reader/<id>.eml and scans where its text, HTML and attachments are, so the safe HTML
view, the text and attachment downloads all come from that one file. It is a short-lived copy,
not an archive: at most a few emails, each for at most 10 minutes, deleted on restart.
"""

import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.archive import mime, store
from app.config import get_settings
from app.gmail.client import GmailClient

TTL_SECONDS = 600
MAX_FILES = 8
_lock = threading.Lock()
_open: dict[str, "Opened"] = {}


@dataclass
class PartRef:
    """What render.py and downloads need of an attachment (as an archived one has)."""

    id: int
    filename: str
    content_type: str
    content_id: str
    inline: bool
    encoding: str
    offset_start: int
    offset_end: int
    size_bytes: int


@dataclass
class Opened:
    gmail_id: str
    path: Path
    structure: mime.Structure
    body_parts: list[dict] = field(default_factory=list)
    attachments: list[PartRef] = field(default_factory=list)
    until: float = 0.0


def _dir() -> Path:
    folder = get_settings().tmp_dir / "reader"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _forget(gmail_id: str) -> None:
    opened = _open.pop(gmail_id, None)
    if opened:
        opened.path.unlink(missing_ok=True)


def expire() -> None:
    now = time.monotonic()
    with _lock:
        for gmail_id, opened in list(_open.items()):
            if opened.until < now:
                _forget(gmail_id)
        while len(_open) > MAX_FILES:
            _forget(min(_open.values(), key=lambda o: o.until).gmail_id)


def clear() -> None:
    """At start: nothing kept from before a restart."""
    with _lock:
        _open.clear()
    folder = get_settings().tmp_dir / "reader"
    if folder.is_dir():
        for leftover in folder.glob("*"):
            leftover.unlink(missing_ok=True)


def open_email(client: GmailClient, gmail_id: str) -> Opened | None:
    """The email's file and parts, downloading it if it isn't open already. None if gone."""
    expire()
    with _lock:
        opened = _open.get(gmail_id)
        if opened and opened.path.is_file():
            opened.until = time.monotonic() + TTL_SECONDS
            return opened
    store.check_disk(0)
    path = _dir() / f"{gmail_id}.{secrets.token_hex(4)}.eml"
    sink = store.RawSink(path)
    try:
        if not client.download_raw(gmail_id, sink):
            path.unlink(missing_ok=True)
            return None
        structure = mime.scan(path)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    opened = Opened(
        gmail_id=gmail_id,
        path=path,
        structure=structure,
        body_parts=[
            {
                "type": kind,
                "start": p.start,
                "end": p.end,
                "encoding": p.encoding,
                "charset": p.charset,
            }
            for kind in ("text", "html")
            if (p := structure.body(kind)) is not None
        ],  # fmt: skip
        attachments=[
            PartRef(
                id=i,
                filename=p.filename,
                content_type=p.content_type,
                content_id=p.content_id,
                inline=bool(p.content_id) and p.disposition != "attachment",
                encoding=p.encoding,
                offset_start=p.start,
                offset_end=p.end,
                size_bytes=p.estimated_size,
            )
            for i, p in enumerate(structure.attachments)
        ],
        until=time.monotonic() + TTL_SECONDS,
    )
    with _lock:
        old = _open.get(gmail_id)
        _open[gmail_id] = opened
        if old and old.path != path:
            old.path.unlink(missing_ok=True)
    expire()
    return opened
