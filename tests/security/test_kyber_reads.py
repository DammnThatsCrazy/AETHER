"""Kyber pages read through Kyber's own routes, whatever the page is about.

A signed-in operator is never admitted to a tenant's own routes. What a page
needs from one is asked again, inside Aether, as that tenant with one read
permission; what is platform-wide is asked as the platform. Through the real app
and its whole middleware.
"""
from __future__ import annotations

from typing import Any

import pytest

from test_kyber_action_gates import confirm
from test_kyber_tenant_cases import BASE, OTHER, TENANT, World, world  # noqa: F401

READ = f"/v1/kyber/tenants/{TENANT}/read"
ASK = f"/v1/kyber/tenants/{TENANT}/ask"
PLATFORM = "/v1/kyber/platform/read"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    "/entities", "/conversions", "/journeys", "/spend", "/spend/reconciliation?campaign_id=c1&period_start=2026-01-01&period_end=2026-02-01",
    "/attribution/runs",
    "/measurement/overview", "/measurement/health", "/measurement/quality", "/analytics/dashboard/summary",
    "/automation/insights", "/intelligence/alerts", "/profile/u1", "/profile/u1/timeline", "/behavioral/entity/u1",
    "/profile360/user/u1", "/diagnostics/sdk/health", "/diagnostics/sdk/drift/incidents", "/config/sdk/rollout",
    "/notifications/alerts", "/noesis/capabilities",
    "/agent/status", "/agent/objectives", "/agent/health", "/agent/runs?status=failed", "/agent/runs/stuck",
    "/agent/briefings", "/agent/ops/alerts", f"/comms/admin/sync-runs?tenant_id={TENANT}", "/demo-seed/status",
])
async def test_an_operator_reads_what_the_tenant_reads_once_the_tenant_is_open(world: World, path: str):
    refused = await world.call("ops", "GET", "/v1" + path)
    assert refused.status_code in (401, 403), (path, refused.status_code)
    assert (await world.call("ops", "GET", READ + path)).status_code == 403
    await world.enter("ops")
    got = await world.call("ops", "GET", READ + path)
    assert got.status_code == 200, (path, got.text)


@pytest.mark.asyncio
async def test_the_answer_is_the_tenants_own(world: World):
    await world.call("tenant", "POST", "/v1/notifications/alerts", json={
        "name": "Spend", "condition": "spend > 5", "channels": ["email"], "recipients": []})
    await world.enter("ops")
    own = (await world.call("tenant", "GET", "/v1/notifications/alerts")).json()["data"]
    seen = (await world.call("ops", "GET", READ + "/notifications/alerts")).json()["data"]
    assert [a["name"] for a in seen] == ["Spend"] and seen == own
    await world.enter("ops", OTHER)
    other = await world.call("ops", "GET", f"/v1/kyber/tenants/{OTHER}/read/notifications/alerts")
    assert other.json()["data"] == []


@pytest.mark.asyncio
async def test_one_open_tenant_never_answers_for_another(world: World):
    await world.enter("ops", OTHER)
    assert (await world.call("ops", "GET", READ + "/entities")).status_code == 403
    await world.enter("ops")
    for query in (f"tenant_id={OTHER}", f"tenantId={OTHER}", f"tenantId={TENANT}&tenantId={OTHER}"):
        got = await world.call("ops", "GET", f"{READ}/demo-seed/status?{query}")
        assert got.status_code == 400, (query, got.text)


@pytest.mark.asyncio
async def test_a_read_for_operators_answers_only_for_the_open_tenant_however_it_is_named(world: World):
    """Without a tenant, that route answers for all of them."""
    await world.enter("ops")
    named = (await world.call("ops", "GET", f"{READ}/comms/admin/health?tenant_id={TENANT}")).json()["data"]
    fleet = (await world.call("ops", "GET", "/v1/kyber/platform/read/comms/admin/health")).json()["data"]
    assert named != fleet
    for query in (f"?tenantId={TENANT}", ""):
        got = await world.call("ops", "GET", f"{READ}/comms/admin/health{query}")
        assert (got.status_code, got.json().get("data")) == (200, named), query


