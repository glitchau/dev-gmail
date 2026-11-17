"""AI categories (phase 5): the text the model sees, the worker's queue and key, rules."""

import base64
import json
from datetime import UTC, datetime, timedelta

import httpx
import pyotp
import pytest
from sqlalchemy import select

from app import preferences
from app.categories import service
from app.categories.text import body_text, html_to_text
from app.db import get_sessionmaker
from app.gmail import oauth, sync
from app.models import AdminUser, Category, Classification, GmailAccount
from app.rules.definition import RuleDefinition, definition_hash
from app.security import crypto
from app.security.passwords import hash_password
from app.worker.__main__ import Config, classify, run_batch
from tests.fake_gmail import FakeGmail, message

PASSWORD = "correct horse battery"


def _b64(text: str, charset: str = "utf-8") -> str:
    return base64.urlsafe_b64encode(text.encode(charset)).decode()


@pytest.fixture(autouse=True)
def starter_list():
    """The migration seeds the list, but every test empties the tables."""
    service._leases.clear()
    with get_sessionmaker()() as db:
        for i, (k, n, h) in enumerate(service.STARTER):
            db.add(Category(key=k, name=n, hint=h, position=i))
        db.commit()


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
            message("old", subject="Jobs for you", days_ago=30, text="Senior developer roles"),
            message("new", subject="Your bill", days_ago=1, text="Amount due $214"),
            message("mid", subject="Dinner?", days_ago=10, text="Free Saturday?"),
        ]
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


@pytest.fixture
def worker(client, signed_in):
    token = client.post("/api/categories/token", headers=signed_in).json()["token"]
    return {"Authorization": f"Bearer {token}"}


# --- the text the model sees ------------------------------------------------------------------


def test_body_text_prefers_plain_and_skips_attachments():
    payload = {
        "mimeType": "multipart/mixed",
        "parts": [
            {
                "mimeType": "multipart/alternative",
                "parts": [
                    {"mimeType": "text/plain", "body": {"data": _b64("Hello   there\n\n\n\nBye")}},
                    {"mimeType": "text/html", "body": {"data": _b64("<p>Hello</p>")}},
                ],
            },
            {"mimeType": "text/plain", "filename": "notes.txt", "body": {"data": _b64("secret")}},
        ],
    }
    assert body_text(payload) == "Hello there\n\nBye"
    assert body_text(payload, limit=5) == "Hello"


def test_body_text_falls_back_to_html_without_scripts_and_reads_charsets():
    html = "<html><head><style>p{}</style></head><body><p>Caf\xe9</p><script>x()</script>Ok</body>"
    payload = {
        "mimeType": "text/html",
        "headers": [{"name": "Content-Type", "value": 'text/html; charset="iso-8859-1"'}],
        "body": {"data": _b64(html, "latin-1")},
    }
    assert body_text(payload) == "Café\nOk"
    assert html_to_text("<b>broken <i>html") == "broken html"


# --- the worker's queue -----------------------------------------------------------------------


def test_worker_needs_its_key(client, signed_in, mailbox):
    assert client.post("/api/worker/claim", json={}).status_code == 401
    bad = {"Authorization": "Bearer mtw_nope"}
    assert client.post("/api/worker/claim", json={}, headers=bad).status_code == 401
    # The admin's cookie is not a worker key either.
    assert client.post("/api/worker/claim", json={}, headers=signed_in).status_code == 401


def test_claim_gives_newest_first_with_text_and_results_are_stored(client, worker, mailbox):
    claim = client.post("/api/worker/claim", json={"limit": 2}, headers=worker).json()
    assert [i["gmail_id"] for i in claim["items"]] == ["new", "mid"]
    assert claim["items"][0]["body"] == "Amount due $214"
    assert [c["key"] for c in claim["categories"]][:2] == ["job-advert", "newsletter"]
    # Leased: a second worker call gets the rest, not the same ones.
    again = client.post("/api/worker/claim", json={"limit": 5}, headers=worker).json()
    assert [i["gmail_id"] for i in again["items"]] == ["old"]

    sent = client.post(
        "/api/worker/results",
        json={
            "version": claim["version"],
            "model": "qwen2.5:7b",
            "results": [
                {"gmail_id": "new", "category": "bill", "confidence": 0.9},
                {"gmail_id": "mid", "category": "made-up", "confidence": 0.7},
            ],
        },
        headers=worker,
    )
    assert sent.json() == {"stored": 2}
    with get_sessionmaker()() as db:
        rows = {c.gmail_id: c for c in db.scalars(select(Classification))}
    assert rows["new"].category == "bill"
    assert rows["mid"].category == "other"  # not in the list


