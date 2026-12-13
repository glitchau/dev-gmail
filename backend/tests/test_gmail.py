"""Connecting Gmail, the sync, the analysis and binning a sender (phase 2), with a fake Gmail."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pyotp
import pytest
from sqlalchemy import func, select

from app import tasks
from app.db import get_sessionmaker
from app.gmail import oauth, sync
from app.gmail.client import GmailApiError
from app.gmail.parse import parse_metadata, unsubscribe_link
from app.models import AdminUser, AuditEvent, GmailAccount, Message, OAuthState
from app.security import crypto
from app.security.passwords import hash_password
from tests.fake_gmail import FakeGmail, message

PASSWORD = "correct horse battery"


@pytest.fixture
def signed_in(client):
    """A signed-in admin; returns the CSRF header."""
    with get_sessionmaker()() as db:
        db.add(AdminUser(username="matt", password_hash=hash_password(PASSWORD)))
        db.commit()
    login = client.post("/api/auth/login", json={"username": "matt", "password": PASSWORD})
    csrf = login.json()["csrf_token"]
    secret = client.get("/api/auth/totp/setup").json()["secret"]
    done = client.post(
        "/api/auth/totp", json={"code": pyotp.TOTP(secret).now()}, headers={"X-CSRF-Token": csrf}
    )
    return {"X-CSRF-Token": done.json()["csrf_token"]}


@pytest.fixture
def mailbox():
    return FakeGmail(
        [
            message("m1", days_ago=20),
            message("m2", days_ago=10, labels=("INBOX", "CATEGORY_UPDATES")),
            message("m3", days_ago=1),
            message("m4", days_ago=30, labels=("INBOX", "UNREAD", "STARRED")),
            message(
                "m5",
                sender='"Mum" <mum@example.com>',
                subject="=?utf-8?q?Caf=C3=A9_photos?=",
                labels=("INBOX", "CATEGORY_PERSONAL"),
                size=5_000_000,
                unsubscribe=None,
                attachment=True,
            ),
            message("spam1", labels=("SPAM",)),
            message("bin1", labels=("TRASH",)),
        ]
    )


def connect(mailbox: FakeGmail, monkeypatch) -> None:
    """Store a connected account and sync it, as the OAuth callback would."""
    monkeypatch.setattr(sync, "make_client", lambda account: mailbox)
    with get_sessionmaker()() as db:
        db.add(
            GmailAccount(
                email=mailbox.email,
                refresh_token_enc=crypto.encrypt("refresh-token"),
                scopes=oauth.SCOPE,
            )
        )
        db.commit()
    assert sync.start_sync("full", background=False)


def count_messages() -> int:
    with get_sessionmaker()() as db:
        return db.scalar(select(func.count()).select_from(Message))


def oauth_state(client, headers) -> str:
    url = client.post("/api/gmail/oauth/start", headers=headers).json()["url"]
    return parse_qs(urlparse(url).query)["state"][0]


# --- parsing -----------------------------------------------------------------------------


def test_parse_reads_sender_category_and_encoded_subject():
    row = parse_metadata(
        message("x", sender='"Mum" <Mum@Example.com>', subject="=?utf-8?q?Caf=C3=A9?=")
    )
    assert row["from_email"] == "mum@example.com" and row["from_domain"] == "example.com"
    assert row["from_name"] == "Mum" and row["subject"] == "Café"
    assert row["category"] == "updates" and row["is_unread"] is True


def test_parse_leaves_out_spam_and_bin():
    assert parse_metadata(message("x", labels=("SPAM",))) is None
    assert parse_metadata(message("x", labels=("TRASH", "INBOX"))) is None


def test_unsubscribe_link_prefers_https_and_ignores_other_schemes():
    assert unsubscribe_link("<mailto:a@b.c>, <https://b.c/u>") == "https://b.c/u"
    assert unsubscribe_link("<mailto:a@b.c>") == "mailto:a@b.c"
    assert unsubscribe_link("<javascript:alert(1)>") is None
    assert unsubscribe_link(None) is None


# --- connecting ----------------------------------------------------------------------------


def test_connect_needs_sign_in(client):
    assert client.post("/api/gmail/oauth/start").status_code == 401


def test_oauth_round_trip(client, signed_in, mailbox, monkeypatch):
    start = client.post("/api/gmail/oauth/start", headers=signed_in)
    assert start.status_code == 200
    query = parse_qs(urlparse(start.json()["url"]).query)
    assert query["scope"] == [oauth.SCOPE]
    assert query["code_challenge_method"] == ["S256"]
    assert query["access_type"] == ["offline"]
    assert query["redirect_uri"] == ["http://testserver/api/gmail/oauth/callback"]
    state = query["state"][0]

    seen = {}

    def exchange(code, verifier, redirect_uri):
        seen.update(code=code, verifier=verifier)
        return {"access_token": "a", "refresh_token": "r-token", "scope": oauth.SCOPE}

    monkeypatch.setattr(oauth, "exchange_code", exchange)
    monkeypatch.setattr("app.api.gmail.GmailClient", lambda token: mailbox)
    monkeypatch.setattr(sync, "make_client", lambda account: mailbox)
    monkeypatch.setattr(sync, "start_sync", lambda kind="auto", **kw: sync.run_sync(kind) or True)

    # Google's redirect carries no session cookie (SameSite=Strict): the state is the proof.
    client.cookies.clear()
    back = client.get(
        "/api/gmail/oauth/callback", params={"state": state, "code": "c0de"}, follow_redirects=False
    )
    assert back.status_code == 303 and back.headers["location"] == "/settings?gmail=connected"
    assert seen["code"] == "c0de" and len(seen["verifier"]) > 40

    with get_sessionmaker()() as db:
        account = db.scalar(select(GmailAccount))
        assert account.email == "owner@gmail.com"
        assert crypto.decrypt(account.refresh_token_enc) == "r-token"
        assert "r-token" not in account.refresh_token_enc
        assert account.sync_state == "idle" and account.history_id == "100"
        assert db.scalar(select(func.count()).select_from(OAuthState)) == 0
    assert count_messages() == 5  # spam and bin left out

    # The state works once only.
    again = client.get(
        "/api/gmail/oauth/callback", params={"state": state, "code": "c0de"}, follow_redirects=False
    )
    assert "gmail_error" in again.headers["location"]


def test_callback_rejects_unknown_state(client, signed_in):
    response = client.get(
        "/api/gmail/oauth/callback",
        params={"state": "made-up", "code": "x"},
        follow_redirects=False,
    )
    assert response.status_code == 303 and "gmail_error" in response.headers["location"]


def test_callback_without_gmail_permission_is_refused(client, signed_in, monkeypatch):
    state = oauth_state(client, signed_in)
    monkeypatch.setattr(
        oauth, "exchange_code", lambda *a: {"refresh_token": "r", "scope": "openid email"}
    )
    monkeypatch.setattr(oauth, "revoke", lambda token: None)
    response = client.get(
        "/api/gmail/oauth/callback", params={"state": state, "code": "c"}, follow_redirects=False
    )
    assert "permission" in response.headers["location"]
    with get_sessionmaker()() as db:
        assert db.scalar(select(GmailAccount)) is None


def test_status_and_disconnect(client, signed_in, mailbox, monkeypatch):
    assert client.get("/api/gmail/status").json()["connected"] is False
    connect(mailbox, monkeypatch)
    status = client.get("/api/gmail/status").json()
    assert status["connected"] and status["email"] == "owner@gmail.com" and status["messages"] == 5
    assert status["sync"]["state"] == "idle" and status["sync"]["kind"] == "full"

    revoked = []
    monkeypatch.setattr(oauth, "revoke", revoked.append)
    assert client.post("/api/gmail/disconnect", headers=signed_in).status_code == 204
    assert revoked == ["refresh-token"]
    assert count_messages() == 0
    assert client.get("/api/gmail/status").json()["connected"] is False


# --- sync ----------------------------------------------------------------------------------


def test_incremental_sync_applies_history(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    mailbox.messages["m6"] = message("m6", sender="news@shop.com")
    mailbox.messages["m3"]["labelIds"] = ["INBOX", "CATEGORY_UPDATES"]  # now read
    mailbox.messages["m2"]["labelIds"] = ["TRASH"]  # binned in Gmail
    mailbox.history_pages = [
        {
            "historyId": "200",
            "history": [
                {"messagesAdded": [{"message": {"id": "m6"}}]},
                {"labelsRemoved": [{"message": {"id": "m3"}}]},
                {"labelsAdded": [{"message": {"id": "m2"}}]},
                {"messagesDeleted": [{"message": {"id": "m1"}}]},
            ],
        }
    ]
    assert sync.start_sync("auto", background=False)
    with get_sessionmaker()() as db:
        assert set(db.scalars(select(Message.gmail_id))) == {"m3", "m4", "m5", "m6"}
        assert db.get(Message, "m3").is_unread is False
        account = db.scalar(select(GmailAccount))
        assert account.history_id == "200" and account.sync_kind == "incremental"


def test_expired_history_falls_back_to_a_full_sync(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    del mailbox.messages["m1"]
    mailbox.history_expired = True
    sync.start_sync("auto", background=False)
    with get_sessionmaker()() as db:
        assert db.scalar(select(GmailAccount)).sync_kind == "full"
    assert count_messages() == 4


def test_an_interrupted_first_sync_carries_on_where_it_stopped(mailbox, monkeypatch):
    """D-015: the owner's first sync stopped on Gmail's quota; the next one must not start over."""
    monkeypatch.setattr(sync, "make_client", lambda account: mailbox)
    monkeypatch.setattr(sync, "CHUNK", 2)
    with get_sessionmaker()() as db:
        db.add(
            GmailAccount(
                email=mailbox.email, refresh_token_enc=crypto.encrypt("t"), scopes=oauth.SCOPE
            )
        )
        db.commit()

    fetched: list[str] = []
    real = mailbox.get_metadata

    def flaky(message_id):
        if len(fetched) == 3:
            raise GmailApiError(403, "Quota exceeded")
        fetched.append(message_id)
        return real(message_id)

    mailbox.get_metadata = flaky
    sync.start_sync("auto", background=False)
    with get_sessionmaker()() as db:
        account = db.scalar(select(GmailAccount))
        assert account.sync_state == "error" and account.history_id is None
    stored = count_messages()
    assert stored == 2  # the first chunk was saved

    fetched.clear()
    mailbox.get_metadata = lambda message_id: fetched.append(message_id) or real(message_id)
    sync.start_sync("auto", background=False)
    assert len(fetched) == 5 - stored  # only the ones it didn't have
    assert count_messages() == 5
    with get_sessionmaker()() as db:
        account = db.scalar(select(GmailAccount))
        assert account.sync_state == "idle" and account.sync_done == 5 and account.sync_total == 5


def test_a_requested_full_resync_refreshes_everything(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    fetched: list[str] = []
    real = mailbox.get_metadata
    mailbox.get_metadata = lambda message_id: fetched.append(message_id) or real(message_id)
    sync.start_sync("full", background=False)
    assert len(fetched) == 5


def test_a_failed_sync_is_recorded(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)

    def broken(history_id):
        raise RuntimeError("Gmail is down")

    mailbox.history = broken
    sync.start_sync("auto", background=False)
    status = client.get("/api/gmail/status").json()["sync"]
    assert status["state"] == "error" and "Gmail is down" in status["error"]


def test_reconnecting_after_a_refused_sign_in_keeps_the_mailbox(
    client, signed_in, mailbox, monkeypatch
):
    connect(mailbox, monkeypatch)
    assert count_messages() == 5

    def refused(history_id):
        raise oauth.OAuthError("Google refused (400 invalid_grant).")

    mailbox.history = refused
    sync.start_sync("auto", background=False)
    status = client.get("/api/gmail/status").json()
    assert status["connected"] and "invalid_grant" in status["sync"]["error"]

    # Reconnect Gmail: the same address replaces the token and keeps the synced metadata.
    del mailbox.history
    state = oauth_state(client, signed_in)
    monkeypatch.setattr(
        oauth, "exchange_code", lambda *a: {"refresh_token": "new-token", "scope": oauth.SCOPE}
    )
    monkeypatch.setattr("app.api.gmail.GmailClient", lambda token: mailbox)
    client.cookies.clear()
    back = client.get(
        "/api/gmail/oauth/callback", params={"state": state, "code": "c"}, follow_redirects=False
    )
    assert back.headers["location"] == "/settings?gmail=connected"
    with get_sessionmaker()() as db:
        account = db.scalar(select(GmailAccount))
        assert crypto.decrypt(account.refresh_token_enc) == "new-token"
        assert account.sync_state == "idle"
    assert count_messages() == 5


def test_a_second_task_waits_in_the_queue(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    assert sync._running.acquire(blocking=False)  # something else is running
    try:
        response = client.post("/api/gmail/sync", json={}, headers=signed_in)
        assert response.status_code == 202
        assert response.json() == {"started": True, "queued": True, "ahead": 1}
        again = client.post("/api/gmail/sync", json={"full": True}, headers=signed_in).json()
        assert again["queued"] is True  # the waiting sync is widened, not doubled
        with get_sessionmaker()() as db:
            line = tasks.waiting(db)
            assert [(t.kind, t.params["full"]) for t in line] == [("sync", True)]
        assert client.get("/api/gmail/status").json()["sync_queued"] is True
    finally:
        sync._running.release()
    tasks.run_pending()
    status = client.get("/api/gmail/status").json()
    assert status["sync_queued"] is False and status["sync"]["kind"] == "full"


def test_scheduler_queues_a_sync_and_the_rules_when_due(mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    monkeypatch.setattr(tasks, "INLINE", False)  # look at the queue without running it
    with get_sessionmaker()() as db:
        assert tasks.queue_scheduled_sync(db) is False  # synced just now
        db.scalar(select(GmailAccount)).last_sync_at = datetime.now(UTC) - timedelta(hours=25)
        db.commit()
        assert tasks.queue_scheduled_sync(db) is True
        assert tasks.queue_scheduled_sync(db) is False  # one is already waiting
        line = tasks.waiting(db)
        assert [(t.kind, t.params) for t in line] == [("sync", {"full": False, "run_rules": True})]


def test_the_sync_frequency_is_chosen_in_settings(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    status = client.get("/api/gmail/status").json()
    assert status["sync_interval_hours"] == 24 and status["next_sync_at"] is not None
    bad = client.put("/api/gmail/schedule", json={"sync_interval_hours": 5}, headers=signed_in)
    assert bad.status_code == 422
    out = client.put(
        "/api/gmail/schedule", json={"sync_interval_hours": 3}, headers=signed_in
    ).json()
    assert out["sync_interval_hours"] == 3
    due = datetime.fromisoformat(out["next_sync_at"])
    assert timedelta(hours=2) < due - datetime.now(UTC) <= timedelta(hours=3)
    with get_sessionmaker()() as db:
        db.scalar(select(GmailAccount)).last_sync_at = datetime.now(UTC) - timedelta(hours=4)
        db.commit()
        monkeypatch.setattr(tasks, "INLINE", False)
        assert tasks.queue_scheduled_sync(db) is True  # 4 h ago: due at every 3 h
        tasks.cancel_all(db)
        db.commit()
    off = client.put("/api/gmail/schedule", json={"sync_interval_hours": 0}, headers=signed_in)
    assert off.json()["next_sync_at"] is None
    with get_sessionmaker()() as db:
        assert tasks.queue_scheduled_sync(db) is False  # off: only when asked


# --- analysis ------------------------------------------------------------------------------


def test_summary(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    data = client.get("/api/analysis/summary").json()
    assert data["messages"] == 5 and data["unread"] == 3 and data["with_attachments"] == 1
    assert data["bytes"] == 4 * 10_000 + 5_000_000
    assert {b["key"] for b in data["by_category"]} == {"updates", "primary"}
    assert [b["key"] for b in data["by_year"]] == ["2023"]


def test_senders_and_domains(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    seek = client.get("/api/analysis/senders").json()[0]
    assert seek["key"] == "jobs@seek.com.au" and seek["count"] == 4 and seek["unread"] == 3
    assert seek["unread_share"] == 0.75 and seek["unsubscribe_url"].startswith("https://")
    assert seek["last_read"] is not None
    by_size = client.get("/api/analysis/senders", params={"sort": "bytes"}).json()
    assert by_size[0]["key"] == "mum@example.com"
    domains = client.get("/api/analysis/senders", params={"group": "domain"}).json()
    assert {d["key"] for d in domains} == {"seek.com.au", "example.com"}
    found = client.get("/api/analysis/senders", params={"q": "MUM"}).json()
    assert [r["key"] for r in found] == ["mum@example.com"]


def test_unsubscribe_candidates(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    params = {"min_count": 3, "min_unread_share": 0.7}
    rows = client.get("/api/analysis/unsubscribe", params=params).json()
    assert [r["key"] for r in rows] == ["jobs@seek.com.au"]
    params["min_unread_share"] = 0.9
    assert client.get("/api/analysis/unsubscribe", params=params).json() == []


def test_largest(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    rows = client.get("/api/analysis/largest", params={"limit": 2}).json()
    assert rows[0]["gmail_id"] == "m5" and rows[0]["has_attachments"] is True


def test_overview_shows_the_mailbox(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    data = client.get("/api/overview").json()
    assert data["gmail_connected"] and data["mailbox_messages"] == 5
    assert data["mailbox_unread"] == 3


# --- binning a sender ----------------------------------------------------------------------


def test_bin_sender_keeps_starred_and_logs(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    body = {"from_email": "Jobs@Seek.com.au"}
    preview = client.post("/api/actions/bin-sender/preview", json=body, headers=signed_in).json()
    assert preview == {"count": 3, "bytes": 30_000, "starred_kept": 1}

    stale = client.post(
        "/api/actions/bin-sender", json={**body, "expected_count": 2}, headers=signed_in
    )
    assert stale.status_code == 409

    done = client.post(
        "/api/actions/bin-sender", json={**body, "expected_count": 3}, headers=signed_in
    ).json()
    assert done == {"binned": 3, "bytes": 30_000, "failed": 0}
    assert sorted(mailbox.trashed) == ["m1", "m2", "m3"]  # m4 is starred
    with get_sessionmaker()() as db:
        assert set(db.scalars(select(Message.gmail_id))) == {"m4", "m5"}
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == "gmail.bin_sender"))
        assert event.detail["binned"] == 3
        assert sorted(event.detail["gmail_ids"]) == ["m1", "m2", "m3"]


def test_bin_sender_reports_failures(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    mailbox.fail_trash = {"m2"}
    done = client.post(
        "/api/actions/bin-sender",
        json={"from_email": "jobs@seek.com.au", "expected_count": 3},
        headers=signed_in,
    ).json()
    assert done["binned"] == 2 and done["failed"] == 1
    with get_sessionmaker()() as db:
        assert db.get(Message, "m2") is not None  # still in Gmail, still listed


def test_bin_sender_needs_csrf(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    response = client.post(
        "/api/actions/bin-sender", json={"from_email": "jobs@seek.com.au", "expected_count": 3}
    )
    assert response.status_code == 403
    assert mailbox.trashed == []
