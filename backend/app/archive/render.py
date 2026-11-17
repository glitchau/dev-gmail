"""Showing an archived email's HTML in the page, safely (D-018).

The HTML is served on its own with a Content-Security-Policy that runs no scripts, loads nothing
from anywhere (remote images would tell the sender it was opened) and sandboxes the document; the
app shows it in a sandboxed <iframe>. Images inside the email (cid:) are embedded as data: URIs.
Links open in a new tab.
"""

import base64
import html
import re
from pathlib import Path
from typing import Any, Protocol

from app.archive import mime


class Email(Protocol):
    """An archived email, or one read from Gmail just now (app.mail.reader)."""

    body_parts: list[dict[str, Any]]
    attachments: Any


HTML_LIMIT = 5 * 1024 * 1024
TEXT_LIMIT = 1024 * 1024
INLINE_IMAGE_LIMIT = 2 * 1024 * 1024
INLINE_TOTAL_LIMIT = 8 * 1024 * 1024

CSP = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:; "
    "form-action 'none'; base-uri 'none'; frame-ancestors 'self'; "
    "sandbox allow-popups allow-popups-to-escape-sandbox"
)
# "Show images" for one email (D-027): remote images over https only; still no scripts.
CSP_IMAGES = CSP.replace("img-src data:;", "img-src data: https:;")
HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "no-referrer",
    "X-DNS-Prefetch-Control": "off",
    "Cache-Control": "no-store",
}
HEADERS_IMAGES = {**HEADERS, "Content-Security-Policy": CSP_IMAGES}

_CID = re.compile(r"""(["'(\s=])cid:([^"')\s>]+)""", re.IGNORECASE)
# Things that can still reach out or move the page even without scripts.
_META_REFRESH = re.compile(r"<meta\b[^>]*http-equiv[^>]*>", re.IGNORECASE)
_LINK = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_BASE = re.compile(r"<base\b[^>]*>", re.IGNORECASE)
_HEAD = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_PLACEHOLDER = "data:image/gif;base64,R0lGODlhAQABAAAAACw="


def body(path: Path, archived: Email, kind: str, limit: int) -> tuple[str, bool] | None:
    part = next((p for p in archived.body_parts if p["type"] == kind), None)
    if part is None:
        return None
    return mime.read_text(path, part, limit)


def html_document(path: Path, archived: Email) -> str:
    """The email's HTML, ready for the sandboxed frame; its text in <pre> if it has no HTML."""
    found = body(path, archived, "html", HTML_LIMIT)
    if found is None:
        text = body(path, archived, "text", TEXT_LIMIT)
        content = html.escape(text[0]) if text else "(This email has no text.)"
        return (
            '<!doctype html><meta charset="utf-8">'
            "<style>html{background:#fff;color:#111}"
            "body{font:14px/1.5 system-ui,sans-serif;margin:16px;white-space:pre-wrap;"
            "word-wrap:break-word}</style>" + content
        )
    markup, cut = found
    markup = _META_REFRESH.sub("", markup)
    markup = _LINK.sub("", markup)
    markup = _BASE.sub("", markup)
    markup = _inline_images(path, archived, markup)
    # Emails are designed for a white page, whatever the app's theme.
    base = (
        '<base target="_blank"><meta name="color-scheme" content="light">'
        "<style>html{background:#fff;color:#111}</style>"
    )
    if _HEAD.search(markup):
        markup = _HEAD.sub(lambda m: m.group(0) + base, markup, count=1)
    else:
        markup = base + markup
    if cut:
        markup += "<p><em>(Cut short here: download the .eml to see all of it.)</em></p>"
    return markup


def _inline_images(path: Path, archived: Email, markup: str) -> str:
    by_cid = {a.content_id.lower(): a for a in archived.attachments if a.content_id}
    cache: dict[str, str] = {}
    total = 0

    def replace(match: re.Match) -> str:
        nonlocal total
        cid = match.group(2).lower()
        if cid not in cache:
            attachment = by_cid.get(cid)
            uri = _PLACEHOLDER
            if (
                attachment is not None
                and attachment.content_type.startswith("image/")
                and attachment.size_bytes <= INLINE_IMAGE_LIMIT
                and total + attachment.size_bytes <= INLINE_TOTAL_LIMIT
            ):
                data = b"".join(
                    mime.decoded(
                        path, attachment.offset_start, attachment.offset_end, attachment.encoding
                    )
                )
                total += len(data)
                kind = re.sub(r"[^a-z0-9.+/-]", "", attachment.content_type)
                uri = f"data:{kind};base64,{base64.b64encode(data).decode()}"
            cache[cid] = uri
        return match.group(1) + cache[cid]

    return _CID.sub(replace, markup)
