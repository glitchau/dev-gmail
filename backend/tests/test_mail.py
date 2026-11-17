"""Phase 6: the Mail list, conversations, the reader, one-off actions, charts and rule ideas."""

import pyotp
import pytest
from sqlalchemy import select

from app.api import mail as mail_api
from app.categories import service
from app.config import get_settings
from app.db import get_sessionmaker
from app.gmail import oauth, sync
from app.mail import reader
from app.models import (
    AdminUser,
    ArchivedMessage,
    AuditEvent,
    Category,
    Classification,
    GmailAccount,
    Message,
    Rule,
)
from app.security import crypto
from app.security.passwords import hash_password
from tests.fake_gmail import FakeGmail, message
from tests.test_archive import PDF, sample_eml

PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "archive_min_free_mb", 1)
    reader.clear()
    service._leases.clear()
    yield tmp_path / "data"
    reader.clear()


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
    shop = "Shop <billing@shop.example>"
    messages = [
        message("inv1", sender=shop, subject="Invoice 1203 for March", days_ago=40,
                labels=("INBOX", "UNREAD", "CATEGORY_UPDATES"), size=300_000, attachment=True),
        message("inv2", sender=shop, subject="Invoice 1290 for March", days_ago=10,
                labels=("INBOX", "UNREAD", "CATEGORY_UPDATES"), size=200_000, attachment=True),
        message("star", sender=shop, subject="Invoice kept", days_ago=50,
                labels=("INBOX", "STARRED", "CATEGORY_UPDATES"), size=100_000),
        message("news", sender="News <hi@news.shop.example>", subject="Weekly news",
                days_ago=400, labels=("CATEGORY_PROMOTIONS",), size=5_000),
        message("reply", sender="Sam <sam@example.com>", subject="Re: Invoice 1203 for March",
                days_ago=39, labels=("INBOX",), size=4_000),
    ]  # fmt: skip
    messages[4]["threadId"] = "tinv1"  # a reply in the invoice's conversation
    fake = FakeGmail(messages)
    fake.raw = {m["id"]: sample_eml(m["payload"]["headers"][1]["value"]) for m in messages}
    monkeypatch.setattr(sync, "make_client", lambda account: fake)
    monkeypatch.setattr(mail_api, "_background", lambda: False)
    with get_sessionmaker()() as db:
        db.add(
            GmailAccount(
                email=fake.email, refresh_token_enc=crypto.encrypt("t"), scopes=oauth.SCOPE
            )
        )
        if not service.categories(db):  # seeded by the migration until the first test empties it
            for i, (k, n, h) in enumerate(service.STARTER):
                db.add(Category(key=k, name=n, hint=h, position=i))
        db.commit()
    assert sync.start_sync("full", background=False)
    return fake


def classify(pairs: dict[str, str]) -> None:
    with get_sessionmaker()() as db:
        version = service.current_version(db)
        for gmail_id, key in pairs.items():
            db.add(
                Classification(gmail_id=gmail_id, category=key, confidence=0.9,
                               list_version=version)
            )  # fmt: skip
        db.commit()


def ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [i["gmail_id"] for i in response.json()["items"]]


# --- the list ---------------------------------------------------------------------------------


def test_mail_list_filters_and_sorts(client, signed_in, mailbox):
    get = lambda **p: client.get("/api/mail", params=p)  # noqa: E731
    assert ids(get()) == ["inv2", "reply", "inv1", "star", "news"]
    assert ids(get(sender="billing@shop.example", sort="largest")) == ["inv1", "inv2", "star"]
    assert ids(get(domain="news.shop.example")) == ["news"]
    assert ids(get(unread="true")) == ["inv2", "inv1"]
    assert ids(get(starred="true")) == ["star"]
    assert ids(get(subject="invoice march")) == ["inv2", "reply", "inv1"]  # every word
    assert ids(get(category="promotions")) == ["news"]
    classify({"news": "newsletter"})
    assert ids(get(ai="newsletter")) == ["news"]
    row = get(ai="newsletter").json()["items"][0]
    assert row["ai_category"] == "newsletter"


def test_conversations_group_a_thread(client, signed_in, mailbox):
    page = client.get("/api/mail", params={"threads": "true"}).json()
    assert page["threads"] is True
    by_thread = {i["thread_id"]: i for i in page["items"]}
    assert by_thread["tinv1"]["thread_count"] == 2
    assert by_thread["tinv1"]["gmail_id"] == "reply"  # the newest email of the thread
    assert page["total"] == 4


