"""AI categories (D-021, D-022): the list, its version, and the queue the PC worker takes from.

The worker on the owner's PC asks for a few emails at a time (newest first: new mail, then the
rest of the mailbox), gets each one's sender, subject, Gmail snippet and the start of its text
(read from Gmail just then, never stored), asks the local model, and sends back a category and
how sure it is. A changed category list has a new version, so everything is done again.
"""

import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.categories.text import body_text
from app.config import get_settings
from app.gmail.client import GmailClient
from app.models import Category, Classification, Message

OTHER = "other"
KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
LEASE_SECONDS = 600
MAX_CLAIM = 25
BODY_CHARS = 2000

STARTER = [
    ("job-advert", "Job advert", "Job alerts and vacancies from job boards, recruiters, LinkedIn"),
    ("newsletter", "Newsletter", "Regular newsletters, digests and blogs you subscribed to"),
    ("receipt", "Receipt or invoice", "Order confirmations, receipts, invoices, tax invoices"),
    ("bill", "Bill", "Bills and statements to pay: power, phone, internet, rates, insurance"),
    ("notification", "Notification", "Automatic alerts: security codes, account, delivery, app"),
    ("promotion", "Promotion", "Sales, offers and marketing from shops and brands"),
    ("travel", "Travel", "Bookings, tickets, itineraries, boarding passes"),
    ("personal", "Personal", "Written by a person to you: friends, family, work contacts"),
]

_leases: dict[str, float] = {}
_lock = threading.Lock()


def categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.position, Category.id)))


def list_version(items: list[Category]) -> str:
    """Changes whenever a key, name, hint or the order changes."""
    payload = json.dumps([[c.key, c.name, c.hint] for c in items], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def current_version(db: Session) -> str:
    return list_version(categories(db))


def slug(name: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    return key or "category"


def _lease(ids: list[str]) -> list[str]:
    now = time.monotonic()
    with _lock:
        for gmail_id, until in list(_leases.items()):
            if until < now:
                del _leases[gmail_id]
        free = [i for i in ids if i not in _leases]
        for gmail_id in free:
            _leases[gmail_id] = now + LEASE_SECONDS
        return free


def release(ids: list[str]) -> None:
    with _lock:
        for gmail_id in ids:
            _leases.pop(gmail_id, None)


def todo_query(version: str):
    """Messages without a category from the current list."""
    return (
        select(Message.gmail_id)
        .outerjoin(Classification, Classification.gmail_id == Message.gmail_id)
        .where((Classification.gmail_id.is_(None)) | (Classification.list_version != version))
    )


def remaining(db: Session, version: str) -> int:
    return db.scalar(select(func.count()).select_from(todo_query(version).subquery())) or 0


def claim(db: Session, client: GmailClient, limit: int) -> tuple[str, list[dict]]:
    """Up to `limit` emails for the worker, with the start of their text."""
    version = current_version(db)
    limit = max(1, min(limit, MAX_CLAIM))
    candidates = list(
        db.scalars(todo_query(version).order_by(Message.received_at.desc()).limit(limit * 4))
    )
    leased = _lease(candidates)
    ids = leased[:limit]
    release(leased[limit:])  # leased but not handed out this time
    if not ids:
        return version, []
    meta = {m.gmail_id: m for m in db.scalars(select(Message).where(Message.gmail_id.in_(ids)))}
    with ThreadPoolExecutor(max_workers=max(1, get_settings().gmail_concurrency)) as pool:
        full = list(pool.map(client.get_full, ids))
    items = []
    for gmail_id, message in zip(ids, full, strict=True):
        m = meta.get(gmail_id)
        if message is None or m is None:
            release([gmail_id])
            continue
        items.append(
            {
                "gmail_id": gmail_id,
                "from_name": m.from_name,
                "from_email": m.from_email,
                "subject": m.subject,
                "snippet": message.get("snippet", "")[:500],
                "body": body_text(message.get("payload", {}), BODY_CHARS),
            }
        )
    return version, items


class StaleList(Exception):
    """The results were for a category list that has changed since."""


def store(db: Session, version: str, model: str, results: list[dict]) -> int:
    """Save the worker's answers. Unknown categories count as other."""
    if version != current_version(db):
        release([r["gmail_id"] for r in results])
        raise StaleList("The category list changed; those answers were for the old one.")
    keys = {c.key for c in categories(db)}
    known = set(
        db.scalars(
            select(Message.gmail_id).where(Message.gmail_id.in_([r["gmail_id"] for r in results]))
        )
    )
    rows = [
        {
            "gmail_id": r["gmail_id"],
            "category": r["category"] if r["category"] in keys else OTHER,
            "confidence": min(1.0, max(0.0, float(r["confidence"]))),
            "list_version": version,
            "model": model[:100],
            "classified_at": datetime.now(UTC),
        }
        for r in results
        if r["gmail_id"] in known
    ]
    if rows:
        statement = insert(Classification).values(rows)
        db.execute(
            statement.on_conflict_do_update(
                index_elements=["gmail_id"],
                set_={k: statement.excluded[k] for k in rows[0] if k != "gmail_id"},
            )
        )
    release([r["gmail_id"] for r in results])
    return len(rows)


def matching(db: Session, ids: list[str], key: str, floor: float) -> set[str]:
    """Which of `ids` the model put in `key`, at least `floor` sure, from the current list."""
    version = current_version(db)
    found: set[str] = set()
    for start in range(0, len(ids), 1000):
        found.update(
            db.scalars(
                select(Classification.gmail_id).where(
                    Classification.gmail_id.in_(ids[start : start + 1000]),
                    Classification.category == key,
                    Classification.confidence >= floor,
                    Classification.list_version == version,
                )
            )
        )
    return found
