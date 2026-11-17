"""Reading an archived .eml without loading it into memory (D-017).

`scan` walks the file once, line by line, and records where each part's body is (byte offsets)
and what it is: the text and HTML bodies, and every attachment. Attachments are never written out
separately; `decoded` turns a part's bytes back into the file on download. Memory use stays a few
lines plus the headers, whatever the size of the email (the container has 256 MB, D-003).
"""

import binascii
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage, Message
from email.parser import BytesHeaderParser
from email.utils import getaddresses, parseaddr
from pathlib import Path

MAX_DEPTH = 20
MAX_HEADER_BYTES = 1_000_000
CHUNK = 64 * 1024
_NOT_BASE64 = re.compile(rb"[^A-Za-z0-9+/=]")


@dataclass
class Part:
    content_type: str
    encoding: str
    start: int
    end: int
    charset: str = ""
    filename: str = ""
    disposition: str = ""
    content_id: str = ""

    @property
    def is_body(self) -> bool:
        """A text or HTML body rather than an attachment."""
        return (
            self.content_type in ("text/plain", "text/html")
            and self.disposition != "attachment"
            and not self.filename
        )

    @property
    def estimated_size(self) -> int:
        size = self.end - self.start
        return size * 3 // 4 if self.encoding == "base64" else size


@dataclass
class Structure:
    from_name: str = ""
    from_email: str = ""
    to: str = ""
    cc: str = ""
    subject: str = ""
    parts: list[Part] = field(default_factory=list)

    def body(self, kind: str) -> Part | None:
        """The first text/plain ("text") or text/html ("html") body."""
        wanted = "text/plain" if kind == "text" else "text/html"
        return next((p for p in self.parts if p.is_body and p.content_type == wanted), None)

    @property
    def attachments(self) -> list[Part]:
        return [p for p in self.parts if not p.is_body]


class _Reader:
    """Lines of a binary file, with the offset each starts at, and one line of push-back."""

    def __init__(self, f) -> None:
        self.f = f
        self.pos = 0
        self._back: tuple[int, bytes] | None = None

    def readline(self) -> tuple[int, bytes]:
        if self._back is not None:
            item, self._back = self._back, None
            self.pos = item[0] + len(item[1])
            return item
        start = self.pos
        line = self.f.readline()
        self.pos += len(line)
        return start, line

    def unread(self, item: tuple[int, bytes]) -> None:
        self._back = item
        self.pos = item[0]


def _boundary(line: bytes, stack: list[bytes]) -> tuple[bytes, bool] | None:
    """(boundary, is_closing) when the line is a boundary of an open multipart."""
    if not line.startswith(b"--"):
        return None
    text = line.rstrip()
    for b in reversed(stack):
        if text == b"--" + b:
            return b, False
        if text == b"--" + b + b"--":
            return b, True
    return None


def _headers(reader: _Reader, stack: list[bytes]) -> bytes:
    """Header lines up to the blank line that ends them (or a boundary, if malformed)."""
    lines: list[bytes] = []
    size = 0
    while True:
        item = reader.readline()
        line = item[1]
        if not line or line in (b"\r\n", b"\n"):
            return b"".join(lines)
        if _boundary(line, stack):
            reader.unread(item)
            return b"".join(lines)
        size += len(line)
        if size > MAX_HEADER_BYTES:
            raise ValueError("headers too long")
        lines.append(line)


def _parse_headers(raw: bytes) -> Message:
    try:
        return BytesHeaderParser(policy=policy.default).parsebytes(raw)
    except Exception:  # noqa: BLE001 - odd headers: fall back to the lenient parser
        return BytesHeaderParser(policy=policy.compat32).parsebytes(raw)


def _text(value: object) -> str:
    try:
        return str(value or "")
    except Exception:  # noqa: BLE001 - an undecodable header shows as empty
        return ""


def _leaf(headers: Message, start: int, end: int) -> Part:
    def safe(fn, default=""):
        try:
            return fn() or default
        except Exception:  # noqa: BLE001
            return default

    return Part(
        content_type=safe(headers.get_content_type, "text/plain").lower()[:200],
        encoding=_text(headers.get("content-transfer-encoding", "7bit")).strip().lower()[:32]
        or "7bit",
        start=start,
        end=end,
        charset=safe(headers.get_content_charset),
        filename=safe(headers.get_filename)[:500],
        disposition=safe(headers.get_content_disposition),
        content_id=_text(headers.get("content-id", "")).strip().strip("<>")[:300],
    )


