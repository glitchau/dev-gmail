"""The unsubscribe helper and saved views (phase 5)."""

import socket
from datetime import UTC, datetime, timedelta

import httpx
import pyotp
import pytest
from sqlalchemy import select

from app import unsubscribe
from app.db import get_sessionmaker
from app.gmail import oauth, sync
from app.models import AdminUser, GmailAccount, Message, Unsubscribe
from app.security import crypto
from app.security.passwords import hash_password
from tests.fake_gmail import FakeGmail, message

PASSWORD = "correct horse battery"


@pytest.fixture
def signed_in(client):
    with get_sessionmaker()() as db:
        db.add(AdminUser(username="matt", password_hash=hash_password(PASSWORD)))
        db.commit()
    csrf = client.post("/api/auth/login", json={"username": "matt", "password": PASSWORD}).json()[
        "csrf_token"
    ]
    secret = client.get("/api/auth/totp/setup").json()["secret"]
    done = client.post(
        "/api/auth/totp", json={"code": pyotp.TOTP(secret).now()}, headers={"X-CSRF-Token": csrf}
    )
    return {"X-CSRF-Token": done.json()["csrf_token"]}


@pytest.fixture
def mailbox(monkeypatch):
    fake = FakeGmail(
        [
            message(
                f"n{i}",
                sender="News <news@shop.example>",
                unsubscribe="<https://shop.example/unsub?u=1>",
                one_click=True,
                days_ago=i,
            )
            for i in range(6)
        ]
        + [message(f"s{i}", days_ago=i) for i in range(6)]  # Seek: a link, no one-click
    )
    monkeypatch.setattr(sync, "make_client", lambda account: fake)
    with get_sessionmaker()() as db:
        db.add(
            GmailAccount(
                email=fake.email, refresh_token_enc=crypto.encrypt("t"), scopes=oauth.SCOPE
            )
        )
        db.commit()
    assert sync.start_sync("full", background=False)
    return fake


def public_dns(monkeypatch, address: str = "93.184.215.14"):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, 1, 6, "", (address, 443))]
    )


def test_one_click_needs_both_headers_and_https():
    both = {
        "list-unsubscribe": "<mailto:u@x.example>, <https://x.example/u>",
        "list-unsubscribe-post": "List-Unsubscribe=One-Click",
    }
    assert unsubscribe.one_click_url(both) == "https://x.example/u"
    assert unsubscribe.one_click_url({"list-unsubscribe": "<https://x.example/u>"}) is None
    assert unsubscribe.one_click_url({**both, "list-unsubscribe": "<http://x.example/u>"}) is None


def test_one_click_post_goes_to_the_checked_address(monkeypatch):
    public_dns(monkeypatch)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    code = unsubscribe.post_one_click(
        "https://x.example/u?id=7", transport=httpx.MockTransport(handler)
    )
    assert code == 200
    request = seen[0]
    assert request.method == "POST"
    assert request.url.host == "93.184.215.14"
    assert request.url.query == b"id=7"
    assert request.headers["host"] == "x.example"
    assert request.content == b"List-Unsubscribe=One-Click"
    assert "cookie" not in request.headers


@pytest.mark.parametrize(
    "url",
    ["http://x.example/u", "https://x.example:8443/u", "https://user@x.example/u"],
)
def test_one_click_refuses_odd_links(url):
    with pytest.raises(unsubscribe.NotAllowed):
        unsubscribe.post_one_click(url)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "100.64.0.1", "::1"])
def test_one_click_refuses_private_addresses(monkeypatch, address):
    public_dns(monkeypatch, address)
    with pytest.raises(unsubscribe.NotAllowed, match="not a public address"):
        unsubscribe.post_one_click("https://x.example/u")


def test_unsubscribe_one_click_then_still_sending(client, signed_in, mailbox, monkeypatch):
    posted: list[str] = []
    monkeypatch.setattr(unsubscribe, "post_one_click", lambda url: posted.append(url) or 200)
    answer = client.post(
        "/api/actions/unsubscribe", json={"from_email": "news@shop.example"}, headers=signed_in
    )
    assert answer.json() == {"method": "one_click", "status": "done", "url": None, "detail": ""}
    assert posted == ["https://shop.example/unsub?u=1"]

    # Mail more than two days after unsubscribing counts as "still sending".
    with get_sessionmaker()() as db:
        row = db.scalar(select(Unsubscribe))
        assert row is not None
        row.created_at = datetime.now(UTC) - timedelta(days=30)
        for m in db.scalars(select(Message).where(Message.from_email == "news@shop.example")):
            m.received_at = datetime.now(UTC) - timedelta(days=1)
        db.commit()
    rows = client.get("/api/analysis/senders").json()
    news = next(r for r in rows if r["key"] == "news@shop.example")
    assert news["unsubscribe_status"] == "done"
    assert news["sent_since"] == 6


def test_unsubscribe_without_one_click_gives_the_link(client, signed_in, mailbox):
    answer = client.post(
        "/api/actions/unsubscribe", json={"from_email": "jobs@seek.com.au"}, headers=signed_in
    ).json()
    assert answer["method"] == "link"
    assert answer["status"] == "opened"
    assert answer["url"] == "https://seek.com.au/unsub?x=1"


def test_a_refused_one_click_offers_the_link(client, signed_in, mailbox, monkeypatch):
    monkeypatch.setattr(unsubscribe, "post_one_click", lambda url: 500)
    answer = client.post(
        "/api/actions/unsubscribe", json={"from_email": "news@shop.example"}, headers=signed_in
    ).json()
    assert answer["status"] == "failed"
    assert answer["url"] == "https://shop.example/unsub?u=1"


def test_saved_views(client, signed_in):
    made = client.post(
        "/api/views",
        json={"kind": "search", "name": "Big  old", "params": {"query": "larger:10M"}},
        headers=signed_in,
    )
    assert made.status_code == 201, made.text
    assert made.json()["name"] == "Big old"
    client.post(
        "/api/views",
        json={"kind": "archive", "name": "Receipts", "params": {"label": "Receipts"}},
        headers=signed_in,
    )
    assert [v["name"] for v in client.get("/api/views?kind=search").json()] == ["Big old"]
    bad = client.post(
        "/api/views",
        json={"kind": "search", "name": "x", "params": {"evil": "1"}},
        headers=signed_in,
    )
    assert bad.status_code == 422
    empty = client.post(
        "/api/views", json={"kind": "archive", "name": "x", "params": {"q": " "}}, headers=signed_in
    )
    assert empty.status_code == 422
    assert client.delete(f"/api/views/{made.json()['id']}", headers=signed_in).status_code == 204
    assert len(client.get("/api/views").json()) == 1
