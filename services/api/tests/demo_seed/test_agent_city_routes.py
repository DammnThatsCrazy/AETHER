"""One city company, read from its own stored facts by its own visitor."""
from __future__ import annotations

import asyncio
import dataclasses
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from config.settings import settings
from governance.demo_seed import agent_city_routes as routes
from governance.demo_seed import agent_city_seeder
from governance.demo_seed.agent_city import COMPANIES, city_events
from ingestion.silver import writer as silver
from intelligence.agent_choice import ghost_routes, held_routes, weather_routes, world_routes
from repositories.repos import AdminRepository, reset_in_memory_stores
from shared.auth.auth import Role, TenantContext
from shared.common.common import ForbiddenError

FACTS = agent_city_seeder.FACTS


@pytest.fixture(scope="module")
def city():
    """Seeded once: the tests only read it, or change a copy."""
    patch = pytest.MonkeyPatch()
    patch.delenv("DATABASE_URL", raising=False)
    patch.setenv("AETHER_ALLOW_INMEMORY_SEED", "1")
    reset_in_memory_stores()
    silver.reset_local_tables()
    asyncio.run(agent_city_seeder.AgentCitySeeder(environment="local").seed("a-long-made-up-password"))
    yield silver._local_tables[FACTS]
    reset_in_memory_stores()
    silver.reset_local_tables()
    patch.undo()


@pytest.fixture
def client(city, monkeypatch):
    monkeypatch.setattr(settings, "choice360", SimpleNamespace(enabled=True))
    monkeypatch.setattr(settings, "external_agent_telemetry",
                        dataclasses.replace(settings.external_agent_telemetry, registry_enabled=True))
    app = FastAPI()

    @app.exception_handler(ForbiddenError)
    async def _forbidden(request, error):
        return JSONResponse({"detail": str(error)}, status_code=403)

    @app.middleware("http")
    async def _who(request: Request, call_next):
        request.state.tenant = app.state.who
        return await call_next(request)

    app.include_router(routes.router)
    app.include_router(ghost_routes.router)
    app.include_router(weather_routes.router)
    app.include_router(world_routes.router)
    app.include_router(held_routes.router)
    return TestClient(app)


def as_visitor(client, tenant, permissions=("read", "agent:manage")):
    client.app.state.who = TenantContext(tenant, user_id="v", role=Role.VIEWER, permissions=list(permissions))
    return client.get("/v1/agent-city")


def test_a_company_reads_its_own_week(client):
    answer = as_visitor(client, "agent-city-harborlight").json()
    assert (answer["synthetic"], answer["company"]) == (True, "Harborlight Pay")
    assert (len(answer["agents"]), len(answer["tasks"])) == (12, 400)
    assert answer["window"] == {"start": "2026-03-02T00:00:00+00:00", "second_week": "2026-03-09T00:00:00+00:00",
                                "end": "2026-03-16T00:00:00+00:00"}
    payment = next(task for task in answer["tasks"] if task["ref"] == "t-payment")
    assert (payment["agent"], payment["state"]) == ("harborlight-payments", "succeeded")
    assert payment["started_at"] < payment["ended_at"] < payment["reopened_at"]
    assert [task["started_at"] for task in answer["tasks"]] == sorted(task["started_at"] for task in answer["tasks"])


def test_every_task_ends_as_the_events_say(client):
    for company in COMPANIES:
        tasks = as_visitor(client, company.tenant_id).json()["tasks"]
        ended = {e["properties"]["taskId"]: e["type"] for e in city_events(company.key)
                 if e["type"] in ("agent_task_completed", "agent_task_failed")}
        want = {"agent_task_completed": "succeeded", "agent_task_failed": "failed", None: "no_result"}
        assert {task["ref"]: task["state"] for task in tasks} == {task["ref"]: want[ended.get(task["ref"])] for task in tasks}
        assert sum(task["state"] == "no_result" for task in tasks) == 2


