# ruff: noqa: F811 - signed_in is the fixture imported from test_gmail
"""Sent mail (D-038): recipients from the headers, the Sent analysis, and acting on it."""

import pytest
from sqlalchemy import select, update

from app.db import get_sessionmaker
from app.gmail import sync
from app.gmail.parse import parse_metadata, recipients_of
from app.models import GmailAccount, Message
from tests.fake_gmail import FakeGmail, message
from tests.test_gmail import connect, signed_in  # noqa: F401

ME = "Me <owner@gmail.com>"
SENT = ("SENT",)


@pytest.fixture
def mailbox():
    return FakeGmail(
        [
            message("r1"),  # received, from Seek
            message("r2", sender='"Mum" <mum@example.com>', unsubscribe=None),
            message("s1", sender=ME, labels=SENT, to='"Mum" <Mum@Example.com>', size=1_000,
                    days_ago=400, unsubscribe=None),
            message("s2", sender=ME, labels=SENT, to="mum@example.com, dad@example.com",
                    cc="owner@gmail.com", size=2_000, unsubscribe=None),
            message("s3", sender=ME, labels=SENT, to="boss@work.example", size=3_000_000,
                    attachment=True, unsubscribe=None),
        ]
    )  # fmt: skip


def test_recipients_come_from_to_cc_and_bcc():
    headers = {"to": '"A" <A@x.com>, b@y.org', "cc": "a@x.com", "bcc": "=?utf-8?q?C?= <c@z.net>"}
    assert recipients_of(headers) == ["a@x.com", "b@y.org", "c@z.net"]
    row = parse_metadata(message("s", labels=SENT, to="a@x.com, b@x.com"))
    assert row["is_sent"] and row["recipients"] == ["a@x.com", "b@x.com"]
    assert row["recipient_domains"] == ["x.com"]
    assert parse_metadata(message("r"))["is_sent"] is False


def test_the_sent_summary(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    data = client.get("/api/analysis/sent").json()
    assert data["messages"] == 3 and data["bytes"] == 3_003_000
    assert data["with_attachments"] == 1 and data["recipients_missing"] == 0
    assert data["recipients"] == 3  # mum, dad, boss: not the owner's own address
    assert [b["key"] for b in data["by_year"]] == ["2022", "2023"]


def test_top_recipients_and_domains(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    rows = client.get("/api/analysis/sent/recipients").json()
    assert [(r["key"], r["count"]) for r in rows] == [
        ("mum@example.com", 2), ("boss@work.example", 1), ("dad@example.com", 1),
    ]  # fmt: skip
    assert rows[0]["first_sent"] < rows[0]["last_sent"]
    by_size = client.get("/api/analysis/sent/recipients", params={"sort": "bytes"}).json()
    assert by_size[0]["key"] == "boss@work.example"
    domains = client.get("/api/analysis/sent/recipients", params={"group": "domain"}).json()
    assert [(r["key"], r["count"], r["bytes"]) for r in domains][0] == ("example.com", 2, 3_000)
    assert {r["key"] for r in domains} == {"example.com", "work.example", "gmail.com"}
    found = client.get("/api/analysis/sent/recipients", params={"q": "DAD"}).json()
    assert [r["key"] for r in found] == ["dad@example.com"]


def test_largest_sent_and_received(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    sent = client.get("/api/analysis/largest", params={"sent": "true"}).json()
    assert [r["gmail_id"] for r in sent] == ["s3", "s2", "s1"]
    assert sent[0]["recipients"] == ["boss@work.example"]
    received = client.get("/api/analysis/largest", params={"sent": "false"}).json()
    assert {r["gmail_id"] for r in received} == {"r1", "r2"}


def test_senders_leave_out_sent_mail(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    keys = {r["key"] for r in client.get("/api/analysis/senders").json()}
    assert keys == {"jobs@seek.com.au", "mum@example.com"}
    assert client.get("/api/analysis/summary").json()["messages"] == 5  # totals: everything


def test_the_mail_page_filters_by_recipient(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    page = client.get("/api/mail", params={"sent": "true", "to": "MUM@example.com"}).json()
    assert sorted(r["gmail_id"] for r in page["items"]) == ["s1", "s2"]
    assert page["items"][0]["is_sent"] is True and page["items"][0]["recipients"]
    page = client.get("/api/mail", params={"to_domain": "@work.example"}).json()
    assert [r["gmail_id"] for r in page["items"]] == ["s3"]
    assert client.get("/api/mail", params={"sent": "false"}).json()["total"] == 2


def test_bin_everything_sent_to_someone(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    selection = {"filter": {"sent": True, "to": "mum@example.com"}}
    preview = client.post("/api/mail/actions/preview", json=selection, headers=signed_in).json()
    assert preview == {"count": 2, "bytes": 3_000, "starred_kept": 0}
    started = client.post(
        "/api/mail/actions",
        json={"selection": selection, "actions": ["trash"], "expected_count": 2},
        headers=signed_in,
    )
    assert started.status_code == 202, started.text
    assert sorted(mailbox.trashed) == ["s1", "s2"]


def test_the_next_sync_fills_in_missing_recipients(client, signed_in, mailbox, monkeypatch):
    """Sent emails synced before 0009 have no recipients; an incremental sync reads them."""
    connect(mailbox, monkeypatch)
    with get_sessionmaker()() as db:
        db.execute(update(Message).where(Message.is_sent).values(recipients=None))
        db.commit()
    assert client.get("/api/analysis/sent").json()["recipients_missing"] == 3
    with get_sessionmaker()() as db:
        assert db.scalar(select(GmailAccount)).history_id  # so the next sync is incremental
    assert sync.start_sync("auto", background=False)
    data = client.get("/api/analysis/sent").json()
    assert data["recipients_missing"] == 0 and data["recipients"] == 3
