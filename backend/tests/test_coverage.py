# ruff: noqa: F811 - signed_in is the fixture imported from test_gmail
"""Every sender should have a rule (D-041): Keep rules, adding senders, who has none."""

import pytest

from app.rules.coverage import Coverage
from tests.fake_gmail import FakeGmail, message
from tests.test_gmail import connect, signed_in  # noqa: F401


@pytest.fixture
def mailbox():
    return FakeGmail(
        [
            message("a1", sender="Seek <jobs@seek.com.au>"),
            message("a2", sender="Seek <jobs@seek.com.au>"),
            message("b1", sender="Shop <news@shop.example>", size=50_000),
            message("c1", sender="Shop deals <deals@mail.shop.example>"),
            message("d1", sender="Mum <mum@example.com>"),
            message("e1", sender="Me <owner@gmail.com>", labels=("SENT",)),
        ]
    )


def rule(client, headers, senders: list[str], actions=("trash",), name="A rule") -> dict:
    body = {"name": name, "definition": {"conditions": {"senders": senders},
                                         "actions": list(actions)}}  # fmt: skip
    response = client.post("/api/rules", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def without(client, **params) -> dict:
    return client.get("/api/analysis/senders/without-rule", params=params).json()


def test_coverage_by_address_domain_and_subdomain():
    cover = Coverage(["news@shop.example", "@seek.com.au", "example.com"])
    assert cover.covers("news@shop.example", "shop.example")
    assert not cover.covers("deals@shop.example", "shop.example")
    assert cover.covers("jobs@seek.com.au", "seek.com.au")
    assert cover.covers("x@mail.example.com", "mail.example.com")  # a subdomain
    assert not cover.covers("x@notexample.com", "notexample.com")


def test_senders_without_a_rule(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    data = without(client)
    assert (data["senders"], data["covered"], data["total"]) == (4, 0, 4)  # sent mail left out
    assert data["rows"][0]["key"] == "jobs@seek.com.au"  # most emails first
    rule(client, signed_in, ["@seek.com.au", "news@shop.example"])  # not approved: still counts
    data = without(client)
    assert data["covered"] == 2
    assert {r["key"] for r in data["rows"]} == {"deals@mail.shop.example", "mum@example.com"}
    assert [r["key"] for r in without(client, q="MUM")["rows"]] == ["mum@example.com"]
    rule(client, signed_in, ["shop.example"], name="Shop")  # a domain covers its subdomains
    assert [r["key"] for r in without(client)["rows"]] == ["mum@example.com"]


def test_a_keep_rule_needs_no_approval_and_never_runs(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    keep = rule(client, signed_in, ["mum@example.com"], actions=["keep"], name="Family")
    assert keep["approved"] is True and keep["next_run_at"] is None
    refused = client.post(f"/api/rules/{keep['id']}/run", json={}, headers=signed_in)
    assert refused.status_code == 409
    mixed = {"name": "x", "definition": {"conditions": {"senders": ["a@b.c"]},
                                         "actions": ["keep", "trash"]}}  # fmt: skip
    assert client.post("/api/rules", json=mixed, headers=signed_in).status_code == 422
    assert mailbox.trashed == []


def test_keep_in_one_click_fills_one_keep_rule(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    first = client.post("/api/rules/keep", json={"senders": ["mum@example.com"]},
                        headers=signed_in).json()  # fmt: skip
    again = client.post("/api/rules/keep", json={"senders": ["@seek.com.au"]},
                        headers=signed_in).json()  # fmt: skip
    assert first["id"] == again["id"] and again["name"] == "Keep (do nothing)"
    assert again["definition"]["conditions"]["senders"] == ["mum@example.com", "@seek.com.au"]
    assert again["approved"] is True
    assert without(client)["covered"] == 2


def test_adding_senders_to_a_rule_needs_a_new_approval(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    jobs = rule(client, signed_in, ["@seek.com.au"])
    preview = client.post(f"/api/rules/{jobs['id']}/preview", headers=signed_in).json()
    approved = client.post(f"/api/rules/{jobs['id']}/approve",
                           json={"preview_run_id": preview["id"]}, headers=signed_in)  # fmt: skip
    assert approved.json()["approved"] is True
    out = client.post(f"/api/rules/{jobs['id']}/senders", json={"senders": ["Mum@Example.com"]},
                      headers=signed_in).json()  # fmt: skip
    assert out["definition"]["conditions"]["senders"] == ["@seek.com.au", "mum@example.com"]
    assert out["approved"] is False  # it acts on more mail now: preview and approve again
    assert "mum@example.com" in out["query"]


def test_a_rule_that_acts_has_at_most_100_senders(client, signed_in, mailbox, monkeypatch):
    connect(mailbox, monkeypatch)
    jobs = rule(client, signed_in, ["@seek.com.au"])
    many = [f"s{i}@x.example" for i in range(100)]
    over = client.post(f"/api/rules/{jobs['id']}/senders", json={"senders": many},
                       headers=signed_in)  # fmt: skip
    assert over.status_code == 422 and "at most 100" in over.json()["detail"]
    keep = client.post("/api/rules/keep", json={"senders": many}, headers=signed_in)
    assert keep.status_code == 200  # Keep rules take up to 500