def test_only_open_storylines_are_offered_each_in_its_own_company(client, monkeypatch):
    offered = {c.key: as_visitor(client, c.tenant_id).json()["stories"] for c in COMPANIES}
    assert {key: [story["key"] for story in stories] for key, stories in offered.items()} == {
        "meridian": ["update", "default"], "copperline": ["liar", "unseen", "held"], "lumen": [], "fathom": ["overreach"], "harborlight": ["payment"]}
    assert offered["fathom"][0]["decision"] == {"ref": "d-spend-3", "agent": "fathom-buyer", "run": "r-spend-3"}
    assert (offered["meridian"][1]["decision"], offered["meridian"][1]["ghosts"]) == (None, {"option": "copperline"})
    assert [story["worlds"] for story in offered["meridian"]] == [None, {"change": "rule", "rule": "preferred-supplier", "version": "1"}]
    assert offered["meridian"][0]["weather"] == {"kind": "provider", "name": "relaybox", "version": "2"}
    assert offered["copperline"][1]["ghosts"] == {"option": "copperline"}
    assert (offered["copperline"][2]["leaderboard"], offered["copperline"][0]["leaderboard"]) == (True, False)
    monkeypatch.setattr(settings, "choice360", SimpleNamespace(enabled=False))
    assert as_visitor(client, "agent-city-fathom").json()["stories"] == []


def test_the_other_companies_are_named_with_the_address_that_opens_them(client):
    companies = as_visitor(client, "agent-city-lumen").json()["companies"]
    assert [company["name"] for company in companies] == [company.name for company in COMPANIES]
    assert [company["name"] for company in companies if company["current"]] == ["Lumenfold Studio"]
    assert companies[0]["sign_in"] == "visitor@meridian.agent-city.example"


def test_no_answer_uses_another_tenants_facts(client, city):
    before = as_visitor(client, "agent-city-lumen").json()
    others = {key: row for key, row in city.items() if row["tenant_id"] != "agent-city-lumen"}
    for key in others:
        del city[key]
    try:
        assert as_visitor(client, "agent-city-lumen").json() == before
    finally:
        city.update(others)


def test_any_other_tenant_finds_nothing_even_with_a_city_id(client):
    assert (as_visitor(client, "real").status_code, as_visitor(client, "real").json()["detail"]) == (404, {"code": "not_found"})
    repository = AdminRepository()
    # Keep the value, not the row: the in-memory store returns the live dict,
    # which the update below changes in place.
    origin = asyncio.run(repository.find_by_id("agent-city-lumen"))["data_origin"]
    asyncio.run(repository.update("agent-city-lumen", {"data_origin": "something_else"}))
    try:
        assert as_visitor(client, "agent-city-lumen").status_code == 404
    finally:
        asyncio.run(repository.update("agent-city-lumen", {"data_origin": origin}))


def test_it_needs_permission_to_read_agents(client):
    assert as_visitor(client, "agent-city-lumen", ["read"]).status_code == 403


@pytest.mark.parametrize("flag, there", [("", False), ("true", True)])
def test_the_route_exists_only_with_its_flag(flag, there):
    code = "import main; print('/v1/agent-city' in main.app.openapi()['paths'])"
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True,
                         env={**os.environ, "AGENT_CITY_ENABLED": flag}, timeout=120)
    assert out.stdout.strip().splitlines()[-1] == str(there), out.stderr[-500:]


def market(client, tenant, permissions=("read", "agent:manage"), **ask):
    as_visitor(client, tenant, permissions)
    return client.get("/v1/choice360/ghosts", params=ask)


def test_the_buyer_sees_the_rule_and_the_seller_sees_nothing(client):
    seen = market(client, "agent-city-meridian", option="copperline").json()
    assert seen["asked"] == {"option": "copperline", "agent": None, "state": "observed", "decisions": 12}
    assert {(g["kind"], g["winner"], g["rule"]["policy"], *g["rule"]["codes"]) for g in seen["ghosts"]} == {
        ("blocked", "brightforge", "preferred-supplier", "preferred_supplier_only")}
    assert (seen["ghosts_total"], seen["trust"], seen["source_truncated"]) == (12, "reported_not_verified", False)
    unseen = market(client, "agent-city-copperline", option="copperline").json()
    assert unseen["asked"] == {"option": "copperline", "agent": None, "state": "not_observed", "decisions": 0} and unseen["ghosts"] == []


def test_every_recorded_decision_is_read_and_every_empty_task_is_counted(client):
    for company in COMPANIES:
        seen = market(client, company.tenant_id).json()
        tasks = as_visitor(client, company.tenant_id).json()["tasks"]
        assert seen["decisions"]["read"] >= 390 and seen["window"]["end"].startswith("2026-03")
        ground = seen["empty_ground"]
        assert ground["no_result"] <= sum(t["state"] == "no_result" for t in tasks)
        assert ground["failed"] == sum(t["state"] == "failed" for t in tasks)


