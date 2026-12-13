"""The public pages (D-044, D-047): frontend/public/{about,privacy,terms}.html, readable without
signing in, filled in with this site's own address and contact so every copy of the app
describes itself, not the author's site.

Placeholders in the files: {{SITE}} (the site's host name) and {{CONTACT}} (a sentence ending,
with a link when CONTACT_URL is set).
"""

from html import escape
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import HTMLResponse

from app.config import get_settings

# The app's home page, privacy policy and terms, which Google's OAuth consent screen links to.
PUBLIC_PAGES = frozenset({"about", "privacy", "terms"})

NO_CONTACT = (
    "the person who runs this website, at the support email address Google shows when you connect"
)


def page_name(path: str) -> str | None:
    """The public page a path asks for (`privacy` or `privacy.html`), else None."""
    name = path.removesuffix(".html")
    return name if name in PUBLIC_PAGES else None


def site_host(request: Request) -> str:
    public_url = get_settings().public_url
    return urlparse(public_url).hostname or request.url.hostname or "this website"


def contact_html() -> str:
    """CONTACT_URL as a link (mailto: or https:), or where to find the operator without one."""
    url = get_settings().contact_url.strip()
    if not url.lower().startswith(("mailto:", "https://", "http://")):
        return escape(NO_CONTACT)
    shown = url.split(":", 1)[1].removeprefix("//").rstrip("/")
    return f'<a href="{escape(url)}">{escape(shown)}</a>'


def render(dist: Path, name: str, request: Request) -> HTMLResponse | None:
    """The page with this site's details, or None when the frontend isn't built."""
    path = dist / f"{name}.html"
    if not path.is_file():
        return None
    html = path.read_text(encoding="utf-8")
    html = html.replace("{{SITE}}", escape(site_host(request))).replace(
        "{{CONTACT}}", contact_html()
    )
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})
