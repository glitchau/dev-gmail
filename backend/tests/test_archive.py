"""The archive (phase 4): save, check, then bin / keep / label; browse, read, download, put back.

Every email here is made up.
"""

import base64
import hashlib
import io
import json
import os
import stat
import zipfile
from datetime import UTC, datetime

import httpx
import pyotp
import pytest
from sqlalchemy import select

from app.api import archive as archive_api
from app.api import rules as rules_api
from app.archive import jobs, mime, store
from app.config import get_settings
from app.db import get_sessionmaker
from app.gmail import oauth, sync
from app.gmail.client import GmailClient, QuotaBudget
from app.models import (
    AdminUser,
    ArchivedMessage,
    ArchiveJob,
    AuditEvent,
    GmailAccount,
    Message,
)
from app.rules.definition import RuleDefinition, build_query, definition_hash
from app.security import crypto
from app.security.passwords import hash_password
from tests.fake_gmail import FakeGmail, message

PASSWORD = "correct horse battery"
PDF = b"%PDF-1.4 made-up " + bytes(range(256)) * 40
PNG = b"\x89PNG\r\n\x1a\n" + bytes(64)


def _wrap(data: bytes) -> list[str]:
    text = base64.b64encode(data).decode()
    return [text[i : i + 76] for i in range(0, len(text), 76)]


def sample_eml(
    subject: str = "Invoice March", sender: str = "Shop <billing@shop.example>"
) -> bytes:
    """A made-up email: QP text, HTML with an inline image and trackers, a PDF attachment."""
    lines = [
        f"From: {sender}",
        "To: Owner <owner@gmail.com>",
        "Cc: a@b.example, C Person <c@d.example>",
        f"Subject: {subject}",
        "Date: Tue, 14 Nov 2023 10:00:00 +0000",
        "Message-ID: <m1@shop.example>",
        "MIME-Version: 1.0",
        'Content-Type: multipart/mixed; boundary="outer"',
        "",
        "This is a multi-part message.",
        "--outer",
        'Content-Type: multipart/related; boundary="rel"',
        "",
        "--rel",
        'Content-Type: multipart/alternative; boundary="alt"',
        "",
        "--alt",
        "Content-Type: text/plain; charset=utf-8",
        "Content-Transfer-Encoding: quoted-printable",
        "",
        "Caf=C3=A9 invoice, see the PDF. This line is soft =",
        "broken.",
        "--alt",
        "Content-Type: text/html; charset=utf-8",
        "",
        '<html><head><meta http-equiv="refresh" content="0;url=https://tracker.example/">'
        '<link rel="dns-prefetch" href="//tracker.example"></head><body><p>Café invoice</p>'
        '<img src="cid:logo@shop"><img src="https://tracker.example/pixel.gif">'
        '<a href="https://shop.example/">shop</a></body></html>',
        "--alt--",
        "--rel",
        "Content-Type: image/png",
        "Content-Transfer-Encoding: base64",
        "Content-ID: <logo@shop>",
        "",
        *_wrap(PNG),
        "--rel--",
        "--outer",
        "Content-Type: application/pdf",
        "Content-Disposition: attachment; filename*=utf-8''R%C3%A9sum%C3%A9.pdf",
        "Content-Transfer-Encoding: base64",
        "",
        *_wrap(PDF),
        "--outer--",
        "the epilogue",
        "",
    ]
    return "\r\n".join(lines).encode()


def plain_eml(subject: str) -> bytes:
    return (
        f"From: Bob <bob@news.example>\r\nSubject: {subject}\r\n"
        "Content-Type: text/plain; charset=us-ascii\r\n\r\nHello there.\r\n"
    ).encode()


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "archive_min_free_mb", 1)
    return tmp_path / "data"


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
                "inv1",
                sender="Shop <billing@shop.example>",
                subject="Invoice March",
                labels=("INBOX", "CATEGORY_UPDATES", "Label_9"),
                size=30_000,
                attachment=True,
            ),
            message(
                "inv2",
                sender="Shop <billing@shop.example>",
                subject="Invoice April",
                labels=("INBOX", "STARRED", "CATEGORY_UPDATES"),
                attachment=True,
            ),
            message(
                "news1",
                sender="Bob <bob@news.example>",
                subject="Weekly news",
                labels=("CATEGORY_PROMOTIONS",),
                days_ago=400,
            ),
        ]
    )
    fake.user_labels["Label_9"] = "Receipts"
    fake.raw = {
        "inv1": sample_eml(),
        "inv2": sample_eml("Invoice April"),
        "news1": plain_eml("Weekly news"),
    }
    monkeypatch.setattr(sync, "make_client", lambda account: fake)
    monkeypatch.setattr(archive_api, "_background", lambda: False)
    monkeypatch.setattr(rules_api, "_background", lambda: False)
    with get_sessionmaker()() as db:
        db.add(
            GmailAccount(
                email=fake.email, refresh_token_enc=crypto.encrypt("t"), scopes=oauth.SCOPE
            )
        )
        db.commit()
    assert sync.start_sync("full", background=False)
    return fake


