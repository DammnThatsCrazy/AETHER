"""GET /v1/choice360/held: the ranking of work that held, read through the Choice 360 facts."""
from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from intelligence.agent_choice import held_routes


def _client(monkeypatch, facts=(), truncated=False):
    seen = {}

    async def read_facts(request, start, end, *, whole_tasks):
        seen["window"] = (start, end)
        return SimpleNamespace(facts=list(facts), start="2026-12-01T00:00:00+00:00",
                               end="2026-12-31T00:00:00+00:00", truncated=truncated, earlier=frozenset(), begun=frozenset())

    monkeypatch.setattr(held_routes, "read_facts", read_facts)
    app = FastAPI()
    app.include_router(held_routes.router)
    return TestClient(app), seen


def test_an_empty_workspace_answers_an_empty_board(monkeypatch):
    client, _ = _client(monkeypatch)
    answer = client.get("/v1/choice360/held")
    assert answer.status_code == 200
    body = answer.json()
    assert (body["trust"], body["source_truncated"]) == ("reported_not_verified", False)
    assert body["board"]["agents"] == [] and body["board"]["days"] == 7
    assert body["effort"] == {"kinds": []}


def test_the_window_is_passed_on_and_the_works_are_ranked(monkeypatch):
    client, seen = _client(monkeypatch, truncated=True)
    got = {}

    def works(facts, start, end, *, earlier, begun, as_of):
        got["args"] = (start, end, earlier)
        return []

    monkeypatch.setattr(held_routes, "works", works)
    answer = client.get("/v1/choice360/held", params={"from": "2026-12-01T00:00:00Z", "to": "2026-12-31T00:00:00Z"})
    assert answer.status_code == 200 and answer.json()["source_truncated"] is True
    assert [str(x) for x in seen["window"]] == ["2026-12-01 00:00:00+00:00", "2026-12-31 00:00:00+00:00"]
    assert got["args"] == ("2026-12-01T00:00:00+00:00", "2026-12-31T00:00:00+00:00", frozenset())


def test_it_answers_the_same_as_the_leaderboard(monkeypatch):
    client, _ = _client(monkeypatch)
    held, ranked = (client.get(f"/v1/choice360/{path}").json() for path in ("held", "leaderboard"))
    assert {**held.pop("board"), **held} == ranked


def test_the_route_is_mounted_behind_choice360():
    source = open(held_routes.__file__.replace("intelligence/agent_choice/held_routes.py", "main.py")).read()
    block = source[source.index("if settings.choice360.enabled:"):source.index("if settings.agent_city.enabled:")]
    assert "held_routes import router" in block


def test_it_says_how_much_work_began_too_early(monkeypatch):
    client, _ = _client(monkeypatch)
    monkeypatch.setattr(held_routes, "left_out", lambda facts, start, end, made: 4)
    assert client.get("/v1/choice360/held").json()["began_earlier"] == client.get("/v1/choice360/leaderboard").json()["began_earlier"] == 4
