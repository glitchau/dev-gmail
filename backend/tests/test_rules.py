"""Rules (phase 3): the Gmail search, preview and approval, runs, the cap, the daily run."""

import threading
import time
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app import tasks
from app.api import rules as rules_api
from app.db import get_sessionmaker
from app.gmail import oauth, sync
from app.models import AdminUser, AuditEvent, GmailAccount, Message, Rule, RuleRun, RuleRunItem
from app.rules import engine
from app.rules.definition import TEMPLATES, RuleDefinition, build_query
from app.security import crypto
from app.security.passwords import hash_password
from tests.fake_gmail import FakeGmail, message

PASSWORD = "correct horse battery"
JOBS = {
    "name": "Old job adverts",
    "definition": {
        "conditions": {"senders": ["seek.com.au"], "older_than_days": 14},
        "actions": ["trash"],
    },
}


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
            message("old1", days_ago=20),
            message("old2", days_ago=30, labels=("INBOX", "CATEGORY_UPDATES")),
            message("new1", days_ago=2),
            message("star", days_ago=40, labels=("INBOX", "STARRED", "CATEGORY_UPDATES")),
            message("imp", days_ago=40, labels=("INBOX", "IMPORTANT", "CATEGORY_UPDATES")),
            message(
                "promo",
                sender="Shop <news@shop.example>",
                days_ago=50,
                labels=("INBOX", "UNREAD", "CATEGORY_PROMOTIONS"),
            ),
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


