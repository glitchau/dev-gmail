"""The Gmail REST API, just the calls this app makes. Thread-safe: syncs use several threads.

What it can change: move to the Bin (`trash`), labels and read/unread (`batch_modify`), and
create labels. There is deliberately no permanent delete (D-004).
"""

import threading
import time
from collections.abc import Iterator

import httpx

from app.gmail import oauth

BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
METADATA_HEADERS = ["From", "Subject", "Date", "List-Unsubscribe"]
RETRY_STATUSES = {429, 500, 502, 503, 504}


class GmailApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class HistoryExpired(Exception):
    """The stored historyId is too old: a full sync is needed."""


class GmailClient:
    def __init__(self, refresh_token: str, http: httpx.Client | None = None) -> None:
        self._refresh_token = refresh_token
        self._http = http or httpx.Client(timeout=httpx.Timeout(30.0))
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
        self, method: str, path: str, params: dict | None = None, json: dict | None = None
    ) -> dict:
        refreshed = False
        for attempt in range(6):
            headers = {"Authorization": f"Bearer {self._access_token()}"}
            try:
                response = self._http.request(
                    method, BASE + path, params=params, json=json, headers=headers
                )
            except httpx.HTTPError as exc:
                if attempt == 5:
                    raise GmailApiError(0, f"Could not reach Gmail: {exc}") from exc
                time.sleep(2**attempt)
                continue
            if response.status_code == 401 and not refreshed:
                self._access_token(force=True)
                refreshed = True
                continue
            rate_limited = response.status_code == 403 and "rateLimitExceeded" in response.text
            if (response.status_code in RETRY_STATUSES or rate_limited) and attempt < 5:
                time.sleep(min(2**attempt, 30))
                continue
            if response.status_code >= 400:
                raise GmailApiError(response.status_code, _message(response))
            return response.json() if response.content else {}
        raise GmailApiError(429, "Gmail kept asking to slow down.")

    def profile(self) -> dict:
        """{emailAddress, messagesTotal, threadsTotal, historyId}."""
        return self._request("GET", "/profile")

    def list_ids(self, query: str | None = None) -> Iterator[str]:
        """Every message id (newest first), without Spam and Bin."""
        params: dict = {"maxResults": 500, "includeSpamTrash": "false"}
        if query:
            params["q"] = query
        while True:
            page = self._request("GET", "/messages", params)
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
                {"format": "metadata", "metadataHeaders": METADATA_HEADERS},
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
                page = self._request("GET", "/history", params)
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
        return self._request("GET", "/labels").get("labels", [])

    def create_label(self, name: str) -> dict:
        return self._request(
            "POST",
            "/labels",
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
            json={"ids": ids, "addLabelIds": add, "removeLabelIds": remove},
        )

    def trash(self, message_id: str) -> None:
        """Move one message to the Bin (Gmail deletes it for good after 30 days)."""
        self._request("POST", f"/messages/{message_id}/trash")


def _message(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
        return f"Gmail error {response.status_code}: {error.get('message', '')}".strip()
    except ValueError:
        return f"Gmail error {response.status_code}"