@pytest.mark.asyncio
async def test_only_listed_reads_are_answered(world: World):
    await world.enter("ops")
    for path in ("/admin/tenants", "/me/api-keys", "/kyber/ops/commands", "/kyber/tenants/x/read/entities",
                 "/entities/../admin/tenants", "/diagnostics/health", "/nothing/here", "//entities"):
        got = await world.call("ops", "GET", READ + path)
        assert got.status_code == 404, (path, got.status_code, got.text)
    assert (await world.call("ops", "POST", READ + "/notifications/alerts", json={})).status_code in (403, 405)


@pytest.mark.asyncio
async def test_a_read_that_needs_a_body_can_be_asked_and_a_write_cannot(world: World):
    await world.enter("ops")
    for path, body in (("/analytics/events/query", {"limit": 5}), ("/noesis/query", {"message": "how many wallets", "surface": "kyber", "tenant_id": TENANT})):
        got = await world.call("ops", "POST", ASK + path, json=body)
        assert got.status_code == 200, (path, got.text)
    for path in ("/notifications/alerts", "/journeys/j1/rebuild", "/comms/admin/dsr/erase", "/agent/kill-switch"):
        got = await world.call("ops", "POST", ASK + path, json={})
        assert got.status_code == 404, (path, got.text)
    named = await world.call("ops", "POST", ASK + "/noesis/query", json={"message": "hi", "surface": "kyber", "tenant_id": OTHER})
    assert named.status_code == 400, named.text


@pytest.mark.asyncio
async def test_platform_reads_need_no_tenant_and_name_none(world: World):
    for path in ("/diagnostics/health", "/diagnostics/errors", "/diagnostics/report", "/diagnostics/circuit-breakers",
                 "/health/pipeline", "/config/sdk/versions", "/comms/admin/health"):
        got = await world.call("ops", "GET", PLATFORM + path)
        assert got.status_code == 200, (path, got.text)
        # An observer sees totals, not a customer's row or an error's own words.
        words = path in ("/diagnostics/errors", "/diagnostics/report", "/comms/admin/health")
        assert (await world.call("observer", "GET", PLATFORM + path)).status_code == (403 if words else 200), path
    for path in ("/entities", "/admin/tenants", f"/comms/admin/health?tenant_id={TENANT}"):
        got = await world.call("ops", "GET", PLATFORM + path)
        assert got.status_code in (400, 404), (path, got.text)
    assert (await world.call("tenant", "GET", PLATFORM + "/diagnostics/health")).status_code == 403


@pytest.mark.asyncio
async def test_operators_who_may_open_a_tenant_can_list_them(world: World):
    from governance.admin.routes import _repo

    await _repo.insert(TENANT, {"name": "Customer", "plan": "delta", "status": "active", "contact_email": "a@b.co"})
    got = await world.call("ops", "GET", "/v1/kyber/tenants?limit=10")
    assert got.status_code == 200, got.text
    [row] = got.json()["data"]["tenants"]
    assert (row["id"], row["name"], row["plan"], row["status"]) == (TENANT, "Customer", "delta", "active")
    assert "contact_email" not in row
    assert got.json()["data"]["total"] == 1
    for who in ("observer", "tenant"):
        assert (await world.call(who, "GET", "/v1/kyber/tenants")).status_code == 403


async def suggest(tenant: str = TENANT) -> str:
    from intelligence.suggestions.repository import SuggestionRepository

    row = {"id": "s1", "suggestion_id": "s1", "tenant_id": tenant, "status": "review_required", "title": "Email them",
           "audit_trail": []}
    await SuggestionRepository().insert("s1", row)
    return "s1"


@pytest.mark.asyncio
async def test_a_suggestion_is_decided_in_the_open_tenant_by_the_named_operator(world: World):
    one = f"{BASE}/suggestions/{await suggest()}"
    assert (await world.call("ops", "POST", one + "/reject", json={"reason": "no"})).status_code == 403
    await world.enter("ops")
    forged = await world.call("ops", "POST", one + "/reject", json={"reason": "no", "actor_id": "someone"})
    assert forged.status_code == 400, forged.text
    # Approving can send something to a customer, so it needs a fresh sign-in.
    unconfirmed = await world.call("ops", "POST", one + "/approve", json={})
    assert (unconfirmed.status_code, "step_up" in unconfirmed.text) == (403, True), unconfirmed.text
    await confirm(world, "ops")
    done = await world.call("ops", "POST", one + "/approve", json={"notes": "checked"})
    assert done.status_code == 200, done.text
    assert f"kyber:{world.operators['ops']}" in done.text


