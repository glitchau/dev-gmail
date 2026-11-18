"""A fake Gmail with the same methods as app.gmail.client.GmailClient, for tests.

Raw messages for the archive are in `raw` (made-up .eml bytes); downloads are fed to the sink in
small, odd-sized pieces, as a slow network would.

It understands the subset of Gmail's search that rules build (from:, subject:, category:,
label:, older_than:, larger:, has:attachment, is:/in:, negation, parentheses with OR), so rule
tests run real queries against it.
"""

import base64
import json

from app.gmail.client import GmailApiError, HistoryExpired

BASE_TIME_MS = 1_700_000_000_000  # 2023-11-14: "now" for older_than:
DAY_MS = 86_400_000


def message(
    message_id: str,
    sender: str = "Seek <jobs@seek.com.au>",
    subject: str = "New jobs for you",
    labels: tuple[str, ...] = ("INBOX", "UNREAD", "CATEGORY_UPDATES"),
    size: int = 10_000,
    days_ago: int = 0,
    unsubscribe: str | None = "<mailto:u@seek.com.au>, <https://seek.com.au/unsub?x=1>",
    attachment: bool = False,
    one_click: bool = False,
    text: str = "",
    to: str | None = None,
    cc: str | None = None,
) -> dict:
    headers = [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]
    if to:
        headers.append({"name": "To", "value": to})
    if cc:
        headers.append({"name": "Cc", "value": cc})
    if unsubscribe:
        headers.append({"name": "List-Unsubscribe", "value": unsubscribe})
    if one_click:
        headers.append({"name": "List-Unsubscribe-Post", "value": "List-Unsubscribe=One-Click"})
    return {
        "id": message_id,
        "threadId": f"t{message_id}",
        "labelIds": list(labels),
        "sizeEstimate": size,
        "internalDate": str(BASE_TIME_MS - days_ago * DAY_MS),
        "payload": {
            "mimeType": "multipart/mixed" if attachment else "multipart/alternative",
            "headers": headers,
        },
        "snippet": (text or subject)[:100],
        "text": text or f"The body of {subject}.",
    }


def _tokens(query: str) -> list[str]:
    """Split on spaces outside parentheses and quotes."""
    out, depth, quoted, current = [], 0, False, ""
    for ch in query:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch == "(":
            depth += 1
        elif not quoted and ch == ")":
            depth -= 1
        if ch == " " and depth == 0 and not quoted:
            if current:
                out.append(current)
            current = ""
        else:
            current += ch
    if current:
        out.append(current)
    return out


