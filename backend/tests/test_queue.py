"""The task queue (D-034) and when rules next run with the chosen sync frequency (D-035)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app import tasks
from app.db import get_sessionmaker
from app.gmail import sync
from app.mail import actions
from app.models import ActionJob, QueuedTask
from tests.test_mail import data_dir, mailbox, signed_in  # noqa: F401 - fixtures


def start(client, headers, selection, actions_, expected):
    response = client.post(
        "/api/mail/actions",
        json={"selection": selection, "actions": actions_, "expected_count": expected},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    return response.json()


class Busy:
    """Holds the mailbox lock, as a running task does."""

    def __enter__(self):
        assert sync._running.acquire(blocking=False)

    def __exit__(self, *_):
        sync._running.release()


def test_tasks_wait_their_turn_and_can_be_reordered_or_cancelled(
    client,
    signed_in,  # noqa: F811
    mailbox,  # noqa: F811
):
    with Busy():
        first = start(client, signed_in, {"sender": "billing@shop.example"}, ["trash"], 2)
        second = start(client, signed_in, {"ids": ["news"]}, ["mark_read"], 1)
        third = client.post("/api/gmail/sync", json={}, headers=signed_in).json()
        assert (first["status"], first["ahead"]) == ("queued", 1)
        assert second["ahead"] == 2 and third == {"started": True, "queued": True, "ahead": 3}

        listed = client.get("/api/jobs").json()
        waiting = [j for j in listed["jobs"] if j["status"] == "queued"]
        assert listed["queued"] == 3
        assert [(j["title"], j["place"]) for j in waiting] == [
            ("Move to Bin", 1), ("Mark read", 2), ("Sync", 3),
        ]  # fmt: skip

        to_top = client.post(
            f"/api/queue/{waiting[2]['queue_id']}/move", json={"to": "top"}, headers=signed_in
        )
        assert to_top.status_code == 204
        client.post(f"/api/queue/{waiting[0]['queue_id']}/move", json={"to": "down"},
                    headers=signed_in)  # fmt: skip
        order = [j["title"] for j in client.get("/api/jobs").json()["jobs"]
                 if j["status"] == "queued"]  # fmt: skip
        assert order == ["Sync", "Mark read", "Move to Bin"]

        # Cancelling a waiting action: via the queue, or Stop on the job (both cancel it).
        cancelled = client.post(f"/api/mail/jobs/{first['id']}/stop", headers=signed_in).json()
        assert cancelled["status"] == "cancelled"
        gone = client.post(f"/api/queue/{waiting[0]['queue_id']}/cancel", headers=signed_in)
        assert gone.status_code == 409  # it already left the queue

    tasks.run_pending()
    assert mailbox.trashed == []  # the cancelled Bin never ran
    assert client.get(f"/api/mail/jobs/{second['id']}").json()["status"] == "done"
    with get_sessionmaker()() as db:
        assert tasks.waiting(db) == []
        assert {t.status for t in db.scalars(select(QueuedTask))} == {"done", "cancelled"}


def test_a_paused_queue_starts_nothing_until_resumed(client, signed_in, mailbox):  # noqa: F811
    assert client.post("/api/queue/pause", headers=signed_in).status_code == 204
    job = start(client, signed_in, {"sender": "billing@shop.example"}, ["trash"], 2)
    assert job["status"] == "queued" and mailbox.trashed == []
    assert client.get("/api/jobs").json()["queue_paused"] is True
    assert client.post("/api/queue/resume", headers=signed_in).status_code == 204
    assert client.get(f"/api/mail/jobs/{job['id']}").json()["status"] == "done"
    assert sorted(mailbox.trashed) == ["inv1", "inv2"]


def test_a_restart_keeps_the_queue_and_fails_what_was_running(signed_in, mailbox):  # noqa: F811
    with get_sessionmaker()() as db:
        job = ActionJob(created_by="matt", actions=["trash"], gmail_ids=["inv1"], requested=1,
                        status="queued")  # fmt: skip
        db.add(job)
        db.flush()
        waiting = tasks.enqueue(db, "action", "Move to Bin", "", {"job_id": job.id}, "matt")
        cut = tasks.enqueue(db, "sync", "Sync", "", {"full": False}, "matt")
        cut.status = "running"
        db.commit()
        ids = (job.id, waiting.id, cut.id)
    actions.reset_interrupted()
    tasks.reset_interrupted()
    with get_sessionmaker()() as db:
        assert db.get(ActionJob, ids[0]).status == "queued"
        assert db.get(QueuedTask, ids[1]).status == "queued"
        assert db.get(QueuedTask, ids[2]).status == "failed"


def test_rules_say_when_they_next_run_and_run_now_queues(client, signed_in, mailbox):  # noqa: F811
    body = {"name": "Old shop mail", "definition": {
        "conditions": {"senders": ["shop.example"], "older_than_days": 30}, "actions": ["trash"]}}  # fmt: skip
    rule = client.post("/api/rules", json=body, headers=signed_in).json()
    assert rule["next_run_at"] is None  # not approved yet
    preview = client.post(f"/api/rules/{rule['id']}/preview", headers=signed_in).json()
    client.post(f"/api/rules/{rule['id']}/approve", json={"preview_run_id": preview["id"]},
                headers=signed_in)  # fmt: skip
    listed = client.get("/api/rules").json()[0]
    due = datetime.fromisoformat(listed["next_run_at"])
    assert timedelta(hours=23) < due - datetime.now(UTC) <= timedelta(hours=24)

    client.put("/api/gmail/schedule", json={"sync_interval_hours": 0}, headers=signed_in)
    assert client.get("/api/rules").json()[0]["next_run_at"] is None  # scheduled syncs off

    with Busy():
        queued = client.post(f"/api/rules/{rule['id']}/run", json={}, headers=signed_in).json()
        assert queued["queued"] is True and queued["ahead"] == 1
        assert client.get("/api/rules").json()[0]["run_queued"] is True
        twice = client.post(f"/api/rules/{rule['id']}/run", json={}, headers=signed_in).json()
        assert twice == {**twice, "started": False, "queued": True}  # not queued twice
    tasks.run_pending()
    assert "inv1" in mailbox.trashed and "star" not in mailbox.trashed
    assert client.get("/api/rules").json()[0]["run_queued"] is False
