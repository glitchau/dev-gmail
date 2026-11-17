"""The Gmail client's quota budget and retries (D-015), against a fake HTTP transport."""

import httpx
import pytest

from app.gmail import oauth
from app.gmail.client import ATTEMPTS, COST, GmailApiError, GmailClient, QuotaBudget

# The error Gmail returned on the owner's first sync, 2026-11-17.
QUOTA_BODY = {
    "error": {
        "code": 403,
        "message": "Quota exceeded for quota metric 'Total Query Cost' and limit 'Units per "
        "minute per user' of service 'gmail.googleapis.com' for consumer 'project_number:1'.",
        "status": "PERMISSION_DENIED",
    }
}


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(oauth, "refresh_access_token", lambda refresh: ("access", 3600))


def make_client(responses: list[httpx.Response], clock: Clock) -> tuple[GmailClient, list]:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return responses.pop(0) if len(responses) > 1 else responses[0]

    quota = QuotaBudget(1000, clock=clock, sleep=clock.sleep)
    client = GmailClient(
        "refresh",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        quota=quota,
        sleep=clock.sleep,
    )
    return client, calls


def test_budget_waits_only_when_spent():
    clock = Clock()
    budget = QuotaBudget(10, burst=20, clock=clock, sleep=clock.sleep)
    assert budget.take(20) == 0
    assert budget.take(10) == pytest.approx(1.0)
    clock.now += 2
    assert budget.take(10) == 0


def test_budget_keeps_a_sync_under_gmails_limit():
    """Reading 3,000 emails' metadata at 150 units/s takes about 100 s: under 15,000 a minute."""
    clock = Clock()
    budget = QuotaBudget(150, clock=clock, sleep=clock.sleep)
    for _ in range(3000):
        budget.take(COST["get"])
    per_minute = 3000 * COST["get"] / (clock.now / 60)
    assert per_minute < 15_000


def test_pause_holds_back_the_next_call():
    clock = Clock()
    budget = QuotaBudget(10, burst=10, clock=clock, sleep=clock.sleep)
    budget.pause(5)
    assert budget.take(1) == pytest.approx(5.1)


def test_quota_exceeded_waits_and_retries():
    clock = Clock()
    client, calls = make_client(
        [
            httpx.Response(403, json=QUOTA_BODY, headers={"Retry-After": "3"}),
            httpx.Response(200, json={"emailAddress": "me@example.com", "historyId": "1"}),
        ],
        clock,
    )
    assert client.profile()["emailAddress"] == "me@example.com"
    assert len(calls) == 2
    assert any(3 <= s <= 4 for s in clock.slept)


def test_429_without_retry_after_backs_off():
    clock = Clock()
    client, calls = make_client(
        [httpx.Response(429, json={}), httpx.Response(429, json={}), httpx.Response(200, json={})],
        clock,
    )
    client.profile()
    assert len(calls) == 3 and sum(clock.slept) >= 2 + 4


def test_other_403s_are_not_retried():
    clock = Clock()
    denied = {"error": {"code": 403, "message": "Request had insufficient authentication scopes."}}
    client, calls = make_client([httpx.Response(403, json=denied)], clock)
    with pytest.raises(GmailApiError, match="insufficient"):
        client.profile()
    assert len(calls) == 1


def test_gives_up_after_the_last_attempt():
    clock = Clock()
    client, calls = make_client([httpx.Response(403, json=QUOTA_BODY)], clock)
    with pytest.raises(GmailApiError, match="slow down"):
        client.profile()
    assert len(calls) == ATTEMPTS


def test_metadata_of_a_deleted_message_is_none():
    clock = Clock()
    client, _ = make_client([httpx.Response(404, json={"error": {"message": "gone"}})], clock)
    assert client.get_metadata("x") is None