def test_ghosts_need_the_permission_the_switch_and_a_possible_window(client, monkeypatch):
    assert market(client, "agent-city-meridian", ("read",)).status_code == 403
    for ask in ({"kind": "other"}, {"limit": 0}, {"limit": 501}, {"from": "2026-03-02"}, {"option": ""}):
        assert market(client, "agent-city-meridian", **ask).status_code == 422, ask
    wrong = market(client, "agent-city-meridian", **{"from": "2026-03-09T00:00:00Z", "to": "2026-03-02T00:00:00Z"})
    assert (wrong.status_code, wrong.json()["detail"]) == (422, {"code": "window_invalid"})
    week = market(client, "agent-city-meridian", **{"from": "2026-03-02T00:00:00Z", "to": "2026-03-03T00:00:00Z"}).json()
    assert 0 < week["decisions"]["read"] < 390 and week["window"]["end"].startswith("2026-03-03")
    monkeypatch.setattr(settings, "external_agent_telemetry",
                        dataclasses.replace(settings.external_agent_telemetry, registry_enabled=False, enabled=False))
    assert market(client, "agent-city-meridian").status_code == 404


def test_a_workspace_without_facts_answers_with_nothing(client):
    empty = market(client, "someone-else").json()
    assert empty["window"] == {"start": None, "end": None} and empty["decisions"]["read"] == 0


@pytest.mark.parametrize("failing", [True])
def test_a_store_that_does_not_answer_is_not_an_empty_market(client, monkeypatch, failing):
    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(ghost_routes, "load_tenant_facts", broken)
    answer = market(client, "agent-city-meridian")
    assert (answer.status_code, answer.json()["detail"]) == (503, {"code": "facts_unavailable"})


def forecast(client, tenant, permissions=("read", "agent:manage"), **ask):
    as_visitor(client, tenant, permissions)
    return client.get("/v1/choice360/weather", params=ask)


UPDATE = {"kind": "provider", "name": "relaybox", "version": "2"}


def test_every_company_sees_its_own_eight_agents_meet_the_update(client):
    for company in COMPANIES:
        answer = forecast(client, company.tenant_id, **UPDATE).json()
        front = answer["front"]
        assert {end: n for end, n in front["exposed"]["ends"].items() if n} == {"recovered": 3, "finished": 3, "stalled": 2}
        assert {t["switched_to"] for t in front["exposed"]["list"] if t["end"] == "recovered"} == {"sendwell"}
        assert (front["exposed"]["agents"], front["previous"]) == (8, None)
        assert front["not_exposed"]["tasks"] > 100 and front["until"] == answer["window"]["end"]
        assert any(c["name"] == "relaybox" and c["version"] == "2" for c in answer["changes"])


def test_weather_needs_the_permission_the_switch_and_a_possible_question(client, monkeypatch):
    assert forecast(client, "agent-city-meridian", ("read",)).status_code == 403
    for ask in ({"kind": "other", "name": "x"}, {"from": "2026-03-02"}, {"kind": "provider", "name": ""}):
        assert forecast(client, "agent-city-meridian", **ask).status_code == 422, ask
    for ask, code in (({"name": "relaybox"}, "change_incomplete"), ({"kind": "provider"}, "change_incomplete"), ({"version": "2"}, "change_incomplete"),
                      ({"from": "2026-03-09T00:00:00Z", "to": "2026-03-02T00:00:00Z"}, "window_invalid")):
        wrong = forecast(client, "agent-city-meridian", **ask)
        assert (wrong.status_code, wrong.json()["detail"]) == (422, {"code": code})
    assert forecast(client, "someone-else", **UPDATE).json()["front"] == {"state": "not_observed"}

    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    with monkeypatch.context() as patch:
        patch.setattr(ghost_routes, "load_tenant_facts", broken)
        assert forecast(client, "agent-city-meridian").status_code == 503
    monkeypatch.setattr(settings, "external_agent_telemetry",
                        dataclasses.replace(settings.external_agent_telemetry, registry_enabled=False, enabled=False))
    assert forecast(client, "agent-city-meridian").status_code == 404


def worlds(client, tenant, permissions=("read", "agent:manage"), path="", **ask):
    as_visitor(client, tenant, permissions)
    return client.get(f"/v1/choice360/worlds{path}", params=ask)


