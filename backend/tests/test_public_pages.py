"""The public home page, privacy policy and terms (D-044): readable without signing in."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import PUBLIC_PAGES, create_app

PUBLIC = Path(__file__).resolve().parents[2] / "frontend" / "public"


def test_every_public_page_has_its_file():
    for name in PUBLIC_PAGES:
        html = (PUBLIC / f"{name}.html").read_text(encoding="utf-8")
        assert "<script" not in html  # plain HTML: Google's checks read it without JavaScript
        assert 'href="/privacy"' in html or name == "privacy"


def test_the_privacy_policy_states_limited_use():
    html = (PUBLIC / "privacy.html").read_text(encoding="utf-8")
    assert "Limited Use" in html and "gmail.modify" in html


def test_public_pages_are_served_without_signing_in(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<p>the app</p>", encoding="utf-8")
    for name in PUBLIC_PAGES:
        (tmp_path / f"{name}.html").write_text(f"<h1>{name} page</h1>", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "frontend_dist", tmp_path)
    client = TestClient(create_app())

    for name in PUBLIC_PAGES:
        page = client.get(f"/{name}")
        assert page.status_code == 200 and f"{name} page" in page.text
        assert page.headers["content-type"].startswith("text/html")
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    # Every other path is still the app, which asks to sign in.
    assert client.get("/settings").text == "<p>the app</p>"
    assert client.get("/privacy/x").text == "<p>the app</p>"
