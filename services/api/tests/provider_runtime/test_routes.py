"""API route tests for the Universal Provider Runtime routers.

Routers are constructor-injected: tests monkeypatch the module-level singleton
globals (``_REGISTRY``, ``_ORCHESTRATOR``, …) with fakes so every endpoint is
exercised without the not-yet-landed sibling seams or any live network call.
The operator gate mirrors the Kyber pattern — admin routes are fail-closed.
"""
from __future__ import annotations

import asyncio
import os
import sys

os.environ.setdefault("AETHER_ENV", "local")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

import connectors.provider_runtime.routes as routes_mod
from connectors.provider_runtime.connection import ProviderConnection
from connectors.provider_runtime.errors import (
    ProviderNotInstalled,
    ProviderRateLimited,
    WebhookVerificationFailed,
)
from shared.certification.readiness import CredentialReadiness
from shared.common.common import AetherError
from shared.integration_contracts.acquisition import ProviderAccount
from shared.integration_contracts.health import ProviderHealthReport
from shared.integration_contracts.lifecycle import ConnectionState
from shared.integration_contracts.manifest import (
    Accounts,
    Authentication,
    Availability,
    Configuration,
    CredentialFieldSpec,
    Deployment,
    ManifestReadiness,
    ProviderManifest,
    Sync,
    Webhooks,
)
from shared.integration_contracts.normalization import NormalizationResult
from shared.integration_contracts.results import AdapterResult, AdapterStatus

# ── Fakes ───────────────────────────────────────────────────────────────────


class FakeConnectionsRepo:
    def __init__(self) -> None:
        self._store: dict[str, ProviderConnection] = {}

    async def find(self, connection_id: str):
        return self._store.get(connection_id)

    async def find_by_id(self, connection_id: str):
        return self._store.get(connection_id)

    async def upsert(self, record: ProviderConnection):
        self._store[record.connection_id] = record
        return record

    async def list_for_tenant(self, tenant_id: str, *, limit: int = 100):
        return [c for c in self._store.values() if c.tenant_id == tenant_id]

    async def find_many(self, filters=None, **kwargs):
        rows = [c.model_dump() for c in self._store.values()]
        if filters:
            rows = [
                r for r in rows
                if all(r.get(k) == v for k, v in filters.items())
            ]
        return rows