def archive(client, headers, ids, mode="bin", **extra) -> dict:
    response = client.post(
        "/api/archive/jobs", json={"ids": ids, "mode": mode, **extra}, headers=headers
    )
    assert response.status_code == 202, response.text
    return client.get(f"/api/archive/jobs/{response.json()['id']}").json()


def archived(gmail_id: str) -> ArchivedMessage:
    with get_sessionmaker()() as db:
        row = db.scalar(select(ArchivedMessage).where(ArchivedMessage.gmail_id == gmail_id))
        assert row is not None
        row.attachments  # noqa: B018 - load before the session closes
        return row


# --- reading .eml files -----------------------------------------------------------------------


def test_scan_finds_bodies_and_attachments_in_place(tmp_path):
    path = tmp_path / "m.eml"
    path.write_bytes(sample_eml())
    s = mime.scan(path)
    assert s.from_email == "billing@shop.example"
    assert s.cc == "a@b.example, C Person <c@d.example>"
    assert [p.content_type for p in s.parts] == [
        "text/plain",
        "text/html",
        "image/png",
        "application/pdf",
    ]
    text = s.body("text")
    assert text is not None
    content, cut = mime.read_text(
        path,
        {"start": text.start, "end": text.end, "encoding": text.encoding, "charset": "utf-8"},
        10_000,
    )
    assert content == "Café invoice, see the PDF. This line is soft broken."
    assert not cut
    png, pdf = s.attachments
    assert png.content_id == "logo@shop"
    assert pdf.filename == "Résumé.pdf"
    assert b"".join(mime.decoded(path, pdf.start, pdf.end, pdf.encoding)) == PDF
    assert b"".join(mime.decoded(path, png.start, png.end, png.encoding)) == PNG


def test_scan_handles_a_single_part_email(tmp_path):
    path = tmp_path / "m.eml"
    path.write_bytes(plain_eml("Hi"))
    s = mime.scan(path)
    assert [p.content_type for p in s.parts] == ["text/plain"]
    assert s.attachments == []


@pytest.mark.parametrize("piece", [1, 3, 7, 4096])
def test_raw_sink_decodes_gmails_answer_in_pieces(tmp_path, piece):
    raw = sample_eml()
    body = json.dumps({"raw": base64.urlsafe_b64encode(raw).decode()}).encode()
    sink = store.RawSink(tmp_path / "out.part")
    sink(body[i : i + piece] for i in range(0, len(body), piece))
    assert (tmp_path / "out.part").read_bytes() == raw
    assert sink.sha256 == hashlib.sha256(raw).hexdigest()
    assert sink.size == len(raw)


def test_raw_sink_refuses_a_cut_short_download(tmp_path):
    sink = store.RawSink(tmp_path / "out.part")
    with pytest.raises(store.ArchiveError):
        sink(iter([b'{"raw": "aGVsbG8']))


def test_client_streams_raw_and_uploads_media(tmp_path, monkeypatch):
    monkeypatch.setattr(oauth, "refresh_access_token", lambda refresh: ("access", 3600))
    raw = sample_eml()
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/untrash"):
            return httpx.Response(200, json={"id": "m1"})
        if request.url.path.startswith("/upload/"):
            return httpx.Response(200, json={"id": "new1"})
        return httpx.Response(200, json={"raw": base64.urlsafe_b64encode(raw).decode()})

    client = GmailClient(
        "refresh",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        quota=QuotaBudget(10_000),
    )
    sink = store.RawSink(tmp_path / "x.part")
    assert client.download_raw("m1", sink)
    assert (tmp_path / "x.part").read_bytes() == raw
    assert calls[0].url.params["format"] == "raw"
    assert calls[0].url.params["fields"] == "raw"

    assert client.insert_raw(lambda: iter([raw[:10], raw[10:]]), len(raw)) == "new1"
    upload = calls[1]
    assert upload.url.path == "/upload/gmail/v1/users/me/messages"
    assert upload.url.params["uploadType"] == "media"
    assert upload.url.params["internalDateSource"] == "dateHeader"
    assert upload.headers["content-type"] == "message/rfc822"
    assert upload.read() == raw

    client.untrash("m1")
    assert calls[2].url.path.endswith("/messages/m1/untrash")


