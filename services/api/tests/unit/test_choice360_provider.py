"""Choice 360: who may read which decision, over the route and the product frame."""
from __future__ import annotations

import copy
import dataclasses
import re
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from actions.agent import behavior_read_model
from config.settings import settings
from intelligence.agent_choice import routes
from intelligence.agent_choice.choice360_provider import Choice360Provider, decision_subject_id, parse_subject_id
from repositories.repos import reset_in_memory_stores
from shared.auth.auth import Role, TenantContext
from shared.common.common import ForbiddenError
from shared.intelligence_projections.registry import projection_registry
from shared.intelligence_projections.routes import router as frames_router

from ..agent.test_behavior_attribution import BOT, fact
from ..agent_sessions.test_runs import end, row, start

REF = "ab" * 16
DECISION = f"{REF}-3"
BASE = "/v1/choice360/decisions"
SLOTS = ("request", "available", "permitted", "recommended", "selected", "attempted", "replaced", "fulfilled",
         "evidence_trace")


def tracked(run="run-1", person="sam"):
    return [
        fact(f"{run}-a", "agent_candidate_considered", 1, run=run, decision_ref="d-1", candidate_ref="a"),
        fact(f"{run}-b", "agent_candidate_considered", 2, run=run, decision_ref="d-1", candidate_ref="b"),
        fact(f"{run}-pick", "agent_action_selected", 3, run=run, decision_ref="d-1", candidate_ref="a", principal_id=person),
        fact(f"{run}-x", "agent_execution_succeeded", 4, run=run, decision_ref="d-1", status="succeeded", principal_id=person),
    ]


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    reset_in_memory_stores()
    monkeypatch.setattr(settings, "choice360", SimpleNamespace(enabled=True))
    monkeypatch.setattr(settings, "agent_session_import", SimpleNamespace(enabled=True))
    monkeypatch.setattr(settings, "external_agent_telemetry",
                        dataclasses.replace(settings.external_agent_telemetry, registry_enabled=True))
    if projection_registry.get("choice360") is None:
        projection_registry.register(Choice360Provider())
    yield
    reset_in_memory_stores()


@pytest.fixture
def facts(monkeypatch):
    seen = SimpleNamespace(rows=tracked(), truncated=False)

    async def load(tenant_id, agent_ref):
        return (seen.rows if (tenant_id, agent_ref) == ("t-1", BOT) else []), seen.truncated

    monkeypatch.setattr(behavior_read_model, "load_behavior_facts", load)
    return seen


@pytest.fixture
def client(monkeypatch):
    async def get(self, tenant_id, person_id, session_ref, *, now):
        if (tenant_id, person_id, session_ref) != ("t-1", "p-1", REF):
            return None
        stored = row(start(1), end(1, "tool_failed"), start(2, "Read"), end(2, tool="Read"))
        stored["record"]["session_ref"] = REF
        return stored

    monkeypatch.setattr(routes.AgentSessionStore, "get", get)
    app = FastAPI()
    app.state.who = TenantContext("t-1", user_id="p-1", role=Role.EDITOR, permissions=["read", "agent:manage"])

    @app.exception_handler(ForbiddenError)
    async def _forbidden(request, error):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "forbidden"}, status_code=403)

    @app.middleware("http")
    async def _tenant(request: Request, call_next):
        request.state.tenant = app.state.who
        return await call_next(request)

    app.include_router(routes.router)
    app.include_router(frames_router)
    return TestClient(app)


def act_as(client, **changes):
    who = copy.copy(client.app.state.who)
    for name, value in changes.items():
        setattr(who, name, value)
    client.app.state.who = who


def frame(client, subject=None, **body):
    subject = subject or decision_subject_id(BOT, "d-1")
    return client.post("/v1/experience360/frames", json={
        "surfaceId": "choice360", "subject": {"kind": "decision", "id": subject}, **body})


def slots(response):
    assert response.status_code == 200, response.text
    return {slot["id"]: slot for slot in response.json()["slots"]}


def content(slot):
    return slot["content"]["sections"][0]["content"]


def hide_people(monkeypatch):
    from governance.security.access_control import access_control

    real = access_control.evaluate

    async def evaluate(**kwargs):
        decision = await real(**kwargs)
        return decision.model_copy(update={"allowed": False}) if kwargs["domain"] == "profile" else decision

    monkeypatch.setattr(access_control, "evaluate", evaluate)