# --- reading ----------------------------------------------------------------------------------


def test_reading_downloads_once_marks_read_and_serves_parts(client, signed_in, mailbox):
    opened = client.get("/api/mail/inv1")
    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert body["subject"] == "Invoice 1203 for March"
    assert body["text"] == "Café invoice, see the PDF. This line is soft broken."
    assert body["is_unread"] is False
    assert body["thread"] == ["inv1", "reply"]
    assert mailbox.modified[-1] == (["inv1"], [], ["UNREAD"])
    with get_sessionmaker()() as db:
        assert db.get(Message, "inv1").is_unread is False

    pdf = next(a for a in body["attachments"] if a["filename"])
    download = client.get(f"/api/mail/inv1/attachments/{pdf['id']}")
    assert download.content == PDF
    html = client.get("/api/mail/inv1/html")
    assert "img-src data:;" in html.headers["content-security-policy"]
    assert "sandbox" in html.headers["content-security-policy"]
    with_images = client.get("/api/mail/inv1/html", params={"images": "true"})
    assert "img-src data: https:;" in with_images.headers["content-security-policy"]
    assert "script" not in with_images.headers["content-security-policy"]
    assert mailbox.downloads == ["inv1"]  # one download for all of it

    assert client.post("/api/mail/inv1/unread", headers=signed_in).status_code == 204
    assert mailbox.modified[-1] == (["inv1"], ["UNREAD"], [])


def test_reading_a_gone_email(client, signed_in, mailbox):
    del mailbox.messages["news"]
    assert client.get("/api/mail/news").status_code == 404


def test_the_reader_keeps_only_a_few_files(client, signed_in, mailbox, data_dir, monkeypatch):
    monkeypatch.setattr(reader, "MAX_FILES", 2)
    for gmail_id in ("inv1", "inv2", "news"):
        client.get(f"/api/mail/{gmail_id}", params={"mark_read": "false"})
    assert len(list((data_dir / "tmp" / "reader").glob("*.eml"))) == 2
    reader.clear()
    assert not list((data_dir / "tmp" / "reader").glob("*"))


def test_more_like_this(client, signed_in, mailbox):
    classify({"inv1": "receipt", "inv2": "receipt"})
    ideas = {i["title"]: i for i in client.get("/api/mail/inv1/similar").json()}
    assert ideas["From billing@shop.example"]["count"] == 3
    subject = ideas['From shop.example, subject with "invoice march"']
    assert subject["count"] == 2
    assert subject["conditions"] == {"senders": ["shop.example"], "subject": "invoice march"}
    assert ideas["AI category: Receipt or invoice"]["count"] == 2
    assert ideas["AI category: Receipt or invoice"]["conditions"] == {"ai_category": "receipt"}


# --- one-off actions --------------------------------------------------------------------------


def act(client, headers, selection, actions, expected, **extra):
    response = client.post(
        "/api/mail/actions",
        json={"selection": selection, "actions": actions, "expected_count": expected, **extra},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    return client.get(f"/api/mail/jobs/{response.json()['id']}").json()


def test_bin_all_from_a_sender_keeps_starred_and_needs_the_previewed_count(
    client, signed_in, mailbox
):
    preview = client.post(
        "/api/mail/actions/preview", json={"sender": "billing@shop.example"}, headers=signed_in
    ).json()
    assert preview == {"count": 2, "bytes": 500_000, "starred_kept": 1}
    wrong = client.post(
        "/api/mail/actions",
        json={"selection": {"sender": "billing@shop.example"}, "actions": ["trash"],
              "expected_count": 3},
        headers=signed_in,
    )  # fmt: skip
    assert wrong.status_code == 409
    job = act(client, signed_in, {"sender": "billing@shop.example"}, ["trash"], 2)
    assert job["status"] == "done", job
    assert sorted(mailbox.trashed) == ["inv1", "inv2"]
    with get_sessionmaker()() as db:
        assert db.get(Message, "inv1") is None
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == "mail.action"))
        assert event is not None and event.detail["done"] == 2


def test_picked_emails_include_starred(client, signed_in, mailbox):
    job = act(client, signed_in, {"ids": ["star", "news"]}, ["trash"], 2)
    assert sorted(mailbox.trashed) == ["news", "star"]
    assert job["done"] == 2


