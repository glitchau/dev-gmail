# ruff: noqa: F811 - signed_in is the fixture imported from test_gmail
"""Bin all of a sender's mail except what the owner keeps (D-040)."""

import pytest

from app.categories import service as categories
from app.db import get_sessionmaker
from app.models import Classification
from tests.fake_gmail import FakeGmail, message
from tests.test_gmail import connect, signed_in  # noqa: F401

SHOP = "Shop <news@shop.example>"
PROMO = ("INBOX", "CATEGORY_PROMOTIONS")


@pytest.fixture
def mailbox():
    # BASE_TIME_MS is 2023-11-14: days_ago 0 / 30 / 400 / 800.
    return FakeGmail(
        [
            message("p1", sender=SHOP, labels=PROMO, days_ago=0, size=1_000),
            message("p2", sender=SHOP, labels=PROMO, days_ago=30, size=2_000),
            message("p3", sender=SHOP, labels=PROMO, days_ago=800, size=3_000),
            message("u1", sender=SHOP, labels=("INBOX", "CATEGORY_UPDATES"), days_ago=400,
                    size=4_000),
            message("r1", sender=SHOP, labels=("INBOX", "CATEGORY_PERSONAL"), days_ago=400,
                    size=5_000),
            message("s1", sender=SHOP, labels=("INBOX", "STARRED", "CATEGORY_PROMOTIONS")),
            message("x1"),  # someone else
        ]
    )  # fmt: skip


def classify(**by_id: str) -> None:
    with get_sessionmaker()() as db:
        version = categories.current_version(db)
        for gmail_id, key in by_id.items():
            db.add(Classification(gmail_id=gmail_id, category=key, confidence=0.9,
                                  list_version=version))  # fmt: skip
        db.commit()


def preview(client, headers, keep: dict) -> dict:
    body = {"sender": "news@shop.example", "keep": keep}
    response = client.post("/api/mail/actions/preview", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_breakdown_of_a_senders_mail(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    classify(r1="receipt", u1="receipt", p1="promotion")
    data = client.get("/api/analysis/sender-breakdown", params={"sender": "News@Shop.example"})
    data = data.json()
    assert data["count"] == 6 and data["starred"] == 1
    assert {c["key"]: c["count"] for c in data["categories"]} == {
        "promotions": 4, "updates": 1, "primary": 1,
    }  # fmt: skip
    assert {c["key"]: c["count"] for c in data["ai"]} == {"receipt": 2, "promotion": 1}
    assert data["unclassified"] == 3


def test_keep_a_gmail_tab(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    # Keep everything outside Promotions: bin p1-p3 (s1 is starred, so left alone anyway).
    out = preview(client, signed_in, {"categories": ["primary", "updates"]})
    assert out == {"count": 3, "bytes": 6_000, "starred_kept": 1}


def test_keep_ai_categories_and_what_isnt_sorted_yet(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    classify(r1="receipt", u1="receipt", p1="promotion")
    assert preview(client, signed_in, {"ai": ["receipt"]})["count"] == 3  # p1, p2, p3
    sorted_only = preview(client, signed_in, {"ai": ["receipt"], "unclassified": True})
    assert sorted_only["count"] == 1  # p1, the only one sorted as something else


def test_keep_a_date_range(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    keep = {"after": "2022-01-01T00:00:00Z", "before": "2023-01-01T00:00:00Z"}
    assert preview(client, signed_in, keep)["count"] == 3  # u1 and r1 (2022-10) kept
    assert preview(client, signed_in, {"after": "2023-01-01T00:00:00Z"})["count"] == 3


def test_bin_all_except_and_record_what_was_kept(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    selection = {"sender": "news@shop.example", "keep": {"categories": ["primary"]}}
    started = client.post(
        "/api/mail/actions",
        json={"selection": selection, "actions": ["trash"], "expected_count": 4},
        headers=signed_in,
    )
    assert started.status_code == 202, started.text
    assert sorted(mailbox.trashed) == ["p1", "p2", "p3", "u1"]
    job = client.get(f"/api/mail/jobs/{started.json()['id']}").json()
    assert job["scope"] == "sender news@shop.example except primary"


def test_keep_needs_a_sender_and_something_to_keep(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    for body in (
        {"domain": "shop.example", "keep": {"categories": ["primary"]}},
        {"sender": "news@shop.example", "keep": {}},
        {"sender": "news@shop.example",
         "keep": {"after": "2023-01-01T00:00:00Z", "before": "2022-01-01T00:00:00Z"}},
    ):  # fmt: skip
        response = client.post("/api/mail/actions/preview", json=body, headers=signed_in)
        assert response.status_code == 422, body