NO_DEFAULT = {"change": "rule", "rule": "preferred-supplier"}


def test_without_the_default_copperline_is_open_twelve_times(client):
    answer = worlds(client, "agent-city-meridian", **NO_DEFAULT).json()
    assert (answer["counts"]["contestable"], answer["opened"]) == (12, [{"option": "copperline", "decisions": 12}])
    assert {(d["used"], *d["opened"]) for d in answer["decisions"]} == {("brightforge", "copperline")}
    assert (answer["estimate"]["state"], answer["causal_claim"], answer["trust"]) == ("locked", "counterfactual_estimate", "reported_not_verified")
    assert answer["estimate"]["not_estimated"] == 12            # it was never open here, so nothing was learned about it
    assert answer["asked"] == {"change": "rule", "rule": "preferred-supplier", "version": None, "option": None, "allowed": None,
                               "amount": None, "currency": None, "agent": None}
    counts = dict(answer["counts"])
    assert counts.pop("decisions") == sum(counts.values())


def test_the_seller_cannot_replay_what_only_the_buyer_recorded(client):
    answer = worlds(client, "agent-city-copperline", **NO_DEFAULT).json()
    assert answer["counts"]["contestable"] == 0
    assert "preferred-supplier" not in worlds(client, "agent-city-copperline", path="/choices").text


def test_what_can_be_changed_is_what_is_on_record(client):
    found = worlds(client, "agent-city-meridian", path="/choices").json()
    assert {"rule": "preferred-supplier", "version": "1", "decisions": 12} in found["rules"]
    assert {o["name"]: o["refused"] for o in found["options"]}["copperline"] == 12


def test_worlds_need_the_permission_the_switch_and_a_whole_question(client, monkeypatch):
    for path in ("", "/choices", "/recipes"):
        assert worlds(client, "agent-city-meridian", ("read",), path=path, **NO_DEFAULT).status_code == 403
    for ask in ({}, {"change": "other"}, {**NO_DEFAULT, "rule": ""}, {"change": "limit", "amount": "NaN", "currency": "USD"},
                {"change": "limit", "amount": "-1", "currency": "USD"}, {**NO_DEFAULT, "limit": "0"}):
        assert worlds(client, "agent-city-meridian", **ask).status_code == 422, ask
    for ask in ({"change": "rule"}, {"change": "permission", "option": "a"}, {"change": "limit", "amount": "5"}, {"change": "limit", "currency": "USD"},
                {"change": "option"}, {**NO_DEFAULT, "option": "a"}, {"change": "option", "option": "a", "allowed": "true"}):
        wrong = worlds(client, "agent-city-meridian", **ask)
        assert (wrong.status_code, wrong.json()["detail"]) == (422, {"code": "change_incomplete"}), ask

    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    with monkeypatch.context() as patch:
        patch.setattr(ghost_routes, "load_tenant_facts", broken)
        assert worlds(client, "agent-city-meridian", **NO_DEFAULT).status_code == 503
    monkeypatch.setattr(settings, "external_agent_telemetry",
                        dataclasses.replace(settings.external_agent_telemetry, registry_enabled=False, enabled=False))
    assert worlds(client, "agent-city-meridian", **NO_DEFAULT).status_code == 404


def held(client, tenant, path="leaderboard", permissions=("read", "agent:manage"), **ask):
    as_visitor(client, tenant, permissions)
    return client.get(f"/v1/choice360/{path}", params=ask)


def test_two_agents_can_be_ranked_and_the_others_did_too_little(client):
    answer = held(client, "agent-city-copperline").json()
    rows = {row["agent"]: row for row in answer["agents"]}
    first, second = rows["copperline-support"], rows["copperline-returns"]
    assert (first["rank"], second["rank"]) == (1, 2) and first["low"] > second["high"]
    assert len(rows) == 12 and {row["reason"] for name, row in rows.items() if name not in ("copperline-support", "copperline-returns")} == {"too_few"}
    assert (answer["needed"], answer["days"], answer["trust"], answer["source_truncated"]) == (20, 7, "reported_not_verified", False)
    effort = {row["kind"]: row for row in answer["effort"]["kinds"]}
    assert (effort["refund-request"]["works"], effort["refund-request"]["reviews"], effort["refund-request"]["reopened"]) == (48, 48, 15)


