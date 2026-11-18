"""The Gmail REST API, just the calls this app makes. Thread-safe: syncs use several threads.

What it can change: move to the Bin (`trash`) and back (`untrash`), labels and read/unread
(`batch_modify`), create labels, and put an archived email back (`insert_raw`, D-019). There is
deliberately no permanent delete (D-004). Whole messages (`download_raw`, for the archive) are
streamed, never held in memory.

Gmail limits each user to 15,000 "quota units" a minute, and each call has a cost (reading one
message's metadata is 5). Every call first takes its cost from one budget shared by all threads
(`QuotaBudget`, GMAIL_UNITS_PER_SECOND), so a sync runs as fast as Gmail allows and no faster;
if Gmail still says slow down, the call waits (Retry-After, or growing pauses) and tries again
(D-015).
"""

import random
import threading
import time
from collections.abc import Callable, Iterable, Iterator

import httpx

from app.config import get_settings
from app.gmail import oauth

BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
UPLOAD_BASE = "https://gmail.googleapis.com/upload/gmail/v1/users/me"
METADATA_HEADERS = [
    "From", "To", "Cc", "Bcc", "Subject", "Date", "List-Unsubscribe", "List-Unsubscribe-Post",
]  # fmt: skip
RETRY_STATUSES = {429, 500, 502, 503, 504}
RATE_LIMIT_REASONS = (
    "rateLimitExceeded",
    "userRateLimitExceeded",
    "quotaExceeded",
    "Quota exceeded",
)
ATTEMPTS = 8
MAX_WAIT = 60.0

# Quota units per call (Gmail API usage limits).
COST = {
    "profile": 1,
    "list": 5,
    "get": 5,
    "history": 2,
    "labels": 1,
    "create_label": 5,
    "batch_modify": 50,
    "trash": 5,
    "untrash": 5,
    "insert": 25,
}


class GmailApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class HistoryExpired(Exception):
    """The stored historyId is too old: a full sync is needed."""


class QuotaBudget:
    """A token bucket of Gmail quota units, shared by every thread (one mailbox per app).

    take(units) returns at once while there is budget, otherwise waits just long enough.
    """

    def __init__(
        self,
        units_per_second: float,
        burst: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.rate = units_per_second
        self.capacity = burst if burst is not None else units_per_second * 2
        self._tokens = self.capacity
        self._clock = clock
        self._sleep = sleep
        self._last = clock()
        self._lock = threading.Lock()

    def take(self, units: float) -> float:
        """Spend `units`; returns how long it waited."""
        with self._lock:
            now = self._clock()
            self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate)
            self._last = now
            self._tokens -= units  # reserve now, so threads queue up in order
            wait = 0.0 if self._tokens >= 0 else -self._tokens / self.rate
        if wait:
            self._sleep(wait)
        return wait

    def pause(self, seconds: float) -> None:
        """Gmail said slow down: hold every thread back for `seconds`."""
        with self._lock:
            self._tokens = min(self._tokens, 0) - seconds * self.rate


_budget: QuotaBudget | None = None
_budget_lock = threading.Lock()


def budget() -> QuotaBudget:
    """The process-wide budget (created on first use from GMAIL_UNITS_PER_SECOND)."""
    global _budget
    with _budget_lock:
        if _budget is None:
            _budget = QuotaBudget(get_settings().gmail_units_per_second)
        return _budget


def is_rate_limited(response: httpx.Response) -> bool:
    if response.status_code == 429:
        return True
    return response.status_code == 403 and any(r in response.text for r in RATE_LIMIT_REASONS)


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after", "")
    try:
        return min(float(value), MAX_WAIT) if value else None
    except ValueError:
        return None


