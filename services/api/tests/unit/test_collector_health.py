"""A collector at the tenant says how it is doing; Aether shows that and decides nothing by it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from actions.agentic_observability import routes
from actions.agentic_observability.collector_health import CollectorHealthRepository
from config.settings import settings
from connectors.integrations.source_inventory import source_inventory
from repositories.repos import reset_in_memory_stores

PATH = "/v1/observability/mcp/collector-health"
NOW = datetime.now(timezone.utc)


@pytest.fixture
async def client(monkeypatch):
    reset_in_memory_stores()
    monkeypatch.setattr(settings.agentic_observability, "mcp_enabled", True)
    app, allowed = FastAPI(), {"read", "write"}
    app.include_router(routes.mcp_router)

    @app.middleware("http")
    async def scoped(request, call_next):
        from fastapi import HTTPException

        def need(permission):
            if permission not in allowed:
                raise HTTPException(status_code=403)

        request.state.tenant = SimpleNamespace(tenant_id="t", require_permission=need)
        return await call_next(request)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        http.allowed = allowed
        yield http
    reset_in_memory_stores()


def _stream(tool="fills", minutes=0, **extra):
    return {"integration_id": "laptop", "provider": "okx", "server_name": "local", "tool_name": tool,
            "state": "ok", "checked_at": (NOW - timedelta(minutes=minutes)).isoformat(), **extra}


def _report(*streams, **extra):
    return {"tenant_id": "t", "streams": list(streams), **extra}


async def _collector():
    found = [item for item in (await source_inventory("t"))["items"] if item["system"] == "tenant_collector"]
    return found[0] if found else None


async def test_a_collector_without_reports_is_visible_with_its_own_statement(client):
    answer = await client.post(PATH, json=_report(
        _stream(), _stream("fees", state="schema_drift", failures=3, schema_breaks=1)))
    assert answer.status_code == 200 and answer.json()["recorded"] == 2
    entry = await _collector()
    assert entry["state"] == "failing" and entry["hosting"] == "tenant"
    health = {item["stream"]: item["health"] for item in entry["streams"]}
    assert health["local.fees"]["status"] == "failing" and health["local.fees"]["state"] == "schema_drift"
    assert health["local.fills"]["status"] == "ok" and health["local.fills"]["said_by"] == "collector"


async def test_silence_is_judged_by_the_server_clock(client):
    await client.post(PATH, json=_report(_stream(paused=True), expected_every_seconds=60))
    assert (await _collector())["state"] == "paused"
    repository = CollectorHealthRepository()
    row, = await repository.all("t")
    await repository.update(row["id"], {**row, "reported_at": (NOW - timedelta(hours=1)).isoformat()})
    assert (await _collector())["state"] == "silent"


async def test_a_delayed_statement_never_replaces_a_newer_one(client):
    await client.post(PATH, json=_report(_stream()))
    late = await client.post(PATH, json=_report(_stream(minutes=5, failures=9, state="retry")))
    assert late.json()["recorded"] == 0 and (await _collector())["state"] == "reporting"


async def test_refusals(client):
    future = _stream(minutes=-60)
    for body in (_report(future), _report(), _report(_stream(rows=[1])), _report(_stream(state="Key abc leaked"))):
        assert (await client.post(PATH, json=body)).status_code == 422
    assert (await client.post(PATH, json={**_report(_stream()), "tenant_id": "other"})).status_code in (400, 403)
    client.allowed.discard("write")
    assert (await client.post(PATH, json=_report(_stream()))).status_code == 403
    assert (await client.delete(f"{PATH}/laptop")).status_code == 403
    assert await _collector() is None


async def test_a_collector_that_was_taken_down_can_be_removed(client):
    await client.post(PATH, json=_report(_stream()))
    assert (await client.delete(f"{PATH}/laptop")).json() == {"removed": 1}
    assert await _collector() is None


async def test_an_account_aether_reads_itself_takes_no_statement(client):
    from actions.agentic_observability.financial_accounts import FinancialConnectionRepository

    await FinancialConnectionRepository().insert("f1", {"tenant_id": "t", "provider": "okx", "status": "active"})
    await client.post(PATH, json=_report({**_stream(), "integration_id": "account-f1-balances"}))
    assert await _collector() is None


async def test_the_sdk_reports_a_real_checkpoint_as_this_route_expects_it(client, tmp_path):
    import json
    import sys
    from pathlib import Path

    sdk = next(parent for parent in Path(__file__).resolve().parents if (parent / "packages/sdk/python").is_dir())
    sys.path.insert(0, str(sdk / "packages/sdk/python"))
    from aether_agentic import COLLECTOR_HEALTH_PATH, collector_health, sync_windows

    examples = sdk / "packages/sdk/python/examples/mcp"
    cases, state = json.loads((examples / "sample.plan.json").read_text()), tmp_path / "state.db"
    start = datetime(2026, 6, 1, tzinfo=timezone.utc)

    async def sent(*_):
        return answers.pop(0)

    for answers, expected in (([False], "failing"), ([True], "reporting")):
        await sync_windows(state, cases, sent, tenant="t", destination=None, base=examples, start=start,
                           stop=start + timedelta(days=1), hours=24, audit=True)
        body = collector_health(state, cases, tenant="t")
        assert COLLECTOR_HEALTH_PATH == PATH and "custom" not in json.dumps(body)
        answer = await client.post(PATH, json=body)
        assert answer.status_code == 200, answer.text
        assert (await _collector())["state"] == expected


async def test_financial_answers_ask_the_read_rights_gate_first(client, monkeypatch):
    from tenancy.rights_authority import projection_shadow as gate

    asked = []

    async def refuse(_request, *, scope_id, **_subject):
        asked.append(scope_id)
        raise gate.RightsRestricted("projection_read", ["financial_feed:laptop"], ["grant_revoked"])

    monkeypatch.setattr(gate, "govern_read", refuse)
    answer = await client.post("/v1/observability/mcp/intelligence", json={
        "recipe": "footprint", "subject": {"kind": "agent", "id": "a"}})
    assert answer.status_code == 403 and answer.json()["detail"]["code"] == "rights_restricted"
    assert (await client.get(f"/v1/observability/mcp/observations/{'0' * 32}")).status_code == 403
    assert asked == ["financial:footprint", "financial:receipt"]
