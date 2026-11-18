"""Gmail API message metadata -> a `messages` row."""

import re
from datetime import UTC, datetime
from email.header import decode_header, make_header
from email.utils import getaddresses, parseaddr

EXCLUDED_LABELS = {"SPAM", "TRASH"}
CATEGORIES = {
    "CATEGORY_PERSONAL": "primary",
    "CATEGORY_SOCIAL": "social",
    "CATEGORY_PROMOTIONS": "promotions",
    "CATEGORY_UPDATES": "updates",
    "CATEGORY_FORUMS": "forums",
}


def _decode(value: str) -> str:
    """RFC 2047 encoded words (=?utf-8?...?=) to text."""
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, LookupError):
        return value


MAX_RECIPIENTS = 100


def recipients_of(headers: dict[str, str]) -> list[str]:
    """To, Cc and Bcc addresses, lower case, each once, in order (at most MAX_RECIPIENTS)."""
    values = [headers[k] for k in ("to", "cc", "bcc") if headers.get(k)]
    out: list[str] = []
    for _, address in getaddresses(values):
        address = address.strip().lower()[:320]
        if "@" in address and address not in out:
            out.append(address)
        if len(out) >= MAX_RECIPIENTS:
            break
    return out


def parse_metadata(message: dict, attachment_ids: set[str] | None = None) -> dict | None:
    """The row's fields, or None when the message is in Spam or the Bin (D-010)."""
    labels: list[str] = message.get("labelIds", [])
    if EXCLUDED_LABELS & set(labels):
        return None
    payload = message.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    name, address = parseaddr(headers.get("from", ""))
    address = address.strip().lower()[:320]
    domain = address.rsplit("@", 1)[1] if "@" in address else ""
    category = next((CATEGORIES[label] for label in labels if label in CATEGORIES), "primary")
    if attachment_ids is not None:
        has_attachments = message["id"] in attachment_ids
    else:
        has_attachments = payload.get("mimeType", "") == "multipart/mixed"
    recipients = recipients_of(headers)
    return {
        "gmail_id": message["id"],
        "thread_id": message.get("threadId", message["id"]),
        "from_name": _decode(name)[:300],
        "from_email": address,
        "from_domain": domain[:255],
        "subject": _decode(headers.get("subject", ""))[:1000],
        "received_at": datetime.fromtimestamp(int(message["internalDate"]) / 1000, UTC),
        "size_bytes": int(message.get("sizeEstimate", 0)),
        "label_ids": labels,
        "category": category,
        "is_unread": "UNREAD" in labels,
        "is_starred": "STARRED" in labels,
        "is_important": "IMPORTANT" in labels,
        "has_attachments": has_attachments,
        "list_unsubscribe": headers.get("list-unsubscribe") or None,
        "is_sent": "SENT" in labels,
        "recipients": recipients,
        "recipient_domains": list(dict.fromkeys(r.rsplit("@", 1)[1] for r in recipients)),
    }


_LINK = re.compile(r"<([^>]+)>")


def unsubscribe_link(header: str | None) -> str | None:
    """The best link in a List-Unsubscribe header: https first, then mailto. Nothing else."""
    if not header:
        return None
    links = [link.strip() for link in _LINK.findall(header)]
    for scheme in ("https://", "mailto:"):
        for link in links:
            if link.lower().startswith(scheme):
                return link
    return None