def create(client, headers, body=JOBS) -> dict:
    response = client.post("/api/rules", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def preview_and_approve(client, headers, rule_id: int) -> dict:
    preview = client.post(f"/api/rules/{rule_id}/preview", headers=headers).json()
    approved = client.post(
        f"/api/rules/{rule_id}/approve", json={"preview_run_id": preview["id"]}, headers=headers
    )
    assert approved.status_code == 200, approved.text
    return preview


def run(client, headers, rule_id: int, **body) -> dict:
    response = client.post(f"/api/rules/{rule_id}/run", json=body, headers=headers)
    assert response.status_code == 202, response.text
    return response.json()


def last_run(rule_id: int) -> RuleRun:
    with get_sessionmaker()() as db:
        return db.scalar(
            select(RuleRun)
            .where(RuleRun.rule_id == rule_id, RuleRun.trigger != "preview")
            .order_by(RuleRun.id.desc())
        )


# --- the Gmail search ----------------------------------------------------------------------


def test_query_for_the_job_adverts_template():
    defn = RuleDefinition.model_validate(TEMPLATES["job-adverts"]["definition"])
    assert build_query(defn) == (
        "from:(seek.com.au OR jobs-noreply@linkedin.com OR jobalerts-noreply@linkedin.com "
        "OR indeed.com OR jora.com) older_than:14d -is:starred -is:important"
    )


def test_query_conditions_and_only_mail_with_work_left():
    defn = RuleDefinition.model_validate(
        {
            "conditions": {
                "senders": ["News@Shop.example"],
                "subject": "sale",
                "category": "promotions",
                "larger_than_mb": 1.5,
                "has_attachment": True,
                "unread": True,
            },
            "extra_query": "-from:boss@work.example",
            "actions": ["label", "mark_read", "remove_inbox"],
            "label_name": "Old shop/Sales",
            "include_important": True,
        }
    )
    assert build_query(defn) == (
        "from:news@shop.example subject:(sale) category:promotions larger:1536K has:attachment "
        "is:unread (-from:boss@work.example) -is:starred "
        "(in:inbox OR is:unread OR -label:Old-shop-Sales)"
    )


@pytest.mark.parametrize(
    ("definition", "message_part"),
    [
        ({"actions": ["trash"]}, "at least one condition"),
        (
            {
                "conditions": {"older_than_days": 3},
                "actions": ["trash", "label"],
                "label_name": "x",
            },
            "combined",
        ),
        ({"conditions": {"older_than_days": 3}, "actions": ["label"]}, "label's name"),
        ({"conditions": {"senders": ["not an address"]}, "actions": ["trash"]}, "not an address"),
        ({"conditions": {"words": "a (b)"}, "actions": ["trash"]}, "brackets"),
        ({"conditions": {"older_than_days": 3}, "actions": []}, "at least 1"),
    ],
)
def test_invalid_definitions(definition, message_part):
    with pytest.raises(ValidationError, match=message_part):
        RuleDefinition.model_validate(definition)


def test_query_endpoint_explains_what_is_missing(client, signed_in):
    ok = client.post("/api/rules/query", json={"definition": JOBS["definition"]}, headers=signed_in)
    assert ok.json()["query"].startswith("from:seek.com.au older_than:14d")
    bad = client.post(
        "/api/rules/query", json={"definition": {"actions": ["trash"]}}, headers=signed_in
    ).json()
    assert bad["query"] is None and "condition" in bad["error"]


# --- preview and approval -------------------------------------------------------------------


def test_preview_changes_nothing_and_shows_a_sample(client, signed_in, mailbox):
    rule = create(client, signed_in)
    assert rule["approved"] is False
    preview = client.post(f"/api/rules/{rule['id']}/preview", headers=signed_in).json()
    assert preview["matched"] == 2  # old1, old2: not new1, not starred, not Important
    assert {i["gmail_id"] for i in preview["items"]} == {"old1", "old2"}
    assert mailbox.trashed == [] and mailbox.modified == []


def test_a_rule_cannot_run_before_approval(client, signed_in, mailbox):
    rule = create(client, signed_in)
    response = client.post(f"/api/rules/{rule['id']}/run", json={}, headers=signed_in)
    assert response.status_code == 409
    assert mailbox.trashed == []


def test_changing_a_rule_needs_a_new_approval(client, signed_in, mailbox):
    rule = create(client, signed_in)
    old_preview = preview_and_approve(client, signed_in, rule["id"])
    changed = {
        **JOBS,
        "definition": {**JOBS["definition"], "conditions": {"senders": ["seek.com.au"]}},
    }
    updated = client.put(f"/api/rules/{rule['id']}", json=changed, headers=signed_in).json()
    assert updated["approved"] is False
    stale = client.post(
        f"/api/rules/{rule['id']}/approve",
        json={"preview_run_id": old_preview["id"]},
        headers=signed_in,
    )
    assert stale.status_code == 409

    renamed = client.put(
        f"/api/rules/{rule['id']}", json={**changed, "name": "New name"}, headers=signed_in
    )
    assert renamed.json()["approved"] is False  # still the unapproved definition


def test_a_rename_keeps_the_approval(client, signed_in, mailbox):
    rule = create(client, signed_in)
    preview_and_approve(client, signed_in, rule["id"])
    renamed = client.put(
        f"/api/rules/{rule['id']}", json={**JOBS, "name": "Renamed"}, headers=signed_in
    )
    assert renamed.json()["approved"] is True


def test_an_old_preview_cannot_approve(client, signed_in, mailbox):
    rule = create(client, signed_in)
    preview = client.post(f"/api/rules/{rule['id']}/preview", headers=signed_in).json()
    with get_sessionmaker()() as db:
        db.get(RuleRun, preview["id"]).started_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
    response = client.post(
        f"/api/rules/{rule['id']}/approve",
        json={"preview_run_id": preview["id"]},
        headers=signed_in,
    )
    assert response.status_code == 409


# --- runs ------------------------------------------------------------------------------------


def test_a_run_saves_its_progress_as_it_goes(client, signed_in, mailbox, monkeypatch):
    """D-037: the total once the search is done, then the counts after every chunk."""
    rule = create(client, signed_in)
    preview_and_approve(client, signed_in, rule["id"])
    monkeypatch.setattr(engine, "CHUNK", 1)
    seen = []
    trash = mailbox.trash

    def trash_and_look(message_id: str) -> None:
        trash(message_id)
        job = next(j for j in client.get("/api/jobs").json()["jobs"] if j["kind"] == "rule")
        seen.append((job["status"], job["total"], job["done"]))

    monkeypatch.setattr(mailbox, "trash", trash_and_look)
    run(client, signed_in, rule["id"])
    assert seen == [("running", 2, 0), ("running", 2, 1)]  # what the jobs list showed
    done = last_run(rule["id"])
    assert (done.status, done.acted, done.bytes) == ("done", 2, 20_000)


def test_a_run_cut_short_by_a_restart_is_recorded(client, signed_in, mailbox):
    rule = create(client, signed_in)
    with get_sessionmaker()() as db:
        db.add(RuleRun(rule_id=rule["id"], trigger="schedule", status="running",
                       definition_hash="x", query="q"))  # fmt: skip
        db.commit()
    engine.reset_interrupted()
    stuck = last_run(rule["id"])
    assert stuck.status == "error" and "restart" in stuck.error


def test_run_bins_what_matches_and_records_it(client, signed_in, mailbox):
    rule = create(client, signed_in)
    preview_and_approve(client, signed_in, rule["id"])
    assert run(client, signed_in, rule["id"]) == {
        "started": True,
        "queued": False,
        "ahead": None,
        "over_cap": False,
        "matched": None,
        "cap": 500,
    }
    assert sorted(mailbox.trashed) == ["old1", "old2"]
    done = last_run(rule["id"])
    assert done.status == "done" and done.trigger == "manual"
    assert done.matched == 2 and done.acted == 2 and done.bytes == 20_000
    with get_sessionmaker()() as db:
        assert db.get(Message, "old1") is None and db.get(Message, "new1") is not None
        items = db.scalars(select(RuleRunItem).where(RuleRunItem.run_id == done.id)).all()
        assert {(i.gmail_id, i.outcome) for i in items} == {("old1", "done"), ("old2", "done")}
        assert (
            db.scalar(select(AuditEvent).where(AuditEvent.action == "rule.run")).detail["acted"]
            == 2
        )

    listed = client.get("/api/rules").json()[0]
    assert listed["stats"] == {"runs": 1, "acted": 2, "bytes": 20_000}
    assert listed["last_run_status"] == "done"


def test_important_mail_only_when_allowed(client, signed_in, mailbox):
    body = {
        "name": "Everything old from Seek",
        "definition": {**JOBS["definition"], "include_important": True},
    }
    rule = create(client, signed_in, body)
    preview_and_approve(client, signed_in, rule["id"])
    run(client, signed_in, rule["id"])
    assert sorted(mailbox.trashed) == ["imp", "old1", "old2"]  # never the starred one


def test_over_the_cap_asks_first(client, signed_in, mailbox, monkeypatch):
    monkeypatch.setattr(engine, "CAP", 1)
    monkeypatch.setattr(rules_api.engine, "CAP", 1)
    rule = create(client, signed_in)
    preview_and_approve(client, signed_in, rule["id"])
    answer = client.post(f"/api/rules/{rule['id']}/run", json={}, headers=signed_in).json()
    assert answer["started"] is False and answer["over_cap"] is True and answer["matched"] == 2
    assert mailbox.trashed == []

    run(client, signed_in, rule["id"], allow_up_to=2)
    assert sorted(mailbox.trashed) == ["old1", "old2"]


def test_scheduled_run_over_the_cap_waits_for_the_owner(client, signed_in, mailbox, monkeypatch):
    monkeypatch.setattr(engine, "CAP", 1)
    rule = create(client, signed_in)
    preview_and_approve(client, signed_in, rule["id"])
    sync.start_sync("auto", background=False, run_rules=True)
    assert mailbox.trashed == []
    assert last_run(rule["id"]).status == "needs_approval"
    assert client.get("/api/rules").json()[0]["pending_count"] == 2


def test_daily_run_after_sync_runs_only_approved_enabled_rules(client, signed_in, mailbox):
    approved = create(client, signed_in)
    preview_and_approve(client, signed_in, approved["id"])
    create(client, signed_in, {**JOBS, "name": "Not approved"})
    paused = create(
        client,
        signed_in,
        {
            "name": "Paused promotions",
            "definition": {"conditions": {"category": "promotions"}, "actions": ["trash"]},
        },
    )
    preview_and_approve(client, signed_in, paused["id"])
    client.post(f"/api/rules/{paused['id']}/enabled", json={"enabled": False}, headers=signed_in)

    sync.start_sync("auto", background=False, run_rules=True)
    assert sorted(mailbox.trashed) == ["old1", "old2"]
    assert last_run(approved["id"]).trigger == "schedule"
    with get_sessionmaker()() as db:
        assert db.scalars(select(Rule.id)).all()  # all still there
    assert last_run(paused["id"]) is None


def test_sync_and_run_rules_runs_the_approved_rules_as_manual(client, signed_in, mailbox):
    approved = create(client, signed_in)
    create(client, signed_in, {**JOBS, "name": "Not approved"})
    assert client.get("/api/gmail/status").json()["rules_to_run"] == 0
    preview_and_approve(client, signed_in, approved["id"])
    assert client.get("/api/gmail/status").json()["rules_to_run"] == 1

    # Sync now on its own leaves the rules alone (D-035).
    client.post("/api/gmail/sync", json={}, headers=signed_in)
    assert mailbox.trashed == [] and last_run(approved["id"]) is None

    # Sync and run rules (D-046): the sync, then every approved rule, recorded as a manual run.
    answer = client.post("/api/gmail/sync", json={"run_rules": True}, headers=signed_in)
    assert answer.status_code == 202
    assert sorted(mailbox.trashed) == ["old1", "old2"]
    assert last_run(approved["id"]).trigger == "manual"


def test_label_read_and_remove_from_inbox_then_nothing_left_to_do(client, signed_in, mailbox):
    body = {
        "name": "File old promotions",
        "definition": {
            "conditions": {"category": "promotions"},
            "actions": ["label", "mark_read", "remove_inbox"],
            "label_name": "Old promos",
        },
    }
    rule = create(client, signed_in, body)
    preview_and_approve(client, signed_in, rule["id"])
    run(client, signed_in, rule["id"])
    assert mailbox.user_labels == {"Label_1": "Old promos"}
    labels = mailbox.messages["promo"]["labelIds"]
    assert "Label_1" in labels and "INBOX" not in labels and "UNREAD" not in labels
    with get_sessionmaker()() as db:
        local = db.get(Message, "promo")
        assert local.is_unread is False and "INBOX" not in local.label_ids

    # Running again: already labelled, read and out of the Inbox, so nothing matches.
    run(client, signed_in, rule["id"])
    assert last_run(rule["id"]).matched == 0 and len(mailbox.modified) == 1


def test_a_failed_run_is_recorded(client, signed_in, mailbox):
    rule = create(client, signed_in)
    preview_and_approve(client, signed_in, rule["id"])

    def broken(query=None):
        raise RuntimeError("Gmail is down")

    mailbox.list_ids = broken
    run(client, signed_in, rule["id"], allow_up_to=500)
    failed = last_run(rule["id"])
    assert failed.status == "error" and "Gmail is down" in failed.error


def test_a_preview_saves_its_count_as_it_searches(client, signed_in, mailbox, monkeypatch):
    """D-039: the running total is saved while Gmail's search is read, page by page."""
    rule = create(client, signed_in)
    monkeypatch.setattr(engine, "PREVIEW_SAVE_EVERY", 1)
    seen = []
    list_ids = mailbox.list_ids

    def list_and_look(query=None):
        for message_id in list_ids(query):
            yield message_id
            with get_sessionmaker()() as db:
                run = db.scalars(select(RuleRun).order_by(RuleRun.id.desc())).first()
                seen.append((run.status, run.matched))

    monkeypatch.setattr(mailbox, "list_ids", list_and_look)
    preview = client.post(f"/api/rules/{rule['id']}/preview", headers=signed_in).json()
    assert preview["status"] == "preview" and preview["matched"] == 2
    assert seen == [("previewing", 1), ("previewing", 2)]


def test_a_preview_answers_at_once_and_approval_waits_for_it(
    client, signed_in, mailbox, monkeypatch
):
    """A broad search can take minutes: the request must not wait for it (nginx stops at 60 s)."""
    rule = create(client, signed_in)
    monkeypatch.setattr(tasks, "INLINE", False)
    gate = threading.Event()
    list_ids = mailbox.list_ids

    def slow(query=None):
        assert gate.wait(10)
        yield from list_ids(query)

    monkeypatch.setattr(mailbox, "list_ids", slow)
    started = client.post(f"/api/rules/{rule['id']}/preview", headers=signed_in).json()
    assert started["status"] == "previewing" and started["items"] == []
    early = client.post(
        f"/api/rules/{rule['id']}/approve", json={"preview_run_id": started["id"]},
        headers=signed_in,
    )  # fmt: skip
    assert early.status_code == 409 and "Wait" in early.json()["detail"]
    gate.set()
    for _ in range(100):
        done = client.get(f"/api/rules/runs/{started['id']}").json()
        if done["status"] != "previewing":
            break
        time.sleep(0.05)
    assert done["status"] == "preview" and done["matched"] == 2 and len(done["items"]) == 2
    approved = client.post(
        f"/api/rules/{rule['id']}/approve", json={"preview_run_id": started["id"]},
        headers=signed_in,
    )  # fmt: skip
    assert approved.status_code == 200


def test_google_refusing_gives_a_clear_message(client, signed_in, mailbox):
    rule = create(client, signed_in)

    def refused(query=None):
        raise oauth.OAuthError("Google refused (400 invalid_grant).")

    mailbox.list_ids = refused
    response = client.post(f"/api/rules/{rule['id']}/preview", headers=signed_in)
    assert response.status_code == 200  # previews run in the background and record why (D-039)
    preview = response.json()
    assert preview["status"] == "error" and "invalid_grant" in preview["error"]
    assert "connect Gmail again" in preview["error"]


def test_templates_are_valid(client, signed_in):
    names = [t["name"] for t in client.get("/api/rules/templates").json()]
    assert "Job adverts older than 14 days" in names


def test_rule_detail_lists_runs(client, signed_in, mailbox):
    rule = create(client, signed_in)
    preview_and_approve(client, signed_in, rule["id"])
    run(client, signed_in, rule["id"])
    detail = client.get(f"/api/rules/{rule['id']}").json()
    assert [r["trigger"] for r in detail["runs"]] == ["manual", "preview"]
    run_detail = client.get(f"/api/rules/runs/{detail['runs'][0]['id']}").json()
    assert len(run_detail["items"]) == 2


def test_delete_rule(client, signed_in, mailbox):
    rule = create(client, signed_in)
    assert client.delete(f"/api/rules/{rule['id']}", headers=signed_in).status_code == 204
    assert client.get("/api/rules").json() == []


# --- activity --------------------------------------------------------------------------------


def test_activity_lists_and_filters(client, signed_in, mailbox):
    rule = create(client, signed_in)
    preview_and_approve(client, signed_in, rule["id"])
    run(client, signed_in, rule["id"])
    everything = [e["action"] for e in client.get("/api/activity").json()]
    assert everything[0] == "rule.run" and "login.succeeded" not in everything[:3]
    actions = {e["action"] for e in client.get("/api/activity", params={"kind": "actions"}).json()}
    assert {"rule.run", "rule.approved", "rule.created"} <= actions
    assert not any(a.startswith(("login", "totp")) for a in actions)
    security = {
        e["action"] for e in client.get("/api/activity", params={"kind": "security"}).json()
    }
    assert security == {"totp.enabled"}


def test_writes_need_csrf(client, signed_in):
    assert client.post("/api/rules", json=JOBS).status_code == 403
