"""A fake Gmail with the same methods as app.gmail.client.GmailClient, for tests."""

from app.gmail.client import GmailApiError, HistoryExpired

BASE_TIME_MS = 1_700_000_000_000  # 2023-11-14


def message(
    message_id: str,
    sender: str = "Seek <jobs@seek.com.au>",
    subject: str = "New jobs for you",
    labels: tuple[str, ...] = ("INBOX", "UNREAD", "CATEGORY_UPDATES"),
    size: int = 10_000,
    days_ago: int = 0,
    unsubscribe: str | None = "<mailto:u@seek.com.au>, <https://seek.com.au/unsub?x=1>",
    attachment: bool = False,
) -> dict:
    headers = [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]
    if unsubscribe:
        headers.append({"name": "List-Unsubscribe", "value": unsubscribe})
    return {
        "id": message_id,
        "threadId": f"t{message_id}",
        "labelIds": list(labels),
        "sizeEstimate": size,
        "internalDate": str(BASE_TIME_MS - days_ago * 86_400_000),
        "payload": {
            "mimeType": "multipart/mixed" if attachment else "multipart/alternative",
            "headers": headers,
        },
    }


class FakeGmail:
    def __init__(self, messages: list[dict], email: str = "owner@gmail.com") -> None:
        self.messages = {m["id"]: m for m in messages}
        self.email = email
        self.history_id = 100
        self.history_pages: list[dict] = []
        self.history_expired = False
        self.trashed: list[str] = []
        self.fail_trash: set[str] = set()

    def profile(self) -> dict:
        return {
            "emailAddress": self.email,
            "messagesTotal": len(self.messages),
            "historyId": str(self.history_id),
        }

    def list_ids(self, query: str | None = None):
        for m in self.messages.values():
            if {"SPAM", "TRASH"} & set(m["labelIds"]):
                continue
            if query == "has:attachment" and m["payload"]["mimeType"] != "multipart/mixed":
                continue
            yield m["id"]

    def get_metadata(self, message_id: str) -> dict | None:
        return self.messages.get(message_id)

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