# --- archiving --------------------------------------------------------------------------------


def test_search_lists_matches_with_what_is_archived(client, signed_in, mailbox):
    found = client.post(
        "/api/archive/search", json={"query": "from:shop.example"}, headers=signed_in
    )
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["total"] == 2
    assert {i["gmail_id"] for i in body["items"]} == {"inv1", "inv2"}
    assert all(not i["archived"] for i in body["items"])
    by_ids = client.post("/api/archive/search", json={"ids": ["news1"]}, headers=signed_in)
    assert [i["subject"] for i in by_ids.json()["items"]] == ["Weekly news"]


def test_archive_saves_checks_then_bins_but_keeps_starred(client, signed_in, mailbox, data_dir):
    job = archive(client, signed_in, ["inv1", "inv2"], query="from:shop.example")
    assert job["status"] == "done", job
    assert job["done"] == 2

    saved = archived("inv1")
    path = data_dir / "archive" / saved.path
    assert saved.path == "2023/11/inv1.eml"
    assert path.read_bytes() == mailbox.raw["inv1"]
    assert saved.sha256 == hashlib.sha256(mailbox.raw["inv1"]).hexdigest()
    assert not os.stat(path).st_mode & stat.S_IWUSR  # read-only: written once
    assert saved.to_addrs == "Owner <owner@gmail.com>"
    assert saved.label_names == ["Inbox", "Updates", "Receipts"]
    assert saved.has_attachments
    assert [(a.filename, a.inline) for a in saved.attachments] == [
        ("", True),
        ("Résumé.pdf", False),
    ]
    assert saved.gmail_action == "binned"
    assert not list((data_dir / "tmp").glob("*"))

    assert mailbox.trashed == ["inv1"]  # the starred one is archived but stays in Gmail
    assert archived("inv2").gmail_action == "kept_starred"
    with get_sessionmaker()() as db:
        assert db.get(Message, "inv1") is None
        assert db.get(Message, "inv2") is not None
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == "archive.job"))
        assert event is not None
        assert event.detail["archived"] == 2


def test_an_archived_email_is_checked_not_saved_again(client, signed_in, mailbox, data_dir):
    archive(client, signed_in, ["inv1"], mode="keep")
    assert archived("inv1").gmail_action == "kept"
    assert mailbox.trashed == []
    job = archive(client, signed_in, ["inv1"], mode="bin")
    assert job["done"] == 1
    assert mailbox.downloads == ["inv1"]  # once
    assert mailbox.trashed == ["inv1"]


def test_a_changed_archive_file_is_never_binned(client, signed_in, mailbox, data_dir):
    archive(client, signed_in, ["news1"], mode="keep")
    path = data_dir / "archive" / archived("news1").path
    path.chmod(0o644)
    path.write_bytes(path.read_bytes() + b"tampered")
    job = archive(client, signed_in, ["news1"], mode="bin")
    assert job["status"] == "partial"
    assert job["failed"] == 1
    assert "hash" in job["failures"][0]["error"]
    assert mailbox.trashed == []


def test_label_mode_labels_the_gmail_copy(client, signed_in, mailbox):
    job = archive(client, signed_in, ["news1"], mode="label", label_name="Archived")
    assert job["status"] == "done", job
    label = next(i for i, n in mailbox.user_labels.items() if n == "Archived")
    assert mailbox.modified == [(["news1"], [label], [])]
    assert archived("news1").gmail_action == "labelled"
    bad = client.post(
        "/api/archive/jobs", json={"ids": ["news1"], "mode": "label"}, headers=signed_in
    )
    assert bad.status_code == 422


def test_a_nearly_full_disk_stops_archiving(client, signed_in, mailbox, monkeypatch):
    monkeypatch.setattr(get_settings(), "archive_min_free_mb", 10**12)
    job = archive(client, signed_in, ["inv1", "news1"])
    assert job["status"] == "error"
    assert "nearly full" in job["error"]
    assert job["done"] == 0
    assert mailbox.trashed == []
    with get_sessionmaker()() as db:
        assert db.scalar(select(ArchivedMessage)) is None


def test_a_gone_email_is_skipped(client, signed_in, mailbox):
    del mailbox.messages["news1"]
    job = archive(client, signed_in, ["news1", "inv1"])
    assert job["skipped"] == 1
    assert job["done"] == 1


