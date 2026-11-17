"""The start of an email's text, for the local model (D-021): from Gmail's format=full payload.

Plain text if the email has it, else its HTML without tags, scripts and styles. Attachments are
skipped. Nothing here is stored: it goes to the worker and is forgotten.
"""

import base64
import re
from html.parser import HTMLParser

MAX_DEPTH = 20
_SPACE = re.compile(r"[ \t\r\f\v]+")
_LINES = re.compile(r"\n\s*\n+")
_CHARSET = re.compile(r'charset="?([A-Za-z0-9._-]+)"?', re.IGNORECASE)


class _Text(HTMLParser):
    SKIP = {"script", "style", "head", "title"}
    BREAK = {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "td"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BREAK:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BREAK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.out.append(data)


def html_to_text(markup: str) -> str:
    parser = _Text()
    try:
        parser.feed(markup)
        parser.close()
    except Exception:  # noqa: BLE001, S110 - broken HTML: whatever was read so far
        pass
    return "".join(parser.out)


def _decode(part: dict) -> str:
    data = part.get("body", {}).get("data")
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    charset = "utf-8"
    for header in part.get("headers", []) or []:
        if header.get("name", "").lower() == "content-type":
            found = _CHARSET.search(header.get("value", ""))
            if found:
                charset = found.group(1)
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def tidy(text: str) -> str:
    text = _SPACE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    return _LINES.sub("\n\n", text).strip()


def body_text(payload: dict, limit: int = 2000) -> str:
    """At most `limit` characters of the email's own text."""
    plain: list[str] = []
    html: list[str] = []

    def walk(part: dict, depth: int) -> None:
        if depth > MAX_DEPTH or part.get("filename"):
            return
        mime = part.get("mimeType", "")
        if mime == "text/plain":
            plain.append(_decode(part))
        elif mime == "text/html":
            html.append(_decode(part))
        for child in part.get("parts", []) or []:
            walk(child, depth + 1)

    walk(payload, 0)
    text = "\n".join(p for p in plain if p.strip()) or html_to_text("\n".join(html))
    return tidy(text)[:limit]