def _skip_to_boundary(reader: _Reader, stack: list[bytes]) -> tuple[bytes, bool] | None:
    while True:
        _, line = reader.readline()
        if not line:
            return None
        hit = _boundary(line, stack)
        if hit:
            return hit


def _body(
    reader: _Reader, headers: Message, stack: list[bytes], parts: list[Part], depth: int
) -> tuple[bytes, bool] | None:
    """Read one entity's body. Returns the boundary line that ended it, or None at the end."""
    boundary = None
    if headers.get_content_maintype() == "multipart" and depth < MAX_DEPTH:
        boundary = headers.get_param("boundary")
    if isinstance(boundary, str) and boundary:
        own = boundary.encode("utf-8", "replace")
        inner = [*stack, own]
        hit = _skip_to_boundary(reader, inner)  # the preamble
        while hit is not None and hit[0] == own and not hit[1]:
            child = _parse_headers(_headers(reader, inner))
            hit = _body(reader, child, inner, parts, depth + 1)
        if hit is not None and hit[0] == own:  # closed: the epilogue runs to an outer boundary
            return _skip_to_boundary(reader, stack) if stack else None
        return hit

    start = reader.pos
    end = start
    while True:
        line_start, line = reader.readline()
        if not line:
            parts.append(_leaf(headers, start, reader.pos))
            return None
        hit = _boundary(line, stack)
        if hit:
            # The line break before a boundary belongs to the boundary (RFC 2046).
            parts.append(_leaf(headers, start, max(start, end)))
            return hit
        end = line_start + len(line.rstrip(b"\r\n"))


def scan(path: Path) -> Structure:
    """The headers the archive shows and where every part is, in one pass over the file."""
    with path.open("rb") as f:
        reader = _Reader(f)
        headers = _parse_headers(_headers(reader, []))
        parts: list[Part] = []
        _body(reader, headers, [], parts, 0)
    name, address = parseaddr(_text(headers.get("from", "")))
    return Structure(
        from_name=name[:300],
        from_email=address.strip().lower()[:320],
        to=_addresses(headers, "to"),
        cc=_addresses(headers, "cc"),
        subject=_text(headers.get("subject", ""))[:1000],
        parts=parts,
    )


def _addresses(headers: Message | EmailMessage, name: str) -> str:
    values = [_text(v) for v in headers.get_all(name, []) or []]
    pairs = getaddresses(values)
    return ", ".join(f"{n} <{a}>" if n else a for n, a in pairs if a)[:5000]


def decoded(path: Path, start: int, end: int, encoding: str) -> Iterator[bytes]:
    """A part's content as it was before it was encoded for e-mail, in pieces."""
    with path.open("rb") as f:
        f.seek(start)
        remaining = end - start
        if encoding == "base64":
            carry = b""
            while remaining > 0:
                data = f.read(min(CHUNK, remaining))
                if not data:
                    break
                remaining -= len(data)
                data = carry + _NOT_BASE64.sub(b"", data)
                cut = len(data) - len(data) % 4
                carry = data[cut:]
                if cut:
                    yield _b64(data[:cut])
            if len(carry) > 1:
                yield _b64(carry + b"=" * (-len(carry) % 4))
        elif encoding == "quoted-printable":
            while remaining > 0:
                line = f.readline(min(CHUNK, remaining))
                if not line:
                    break
                remaining -= len(line)
                yield binascii.a2b_qp(line)
        else:
            while remaining > 0:
                data = f.read(min(CHUNK, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data


def _b64(data: bytes) -> bytes:
    try:
        return binascii.a2b_base64(data)
    except binascii.Error:
        return b""


def read_text(path: Path, part: dict, limit: int) -> tuple[str, bool]:
    """A text or HTML body as text (at most `limit` bytes of it), and whether it was cut short."""
    out = bytearray()
    cut = False
    for chunk in decoded(path, part["start"], part["end"], part["encoding"]):
        out += chunk
        if len(out) > limit:
            del out[limit:]
            cut = True
            break
    charset = part.get("charset") or "utf-8"
    try:
        return out.decode(charset, errors="replace"), cut
    except LookupError:
        return out.decode("utf-8", errors="replace"), cut