class FakeGmail:
    def __init__(self, messages: list[dict], email: str = "owner@gmail.com") -> None:
        self.messages = {m["id"]: m for m in messages}
        self.email = email
        self.history_id = 100
        self.history_pages: list[dict] = []
        self.history_expired = False
        self.trashed: list[str] = []
        self.fail_trash: set[str] = set()
        self.user_labels: dict[str, str] = {}  # id -> name
        self.modified: list[tuple[list[str], list[str], list[str]]] = []
        self.raw: dict[str, bytes] = {}
        self.downloads: list[str] = []
        self.untrashed: list[str] = []
        self.inserted: list[str] = []
        self.piece = 7
        self.full_reads: list[str] = []

    # --- search ------------------------------------------------------------------------

    def _header(self, m: dict, name: str) -> str:
        for h in m["payload"]["headers"]:
            if h["name"].lower() == name:
                return h["value"].lower()
        return ""

    def _term(self, m: dict, term: str) -> bool:
        if term.startswith("-"):
            return not self._term(m, term[1:])
        if term.startswith("(") and term.endswith(")"):
            inner = term[1:-1]
            parts = [p for p in _tokens(inner) if p != "OR"]
            if " OR " in inner:
                return any(self._term(m, p) for p in parts)
            return all(self._term(m, p) for p in parts)
        key, _, value = term.partition(":")
        labels = set(m["labelIds"])
        if not value:
            text = (self._header(m, "subject") + " " + self._header(m, "from")).lower()
            return term.strip('"').lower() in text
        if value.startswith("(") and value.endswith(")"):
            words = [w for w in _tokens(value[1:-1]) if w != "OR"]
            if key == "from":
                return any(self._term(m, f"from:{w}") for w in words)
            return all(self._term(m, f"{key}:{w}") for w in words)
        value = value.strip('"').lower()
        if key == "from":
            return value in self._header(m, "from")
        if key == "subject":
            return value in self._header(m, "subject")
        if key == "category":
            name = "PERSONAL" if value == "primary" else value.upper()
            return f"CATEGORY_{name}" in labels
        if key == "label":
            names = {
                n.lower().replace(" ", "-") for i, n in self.user_labels.items() if i in labels
            }
            return value in names
        if key == "older_than":
            days = int(value.rstrip("d"))
            return int(m["internalDate"]) < BASE_TIME_MS - days * DAY_MS
        if key == "larger":
            factor = 1024 * 1024 if value.endswith("m") else 1024
            return m["sizeEstimate"] > int(value[:-1]) * factor
        if key == "has" and value == "attachment":
            return m["payload"]["mimeType"] == "multipart/mixed"
        if key == "is":
            if value == "read":
                return "UNREAD" not in labels
            return value.upper() in labels
        if key == "in":
            return value.upper() in labels
        raise AssertionError(f"FakeGmail doesn't understand {term!r}")

    def _matches(self, m: dict, query: str) -> bool:
        return all(self._term(m, t) for t in _tokens(query))

    # --- the GmailClient methods ---------------------------------------------------------

    def profile(self) -> dict:
        return {
            "emailAddress": self.email,
            "messagesTotal": len(self.messages),
            "historyId": str(self.history_id),
        }

    def list_ids(self, query: str | None = None):
        for m in list(self.messages.values()):
            if {"SPAM", "TRASH"} & set(m["labelIds"]):
                continue
            if query and not self._matches(m, query):
                continue
            yield m["id"]

    def get_metadata(self, message_id: str) -> dict | None:
        return self.messages.get(message_id)

    def get_full(self, message_id: str) -> dict | None:
        m = self.messages.get(message_id)
        if m is None:
            return None
        self.full_reads.append(message_id)
        data = base64.urlsafe_b64encode(m["text"].encode()).decode()
        return {
            "id": message_id,
            "snippet": m["snippet"],
            "payload": {
                "mimeType": "multipart/mixed",
                "headers": m["payload"]["headers"],
                "parts": [
                    {"mimeType": "text/plain", "body": {"data": data}},
                    {"mimeType": "application/pdf", "filename": "x.pdf", "body": {"size": 9}},
                ],
            },
        }

    def history(self, start_history_id: str):
        if self.history_expired:
            raise HistoryExpired
        yield from self.history_pages

    def trash(self, message_id: str) -> None:
        if message_id in self.fail_trash:
            raise GmailApiError(500, "boom")
        self.trashed.append(message_id)
        m = self.messages[message_id]
        m["labelIds"] = [label for label in m["labelIds"] if label != "INBOX"] + ["TRASH"]

    def labels(self) -> list[dict]:
        return [{"id": i, "name": n, "type": "user"} for i, n in self.user_labels.items()]

    def create_label(self, name: str) -> dict:
        label_id = f"Label_{len(self.user_labels) + 1}"
        self.user_labels[label_id] = name
        return {"id": label_id, "name": name}

    def batch_modify(self, ids: list[str], add: list[str], remove: list[str]) -> None:
        self.modified.append((list(ids), list(add), list(remove)))
        for message_id in ids:
            m = self.messages[message_id]
            labels = [label for label in m["labelIds"] if label not in remove]
            m["labelIds"] = labels + [label for label in add if label not in labels]

    def download_raw(self, message_id: str, sink) -> bool:
        if message_id not in self.messages or message_id not in self.raw:
            return False
        self.downloads.append(message_id)
        encoded = base64.urlsafe_b64encode(self.raw[message_id]).decode()
        body = json.dumps({"raw": encoded}).encode()
        sink(body[i : i + self.piece] for i in range(0, len(body), self.piece))
        return True

    def untrash(self, message_id: str) -> None:
        self.untrashed.append(message_id)
        m = self.messages[message_id]
        m["labelIds"] = [label for label in m["labelIds"] if label != "TRASH"]

    def insert_raw(self, chunks, size: int) -> str:
        data = b"".join(chunks())
        assert len(data) == size
        new_id = f"ins{len(self.inserted) + 1}"
        self.inserted.append(new_id)
        self.raw[new_id] = data
        self.messages[new_id] = {**message(new_id), "labelIds": []}
        return new_id


def query_ids(fake: FakeGmail, query: str) -> list[str]:
    return list(fake.list_ids(query))
