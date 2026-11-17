"""Unsubscribing (D-024): RFC 8058 one-click from the server where the sender offers it.

A sender that sends `List-Unsubscribe-Post: List-Unsubscribe=One-Click` with an https link is
asking for exactly one POST of `List-Unsubscribe=One-Click` to that link: no page, no cookies.
The server does that POST and nothing else (no mail is sent anywhere). Because the address comes
from an email, it must be https, on the normal port, and every address its name resolves to must
be public; the POST goes to the checked address (so DNS can't change in between), follows no
redirects and gives up after 10 seconds. Anything else is left to the owner's own browser.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from app.gmail.parse import unsubscribe_link

TIMEOUT = 10.0
USER_AGENT = "MailTidy-Unsubscribe/1.0"


class NotAllowed(Exception):
    """The link can't safely be called from the server."""


def headers_of(message: dict) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in message.get("payload", {}).get("headers", [])}


def one_click_url(headers: dict[str, str]) -> str | None:
    """The https link to POST to, if the sender offers one-click unsubscribe (RFC 8058)."""
    post = headers.get("list-unsubscribe-post", "").replace(" ", "").lower()
    if post != "list-unsubscribe=one-click":
        return None
    link = unsubscribe_link(headers.get("list-unsubscribe"))
    return link if link and link.lower().startswith("https://") else None


def _public_address(host: str) -> str:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise NotAllowed(f"{host} could not be found.") from exc
    addresses = {info[4][0] for info in infos}
    if not addresses:
        raise NotAllowed(f"{host} could not be found.")
    for address in addresses:
        if not ipaddress.ip_address(address.split("%")[0]).is_global:
            raise NotAllowed(f"{host} is not a public address.")
    return sorted(addresses)[0]


def post_one_click(url: str, transport: httpx.BaseTransport | None = None) -> int:
    """Do the one POST. Returns the HTTP status; raises NotAllowed for links it won't call."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.port not in (None, 443):
        raise NotAllowed("Only https links on the normal port are called from the server.")
    if parts.username or parts.password:
        raise NotAllowed("Links with a user name are not called.")
    host = parts.hostname
    address = _public_address(host)
    # Connect to the checked address, but present the real name (TLS and Host).
    ip_host = f"[{address}]" if ":" in address else address
    target = parts._replace(netloc=ip_host).geturl()
    with httpx.Client(
        timeout=TIMEOUT, follow_redirects=False, transport=transport, trust_env=False
    ) as client:
        response = client.post(
            target,
            content=b"List-Unsubscribe=One-Click",
            headers={
                "Host": host,
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": USER_AGENT,
            },
            extensions={"sni_hostname": host},
        )
    return response.status_code
