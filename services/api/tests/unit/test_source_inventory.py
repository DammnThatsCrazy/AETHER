"""One list of sources over every system that connects them."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from connectors.integrations import source_inventory as inventory
from repositories.repos import reset_in_memory_stores
from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

SECRET = "must-not-appear"


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


async def _seed():
    from actions.agentic_observability.financial_accounts import FinancialConnectionRepository
    from connectors.integrations.connectors.service import connector_service
    from connectors.provider_runtime.connection import ProviderConnectionRepository
    from journeys.comms.sync_runs import SyncRunRepository
    from repositories.lake import BronzeRepository

    await connector_service.repo.insert("t:stripe", {
        "tenant_id": "t", "connector_type": "stripe", "enabled": True, "secret_ref": SECRET, "config": {"k": SECRET}})
    connections = ProviderConnectionRepository()
    for key, tenant, accounts in (("c1", "t", ["a", "b"]), ("c2", "t", ["a"]), ("c3", OLYMPUS_SOURCE_TENANT_ID, [])):
        await connections.insert(key, {
            "connection_id": key, "tenant_id": tenant, "provider_identity": "google_ads.ads.metrics",
            "state": "connected", "selected_accounts": accounts, "credential_ref": SECRET, "config": {"k": SECRET}})
    await SyncRunRepository().insert("r1", {
        "tenant_id": "t", "connector_instance_id": "c1", "provider_account_id": "b", "status": "failed",
        "safe_error_code": "rate_limited"})
    for key in ("f1", "f2"):
        await FinancialConnectionRepository().insert(key, {
            "tenant_id": "t", "provider": "kraken", "label": key, "status": "active", "state": "gaps",
            "subject": {"kind": "human", "id": SECRET}, "access": "read_only",
            "sources": {"balances": {"state": "current", "through": "2027-01-01T00:00:00+00:00", "reports": 2}}})
    bronze = BronzeRepository("sdk_events")
    for key, feed, stamp in (
        ("e1", "laptop", None), ("e2", "laptop", None),
        ("e3", "account-f1-balances", {"source_id": "financial_account:f1"}),
        ("e4", "account-f2-balances", None),  # Stored before reports named their rights source.
    ):
        await bronze.insert(key, {
            "tenant_id": "t", "source": "agentic_observability", "source_tag": "mcp", "received_at": "2027-01-01",
            "payload": {"source": "agentic_observability", "properties": {"sourceRights": stamp, "mcpFeed": {
                "integration_id": feed, "provider": "okx", "server_name": "okx", "tool_name": "fills",
                "channel": "sdk"}}}})
    await BronzeRepository("feeds").insert("x", {"tenant_id": "t", "source": "weather"})


async def test_every_connection_account_and_stream_keeps_its_own_identity():
    await _seed()
    result = await inventory.source_inventory("t")
    by_id = {item["source_id"]: item for item in result["items"]}
    assert set(by_id) == {"native_connector:stripe", "provider_connection:c1", "provider_connection:c2",
                          "financial_account:f1", "financial_account:f2", "tenant_collector:laptop",
                          "server_feed:weather"}
    assert result["complete"] and SECRET not in str(result)
    accounts = {row["account_id"]: row["last_run"] for row in by_id["provider_connection:c1"]["accounts"]}
    assert accounts["a"] is None and accounts["b"]["safe_error_code"] == "rate_limited"
    assert len(by_id["provider_connection:c1"]["rights"]) >= 2
    assert by_id["financial_account:f1"]["streams"][0]["reports"] == 2
    collector = by_id["tenant_collector:laptop"]
    assert collector["hosting"] == "tenant" and collector["streams"][0]["recent_reports"] == 2
    assert by_id["financial_account:f1"]["hosting"] == "aether"


async def test_sites_apps_payments_visibility_and_labels_are_sources_too(monkeypatch):
    from connectors.dune_feeder.platform_labels import stores
    from connectors.integrations.providers.payment_rails import service as rails
    from ingestion.sdk_distribution.sites import SDKSiteRepository
    from intelligence.ai_visibility.store import SourceSnapshotRepository
    from repositories.sdk_repos import SITE_INSTALL_RECORD_TYPE, SDKInstallationRepository

    for key, status in (("s1", "active"), ("s2", "revoked")):
        await SDKSiteRepository().insert(key, {"tenant_id": "t", "name": key, "origins": ["https://a.test"],
                                               "environment": "production", "status": status})
    installs = SDKInstallationRepository()
    for key, extra in (("i1", {"platform": "ios", "sdk_version": "1.0", "last_seen": "2027-01-01"}),
                       ("i2", {"platform": "ios", "sdk_version": "1.0", "last_seen": "2026-12-01"}),
                       ("i3", {"platform": "android", "uninstalled": True}),
                       ("s1", {"record_type": SITE_INSTALL_RECORD_TYPE, "last_seen": "2026-11-01"})):
        await installs.upsert({"tenant_id": "t", "installation_id": key, **extra})
    await SourceSnapshotRepository().put("t", "src_posthog", {
        "source": "posthog", "connected": True, "config": {"host": SECRET}, "last_error": SECRET})
    for tenant in ("t", OLYMPUS_SOURCE_TENANT_ID):
        await stores().feeds.insert(tenant, {"tenant_id": tenant, "source": "dune", "query_ids": [7],
                                             "schedule_active": True})

    async def health(tenant):
        rail = {"last_event_at": None, "last_poll_at": "2027-01-01", "status": "healthy"}
        return [SimpleNamespace(provider="stripe", configured=True, enabled=True, **rail),
                SimpleNamespace(provider="privy", configured=False, enabled=True, **rail)] if tenant == "t" else []

    monkeypatch.setattr(rails, "get_payment_rails_service", lambda: SimpleNamespace(health=health))
    result = await inventory.source_inventory("t")
    assert {item["source_id"]: item["state"] for item in result["items"]} == {
        "sdk_site:s1": "active", "sdk_site:s2": "revoked", "sdk_app:ios": "installed", "sdk_app:android": "inactive",
        "payment_rail:stripe": "healthy", "ai_visibility:posthog": "degraded", "label_feed:dune": "scheduled"}
    by_id = {item["source_id"]: item for item in result["items"]}
    assert by_id["sdk_app:ios"]["streams"] == [{"stream": "1.0", "installations": 2}]
    assert by_id["sdk_app:ios"]["last_activity_at"] == "2027-01-01"
    assert by_id["sdk_site:s1"]["last_activity_at"] == "2026-11-01"
    assert SECRET not in str(result) and result["complete"]
    own = await inventory.source_inventory(OLYMPUS_SOURCE_TENANT_ID)
    assert [item["source_id"] for item in own["items"]] == ["label_feed:dune"]


async def test_olympus_and_tenant_sources_never_mix():
    await _seed()
    own = await inventory.source_inventory(OLYMPUS_SOURCE_TENANT_ID)
    assert [item["source_id"] for item in own["items"]] == ["provider_connection:c3"]
    assert (await inventory.source_inventory("somebody-else"))["items"] == []
    with pytest.raises(ValueError):
        await inventory.source_inventory("")


async def test_a_store_that_does_not_answer_is_named_and_hides_nothing_else(monkeypatch):
    await _seed()

    async def down(_tenant):
        raise RuntimeError(SECRET)

    monkeypatch.setitem(inventory.SYSTEMS, "financial_account", down)
    result = await inventory.source_inventory("t")
    assert result["systems"]["financial_account"] == {"status": "unavailable", "count": None, "complete": False}
    assert result["complete"] is False and result["systems"]["provider_connection"]["count"] == 2
    assert SECRET not in str(result)


async def test_rights_show_the_ledger_and_unknown_is_not_none(monkeypatch):
    from connectors.integrations.data_rights.service import data_rights_service

    await _seed()
    grant = {"source_relationship": "personal_account", "revoked_at": None}

    async def grants(*, tenant_id):
        assert tenant_id == "t"
        return [SimpleNamespace(source_id="financial_account:f1", status="active", **grant),
                SimpleNamespace(source_id="financial_account:f2", status="revoked", **grant)]

    def shown(result):
        return {item["connection_id"]: item["rights"][0]["grant"] for item in result["items"]
                if item["system"] == "financial_account"}

    monkeypatch.setattr(data_rights_service, "list_grants", grants)
    assert shown(await inventory.source_inventory("t")) == {"f1": "recorded", "f2": "withdrawn"}

    async def down(**_):
        raise RuntimeError

    monkeypatch.setattr(data_rights_service, "list_grants", down)
    result = await inventory.source_inventory("t")
    assert shown(result) == {"f1": "unknown", "f2": "unknown"} and result["complete"] is False


async def test_the_tenant_route_is_scoped_and_not_taken_for_an_integration_id():
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from connectors.integrations.connectors.catalog_endpoints import catalog_router, sources_router

    await _seed()
    app = FastAPI()
    # main.py mounts both when connectors are on; the sources must win.
    app.include_router(sources_router)
    app.include_router(catalog_router)

    @app.middleware("http")
    async def scoped(request, call_next):
        request.state.tenant = SimpleNamespace(tenant_id="t", require_permission=lambda _permission: None)
        return await call_next(request)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        answer = await client.get("/v1/tenant-integrations/sources", params={"tenant_id": OLYMPUS_SOURCE_TENANT_ID})
    assert answer.status_code == 200 and answer.json()["data"]["scope"] == "t"


def test_source_views_do_not_wait_for_the_connector_switches():
    """Off by default, those switches once hid every source view from operators."""
    import main

    paths, stack = set(), list(main.app.routes)
    while stack:  # FastAPI keeps included routers nested
        route = stack.pop()
        paths.add(getattr(route, "path", None))
        stack.extend(getattr(getattr(route, "original_router", None), "routes", ()))
    for path in ("/v1/tenant-integrations/sources", f"{ADMIN}/sources", f"{ADMIN}/sources/operations",
                 f"{ADMIN}/source-authority/rules"):
        assert path in paths, path


def test_every_operator_source_route_names_the_capability_it_needs():
    """Undeclared, any operator, a read-only one too, could change which source decides."""
    from connectors.integrations.connectors import routes
    from governance.kyber.access.roles import ROLE_TEMPLATES
    from governance.security.route_registry import match_declaration

    for route in routes.sources_admin_router.routes:
        for method in route.methods:
            declared = match_declaration(route.path, method)
            assert declared is not None, route.path
            writes = method == "POST"
            assert (declared.capability == "kyber.source_authority.manage") is writes, route.path
            assert (declared.action_class >= 4) is writes, route.path
    holders = {name for name, role in ROLE_TEMPLATES.items() if role.grants("kyber.source_authority.manage")}
    assert holders == {"founder_operator", "emergency_root", "cto_engineering_command"}


@pytest.fixture
async def operator(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from connectors.integrations.connectors import routes
    from fastapi.responses import JSONResponse

    from shared.common.common import AetherError, ForbiddenError
    from shared.semantic.authority_store import SourceAuthorityStore

    monkeypatch.setattr(SourceAuthorityStore, "_rules", {})
    allowed = {"operator": True}

    def gate(_request):
        if not allowed["operator"]:
            raise ForbiddenError("operator only")
        return SimpleNamespace(actor_id="op-1")

    monkeypatch.setattr(routes, "require_kyber_operator", gate)
    app = FastAPI()
    app.include_router(routes.sources_admin_router)
    app.add_exception_handler(AetherError, lambda _request, error: JSONResponse(error.to_dict(), error.code.value))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.allowed = allowed
        yield client


ADMIN = "/v1/admin/kyber/connectors"


async def test_an_operator_reads_sources_and_keeps_authority_rules(operator):
    await _seed()
    own = (await operator.get(f"{ADMIN}/sources")).json()["data"]
    assert own["scope"] == OLYMPUS_SOURCE_TENANT_ID and own["count"] == 1
    assert (await operator.get(f"{ADMIN}/sources", params={"tenant_id": "t"})).json()["data"]["count"] == 7
    counts = (await operator.get(f"{ADMIN}/sources/reconciliation", params={"tenant_id": "nobody"})).json()["data"]
    assert counts["facts_missing"] == 0 and counts["facts_written"] == 0
    made = await operator.post(f"{ADMIN}/source-authority/rules", json={
        "domain": "order", "source_precedence": ["shopify"], "tenant_id": "t"})
    rule = made.json()["data"]
    assert rule["valid_from"] and rule["tenant_id"] == "t"
    assert (await operator.get(f"{ADMIN}/source-authority/rules")).json()["data"]["count"] == 0
    assert (await operator.get(f"{ADMIN}/source-authority/rules", params={"tenant_id": "t"})).json()["data"]["count"] == 1
    from governance.security.audit_ledger import audit_ledger
    kept = await audit_ledger._repo.find_many(filters={"tenant_id": "t", "resource_id": rule["rule_id"]})
    assert [event["actor_id"] for event in kept] == ["op-1"]
    close = f"{ADMIN}/source-authority/rules/{rule['rule_id']}/close"
    assert (await operator.post(close)).status_code == 404
    assert (await operator.post(close, params={"tenant_id": "t"})).json()["data"]["closed"]
    for bad in ({"domain": "order"}, {"domain": "order", "source_precedence": ["a"], "property_path": "name"}):
        assert (await operator.post(f"{ADMIN}/source-authority/rules", json=bad)).status_code in (400, 422)


async def test_an_operator_keeps_equivalence_keys(operator, monkeypatch):
    from governance.security.audit_ledger import audit_ledger
    from shared.semantic.authority_store import SourceAuthorityStore

    monkeypatch.setattr(SourceAuthorityStore, "_keys", {})
    keys = f"{ADMIN}/source-authority/equivalence-keys"
    made = (await operator.post(keys, json={
        "domain": "order", "equivalence_window": "PT10M", "tenant_id": "t"})).json()["data"]
    assert made["equivalence_window"] == "PT600S" and made["valid_from"] and made["key_components"] == [
        "object_id", "action"]
    assert (await operator.get(keys)).json()["data"]["count"] == 0
    assert (await operator.get(keys, params={"tenant_id": "t"})).json()["data"]["items"] == [made]
    assert (await operator.post(f"{keys}/{made['key_id']}/close")).status_code == 404
    assert (await operator.post(f"{keys}/{made['key_id']}/close", params={"tenant_id": "t"})).json()["data"]["closed"]
    for bad in ({}, {"domain": "order", "equivalence_window": "ten"}, {"domain": "order", "key_components": ["email"]},
                {"domain": "order", "valid_from": "2027-01-01T00:00:00"}):
        assert (await operator.post(keys, json=bad)).status_code in (400, 422)
    kept = await audit_ledger._repo.find_many(filters={"tenant_id": "t", "resource_id": made["key_id"]})
    assert {event["event_type"] for event in kept} == {
        "source_authority.equivalence_key_added", "source_authority.equivalence_key_closed"}


async def test_an_operator_reads_operations_and_an_earlier_day(operator):
    from datetime import datetime, timedelta, timezone

    from connectors.integrations.source_operations import capture

    await _seed()
    now = datetime.now(timezone.utc)
    await capture("t", now=now - timedelta(days=1))
    seen = (await operator.get(f"{ADMIN}/sources/operations", params={"tenant_id": "t"})).json()["data"]
    assert seen["scope"] == "t" and set(seen) >= {"recovery", "corrections", "withdrawals", "impact"}
    assert SECRET not in str(seen)
    days = (await operator.get(f"{ADMIN}/sources/snapshots", params={"tenant_id": "t"})).json()["data"]
    assert len(days["items"]) == 1
    then = await operator.get(f"{ADMIN}/sources", params={"tenant_id": "t", "as_of": now.isoformat()})
    assert then.json()["data"]["count"] == 7 and then.json()["data"]["taken_at"] == days["items"][0]
    early = (now - timedelta(days=3)).isoformat()
    assert (await operator.get(f"{ADMIN}/sources", params={"tenant_id": "t", "as_of": early})).status_code == 404
    assert (await operator.get(f"{ADMIN}/sources", params={"as_of": "2027-01-01T00:00:00"})).status_code == 422


async def test_source_operations_are_closed_to_everyone_else(operator):
    operator.allowed["operator"] = False
    for call in (operator.get(f"{ADMIN}/sources"), operator.get(f"{ADMIN}/source-authority/rules"),
                 operator.get(f"{ADMIN}/sources/reconciliation", params={"tenant_id": "t"}),
                 operator.post(f"{ADMIN}/source-authority/rules", json={"domain": "o", "source_precedence": ["a"]}),
                 operator.post(f"{ADMIN}/source-authority/rules/x/close"),
                 operator.get(f"{ADMIN}/sources/operations"), operator.get(f"{ADMIN}/sources/snapshots"),
                 operator.get(f"{ADMIN}/source-authority/equivalence-keys"),
                 operator.post(f"{ADMIN}/source-authority/equivalence-keys", json={"domain": "o"}),
                 operator.post(f"{ADMIN}/source-authority/equivalence-keys/x/close")):
        assert (await call).status_code == 403