class GmailClient:
    def __init__(
        self,
        refresh_token: str,
        http: httpx.Client | None = None,
        quota: QuotaBudget | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._refresh_token = refresh_token
        self._http = http or httpx.Client(timeout=httpx.Timeout(30.0))
        self._quota = quota
        self._sleep = sleep
        self._token: str | None = None
        self._expires = 0.0
        self._lock = threading.Lock()

    def _access_token(self, force: bool = False) -> str:
        with self._lock:
            if force or self._token is None or time.monotonic() > self._expires - 60:
                self._token, lifetime = oauth.refresh_access_token(self._refresh_token)
                self._expires = time.monotonic() + lifetime
            return self._token

    def _request(
        self,
        method: str,
        path: str,
        cost: int,
        params: dict | None = None,
        json: dict | None = None,
        *,
        base: str = BASE,
        content: Callable[[], Iterable[bytes]] | None = None,
        headers: dict[str, str] | None = None,
        sink: Callable[[Iterator[bytes]], None] | None = None,
    ) -> dict:
        """One call, with the quota budget and retries.

        content: makes the request body afresh for each attempt (an upload). sink: receives a
        successful response's body in pieces instead of it being read as JSON (a download); it
        is called again from the start if the call is retried.
        """
        quota = self._quota or budget()
        refreshed = False
        for attempt in range(ATTEMPTS):
            quota.take(cost)
            request_headers = {"Authorization": f"Bearer {self._access_token()}", **(headers or {})}
            try:
                with self._http.stream(
                    method,
                    base + path,
                    params=params,
                    json=json,
                    content=content() if content else None,
                    headers=request_headers,
                ) as response:
                    if sink is not None and response.status_code < 400:
                        sink(response.iter_bytes())
                        return {}
                    response.read()
            except httpx.HTTPError as exc:
                if attempt == ATTEMPTS - 1:
                    raise GmailApiError(0, f"Could not reach Gmail: {exc}") from exc
                self._sleep(min(2**attempt, MAX_WAIT))
                continue
            if response.status_code == 401 and not refreshed:
                self._access_token(force=True)
                refreshed = True
                continue
            if is_rate_limited(response):
                if attempt == ATTEMPTS - 1:
                    raise GmailApiError(
                        response.status_code,
                        "Gmail kept asking to slow down; Sync now carries on where it stopped. "
                        f"({_message(response)})",
                    )
                # A per-minute quota: wait what Gmail asks, or 2, 4, 8... up to 60 s, plus jitter,
                # and hold the other threads back too.
                wait = _retry_after(response) or min(2 ** (attempt + 1), MAX_WAIT)
                wait += random.uniform(0, 1)  # noqa: S311 - jitter, not security
                quota.pause(wait)
                self._sleep(wait)
                continue
            if response.status_code in RETRY_STATUSES and attempt < ATTEMPTS - 1:
                self._sleep(min(2**attempt, MAX_WAIT))
                continue
            if response.status_code >= 400:
                raise GmailApiError(response.status_code, _message(response))
            return response.json() if response.content else {}
        raise GmailApiError(429, "Gmail kept asking to slow down; try again in a few minutes.")

    def profile(self) -> dict:
        """{emailAddress, messagesTotal, threadsTotal, historyId}."""
        return self._request("GET", "/profile", COST["profile"])

    def list_ids(self, query: str | None = None) -> Iterator[str]:
        """Every message id (newest first), without Spam and Bin."""
        params: dict = {"maxResults": 500, "includeSpamTrash": "false"}
        if query:
            params["q"] = query
        while True:
            page = self._request("GET", "/messages", COST["list"], params)
            for item in page.get("messages", []):
                yield item["id"]
            token = page.get("nextPageToken")
            if not token:
                return
            params["pageToken"] = token

    def get_metadata(self, message_id: str) -> dict | None:
        """Labels, size, date and the few headers the analysis uses. None if it is gone."""
        try:
            return self._request(
                "GET",
                f"/messages/{message_id}",
                COST["get"],
                {"format": "metadata", "metadataHeaders": METADATA_HEADERS},
            )
        except GmailApiError as exc:
            if exc.status == 404:
                return None
            raise

    def get_full(self, message_id: str) -> dict | None:
        """The snippet and the parsed payload, bodies included but not attachments (for the AI
        categories, D-021; never stored). None if it is gone."""
        try:
            return self._request(
                "GET",
                f"/messages/{message_id}",
                COST["get"],
                {"format": "full", "fields": "id,snippet,payload"},
            )
        except GmailApiError as exc:
            if exc.status == 404:
                return None
            raise

    def history(self, start_history_id: str) -> Iterator[dict]:
        """Pages of changes since start_history_id (each page has `history` and `historyId`)."""
        params: dict = {"startHistoryId": start_history_id, "maxResults": 500}
        while True:
            try:
                page = self._request("GET", "/history", COST["history"], params)
            except GmailApiError as exc:
                if exc.status == 404:
                    raise HistoryExpired from exc
                raise
            yield page
            token = page.get("nextPageToken")
            if not token:
                return
            params["pageToken"] = token

    def labels(self) -> list[dict]:
        """Every label: [{id, name, type}]."""
        return self._request("GET", "/labels", COST["labels"]).get("labels", [])

    def create_label(self, name: str) -> dict:
        return self._request(
            "POST",
            "/labels",
            COST["create_label"],
            json={
                "name": name,
                "labelListVisibility": "labelShow",
                "messageListVisibility": "show",
            },
        )

    def batch_modify(self, ids: list[str], add: list[str], remove: list[str]) -> None:
        """Add and remove label ids (UNREAD, INBOX or user labels) on up to 1000 messages."""
        self._request(
            "POST",
            "/messages/batchModify",
            COST["batch_modify"],
            json={"ids": ids, "addLabelIds": add, "removeLabelIds": remove},
        )

    def trash(self, message_id: str) -> None:
        """Move one message to the Bin (Gmail deletes it for good after 30 days)."""
        self._request("POST", f"/messages/{message_id}/trash", COST["trash"])

    def untrash(self, message_id: str) -> None:
        """Take one message out of the Bin, back where it was."""
        self._request("POST", f"/messages/{message_id}/untrash", COST["untrash"])

    def download_raw(self, message_id: str, sink: Callable[[Iterator[bytes]], None]) -> bool:
        """Stream the original message to `sink` as Gmail's JSON ({"raw": "<base64url>"}).

        False if the message is gone. The archive decodes it on the way to disk (app.archive).
        """
        try:
            self._request(
                "GET",
                f"/messages/{message_id}",
                COST["get"],
                {"format": "raw", "fields": "raw", "prettyPrint": "false"},
                sink=sink,
            )
        except GmailApiError as exc:
            if exc.status == 404:
                return False
            raise
        return True

    def insert_raw(self, chunks: Callable[[], Iterable[bytes]], size: int) -> str:
        """Put an RFC 822 message into the mailbox (like IMAP APPEND, no spam check), dated by
        its Date header. It has no labels yet: add them with batch_modify. Returns its id."""
        answer = self._request(
            "POST",
            "/messages",
            COST["insert"],
            {"uploadType": "media", "internalDateSource": "dateHeader"},
            base=UPLOAD_BASE,
            content=chunks,
            headers={"Content-Type": "message/rfc822", "Content-Length": str(size)},
        )
        return str(answer["id"])


def _message(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
        return f"Gmail error {response.status_code}: {error.get('message', '')}".strip()
    except ValueError:
        return f"Gmail error {response.status_code}"