def test_a_person_reads_a_decision_from_their_own_session(client):
    answer = client.get(f"{BASE}/{DECISION}")
    assert answer.status_code == 200
    body = answer.json()
    assert (body["decision"]["decision_ref"], body["decision"]["source"]) == (DECISION, "session")
    assert (body["trust"], body["people"]) == ("reported_not_verified", "work_only")
    # The moments to compare come from when the person's file reached Aether.
    assert body["arrivals"] and set(body["arrivals"][0]) == {"at", "events"}


def test_another_person_gets_not_found_for_it(client):
    act_as(client, user_id="p-2")
    theirs = client.get(f"{BASE}/{DECISION}")
    missing = client.get(f"{BASE}/{'cd' * 16}-3")
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json() == missing.json()


def test_a_decision_not_in_the_session_is_not_found(client):
    assert client.get(f"{BASE}/{REF}-99").status_code == 404
    assert client.get(f"{BASE}/{REF}-{'9' * 40}").status_code == 422
    assert client.get(f"{BASE}/not-a-session").status_code == 422


def test_with_session_import_off_no_session_decision_is_read(client, monkeypatch):
    monkeypatch.setattr(settings, "agent_session_import", SimpleNamespace(enabled=False))
    assert client.get(f"{BASE}/{DECISION}").status_code == 404


@pytest.mark.parametrize("credential", ["mcp_oauth", "api_key"])
def test_a_connected_agent_reads_a_tracked_decision_and_never_a_session(client, facts, credential):
    act_as(client, credential_class=credential)
    assert client.get(f"{BASE}/d-1", params={"agent": BOT}).json()["decision"]["source"] == "tracked_agent"
    assert content(slots(frame(client))["selected"])["fact"]["options"] == ["a"]
    refused = client.get(f"{BASE}/{DECISION}")
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "person_required")
    # Naming an agent, or asking for a frame, is not a way around it.
    assert client.get(f"{BASE}/{DECISION}", params={"agent": "claude_code"}).status_code == 404
    everything = slots(frame(client, decision_subject_id("claude_code", DECISION)))
    assert all(slot["state"] == "unknown" and not slot.get("content") for slot in everything.values())


def test_a_tracked_decision_needs_permission_to_manage_agents(client, facts):
    act_as(client, permissions=["read"])
    assert client.get(f"{BASE}/d-1", params={"agent": BOT}).status_code == 403
    assert all(not slot.get("content") for slot in slots(frame(client)).values())


def test_asked_by_is_withheld_without_permission_to_see_that_person(client, facts, monkeypatch):
    shown = client.get(f"{BASE}/d-1", params={"agent": BOT}).json()["decision"]
    assert shown["asked_by"][0] == {"kind": "person", "ref": "sam", "state": "known"}
    hide_people(monkeypatch)
    hidden = client.get(f"{BASE}/d-1", params={"agent": BOT})
    assert hidden.json()["decision"]["asked_by"][0] == {"kind": "person", "ref": None, "state": "withheld"}
    assert "sam" not in hidden.text
    assert "sam" not in frame(client).text


def test_a_person_who_is_not_recorded_reads_unknown_not_withheld(client, facts, monkeypatch):
    hide_people(monkeypatch)
    facts.rows = tracked(person=None)
    assert client.get(f"{BASE}/d-1", params={"agent": BOT}).json()["decision"]["asked_by"][0]["state"] == "unknown"


def test_work_only_is_applied_before_anything_is_counted(client, facts, monkeypatch):
    shown = client.get(f"{BASE}/d-1", params={"agent": BOT}).json()["decision"]["evidence_count"]
    hide_people(monkeypatch)
    hidden = client.get(f"{BASE}/d-1", params={"agent": BOT}).json()["decision"]["evidence_count"]
    assert hidden == {**shown, "present": shown["present"] - 1}


def test_a_viewer_cannot_choose_a_wider_people_setting(client, facts):
    assert client.get(f"{BASE}/d-1", params={"agent": BOT, "people": "full"}).status_code == 403


def test_a_reused_id_asks_which_run_and_the_run_settles_it(client, facts):
    facts.rows = tracked("run-1") + tracked("run-2", person="pat")
    asked = client.get(f"{BASE}/d-1", params={"agent": BOT}).json()["decision"]
    assert (asked["state"], len(asked["candidates"])) == ("ambiguous", 2)
    one = client.get(f"{BASE}/d-1", params={"agent": BOT, "run": "run-2"}).json()["decision"]
    assert one["asked_by"][0]["ref"] == "pat"
    assert content(slots(frame(client, decision_subject_id(BOT, "d-1", "run-2")))["request"])["askedBy"][0]["ref"] == "pat"
    assert all(not slot.get("content") for slot in slots(frame(client)).values())


