"""GET /v1/choice360/patterns/{about}: five readings of the workspace's own tracked agents."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from intelligence.agent_choice import pattern_routes

from ..agent.test_behavior_attribution import SAM_GRANT
from ..agent.test_choice_scenarios import task
from ..agent.test_choice_scenarios_work import REVOKED, corrected, outside, scheduled, worker

URL = "/v1/choice360/patterns"


def _client(monkeypatch, facts=(), truncated=False, grants=()):
    seen = {"grants_for": []}

    async def read_facts(request, start, end, **more):
        seen["window"] = (start, end)
        return SimpleNamespace(facts=list(facts), start="2026-12-01T00:00:00+00:00", end="2026-12-31T00:00:00+00:00",
                               truncated=truncated, earlier=frozenset(), begun=frozenset())

    async def load_grant_history(tenant_id, agent_ref, canonical_agent_id=None):
        seen["grants_for"].append((tenant_id, agent_ref))
        return list(grants)

    monkeypatch.setattr(pattern_routes, "read_facts", read_facts)
    monkeypatch.setattr(pattern_routes, "load_grant_history", load_grant_history)
    monkeypatch.setattr(pattern_routes, "active_tenant_id", lambda request: "acme")
    app = FastAPI()
    app.include_router(pattern_routes.router)
    return TestClient(app), seen


@pytest.mark.parametrize("about, empty", [
    ("selection", "decisions"), ("instructions", "instructions"), ("corrections", "sources"), ("dependencies", "dependencies"),
    ("commitments", "commitments"),
])
def test_an_empty_workspace_has_an_answer_for_each(monkeypatch, about, empty):
    client, _ = _client(monkeypatch, truncated=True)
    body = client.get(f"{URL}/{about}").json()
    assert not body[empty]
    assert (body["trust"], body["source_truncated"], body["window"]["start"]) == ("reported_not_verified", True, "2026-12-01T00:00:00+00:00")


def test_anything_else_is_not_a_reading(monkeypatch):
    client, _ = _client(monkeypatch)
    assert client.get(f"{URL}/people").status_code == 422


def test_selection_can_be_narrowed_to_an_option_and_an_agent(monkeypatch):
    client, _ = _client(monkeypatch, task("sam"))
    assert client.get(f"{URL}/selection", params={"option": "a"}).json()["option"] == "a"
    assert client.get(f"{URL}/selection", params={"agent": "nobody"}).json()["decisions"] == 0


def test_instructions_read_the_grants_of_the_agents_that_cite_one(monkeypatch):
    client, seen = _client(monkeypatch, [f for n in range(10) for f in scheduled(n)], grants=[REVOKED])
    one, = client.get(f"{URL}/instructions").json()["instructions"]
    assert one["grants"] == {"applied": 9, "not_in_force": 1}
    assert len(seen["grants_for"]) == 1 and seen["grants_for"][0][0] == "acme"


def test_grants_that_cannot_be_read_are_not_missing_grants(monkeypatch):
    client, _ = _client(monkeypatch, scheduled(1), grants=[SAM_GRANT])

    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(pattern_routes, "load_grant_history", broken)
    assert client.get(f"{URL}/instructions").status_code == 503


def test_the_other_three_read_the_same_facts(monkeypatch):
    client, seen = _client(monkeypatch, [*corrected(), *outside(), *worker(1)])
    assert client.get(f"{URL}/corrections").json()["sources"][0]["source"] == "price-list"
    assert client.get(f"{URL}/commitments").json()["commitments"][0]["name"] == "job-1"
    assert client.get(f"{URL}/dependencies").json()["dependencies"][0]["name"] == "relay"
    assert seen["grants_for"] == []


def test_the_route_is_mounted_behind_choice360():
    source = open(pattern_routes.__file__.replace("intelligence/agent_choice/pattern_routes.py", "main.py")).read()
    block = source[source.index("if settings.choice360.enabled:"):source.index("if settings.agent_city.enabled:")]
    assert "pattern_routes import router" in block