@pytest.mark.asyncio
async def test_changes_need_the_role_the_open_tenant_and_the_listed_route(world: World):
    changes = (
        ("/suggestions/s1/suppress", {"reason": "dup"}), ("/delivery/jobs/j1/replay", {}),
        ("/attribution/backfills", {"start_at": "2026-01-01", "end_at": "2026-01-02", "model_type": "last_touch"}),
        ("/journeys/j1/rebuild", {"trigger_reason": "operator"}),
        ("/web3/transactions/verify", {"chain_id": "eip155:1", "transaction_hash": "0x" + "a" * 64}),
        ("/comms/admin/state/rebuild", {"entity_id": "e1"}), ("/comms/admin/graph/reproject", {"campaign_id": "c1"}),
        ("/comms/admin/suppressions/reconcile", {"provider": "sendgrid", "provider_reported": []}),
        ("/agent/briefings/generate", {}),
    )
    for path, body in changes:
        for who in ("ops", "tenant"):
            assert (await world.call(who, "POST", BASE + path, json=body)).status_code == 403, (who, path)
    for who in ("ops", "auditor"):
        await world.enter(who)
        await confirm(world, who)
    for path, body in changes:
        assert (await world.call("auditor", "POST", BASE + path, json=body)).status_code == 403, path
        got = await world.call("ops", "POST", BASE + path, json=body)
        assert got.status_code in (200, 400, 404) and "Tenant change" not in got.text, (path, got.status_code, got.text)
        assert got.status_code != 400 or "tenant" not in got.text.lower(), (path, got.text)
        named = await world.call("ops", "POST", BASE + path, json={**body, "tenant_id": OTHER})
        assert named.status_code == 400, (path, named.text)
    assert (await world.call("ops", "POST", BASE + "/comms/admin/dsr/erase", json={})).status_code == 403


@pytest.mark.asyncio
async def test_an_operator_quiets_a_platform_error_and_an_auditor_cannot(world: World):
    from shared.diagnostics.error_registry import error_registry

    record = error_registry.register(ValueError("boom"), service="t", operation="o")
    path = f"/v1/kyber/platform/diagnostics/errors/{record.fingerprint}/suppress"
    assert (await world.call("auditor", "POST", path)).status_code == 403
    got = await world.call("ops", "POST", path)
    assert got.status_code == 200 and got.json()["data"]["suppressed"] is True, got.text
    listed = (await world.call("ops", "GET", "/v1/kyber/platform/read/diagnostics/errors")).json()["data"]["errors"]
    assert [e["suppressed"] for e in listed if e["fingerprint"] == record.fingerprint] == [True]


@pytest.fixture
def model_runtime(monkeypatch):
    monkeypatch.setenv("MODEL_RUNTIME_ENABLED", "true")


@pytest.mark.asyncio
async def test_the_model_runtime_answers_kyber_not_a_tenants_routes(model_runtime, world: World):  # noqa: F811
    for path in ("registry", "health", "usage"):
        got = await world.call("ops", "GET", f"{PLATFORM}/model-runtime/{path}")
        assert got.status_code == 200, (path, got.text)
    for path in ("entitlements", "traces"):
        assert (await world.call("ops", "GET", f"{READ}/model-runtime/{path}")).status_code == 403
    await world.enter("ops")
    for path in ("entitlements", "traces"):
        got = await world.call("ops", "GET", f"{READ}/model-runtime/{path}")
        assert got.status_code == 200, (path, got.text)
    assert (await world.call("ops", "GET", f"{READ}/model-runtime/models")).status_code == 404
    assert (await world.call("ops", "GET", f"{PLATFORM}/model-runtime/traces")).status_code == 404