def test_a_cut_short_read_is_unknown_and_a_complete_one_is_not_found(client, facts):
    facts.truncated = True
    assert client.get(f"{BASE}/d-older", params={"agent": BOT}).json()["decision"]["state"] == "unknown"
    found = client.get(f"{BASE}/d-1", params={"agent": BOT}).json()
    assert (found["source_truncated"], found["arrivals"]) == (True, [])
    facts.truncated = False
    assert client.get(f"{BASE}/d-older", params={"agent": BOT}).status_code == 404


def test_then_and_now_is_refused_for_a_tracked_decision(client, facts):
    """The agent's facts do not say when Aether learned them, so "as known then" cannot be answered."""
    answer = client.get(f"{BASE}/d-1", params={"agent": BOT, "as_of": "2026-12-01T00:00:00Z"})
    assert (answer.status_code, answer.json()["detail"]["code"]) == (422, "as_of_not_supported")
    past = slots(frame(client, asOf="2026-12-01T00:00:00Z"))
    assert all(not slot.get("content") for slot in past.values())


def test_the_frame_keeps_each_fact_in_its_own_slot(client, facts):
    found = slots(frame(client))
    assert set(found) == set(SLOTS)
    assert {name: slot["state"] for name, slot in found.items()} == {
        "request": "available", "available": "available", "permitted": "unknown", "recommended": "unknown",
        "selected": "available", "attempted": "available", "replaced": "unknown", "fulfilled": "unknown",
        "evidence_trace": "available"}
    assert content(found["available"])["fact"] == {"state": "partial", "options": ["a", "b"],
                                                   "evidence": ["run-1-a", "run-1-b"]}
    assert "choice360_not_recorded" in found["replaced"]["reasonCodes"]


def test_a_subject_names_the_agent_the_decision_and_the_run():
    for parts in (("a/b:c", "derived:a/b:t%1", None), ("a", "d", "run/1")):
        assert parse_subject_id(decision_subject_id(*parts)) == parts
    for broken in ("", "only-one", "a/", "/d", "a/d/r/more"):
        assert parse_subject_id(broken) is None


def test_with_the_flag_off_the_route_and_the_surface_are_absent(client, facts, monkeypatch):
    listed = client.get("/v1/experience360/catalog").json()["surfaces"]
    assert "choice360" in [surface["id"] for surface in listed]
    monkeypatch.setattr(settings, "choice360", SimpleNamespace(enabled=False))
    listed = client.get("/v1/experience360/catalog").json()["surfaces"]
    assert "choice360" not in [surface["id"] for surface in listed]
    assert frame(client).status_code == 404
    source = (__import__("pathlib").Path(__file__).resolve().parents[2] / "main.py").read_text()
    assert re.search(r"\n    if settings\.choice360\.enabled:\n(        .*\n)*?        from intelligence\.agent_choice\.routes import", source)


@pytest.mark.asyncio
async def test_with_the_flag_off_the_provider_reads_nothing(facts, monkeypatch):
    """A caller that reaches the provider without the frame route gets no decision either."""
    from shared.intelligence_projections.contracts import ProjectionRequest, ProjectionSubject

    monkeypatch.setattr(settings, "choice360", SimpleNamespace(enabled=False))
    result = await projection_registry.project("choice360", ProjectionRequest(
        projectionId="choice360", tenantId="t-1",
        subject=ProjectionSubject(kind="decision", id=decision_subject_id(BOT, "d-1"))))
    assert result.claims == []
    assert {section.state for section in result.sections} == {"not_applicable"}


def test_no_response_uses_the_name_decision_records(client, facts):
    for answer in (client.get(f"{BASE}/{DECISION}"), client.get(f"{BASE}/d-1", params={"agent": BOT}), frame(client)):
        assert answer.status_code == 200
        assert "decision_record" not in answer.text.lower() and "decisionrecord" not in answer.text.lower()


def test_the_cli_and_mcp_reach_it_as_a_decision_read():
    from middleware.middleware import _access_kit_capability

    assert _access_kit_capability("GET", "/v1/choice360/decisions/{decision_ref}") == "agents.decision.read"
    assert _access_kit_capability("GET", "/v1/choice360/patterns/{about}") == "agents.choices.read"


def test_choice_execution_does_not_invent_a_fulfilled_outcome(client, facts):
    detail = client.get(f"{BASE}/d-1", params={"agent": BOT}).json()["decision"]
    projection = slots(frame(client))
    assert projection["attempted"]["state"] == "available"
    assert projection["fulfilled"]["state"] == "unknown"
    assert "run-1-x" in str(detail)
    assert "run-1-x" in str(projection["evidence_trace"])