def test_a_changed_list_refuses_old_answers_and_starts_again(client, signed_in, worker, mailbox):
    claim = client.post("/api/worker/claim", json={"limit": 3}, headers=worker).json()
    client.post(
        "/api/worker/results",
        json={
            "version": claim["version"],
            "results": [{"gmail_id": "new", "category": "bill", "confidence": 0.9}],
        },
        headers=worker,
    )
    status = client.get("/api/categories").json()
    assert status["classified"] == 1
    assert status["remaining"] == 2

    changed = client.put(
        "/api/categories",
        json={"categories": [{"name": "Bill", "hint": "to pay"}, {"name": "Job advert"}]},
        headers=signed_in,
    )
    assert changed.status_code == 200, changed.text
    assert [c["key"] for c in changed.json()["categories"]] == ["bill", "job-advert"]
    assert changed.json()["remaining"] == 3  # everything again

    stale = client.post(
        "/api/worker/results",
        json={
            "version": claim["version"],
            "results": [{"gmail_id": "mid", "category": "personal", "confidence": 0.9}],
        },
        headers=worker,
    )
    assert stale.status_code == 409


def test_category_list_rules(client, signed_in):
    dup = client.put(
        "/api/categories",
        json={"categories": [{"name": "Bills"}, {"key": "bills", "name": "More bills"}]},
        headers=signed_in,
    )
    assert dup.status_code == 422
    other = client.put(
        "/api/categories", json={"categories": [{"name": "Other"}]}, headers=signed_in
    )
    assert other.status_code == 422


def test_a_new_key_replaces_the_old_one(client, signed_in, worker, mailbox):
    client.post("/api/categories/token", headers=signed_in)
    assert client.post("/api/worker/claim", json={}, headers=worker).status_code == 401


def test_analysis_by_category(client, signed_in, worker, mailbox):
    version = client.get("/api/categories").json()["version"]
    client.post(
        "/api/worker/results",
        json={
            "version": version,
            "results": [{"gmail_id": "new", "category": "bill", "confidence": 0.9}],
        },
        headers=worker,
    )
    buckets = {b["key"]: b for b in client.get("/api/analysis/categories").json()}
    assert buckets["bill"]["count"] == 1
    assert buckets["bill"]["name"] == "Bill"
    assert buckets["__none__"]["count"] == 2


# --- rules ------------------------------------------------------------------------------------


