"""The public home page, privacy policy and terms (D-044, D-047): readable without signing in,
and describing the site they are served from."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app
from app.pages import NO_CONTACT, PUBLIC_PAGES

PUBLIC = Path(__file__).resolve().parents[2] / "frontend" / "public"


def test_every_public_page_has_its_file():
    for name in PUBLIC_PAGES:
        html = (PUBLIC / f"{name}.html").read_text(encoding="utf-8")
        assert "<script" not in html  # plain HTML: Google's checks read it without JavaScript
        assert 'href="/privacy"' in html or name == "privacy"
        # Every copy describes itself (D-047): no fixed site name or contact.
        assert "{{SITE}}" in html and "{{CONTACT}}" in html
        assert ".dev" not in html


def test_the_privacy_policy_states_limited_use():
    html = (PUBLIC / "privacy.html").read_text(encoding="utf-8")
    assert "Limited Use" in html and "gmail.modify" in html


@pytest.fixture
def served(tmp_path, monkeypatch):
    """The app serving a built frontend whose pages show their placeholders."""
    (tmp_path / "index.html").write_text("<p>the app</p>", encoding="utf-8")
    for name in PUBLIC_PAGES:
        (tmp_path / f"{name}.html").write_text(
            f"<h1>{name} page</h1><p>{{{{SITE}}}}</p><p>{{{{CONTACT}}}}</p>", encoding="utf-8"
        )
    settings = get_settings()
    monkeypatch.setattr(settings, "frontend_dist", tmp_path)
    return settings


def test_public_pages_are_served_without_signing_in(served):
    client = TestClient(create_app())
    for name in PUBLIC_PAGES:
        for path in (f"/{name}", f"/{name}.html"):
            page = client.get(path)
            assert page.status_code == 200 and f"{name} page" in page.text
            assert page.headers["content-type"].startswith("text/html")
            assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
            assert "{{" not in page.text
    # Every other path is still the app, which asks to sign in.
    assert client.get("/settings").text == "<p>the app</p>"
    assert client.get("/privacy/x").text == "<p>the app</p>"


def test_pages_name_this_site_and_its_contact(served, monkeypatch):
    client = TestClient(create_app())
    monkeypatch.setattr(served, "public_url", "")
    monkeypatch.setattr(served, "contact_url", "")
    page = client.get("/privacy").text
    assert "<p>testserver</p>" in page and NO_CONTACT in page

    monkeypatch.setattr(served, "public_url", "https://mail.example.com")
    monkeypatch.setattr(served, "contact_url", "mailto:owner@example.com")
    page = client.get("/privacy").text
    assert "<p>mail.example.com</p>" in page
    assert '<a href="mailto:owner@example.com">owner@example.com</a>' in page

    monkeypatch.setattr(served, "contact_url", "https://example.com/<b>")
    page = client.get("/terms").text
    assert '<a href="https://example.com/&lt;b&gt;">example.com/&lt;b&gt;</a>' in page

    monkeypatch.setattr(served, "contact_url", "javascript:alert(1)")
    assert NO_CONTACT in client.get("/about").text