def test_the_reopened_refund_walks_back_to_the_first_open_fork_and_has_echoes(client):
    story = next(story for story in as_visitor(client, "agent-city-copperline").json()["stories"] if story["key"] == "held")
    ask = {"decision": story["decision"]["ref"], "agent": story["decision"]["agent"], "run": story["decision"]["run"]}
    answer = held(client, "agent-city-copperline", "rewind", **ask).json()
    assert (answer["state"], answer["ended"]["outcome"], len(answer["forks"]), answer["complete"]) == ("observed", "reopened", 2, True)
    assert answer["earliest"] == answer["forks"][-1]["decision_ref"] and answer["forks"][-1]["others"] and not answer["forks"][0]["others"]
    same = held(client, "agent-city-copperline", "echoes", **{**ask, "decision": answer["earliest"]}, limit=3).json()
    assert (same["state"], len(same["found"]), sum(same["counts"].values())) == ("observed", 3, same["total"]) and same["total"] >= 40


def test_held_work_needs_the_permission_the_switch_and_a_known_decision(client, monkeypatch):
    ask = {"decision": "d-payment", "agent": "harborlight-payments"}
    for path in ("leaderboard", "rewind", "echoes"):
        assert held(client, "agent-city-harborlight", path, ("read",), **ask).status_code == 403
        assert held(client, "agent-city-harborlight", path, **ask, **{"from": "2026-03-09T00:00:00Z", "to": "2026-03-02T00:00:00Z"}).json()["detail"] == {"code": "window_invalid"}
    for path in ("rewind", "echoes"):
        assert held(client, "agent-city-harborlight", path, **ask).json()["state"] == "observed"
        assert held(client, "agent-city-harborlight", path, decision="d-payment").status_code == 422
        for tenant, asked in (("agent-city-lumen", ask), ("agent-city-harborlight", {**ask, "decision": "d-nothing"})):
            missing = held(client, tenant, path, **asked)
            assert (missing.status_code, missing.json()["detail"]) == (404, {"code": "decision_not_found"})
    assert held(client, "someone-else").json()["agents"] == []

    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    with monkeypatch.context() as patch:
        patch.setattr(ghost_routes, "load_tenant_facts", broken)
        assert {held(client, "agent-city-harborlight", path, **ask).status_code for path in ("leaderboard", "rewind", "echoes")} == {503}
    monkeypatch.setattr(settings, "external_agent_telemetry",
                        dataclasses.replace(settings.external_agent_telemetry, registry_enabled=False, enabled=False))
    assert {held(client, "agent-city-harborlight", path, **ask).status_code for path in ("leaderboard", "rewind", "echoes")} == {404}


def test_a_decision_older_than_the_usual_period_is_still_walked_back_or_said_to_be_unread(client, monkeypatch):
    from datetime import timedelta

    from actions.agent import behavior_read_model

    monkeypatch.setattr(behavior_read_model, "TENANT_WINDOW", timedelta(days=1))
    ask = {"decision": "d-refund-returns-1-form", "agent": "copperline-returns", "run": "r-refund-returns-1"}
    old = held(client, "agent-city-copperline", "rewind", **ask).json()
    assert (old["state"], len(old["forks"]), old["complete"]) == ("observed", 2, True) and old["window"]["start"].startswith("2026-03-0")
    assert held(client, "agent-city-copperline", "echoes", **ask).json()["state"] == "observed"
    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_MAX_PAGES", 1)
    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_PAGE_LIMIT", 50)
    for path in ("rewind", "echoes"):
        unread = held(client, "agent-city-copperline", path, **ask)
        assert (unread.status_code, unread.json()["state"], unread.json()["reason"]) == (200, "unknown", "not_read")
        assert held(client, "agent-city-copperline", path, **{**ask, "decision": "d-nothing"}).status_code == 404


def test_older_facts_of_a_task_are_looked_up_even_when_each_names_a_decision(client, city):
    from actions.agent.behavior_read_model import load_tenant_facts

    read = asyncio.run(load_tenant_facts("agent-city-copperline", "2026-03-04T13:00:00Z", None, whole_tasks=True))
    assert ("copperline-returns", "r-refund-returns-1", "t-refund-returns-1") in read.begun
    assert asyncio.run(load_tenant_facts("agent-city-copperline", "2026-03-04T13:00:00Z", None)).begun == frozenset()
