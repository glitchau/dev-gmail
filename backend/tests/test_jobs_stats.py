"""Background jobs in one list, stopping a one-off action (D-032), and the stats (D-033)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import get_sessionmaker
from app.mail import actions
from app.models import ActionJob, ArchivedMessage, AuditEvent
from tests.test_mail import act, data_dir, mailbox, signed_in  # noqa: F401 - fixtures


def test_jobs_list_shows_actions_and_the_sync(client, signed_in, mailbox):  # noqa: F811
    act(client, signed_in, {"sender": "billing@shop.example"}, ["trash"], 2)
    out = client.get("/api/jobs").json()
    assert out["running"] is False
    job = next(j for j in out["jobs"] if j["kind"] == "action")
    assert job["title"] == "Move to Bin" and job["detail"] == "sender billing@shop.example"
    assert (job["status"], job["total"], job["done"], job["bytes"]) == ("done", 2, 2, 500_000)
    assert job["frees_space"] is True and job["can_stop"] is False
    sync_item = next(j for j in out["jobs"] if j["kind"] == "sync")
    assert sync_item["title"] == "Full sync" and sync_item["status"] == "done"


def test_jobs_list_needs_sign_in(client):
    assert client.get("/api/jobs").status_code == 401
    assert client.get("/api/stats").status_code == 401


def test_a_running_job_is_listed_first_and_can_be_stopped(
    client,
    signed_in,  # noqa: F811
    mailbox,  # noqa: F811
    monkeypatch,
):
    with get_sessionmaker()() as db:
        job = ActionJob(
            created_by="matt", actions=["trash"], scope="sender billing@shop.example",
            gmail_ids=["inv1", "inv2"], requested=2, status="running",
        )  # fmt: skip
        db.add(job)
        db.commit()
        job_id = job.id
    listed = client.get("/api/jobs").json()
    assert listed["running"] is True
    assert listed["jobs"][0]["id"] == job_id and listed["jobs"][0]["can_stop"] is True

    # One email a chunk; Stop is pressed while the first is being binned.
    monkeypatch.setattr(actions, "CHUNK", 1)
    trash = mailbox.trash

    def trash_then_stop(message_id: str) -> None:
        trash(message_id)
        stopped = client.post(f"/api/mail/jobs/{job_id}/stop", headers=signed_in)
        assert stopped.status_code == 200 and stopped.json()["stop_requested"] is True

    monkeypatch.setattr(mailbox, "trash", trash_then_stop)
    actions.run_job(job_id)
    done = client.get(f"/api/mail/jobs/{job_id}").json()
    assert done["status"] == "stopped" and done["done"] == 1
    assert mailbox.trashed == ["inv1"]  # what was done stays done; the rest is left alone
    again = client.post(f"/api/mail/jobs/{job_id}/stop", headers=signed_in)
    assert again.status_code == 409
    assert client.post("/api/mail/jobs/999/stop", headers=signed_in).status_code == 404
    with get_sessionmaker()() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "mail.action_stop"))
    shown = client.get("/api/activity?kind=actions").json()
    assert {"mail.action", "mail.action_stop"} <= {e["action"] for e in shown}


def test_stats_count_bins_archives_and_tidying(client, signed_in, mailbox):  # noqa: F811
    empty = client.get("/api/stats").json()
    assert empty["since"] is None and empty["freed"] == {"emails": 0, "bytes": 0}
    assert len(empty["months"]) == 12

    act(client, signed_in, {"sender": "billing@shop.example"}, ["trash"], 2)
    act(client, signed_in, {"ids": ["news"]}, ["label", "mark_read"], 1, label_name="Read")
    act(client, signed_in, {"ids": ["reply"]}, ["archive"], 1, archive_mode="bin")
    with get_sessionmaker()() as db:
        archived = db.scalar(select(ArchivedMessage))
        assert archived is not None and archived.gmail_action == "binned"
        archived_size = archived.size_bytes
        # A rule's daily run, as the engine records it.
        db.add(
            AuditEvent(
                actor="rule", action="rule.run",
                created_at=datetime.now(UTC) - timedelta(days=45),
                detail={"rule": "Old jobs", "trigger": "schedule", "status": "done",
                        "actions": ["trash"], "acted": 3, "bytes": 900_000},
            )
        )  # fmt: skip
        db.commit()

    s = client.get("/api/stats").json()
    assert s["binned_by"]["one_off"] == {"emails": 2, "bytes": 500_000}
    assert s["binned_by"]["rules"] == {"emails": 3, "bytes": 900_000}
    assert s["binned_by"]["archived"] == {"emails": 1, "bytes": archived_size}
    assert s["binned"] == {"emails": 5, "bytes": 1_400_000}
    assert s["freed"] == {"emails": 6, "bytes": 1_400_000 + archived_size}
    # The rule's run was 45 days ago: Gmail's Bin has emptied it already.
    assert s["in_bin_bytes"] == 500_000 + archived_size
    assert s["archive"]["emails"] == 1 and s["archive"]["attachments"] == 1
    assert s["tidied"] == {"labelled": 1, "marked_read": 1, "out_of_inbox": 0}
    assert s["biggest"]["bytes"] == 900_000 and s["biggest"]["what"] == "Rule “Old jobs”"
    assert s["months"][-1]["binned"] == 2 and s["months"][-1]["archived"] == 1
    assert sum(m["freed_bytes"] for m in s["months"]) == s["freed"]["bytes"]
    assert s["mailbox"]["emails"] == 2  # star and news are left
    assert 0 < s["cleared_share"] < 1
    assert s["since"] is not None