def test_an_interrupted_job_is_reset(data_dir):
    with get_sessionmaker()() as db:
        db.add(ArchiveJob(created_by="matt", mode="bin", status="running"))
        db.commit()
    (data_dir / "tmp").mkdir(parents=True)
    (data_dir / "tmp" / "x.abcd.part").write_bytes(b"half")
    jobs.reset_interrupted()
    with get_sessionmaker()() as db:
        job = db.scalar(select(ArchiveJob))
        assert job is not None
        assert job.status == "error"
    assert not list((data_dir / "tmp").glob("*.part"))


# --- rules ------------------------------------------------------------------------------------

ARCHIVE_RULE = {
    "name": "Archive shop mail",
    "definition": {
        "conditions": {"senders": ["shop.example"]},
        "actions": ["archive"],
        "archive_mode": "keep",
    },
}


def test_existing_rules_keep_their_approval():
    """archive_mode is new: rules without it must hash as they did (D-016)."""
    defn = RuleDefinition.model_validate(
        {"conditions": {"senders": ["seek.com.au"], "older_than_days": 14}, "actions": ["trash"]}
    )
    old = defn.model_dump(mode="json")
    old.pop("archive_mode")
    old["conditions"].pop("ai_category")  # phase 5, likewise left out
    old["conditions"].pop("ai_min_confidence")
    expected = hashlib.sha256(
        json.dumps(old, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert definition_hash(defn) == expected


def test_archive_rule_definitions():
    labelled = RuleDefinition.model_validate(
        {
            "conditions": {"senders": ["shop.example"]},
            "actions": ["archive"],
            "archive_mode": "label",
            "label_name": "Archived",
        }
    )
    assert build_query(labelled) == "from:shop.example -is:starred -is:important -label:Archived"
    with pytest.raises(ValueError, match="combined"):
        RuleDefinition.model_validate(
            {"conditions": {"senders": ["a.b"]}, "actions": ["archive", "mark_read"]}
        )
    with pytest.raises(ValueError, match="label"):
        RuleDefinition.model_validate(
            {"conditions": {"senders": ["a.b"]}, "actions": ["archive"], "archive_mode": "label"}
        )


def test_rule_archives_and_a_second_run_does_nothing(client, signed_in, mailbox):
    rule = client.post("/api/rules", json=ARCHIVE_RULE, headers=signed_in).json()
    preview = client.post(f"/api/rules/{rule['id']}/preview", headers=signed_in).json()
    assert preview["matched"] == 1  # the starred invoice is never matched by a rule
    client.post(
        f"/api/rules/{rule['id']}/approve",
        json={"preview_run_id": preview["id"]},
        headers=signed_in,
    )
    assert client.post(f"/api/rules/{rule['id']}/run", json={}, headers=signed_in).json()["started"]
    run = client.get(f"/api/rules/{rule['id']}").json()["runs"][0]
    assert run["status"] == "done", run
    assert run["acted"] == 1
    saved = archived("inv1")
    assert saved.source == "rule"
    assert saved.rule_run_id == run["id"]
    assert mailbox.trashed == []

    client.post(f"/api/rules/{rule['id']}/run", json={}, headers=signed_in)
    again = client.get(f"/api/rules/{rule['id']}").json()["runs"][0]
    assert again["matched"] == 0
    assert mailbox.downloads == ["inv1"]


# --- browsing, reading, downloading ------------------------------------------------------------


def test_browse_filters_and_labels(client, signed_in, mailbox):
    archive(client, signed_in, ["inv1", "inv2", "news1"], mode="keep")
    get = lambda **params: client.get("/api/archive/messages", params=params).json()  # noqa: E731
    assert get()["total"] == 3
    assert [i["gmail_id"] for i in get()["items"]] == ["inv2", "inv1", "news1"]  # newest first
    assert {i["gmail_id"] for i in get(q="april")["items"]} == {"inv2"}
    assert {i["gmail_id"] for i in get(q="bob@")["items"]} == {"news1"}
    assert {i["gmail_id"] for i in get(label="Receipts")["items"]} == {"inv1"}
    assert {i["gmail_id"] for i in get(attachments="true")["items"]} == {"inv1", "inv2"}
    assert {i["gmail_id"] for i in get(before="2023-01-01T00:00:00Z")["items"]} == {"news1"}
    assert {i["gmail_id"] for i in get(after="2023-11-01T00:00:00+11:00")["items"]} == {
        "inv1",
        "inv2",
    }
    assert get(q="100%")["total"] == 0  # % is a character, not a wildcard
    labels = client.get("/api/archive/labels").json()
    assert labels == ["Inbox", "Promotions", "Receipts", "Starred", "Updates"]
    summary = client.get("/api/archive/summary").json()
    assert summary["messages"] == 3
    assert summary["attachments"] == 2
    overview = client.get("/api/overview").json()
    assert overview["archive"]["messages"] == 3


def test_reading_an_email_shows_text_and_a_sandboxed_html(client, signed_in, mailbox):
    archive(client, signed_in, ["inv1"], mode="keep")
    saved_id = archived("inv1").id
    detail = client.get(f"/api/archive/messages/{saved_id}").json()
    assert detail["text"] == "Café invoice, see the PDF. This line is soft broken."
    assert detail["has_html"]
    assert detail["cc_addrs"] == "a@b.example, C Person <c@d.example>"

    page = client.get(f"/api/archive/messages/{saved_id}/html")
    assert page.status_code == 200
    csp = page.headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "img-src data:;" in csp
    assert "sandbox allow-popups" in csp
    assert "script" not in csp
    assert page.headers["x-frame-options"] == "SAMEORIGIN"
    assert page.headers["referrer-policy"] == "no-referrer"
    html = page.text
    assert "Café invoice" in html
    assert 'src="data:image/png;base64,' + base64.b64encode(PNG).decode() + '"' in html
    assert "http-equiv" not in html
    assert "dns-prefetch" not in html
    assert '<base target="_blank">' in html


def test_downloads_give_back_the_exact_bytes(client, signed_in, mailbox):
    archive(client, signed_in, ["inv1", "news1"], mode="keep")
    saved = archived("inv1")
    eml = client.get(f"/api/archive/messages/{saved.id}/eml")
    assert eml.content == mailbox.raw["inv1"]
    assert eml.headers["content-disposition"].startswith("attachment;")

    pdf = next(a for a in saved.attachments if a.filename)
    download = client.get(f"/api/archive/messages/{saved.id}/attachments/{pdf.id}")
    assert download.content == PDF
    assert download.headers["content-type"] == "application/octet-stream"
    assert "filename*=UTF-8''R%C3%A9sum%C3%A9.pdf" in download.headers["content-disposition"]
    other = archived("news1")
    assert client.get(f"/api/archive/messages/{other.id}/attachments/{pdf.id}").status_code == 404

    exported = client.get("/api/archive/export", params={"q": "shop.example"})
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.content)) as zf:
        names = zf.namelist()
        assert len(names) == 1
        assert names[0].startswith("2023/11/2023-11-14 billing@shop.example - Invoice March")
        assert zf.read(names[0]) == mailbox.raw["inv1"]
    with get_sessionmaker()() as db:
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == "archive.exported"))
        assert event is not None
        assert event.detail["count"] == 1