def test_rules_without_a_category_keep_their_hash():
    defn = RuleDefinition.model_validate(
        {"conditions": {"senders": ["seek.com.au"]}, "actions": ["trash"]}
    )
    old = defn.model_dump(mode="json")
    old.pop("archive_mode")
    old["conditions"].pop("ai_category")
    old["conditions"].pop("ai_min_confidence")
    import hashlib

    expected = hashlib.sha256(
        json.dumps(old, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert definition_hash(defn) == expected


def test_a_category_rule_matches_only_confident_answers(client, signed_in, worker, mailbox):
    version = client.get("/api/categories").json()["version"]
    client.post(
        "/api/worker/results",
        json={
            "version": version,
            "results": [
                {"gmail_id": "old", "category": "job-advert", "confidence": 0.9},
                {"gmail_id": "mid", "category": "job-advert", "confidence": 0.6},
            ],
        },
        headers=worker,
    )
    rule = client.post(
        "/api/rules",
        json={
            "name": "AI job adverts",
            "definition": {
                "conditions": {"ai_category": "job-advert", "ai_min_confidence": 0.8},
                "actions": ["mark_read"],
            },
        },
        headers=signed_in,
    )
    assert rule.status_code == 201, rule.text
    preview = client.post(f"/api/rules/{rule.json()['id']}/preview", headers=signed_in).json()
    assert preview["matched"] == 1
    assert [i["gmail_id"] for i in preview["items"]] == ["old"]


# --- the worker program -----------------------------------------------------------------------


def test_worker_batch_asks_ollama_and_sends_answers():
    calls: list[tuple[str, dict]] = []

    def site(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        calls.append((request.url.path, body))
        if request.url.path == "/api/worker/claim":
            return httpx.Response(
                200,
                json={
                    "version": "v1",
                    "categories": [{"key": "bill", "name": "Bill", "hint": "to pay"}],
                    "items": [
                        {
                            "gmail_id": "m1",
                            "from_name": "Power",
                            "from_email": "bills@power.example",
                            "subject": "Your bill",
                            "snippet": "Amount due",
                            "body": "Pay $10",
                        }
                    ],
                },
            )
        return httpx.Response(200, json={"stored": 1})

    def ollama(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(("ollama", body))
        assert body["format"]["properties"]["category"]["enum"] == ["bill", "other"]
        assert "Pay $10" in body["messages"][1]["content"]
        return httpx.Response(
            200, json={"message": {"content": '{"category": "bill", "confidence": 0.93}'}}
        )

    config = Config(site_url="https://site.example", token="mtw_x")
    with (
        httpx.Client(base_url=config.site_url, transport=httpx.MockTransport(site)) as s,
        httpx.Client(transport=httpx.MockTransport(ollama)) as o,
    ):
        assert run_batch(s, o, config) == 1
    sent = calls[-1]
    assert sent[0] == "/api/worker/results"
    assert sent[1]["results"] == [{"gmail_id": "m1", "category": "bill", "confidence": 0.93}]


def test_worker_treats_a_strange_answer_as_other():
    def ollama(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "not json"}})

    item = {
        "gmail_id": "m1",
        "from_name": "",
        "from_email": "a@b.example",
        "subject": "Hi",
        "snippet": "",
        "body": "",
    }
    with httpx.Client(transport=httpx.MockTransport(ollama)) as o:
        answer = classify(o, Config(site_url="x", token="x"), [], item)
    assert answer == {"gmail_id": "m1", "category": "other", "confidence": 0.0}


# --- pausing (D-036) -------------------------------------------------------------------------


def test_ai_categories_pause_for_a_time_until_resumed_or_outside_hours(
    client,
    signed_in,
    mailbox,
    worker,
):
    claim = lambda: client.post("/api/worker/claim", json={"limit": 2}, headers=worker).json()  # noqa: E731
    assert len(claim()["items"]) == 2 and claim()["paused"] is None

    later = datetime.now(UTC) + timedelta(hours=1)
    out = client.post("/api/categories/pause", json={"until": later.isoformat()},
                      headers=signed_in).json()  # fmt: skip
    assert out["pause"]["paused"] == "until"
    assert claim() == {**claim(), "items": [], "paused": "until"}

    out = client.post("/api/categories/pause", json={"indefinitely": True},
                      headers=signed_in).json()  # fmt: skip
    assert out["pause"]["paused"] == "paused" and out["pause"]["resumes_at"] is None
    bad = client.post("/api/categories/pause", json={}, headers=signed_in)
    assert bad.status_code == 422

    out = client.post("/api/categories/resume", headers=signed_in).json()
    assert out["pause"]["paused"] is None and claim()["paused"] is None

    # Only from 22:00 to 07:00 in Sydney: closed at 12:00 there, open at 23:30.
    hours = {"enabled": True, "start": "22:00", "end": "07:00", "tz": "Australia/Sydney"}
    assert client.put("/api/categories/hours", json=hours, headers=signed_in).status_code == 200
    bad_zone = client.put("/api/categories/hours", json={**hours, "tz": "Mars/Base"},
                          headers=signed_in)  # fmt: skip
    assert bad_zone.status_code == 422
    sydney = preferences.zone("Australia/Sydney")
    noon = datetime(2026, 11, 18, 12, 0, tzinfo=sydney)
    with get_sessionmaker()() as db:
        why, opens = preferences.ai_paused(db, noon)
        assert why == "hours" and opens == datetime(2026, 11, 18, 22, 0, tzinfo=sydney)
        assert preferences.ai_paused(db, noon.replace(hour=23, minute=30)) == (None, None)
        assert preferences.ai_paused(db, noon.replace(hour=6, minute=59)) == (None, None)