def test_label_and_mark_read_a_domain(client, signed_in, mailbox):
    job = act(
        client, signed_in, {"domain": "shop.example"}, ["label", "mark_read", "remove_inbox"], 2,
        label_name="Shop",
    )  # fmt: skip
    assert job["status"] == "done", job
    label = next(i for i, n in mailbox.user_labels.items() if n == "Shop")
    assert mailbox.modified[-1] == (["inv1", "inv2"], [label], ["UNREAD", "INBOX"])
    with get_sessionmaker()() as db:
        m = db.get(Message, "inv1")
        assert label in m.label_ids and not m.is_unread and "INBOX" not in m.label_ids


def test_archive_a_conversation(client, signed_in, mailbox):
    job = act(client, signed_in, {"threads": ["tinv1"]}, ["archive"], 2, archive_mode="keep")
    assert job["status"] == "done", job
    with get_sessionmaker()() as db:
        assert {a.gmail_id for a in db.scalars(select(ArchivedMessage))} == {"inv1", "reply"}
    assert mailbox.trashed == []


def test_actions_validate(client, signed_in, mailbox):
    for body in (
        {"selection": {"ids": ["inv1"], "sender": "x@y.z"}, "actions": ["trash"],
         "expected_count": 1},
        {"selection": {"ids": ["inv1"]}, "actions": ["trash", "label"], "label_name": "x",
         "expected_count": 1},
        {"selection": {"ids": ["inv1"]}, "actions": ["label"], "expected_count": 1},
    ):  # fmt: skip
        assert client.post("/api/mail/actions", json=body, headers=signed_in).status_code == 422
    assert client.post("/api/mail/actions/preview", json={"sender": "x@y.z"}).status_code == 403


# --- charts and rule ideas --------------------------------------------------------------------


def test_charts(client, signed_in, mailbox):
    series = client.get(
        "/api/analysis/timeline", params={"by": "month", "months": 60, "tz": "Australia/Melbourne"}
    ).json()
    assert sum(p["count"] for p in series["points"]) == 5
    assert series["keys"][0] == "updates"
    assert series["names"]["promotions"] == "Promotions"
    assert client.get("/api/analysis/timeline", params={"tz": "Mars/Base"}).status_code == 422

    boxes = client.get("/api/analysis/treemap", params={"by": "domain", "limit": 5}).json()
    assert boxes[0] == {"key": "shop.example", "name": "shop.example", "count": 3, "bytes": 600_000}

    cal = client.get("/api/analysis/calendar", params={"tz": "UTC"}).json()
    assert cal["years"] == [2022, 2023]
    assert cal["year"] == 2023
    assert sum(d["count"] for d in cal["days"]) == 4


def test_category_detail_suggests_rules(client, signed_in, mailbox):
    classify({"inv1": "receipt", "inv2": "receipt", "star": "receipt"})
    detail = client.get("/api/analysis/categories/receipt").json()
    assert detail["count"] == 3
    assert detail["senders"][0]["key"] == "billing@shop.example"
    assert {"word": "invoice", "count": 3} in detail["words"]
    titles = [i["title"] for i in detail["ideas"]]
    assert "Receipt or invoice older than 30 days" in titles
    old = detail["ideas"][0]
    assert old["count"] == 3  # the made-up mail is from 2023
    assert old["actions"] == ["archive"]  # receipts are kept, not binned
    assert client.get("/api/analysis/categories/nope").status_code == 404


def test_rule_suggestions_skip_what_a_rule_covers(client, signed_in, mailbox):
    with get_sessionmaker()() as db:
        for i in range(25):
            db.add(
                Message(
                    gmail_id=f"spam{i}", thread_id=f"ts{i}", from_name="Deals",
                    from_email="deals@spam.example", from_domain="spam.example",
                    subject="Deal", received_at=Message.__table__.c.received_at.type.python_type(2020, 1, 1),
                    size_bytes=10_000, label_ids=["UNREAD"], category="promotions",
                    is_unread=True, is_starred=False, is_important=False, has_attachments=False,
                )
            )  # fmt: skip
        db.commit()
    titles = [i["title"] for i in client.get("/api/rules/suggestions").json()]
    assert "Bin mail from deals@spam.example older than 30 days" in titles
    with get_sessionmaker()() as db:
        db.add(Rule(name="x", definition={"conditions": {"senders": ["spam.example"]}},
                    definition_hash="h", query="q"))  # fmt: skip
        db.commit()
    titles = [i["title"] for i in client.get("/api/rules/suggestions").json()]
    assert not any("deals@spam.example" in t for t in titles)
