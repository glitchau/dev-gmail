"""The owner's choices made in the site (D-034 to D-036): one row of `preferences`.

- The queue can be paused.
- Sync frequency: hours between scheduled syncs (each followed by the rules), 0 for off. Until
  the owner picks one, SYNC_INTERVAL_HOURS.
- AI categories: paused until resumed or until a moment, and/or only during set local hours.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import GmailAccount, Preferences

SYNC_CHOICES = (0, 1, 3, 6, 12, 24)


def get(db: Session) -> Preferences:
    """The one row, made on first use (not committed here)."""
    row = db.get(Preferences, 1)
    if row is None:
        row = Preferences(
            id=1, queue_paused=False, ai_paused=False, ai_window_enabled=False,
            ai_window_start=22 * 60, ai_window_end=7 * 60, ai_window_tz="UTC",
        )  # fmt: skip
        db.add(row)
        db.flush()
    return row


def sync_interval_hours(db: Session) -> int:
    """Hours between scheduled syncs; 0 means only when the owner asks."""
    row = db.get(Preferences, 1)
    if row is not None and row.sync_interval_hours is not None:
        return row.sync_interval_hours
    return get_settings().sync_interval_hours


def next_sync_at(db: Session, account: GmailAccount | None) -> datetime | None:
    """When the scheduler will next queue a sync (and so the rules), or None if it won't.

    The scheduler looks every minute, so this is at most a minute early.
    """
    hours = sync_interval_hours(db)
    if account is None or hours <= 0:
        return None
    if account.last_sync_at is None:
        return datetime.now(UTC)
    return max(account.last_sync_at + timedelta(hours=hours), datetime.now(UTC))


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _in_window(start: int, end: int, minute: int) -> bool:
    if start == end:
        return True
    if start < end:
        return start <= minute < end
    return minute >= start or minute < end  # across midnight, e.g. 22:00 to 07:00


def _window_opens(row: Preferences, now: datetime) -> datetime:
    """The next moment the AI hours start, in UTC."""
    local = now.astimezone(zone(row.ai_window_tz))
    opens = local.replace(
        hour=row.ai_window_start // 60, minute=row.ai_window_start % 60, second=0, microsecond=0
    )
    if opens <= local:
        opens += timedelta(days=1)
    return opens.astimezone(UTC)


def ai_paused(db: Session, now: datetime | None = None) -> tuple[str | None, datetime | None]:
    """(why the AI categories are paused, until when) or (None, None) when they may run.

    why: "paused" (until resumed), "until" (until a moment), "hours" (outside the set hours).
    """
    now = now or datetime.now(UTC)
    row = db.get(Preferences, 1)
    if row is None:
        return None, None
    if row.ai_paused:
        return "paused", None
    if row.ai_paused_until is not None and row.ai_paused_until > now:
        return "until", row.ai_paused_until
    if row.ai_window_enabled:
        minute = now.astimezone(zone(row.ai_window_tz))
        if not _in_window(row.ai_window_start, row.ai_window_end, minute.hour * 60 + minute.minute):
            return "hours", _window_opens(row, now)
    return None, None