class FakeOrchestrator:
    def __init__(self) -> None:
        self.connections = FakeConnectionsRepo()
        self.stored_credentials: list[object] = []
        self.sync_calls: list[tuple[str, str | None, list[str]]] = []

    async def create_connection(self, *, tenant_id, provider_identity, display_name="", config=None):
        connection = ProviderConnection(
            connection_id="conn_test",
            tenant_id=tenant_id,
            provider_identity=provider_identity,
            display_name=display_name,
            config=config or {},
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        await self.connections.upsert(connection)
        return connection

    async def store_credential(self, connection, credential):
        self.stored_credentials.append(credential)
        connection.credential_ref = "ref_1"
        return connection

    async def delete_credential(self, connection):
        connection.credential_ref = ""
        return True

    async def test_connection(self, connection, *, plugin=None):
        if plugin is None:
            raise ProviderNotInstalled(
                f"provider plugin not installed for {connection.provider_identity}"
            )
        return AdapterResult.ok(data={"ok": True})

    async def run_sync(self, connection, *, since=None, stream_ids=None):
        self.sync_calls.append((connection.connection_id, since, stream_ids or []))
        return {"sync_run_id": "run_1", "status": "completed"}

    def transition(self, connection, target):
        connection.state = target
        connection.updated_at = "2026-01-01T00:00:00Z"
        return connection


class FakeCoordinator:
    async def discover_accounts(self, connection, *, plugin=None, credential=None):
        if plugin is None:
            raise ProviderNotInstalled(
                f"provider plugin not installed for {connection.provider_identity}"
            )
        return AdapterResult.ok(data=[ProviderAccount(account_id="acct_1", display_name="Shop")])

    async def select_account(self, connection, *, account_id, plugin=None, credential=None):
        if plugin is None:
            raise ProviderNotInstalled(
                f"provider plugin not installed for {connection.provider_identity}"
            )
        connection.selected_accounts.append(account_id)
        return connection


class FakeGateway:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def ingest(self, identity_key, *, raw_body, headers, signature, tenant_id):
        self.calls.append((identity_key, raw_body, headers, signature, tenant_id))
        return {"accepted": True, "record_count": 1, "event_count": 0}


class FakeHealthEngine:
    async def report(self, connection):
        return ProviderHealthReport(
            provider_identity=connection.provider_identity,
            connection_id=connection.connection_id,
            state=connection.state,
            readiness=ManifestReadiness(state=CredentialReadiness.SCAFFOLDED, level=1),
        )


class FakeRegistry:
    def __init__(self, manifests=None, plugins=None) -> None:
        self._manifests = list(manifests or [])
        self._plugins = dict(plugins or {})

    def manifests(self):
        return list(self._manifests)

    def list(self):
        return list(self._plugins.values())

    def get(self, identity_key):
        return self._plugins.get(identity_key)


# ── App fixture ─────────────────────────────────────────────────────────────


def _make_app(*, tenant_id: str = "tenant_abc") -> FastAPI:
    app = FastAPI()

    @app.exception_handler(AetherError)
    async def error_handler(request: Request, exc: AetherError) -> JSONResponse:
        return JSONResponse(status_code=exc.code.value, content=exc.to_dict())

    @app.middleware("http")
    async def inject_tenant(request, call_next):
        tenant = MagicMock()
        tenant.tenant_id = tenant_id
        tenant.user_id = "user_test"
        tenant.require_permission = MagicMock()
        request.state.tenant = tenant
        return await call_next(request)

    app.include_router(routes_mod.router)
    app.include_router(routes_mod.admin_router)
    app.include_router(routes_mod.webhook_public_router)
    return app


def _patch_runtime(monkeypatch: pytest.MonkeyPatch, **singletons) -> None:
    for name, value in singletons.items():
        monkeypatch.setattr(routes_mod, name, value)


@pytest.fixture
def orchestrator() -> FakeOrchestrator:
    return FakeOrchestrator()


@pytest.fixture
def registry() -> FakeRegistry:
    # A registered provider so create/connection routes see a real plugin.
    reg = FakeRegistry()
    reg._plugins["shopify.products.read"] = _ManifestPlugin(
        {
            "identity_key": "shopify.products.read",
            "display_name": "Shop",
            "availability": {"environments": {"local": True}},
        }
    )
    return reg


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def client(monkeypatch, orchestrator, registry, gateway):
    _patch_runtime(
        monkeypatch,
        _ORCHESTRATOR=orchestrator,
        _REGISTRY=registry,
        _COORDINATOR=FakeCoordinator(),
        _GATEWAY=gateway,
        _HEALTH_ENGINE=FakeHealthEngine(),
    )
    return TestClient(_make_app())


# ── Providers ───────────────────────────────────────────────────────────────


def test_list_providers_returns_merged_manifests(client, registry):
    registry._manifests = [{"identity_key": "shopify.products.read", "display_name": "Shop"}]

    response = client.get("/v1/provider-connections/providers")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["data"]["count"] == 1
    assert body["data"]["providers"][0]["identity_key"] == "shopify.products.read"


def test_list_providers_with_real_registry(monkeypatch):
    """Integration: the merged surface honors Team C's registry + ManifestService."""
    from connectors.provider_runtime.registry import provider_registry

    provider_registry.load_all()
    monkeypatch.setattr(routes_mod, "_REGISTRY", provider_registry)

    response = TestClient(_make_app()).get("/v1/provider-connections/providers")

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["count"] >= 1
    # The merged surface carries the legacy connector corpus, source-attributed.
    sources = {p.get("source") for p in body["providers"]}
    assert "legacy" in sources


def test_list_providers_requires_tenant_permission():
    # No tenant injection: the request.state.tenant access raises AttributeError
    # (500). The route never silently succeeds without tenant context.
    app = FastAPI()
    app.include_router(routes_mod.router)
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/v1/provider-connections/providers")

    assert response.status_code == 500


def test_get_provider_manifest_unknown_returns_404(client, registry):
    response = client.get("/v1/provider-connections/providers/nope.products.read")

    assert response.status_code == 404


def test_get_provider_manifest(client, registry):
    manifest = {"identity_key": "shopify.products.read", "display_name": "Shop"}
    registry._plugins["shopify.products.read"] = _ManifestPlugin(manifest)

    response = client.get("/v1/provider-connections/providers/shopify.products.read")

    assert response.status_code == 200
    assert response.json()["data"]["display_name"] == "Shop"


# ── Connection lifecycle ────────────────────────────────────────────────────


def test_create_connection(client):
    response = client.post(
        "/v1/provider-connections",
        json={
            "provider_identity": "shopify.products.read",
            "display_name": "Shopify",
            "config": {"store": "acme"},
        },
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["provider_identity"] == "shopify.products.read"
    assert data["tenant_id"] == "tenant_abc"
    assert data["state"] == ConnectionState.AVAILABLE.value


def test_create_connection_rejects_extra_fields(client):
    response = client.post(
        "/v1/provider-connections",
        json={"provider_identity": "shopify.products.read", "bogus": True},
    )

    assert response.status_code == 422  # extra="forbid"


def test_get_connection_cross_tenant_404(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.get("/v1/provider-connections/conn_test")

    assert response.status_code == 200

    cross = TestClient(_make_app(tenant_id="tenant_other"))
    cross_response = cross.get("/v1/provider-connections/conn_test")
    assert cross_response.status_code == 404


def test_patch_connection(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.patch(
        "/v1/provider-connections/conn_test",
        json={"display_name": "Renamed", "config": {"region": "us"}},
    )

    assert response.status_code == 200
    assert response.json()["data"]["display_name"] == "Renamed"
    assert response.json()["data"]["config"]["region"] == "us"


def test_delete_connection(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.delete("/v1/provider-connections/conn_test")

    assert response.status_code == 200
    assert response.json()["data"]["state"] == ConnectionState.DISABLED.value


def test_store_credential_never_echoes_secrets(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.post(
        "/v1/provider-connections/conn_test/credentials",
        json={"type": "api_key", "api_key": "sk_live_TOP_SECRET"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["credential_ref"] == "ref_1"
    # No secret material ever appears in the response.
    assert "sk_live_TOP_SECRET" not in response.text


def test_delete_credential_clears_broker_reference(client, orchestrator):
    await_create_connection(orchestrator)
    stored = client.post(
        "/v1/provider-connections/conn_test/credentials",
        json={"type": "api_key", "api_key": "sk_live_TOP_SECRET"},
    )
    assert stored.status_code == 200
    response = client.delete("/v1/provider-connections/conn_test/credentials")
    assert response.status_code == 200
    assert response.json()["data"] == {
        "connection_id": "conn_test",
        "credential_deleted": True,
    }
    assert "sk_live_TOP_SECRET" not in response.text
    assert orchestrator.connections._store["conn_test"].credential_ref == ""


def test_delete_credential_enforces_connection_tenant_ownership(client, orchestrator):
    await_create_connection(orchestrator)
    client.post(
        "/v1/provider-connections/conn_test/credentials",
        json={"type": "api_key", "api_key": "sk_live_TOP_SECRET"},
    )
    cross = TestClient(_make_app(tenant_id="tenant_other"))
    response = cross.delete("/v1/provider-connections/conn_test/credentials")
    assert response.status_code == 404
    assert orchestrator.connections._store["conn_test"].credential_ref == "ref_1"


def test_store_credential_rejects_invalid_payload(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.post(
        "/v1/provider-connections/conn_test/credentials",
        json={"type": "no_such_type", "whatever": 1},
    )

    assert response.status_code == 400


def test_test_connection(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.post("/v1/provider-connections/conn_test/test")

    assert response.status_code == 200
    assert response.json()["data"]["success"] is True


# ── Accounts ────────────────────────────────────────────────────────────────


def test_list_accounts(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.get("/v1/provider-connections/conn_test/accounts")

    assert response.status_code == 200
    assert response.json()["data"]["items"][0]["account_id"] == "acct_1"


def test_list_accounts_keeps_error_details_out_of_account_items(client, orchestrator, monkeypatch):
    await_create_connection(orchestrator)

    class FailedCoordinator:
        async def discover_accounts(self, connection, *, plugin=None, credential=None):
            return AdapterResult(
                success=False,
                status=AdapterStatus.PERMANENT_ERROR,
                error_code="scope_required",
                data={"detail": "provider scope is unavailable"},
            )

    monkeypatch.setattr(routes_mod, "_COORDINATOR", FailedCoordinator())
    response = client.get("/v1/provider-connections/conn_test/accounts")

    assert response.status_code == 200
    assert response.json()["data"]["items"] == []
    assert response.json()["data"]["adapter"]["success"] is False


def test_graphql_account_route_reveals_structured_credential_without_exposing_it(
    client, orchestrator, registry, monkeypatch,
):
    import asyncio
    import httpx
    from pydantic import SecretStr

    from repositories.repos import reset_in_memory_stores
    from connectors.provider_runtime.acquisition import AcquisitionCoordinator, ProviderAccountRepository
    from connectors.providers.shopify.plugin import ShopifyOrdersPlugin
    from shared.credentials.types import ApiKeyCredential, MultiCredential
    import connectors.providers.shopify.account as account_mod

    reset_in_memory_stores()
    shop = "synthetic-store.myshopify.com"
    gid = "gid://shopify/Shop/123456"
    connection = ProviderConnection(
        connection_id="conn_test", tenant_id="tenant_abc",
        provider_identity="shopify.admin.orders_read",
        config={"orders_api": "graphql", "source_account_realm": "test", "shop_domain": shop},
        credential_ref="provider:tenant_abc:shopify.admin.orders_read",
    )
    asyncio.run(orchestrator.connections.upsert(connection))
    credential = MultiCredential(credentials={
        "shop_access_token": ApiKeyCredential(api_key=SecretStr("synthetic-secret")),
        "webhook_secret": ApiKeyCredential(api_key=SecretStr("synthetic-hmac")),
    })

    class Broker:
        calls = []

        async def reveal(self, tenant_id, ref):
            self.calls.append((tenant_id, ref))
            return credential

    orchestrator.broker = Broker()
    registry._plugins["shopify.admin.orders_read"] = ShopifyOrdersPlugin()
    repo = ProviderAccountRepository()
    monkeypatch.setattr(routes_mod, "_COORDINATOR", AcquisitionCoordinator(accounts=repo))

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Shopify-Access-Token"] == "synthetic-secret"
        return httpx.Response(
            200,
            json={
                "data": {
                    "shop": {"id": gid, "name": "Synthetic Store"},
                    "currentAppInstallation": {
                        "accessScopes": [{"handle": "read_orders"}],
                    },
                },
            },
        )

    monkeypatch.setattr(account_mod, "_http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    response = client.get("/v1/provider-connections/conn_test/accounts")
    assert response.status_code == 200
    assert response.json()["data"]["items"][0]["external_id"] == gid
    assert orchestrator.broker.calls == [("tenant_abc", connection.credential_ref)]
    assert "synthetic-secret" not in response.text
    assert "synthetic-hmac" not in response.text
    stored = asyncio.run(repo.find(f"conn_test:shop:{shop}"))
    assert stored.external_id == gid
    assert stored.metadata["source_account_realm"] == "test"
    assert "synthetic-secret" not in str(stored.model_dump())


def test_graphql_account_route_requires_brokered_credential(client, orchestrator, registry):
    import asyncio
    from connectors.providers.shopify.plugin import ShopifyOrdersPlugin

    connection = ProviderConnection(
        connection_id="conn_test", tenant_id="tenant_abc",
        provider_identity="shopify.admin.orders_read",
        config={"orders_api": "graphql", "source_account_realm": "test"},
    )
    asyncio.run(orchestrator.connections.upsert(connection))
    registry._plugins["shopify.admin.orders_read"] = ShopifyOrdersPlugin()
    response = client.get("/v1/provider-connections/conn_test/accounts")
    assert response.status_code == 401


def test_select_account(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.post(
        "/v1/provider-connections/conn_test/accounts/select",
        json={"account_id": "acct_1"},
    )

    assert response.status_code == 200
    assert "acct_1" in response.json()["data"]["selected_accounts"]


# ── Sync / health / raw records ────────────────────────────────────────────


def test_trigger_sync(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.post("/v1/provider-connections/conn_test/sync", json={})

    assert response.status_code == 200
    assert response.json()["data"]["sync_run_id"] == "run_1"
    assert orchestrator.sync_calls == [("conn_test", None, [])]


def test_trigger_sync_forwards_selected_streams(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.post(
        "/v1/provider-connections/conn_test/sync",
        json={"stream_ids": ["orders", "refunds"]},
    )

    assert response.status_code == 200
    assert orchestrator.sync_calls == [("conn_test", None, ["orders", "refunds"])]


@pytest.mark.parametrize(
    "stream_ids",
    [
        pytest.param(["orders", "orders"], id="duplicates"),
        pytest.param([f"stream_{index}" for index in range(33)], id="too-many"),
        pytest.param(["s" * 129], id="identifier-too-long"),
        pytest.param([""], id="empty-identifier"),
    ],
)
def test_trigger_sync_rejects_invalid_stream_selection(client, orchestrator, stream_ids):
    await_create_connection(orchestrator)

    response = client.post(
        "/v1/provider-connections/conn_test/sync",
        json={"stream_ids": stream_ids},
    )

    assert response.status_code == 422
    assert orchestrator.sync_calls == []


def test_list_sync_runs(client, orchestrator, monkeypatch):
    await_create_connection(orchestrator)

    class FakeSyncRunService:
        async def list_for_connector(self, tenant_id, connector_instance_id, *, limit=50):
            return [{"sync_run_id": "run_1", "status": "completed"}]

    monkeypatch.setattr(
        "journeys.comms.sync_runs.SyncRunService", FakeSyncRunService
    )

    response = client.get("/v1/provider-connections/conn_test/sync-runs")

    assert response.status_code == 200
    assert response.json()["data"]["count"] == 1


def test_connection_health(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.get("/v1/provider-connections/conn_test/health")

    assert response.status_code == 200
    assert response.json()["data"]["provider_identity"] == "shopify.products.read"


def test_raw_records(client, orchestrator):
    await_create_connection(orchestrator)

    response = client.get("/v1/provider-connections/conn_test/raw-records")

    assert response.status_code == 200
    assert response.json()["data"]["items"] == []


def test_raw_records_are_those_of_the_asked_connection(client, orchestrator, monkeypatch):
    from repositories.lake import BronzeRepository

    await_create_connection(orchestrator)
    tenant = asyncio.run(orchestrator.connections.find("conn_test")).tenant_id
    bronze = BronzeRepository("provider_records")
    for key, owner, connection in (("a", tenant, "conn_test"), ("b", tenant, "conn_other"), ("c", "other", "conn_test")):
        asyncio.run(bronze.insert(f"raw-{key}", {"tenant_id": owner, "source": "shopify.products.read",
                                                 "payload": {"record_id": key, "connection_id": connection}}))
    data = client.get("/v1/provider-connections/conn_test/raw-records").json()["data"]
    assert [row["payload"]["record_id"] for row in data["items"]] == ["a"] and data["total"] == 1

    # Only this connection's own sources decide, not whatever else the tenant withdrew.
    from tenancy.rights_authority import projection_shadow as gate

    monkeypatch.setenv(gate.PROJECTION_READ.env_var, "enforce")
    for held, status in (("financial_feed:laptop", 200), ("provider-account:conn_test:x", 403)):
        async def withdrawn(_tenant, held=held):
            return [held]

        monkeypatch.setattr(gate, "_active_source_ids", withdrawn)
        assert client.get("/v1/provider-connections/conn_test/raw-records").status_code == status, held


# ── Kyber admin (operator-gated, fail-closed) ───────────────────────────────


def test_admin_overview_fail_closed_without_operator():
    client = TestClient(_make_app())

    response = client.get("/v1/admin/kyber/provider-connections/overview")

    # RFC-7807 body: status is an int code, message in ``detail``.
    assert response.status_code in (401, 403)
    body = response.json()
    assert body["status"] == response.status_code
    assert body["detail"]


def test_admin_overview_as_operator(client, orchestrator, monkeypatch):
    await_create_connection(orchestrator)
    monkeypatch.setattr(
        routes_mod, "_require_operator", lambda request: {"actor": "operator"}
    )

    response = client.get("/v1/admin/kyber/provider-connections/overview")

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["total"] == 1
    assert body["providers"]["shopify.products.read"][ConnectionState.AVAILABLE.value] == 1


def test_admin_health_as_operator(client, registry, monkeypatch):
    registry._plugins["shopify.products.read"] = _ManifestPlugin(
        {"identity_key": "shopify.products.read"}
    )
    monkeypatch.setattr(
        routes_mod, "_require_operator", lambda request: {"actor": "operator"}
    )

    response = client.get("/v1/admin/kyber/provider-connections/health")

    assert response.status_code == 200
    assert response.json()["data"]["providers_loaded"] == 1


def test_admin_certify_returns_report(client, registry, monkeypatch):
    from connectors.provider_runtime import certification as cert_mod

    monkeypatch.setattr(cert_mod, "_capability_violations", lambda plugin: [])
    monkeypatch.setattr(
        routes_mod, "_require_operator", lambda request: {"actor": "operator"}
    )
    registry._plugins["shopify.products.read"] = _make_cert_plugin()

    response = client.post(
        "/v1/admin/kyber/provider-connections/certify",
        json={"identity_key": "shopify.products.read"},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["identity"] == "shopify.products.read"
    assert data["passed"] is True


def test_admin_certify_unknown_provider_404(client, monkeypatch):
    monkeypatch.setattr(
        routes_mod, "_require_operator", lambda request: {"actor": "operator"}
    )

    response = client.post(
        "/v1/admin/kyber/provider-connections/certify",
        json={"identity_key": "nope.products.read"},
    )

    assert response.status_code == 404


def test_admin_tenant_view_as_operator(client, orchestrator, monkeypatch):
    await_create_connection(orchestrator)
    monkeypatch.setattr(
        routes_mod, "_require_operator", lambda request: {"actor": "operator"}
    )

    response = client.get("/v1/admin/kyber/provider-connections/tenants/tenant_abc")

    assert response.status_code == 200
    assert response.json()["data"]["items"][0]["health"]["connection_id"] == "conn_test"


# ── Public webhook ──────────────────────────────────────────────────────────


def test_webhook_requires_tenant_header(client, gateway):
    response = client.post("/v1/provider-webhooks/shopify.products.read", content=b"{}")

    assert response.status_code == 400
    assert gateway.calls == []


def test_webhook_ingest_passes_headers(client, gateway):
    response = client.post(
        "/v1/provider-webhooks/shopify.products.read",
        content=b'{"order": 1}',
        headers={
            "X-Aether-Tenant-ID": "tenant_abc",
            "X-Signature": "sig_123",
            "Content-Type": "application/json",
        },
    )

    assert response.status_code == 200
    assert response.json()["data"]["accepted"] is True
    assert len(gateway.calls) == 1
    _, raw_body, headers, signature, tenant_id = gateway.calls[0]
    assert signature == "sig_123"
    assert tenant_id == "tenant_abc"
    assert raw_body == b'{"order": 1}'


def test_webhook_verification_failure_403(client, monkeypatch):
    async def failing_ingest(identity_key, *, raw_body, headers, signature, tenant_id):
        raise WebhookVerificationFailed("signature mismatch")

    monkeypatch.setattr(
        routes_mod, "_GATEWAY", _GatewayWith(failing_ingest)
    )

    response = client.post(
        "/v1/provider-webhooks/shopify.products.read",
        content=b"{}",
        headers={
            "X-Aether-Tenant-ID": "tenant_abc",
            "X-Signature": "bad",
            "X-Aether-Signature": "bad",
        },
    )

    assert response.status_code == 403
    body = response.json()
    assert body["status"] == 403
    assert body["detail"] == "signature mismatch"


def test_webhook_rate_limited_429(client, monkeypatch):
    async def rate_limited(identity_key, *, raw_body, headers, signature, tenant_id):
        raise ProviderRateLimited("rate limited")

    monkeypatch.setattr(routes_mod, "_GATEWAY", _GatewayWith(rate_limited))

    response = client.post(
        "/v1/provider-webhooks/shopify.products.read",
        content=b"{}",
        headers={
            "X-Aether-Tenant-ID": "tenant_abc",
            "X-Signature": "sig",
        },
    )

    assert response.status_code == 429


def test_webhook_denial_acknowledgement_is_403(client, monkeypatch):
    """A gateway that returns ``accepted: False`` (verification/payload denial)
    must surface as a closed 4xx, never a 200."""

    async def denying_ingest(identity_key, *, raw_body, headers, signature, tenant_id):
        return {"accepted": False, "reason": "verification_failed",
                "record_count": 0, "event_count": 0}

    monkeypatch.setattr(routes_mod, "_GATEWAY", _GatewayWith(denying_ingest))

    response = client.post(
        "/v1/provider-webhooks/shopify.products.read",
        content=b"{}",
        headers={
            "X-Aether-Tenant-ID": "tenant_abc",
            "X-Signature": "bad",
            "X-Aether-Signature": "bad",
        },
    )

    assert response.status_code == 403
    body = response.json()
    assert body["status"] == 403
    assert "verification_failed" in body["detail"]


@pytest.mark.parametrize(
    "reason",
    ["webhook_mode_disabled", "graphql_webhook_requires_hydration"],
)
def test_shopify_poll_only_mode_denial_is_permanent_403(client, monkeypatch, reason):
    async def denying_ingest(identity_key, *, raw_body, headers, signature, tenant_id):
        return {
            "accepted": False,
            "reason": reason,
            "error_code": reason,
            "record_count": 0,
            "event_count": 0,
        }

    monkeypatch.setattr(routes_mod, "_GATEWAY", _GatewayWith(denying_ingest))
    response = client.post(
        "/v1/provider-webhooks/shopify.admin.orders_read",
        content=b'{"id":"o1"}',
        headers={"X-Aether-Tenant-ID": "tenant_abc"},
    )

    assert response.status_code == 403
    assert reason in response.json()["detail"]


def test_webhook_processing_failure_is_retryable_server_error(client, monkeypatch):
    async def failing_ingest(identity_key, *, raw_body, headers, signature, tenant_id):
        return {"accepted": False, "reason": "raw_persist_failed",
                "record_count": 0, "event_count": 0}

    monkeypatch.setattr(routes_mod, "_GATEWAY", _GatewayWith(failing_ingest))
    response = client.post(
        "/v1/provider-webhooks/shopify.products.read",
        content=b"{}",
        headers={"X-Aether-Tenant-ID": "tenant_abc"},
    )

    assert response.status_code == 500
    assert "raw_persist_failed" in response.json()["detail"]


def test_create_connection_unknown_provider_404(client):
    """Creating a connection for a provider that is not installed fails fast."""
    response = client.post(
        "/v1/provider-connections",
        json={"provider_identity": "nope.products.read", "display_name": "Ghost"},
    )

    assert response.status_code == 404


def test_test_connection_unregistered_provider_404(client, orchestrator, registry):
    """A connection whose provider is not installed must surface a 404 on test,
    not an unhandled 500 (the seam error is translated to HTTP)."""
    import asyncio

    asyncio.run(
        orchestrator.create_connection(
            tenant_id="tenant_abc",
            provider_identity="ghost.products.read",
            display_name="Ghost",
        )
    )

    response = client.post("/v1/provider-connections/conn_test/test")

    assert response.status_code == 404
    assert response.json()["status"] == 404


# ── Helpers ─────────────────────────────────────────────────────────────────


def await_create_connection(orchestrator: FakeOrchestrator) -> None:
    import asyncio

    asyncio.run(
        orchestrator.create_connection(
            tenant_id="tenant_abc",
            provider_identity="shopify.products.read",
            display_name="Shopify",
        )
    )


class _ManifestPlugin:
    """Minimal plugin whose manifest() returns a plain dict (route shape)."""

    def __init__(self, manifest: dict) -> None:
        self._manifest = manifest

    def manifest(self):
        return self._manifest


class _GatewayWith:
    def __init__(self, ingest) -> None:
        self.ingest = ingest


class _FakeNormalizer:
    def normalize(self, raw):
        return NormalizationResult(events=[], dropped=[])


def _make_cert_plugin():
    """A plugin that satisfies the full certification harness."""
    from shared.integration_contracts.identity import ProviderIdentity

    manifest = ProviderManifest(
        provider_family="shopify",
        product_id="products",
        capability_id="read",
        display_name="Shop",
        category="ecommerce",
        readiness=ManifestReadiness(state=CredentialReadiness.SCAFFOLDED, level=1),
        availability=Availability(),
        authentication=Authentication(
            type="api_key",
            credential_schema=[
                CredentialFieldSpec(name="api_key", type="secret", required=True, secret=True)
            ],
        ),
        configuration=Configuration(),
        accounts=Accounts(),
        webhooks=Webhooks(),
        sync=Sync(),
        data_outputs=["shopify.orders"],
        product_destinations=["olympus_lake"],
        deployment=Deployment(),
    )

    class _CertPlugin:
        def identity(self):
            return ProviderIdentity.parse("shopify.products.read")

        def manifest(self):
            return manifest

        def auth(self):
            return None

        def account(self):
            return None

        def pull(self):
            return None

        def webhook(self):
            return None

        def report(self):
            return None

        def stream(self):
            return None

        def reconciliation(self):
            return None

        def normalizer(self):
            return _FakeNormalizer()

    return _CertPlugin()


def test_selecting_an_account_provisions_its_organization_system_grant(client, orchestrator, monkeypatch):
    import asyncio
    from connectors.integrations.data_rights import service as dr_service_mod
    from connectors.integrations.data_rights.models import GrantStatus

    service = dr_service_mod.DataRightsService()
    monkeypatch.setattr(dr_service_mod, "data_rights_service", service)
    await_create_connection(orchestrator)

    first = client.post("/v1/provider-connections/conn_test/accounts/select", json={"account_id": "acct_1"})
    again = client.post("/v1/provider-connections/conn_test/accounts/select", json={"account_id": "acct_1"})

    assert first.status_code == again.status_code == 200
    grant_id = first.json()["data"]["source_grant_id"]
    assert grant_id and again.json()["data"]["source_grant_id"] == grant_id
    grants = asyncio.run(service._repository.list(
        tenant_id="tenant_abc", source_id="provider-account:conn_test:acct_1", status=GrantStatus.ACTIVE,
    ))
    assert len(grants) == 1
    grant = grants[0]
    assert grant.source_relationship == "organization_system"
    assert grant.raw_data_owner == "tenant"
    assert grant.tenant_lake_allowed and grant.tenant_graph_allowed
    assert not grant.olympus_baseline_allowed and not grant.cross_tenant_aggregate_allowed


def test_olympus_scope_connections_get_no_tenant_grant():
    import asyncio
    from connectors.provider_runtime.organization_grants import ensure_organization_system_grant
    from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

    connection = ProviderConnection(
        connection_id="conn_o", tenant_id=OLYMPUS_SOURCE_TENANT_ID, provider_identity="shopify.admin.orders_read",
    )
    assert asyncio.run(ensure_organization_system_grant(connection, "acct", actor="op")) is None


def test_overlapping_account_selections_create_one_grant():
    """Two concurrent selections must not create two grants (Codex P2 on #899)."""
    import asyncio
    from connectors.integrations.data_rights.service import DataRightsService
    from connectors.provider_runtime.organization_grants import ensure_organization_system_grant

    class SharedCache:
        def __init__(self):
            self.store = {}

        async def set_nx(self, key, value, ttl=0):
            if key in self.store:
                return False
            self.store[key] = value
            return True

        async def delete(self, key):
            self.store.pop(key, None)

    service = DataRightsService()
    original_list = service._repository.list

    async def slow_list(**kwargs):
        rows = await original_list(**kwargs)
        await asyncio.sleep(0.01)  # both requests read before either creates
        return rows

    service._repository.list = slow_list
    connection = ProviderConnection(
        connection_id="conn_race", tenant_id="t_race", provider_identity="shopify.admin.orders_read",
    )
    cache = SharedCache()

    async def race():
        return await asyncio.gather(*[
            ensure_organization_system_grant(connection, "acct", actor="op", grant_service=service, cache=cache)
            for _ in range(2)
        ])

    first, second = asyncio.run(race())
    assert first and first == second
    grants = asyncio.run(original_list(tenant_id="t_race"))
    assert len(grants) == 1
    assert not cache.store


def test_system_sources_fail_closed_without_operator():
    client = TestClient(_make_app())
    response = client.get("/v1/admin/kyber/provider-connections/system-sources")
    assert response.status_code in (401, 403)


def test_system_sources_show_olympus_in_full_and_tenants_in_aggregate(client, orchestrator, monkeypatch):
    import asyncio
    from connectors.integrations.data_rights import service as dr_service_mod
    from connectors.integrations.data_rights.models import DataRightsGrantCreate
    from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

    monkeypatch.setattr(routes_mod, "_require_operator", lambda request: {"actor": "operator"})
    service = dr_service_mod.DataRightsService()
    monkeypatch.setattr(dr_service_mod, "data_rights_service", service)
    for cid, tenant, ref in (("c_oly", OLYMPUS_SOURCE_TENANT_ID, "secret-ref"), ("c_t1", "tenant_abc", "t-ref")):
        asyncio.run(orchestrator.connections.upsert(ProviderConnection(
            connection_id=cid, tenant_id=tenant, provider_identity="dune.analytics.query",
            credential_ref=ref, selected_accounts=["acct"],
        )))
    asyncio.run(service.create_grant(DataRightsGrantCreate(
        tenant_id=OLYMPUS_SOURCE_TENANT_ID, source_id="provider-account:c_oly:acct", connector_id="dune.analytics.query",
        connector_class="olympus_provider", data_category="onchain", raw_data_owner="olympus_labs",
        source_relationship="olympus_source",
    ), granted_by_user_id="op"))
    asyncio.run(service.create_grant(DataRightsGrantCreate(
        tenant_id="tenant_abc", source_id="provider-account:c_t1:acct", connector_id="dune.analytics.query",
        connector_class="tenant_byod_data", data_category="onchain", raw_data_owner="tenant",
        source_relationship="organization_system", tenant_lake_allowed=True,
    ), granted_by_user_id="u"))

    response = client.get("/v1/admin/kyber/provider-connections/system-sources")

    assert response.status_code == 200
    data = response.json()["data"]
    [olympus] = data["olympus"]["connections"]
    assert olympus["connection_id"] == "c_oly" and olympus["credential_stored"] is True
    assert data["olympus"]["grants"][0]["olympus_baseline_allowed"] is True
    tenant_view = data["tenants"]["providers"]["dune.analytics.query"]
    assert tenant_view["grants"] == {"organization_system": 1}
    assert sum(tenant_view["connections"].values()) == 1
    assert data["tenants"]["tenant_count"] == 1
    assert "tenant_abc" not in response.text and "secret-ref" not in response.text and "t-ref" not in response.text


def test_non_shopify_account_routes_use_the_stored_credential(client, orchestrator, registry, monkeypatch):
    """Discovery and selection give every plugin its stored credential.

    TikTok Shop resolves its shop from the credential's shop_id; without the
    credential discovery returned nothing and selection silently failed.
    """
    import asyncio
    from pydantic import SecretStr

    from repositories.repos import reset_in_memory_stores
    from connectors.provider_runtime.acquisition import AcquisitionCoordinator, ProviderAccountRepository
    from connectors.providers.tiktok.plugin import TikTokOrdersPlugin
    from shared.credentials.types import ApiKeyCredential, MultiCredential

    reset_in_memory_stores()
    connection = ProviderConnection(
        connection_id="conn_test", tenant_id="tenant_abc",
        provider_identity="tiktok.shop.orders_read", config={},
        credential_ref="provider:tenant_abc:tiktok.shop.orders_read",
    )
    asyncio.run(orchestrator.connections.upsert(connection))
    credential = MultiCredential(credentials={
        "app_key": ApiKeyCredential(api_key=SecretStr("k")),
        "app_secret": ApiKeyCredential(api_key=SecretStr("tiktok-secret")),
        "shop_id": ApiKeyCredential(api_key=SecretStr("shop-9")),
    })

    class Broker:
        calls = []

        async def reveal(self, tenant_id, ref):
            self.calls.append((tenant_id, ref))
            return credential

    orchestrator.broker = Broker()
    registry._plugins["tiktok.shop.orders_read"] = TikTokOrdersPlugin()
    monkeypatch.setattr(routes_mod, "_COORDINATOR", AcquisitionCoordinator(accounts=ProviderAccountRepository()))

    listed = client.get("/v1/provider-connections/conn_test/accounts")
    assert listed.status_code == 200
    assert [a["account_id"] for a in listed.json()["data"]["items"]] == ["shop:shop-9"]
    selected = client.post(
        "/v1/provider-connections/conn_test/accounts/select", json={"account_id": "shop:shop-9"},
    )
    assert selected.status_code == 200
    assert selected.json()["data"]["selected_accounts"] == ["shop:shop-9"]
    assert "tiktok-secret" not in listed.text + selected.text
    assert len(orchestrator.broker.calls) == 2


def test_create_connection_refuses_provider_unavailable_in_this_environment(
    client, registry, monkeypatch
):
    """Availability per environment is enforced on connect (staging-only and
    unmarked providers are refused locally); the refusal names the reason."""
    registry._plugins["stripe.payments.read"] = _ManifestPlugin(
        {
            "identity_key": "stripe.payments.read",
            "display_name": "Stripe",
            "availability": {"environments": {"staging": True}},
        }
    )
    registry._plugins["unmarked.read"] = _ManifestPlugin(
        {"identity_key": "unmarked.read", "display_name": "Unmarked"}
    )
    for identity in ("stripe.payments.read", "unmarked.read"):
        response = client.post(
            "/v1/provider-connections",
            json={"provider_identity": identity, "display_name": "x", "config": {}},
        )
        assert response.status_code == 403, identity
        assert "provider_not_available_in_environment" in response.text

    monkeypatch.setattr(routes_mod, "_current_environment", lambda: "staging")
    response = client.post(
        "/v1/provider-connections",
        json={"provider_identity": "stripe.payments.read", "display_name": "x", "config": {}},
    )
    assert response.status_code == 200
