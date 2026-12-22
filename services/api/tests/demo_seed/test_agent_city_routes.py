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
    assert payment["started_at"] < payment["ended_at"] < payment["accepted_at"] < payment["reopened_at"]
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
        "meridian": [], "copperline": ["liar"], "lumen": [], "fathom": ["overreach"], "harborlight": ["payment"]}
    assert offered["fathom"][0]["decision"] == {"ref": "d-spend-3", "agent": "fathom-buyer", "run": "r-spend-3"}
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
    row = asyncio.run(repository.find_by_id("agent-city-lumen"))
    asyncio.run(repository.update("agent-city-lumen", {"data_origin": "something_else"}))
    try:
        assert as_visitor(client, "agent-city-lumen").status_code == 404
    finally:
        asyncio.run(repository.update("agent-city-lumen", {"data_origin": row["data_origin"]}))


def test_it_needs_permission_to_read_agents(client):
    assert as_visitor(client, "agent-city-lumen", ["read"]).status_code == 403


@pytest.mark.parametrize("flag, there", [("", False), ("true", True)])
def test_the_route_exists_only_with_its_flag(flag, there):
    code = "import main; print('/v1/agent-city' in main.app.openapi()['paths'])"
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True,
                         env={**os.environ, "AGENT_CITY_ENABLED": flag}, timeout=120)
    assert out.stdout.strip().splitlines()[-1] == str(there), out.stderr[-500:]