def test_putting_back_untrashes_or_uploads_never_duplicates(client, signed_in, mailbox):
    archive(client, signed_in, ["inv1"])  # binned
    saved_id = archived("inv1").id

    back = client.post(f"/api/archive/messages/{saved_id}/restore", headers=signed_in)
    assert back.json() == {"how": "untrash", "gmail_id": "inv1"}
    assert mailbox.untrashed == ["inv1"]

    again = client.post(f"/api/archive/messages/{saved_id}/restore", headers=signed_in)
    assert again.status_code == 409
    assert "second copy" in again.json()["detail"]

    del mailbox.messages["inv1"]  # Gmail emptied its Bin
    uploaded = client.post(f"/api/archive/messages/{saved_id}/restore", headers=signed_in)
    assert uploaded.json() == {"how": "insert", "gmail_id": "ins1"}
    assert mailbox.raw["ins1"] == mailbox.raw["inv1"]
    assert mailbox.modified[-1] == (["ins1"], ["INBOX", "CATEGORY_UPDATES", "Label_9"], [])
    saved = archived("inv1")
    assert saved.restored_how == "insert"
    assert saved.restored_gmail_id == "ins1"


def test_the_archive_needs_sign_in_and_csrf(client, signed_in, mailbox):
    assert client.post("/api/archive/jobs", json={"ids": ["inv1"]}).status_code == 403
    client.cookies.clear()
    for path in ("/api/archive/messages", "/api/archive/summary", "/api/archive/export"):
        assert client.get(path).status_code == 401, path


def test_received_dates_place_files_by_month():
    when = datetime(2024, 1, 31, 23, 30, tzinfo=UTC)
    assert store.relative_path("abc", when) == "2024/01/abc.eml"
