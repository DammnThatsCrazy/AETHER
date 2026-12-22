"""Legacy JSONB campaigns move into the canonical registry; routes stop reading them.

``migrate_legacy_campaigns`` copies every legacy ``CampaignRepository`` row into
the registry as a Custom Campaign (origin ``custom``) with its UTM parameters,
keeps a UUID legacy id as the canonical id (so touchpoints keep resolving) and
records any other legacy id as ``legacy_campaign_id``. It is idempotent and
reports counts the caller verifies before the legacy store is retired.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest

from journeys.campaign import legacy_migration
from journeys.campaign import repository as registry_module
from journeys.campaign.repository import CampaignRegistryRepository
from repositories.repos import CampaignRepository

UUID_ID = str(uuid.uuid4())


@pytest.fixture(autouse=True)
def _isolated_stores():
    saved_registry = dict(registry_module._LOCAL_CAMPAIGNS)
    registry_module._LOCAL_CAMPAIGNS.clear()
    legacy = CampaignRepository()
    saved_legacy = dict(legacy._store)
    legacy._store.clear()
    yield legacy
    legacy._store.clear()
    legacy._store.update(saved_legacy)
    registry_module._LOCAL_CAMPAIGNS.clear()
    registry_module._LOCAL_CAMPAIGNS.update(saved_registry)


async def _seed(legacy: CampaignRepository) -> None:
    await legacy.insert(UUID_ID, {
        "campaign_id": UUID_ID, "tenant_id": "t-a", "name": "Spring",
        "channel": "email", "status": "active", "start_date": "2026-03-01",
        "end_date": "2026-04-01", "budget_usd": 1200.0,
        "utm_params": {"utm_source": "newsletter", "utm_campaign": "spring"},
    })
    await legacy.insert("legacy-slug-1", {
        "campaign_id": "legacy-slug-1", "tenant_id": "t-a", "name": "Old slug",
        "channel": "paid_social", "status": "paused", "utm_params": {"utm_source": "fb"},
    })
    await legacy.insert("other-tenant", {
        "campaign_id": "other-tenant", "tenant_id": "t-b", "name": "B campaign",
        "channel": "search", "utm_params": {},
    })


@pytest.mark.asyncio
async def test_migration_copies_every_row_and_verifies_counts(_isolated_stores):
    await _seed(_isolated_stores)
    report = await legacy_migration.migrate_legacy_campaigns()
    assert report["legacy_total"] == 3
    assert report["migrated"] == 3
    assert report["already_present"] == 0
    assert report["failed"] == []
    assert report["verified"] is True

    registry = CampaignRegistryRepository()
    kept = await registry.get_by_id("t-a", uuid.UUID(UUID_ID))
    assert kept["origin"] == "custom"
    assert kept["name"] == "Spring"
    assert kept["properties"]["utm_params"] == {"utm_source": "newsletter", "utm_campaign": "spring"}
    assert str(kept["budget_usd"]) in {"1200", "1200.0", "1200.00"}

    rows = await registry.list_campaigns("t-a", limit=10)
    slug = next(r for r in rows if r["name"] == "Old slug")
    assert slug["properties"]["legacy_campaign_id"] == "legacy-slug-1"
    assert slug["status"] == "paused"
    # Tenant scope is preserved.
    assert [r["name"] for r in await registry.list_campaigns("t-b", limit=10)] == ["B campaign"]


@pytest.mark.asyncio
async def test_migration_is_idempotent(_isolated_stores):
    await _seed(_isolated_stores)
    await legacy_migration.migrate_legacy_campaigns()
    again = await legacy_migration.migrate_legacy_campaigns()
    assert again["migrated"] == 0
    assert again["already_present"] == 3
    assert again["verified"] is True
    assert len(await CampaignRegistryRepository().list_campaigns("t-a", limit=10)) == 2


@pytest.mark.asyncio
async def test_migration_can_be_scoped_to_one_tenant(_isolated_stores):
    await _seed(_isolated_stores)
    report = await legacy_migration.migrate_legacy_campaigns(tenant_id="t-b")
    assert report["legacy_total"] == 1 and report["migrated"] == 1
    assert await CampaignRegistryRepository().list_campaigns("t-a", limit=10) == []


def test_campaign_routes_no_longer_read_the_legacy_store(_isolated_stores):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from dependencies.providers import get_producer
    from journeys.campaign.routes import router

    import asyncio

    asyncio.run(_seed(_isolated_stores))

    class _Tenant:
        tenant_id = "t-a"

        def require_permission(self, _permission):
            return None

    from fastapi.responses import JSONResponse

    from shared.common.common import AetherError

    app = FastAPI()

    @app.exception_handler(AetherError)
    async def _errors(request: Request, exc: AetherError) -> JSONResponse:
        return JSONResponse(status_code=exc.code.value, content=exc.to_dict())

    @app.middleware("http")
    async def _inject(request: Request, call_next):
        request.state.tenant = _Tenant()
        return await call_next(request)

    app.include_router(router)
    app.dependency_overrides[get_producer] = lambda: AsyncMock()
    client = TestClient(app, raise_server_exceptions=False)

    assert client.get(f"/v1/campaigns/{UUID_ID}").status_code == 404
    listed = client.get("/v1/campaigns", params={"limit": 50}).json()["data"]
    assert all(row["campaign_id"] != UUID_ID for row in listed)
    assert client.patch(f"/v1/campaigns/{UUID_ID}", json={"name": "x"}).status_code == 404
    assert client.delete(f"/v1/campaigns/{UUID_ID}").status_code == 404
    # The legacy row itself is untouched (the migration, not a route, moves it).
    assert asyncio.run(_isolated_stores.find_by_id(UUID_ID)) is not None


@pytest.mark.asyncio
async def test_a_database_already_on_the_columnar_registry_has_nothing_to_migrate(monkeypatch):
    # On PostgreSQL provisioned by the migrations, `campaigns` is the registry
    # table with no `data` column. Reading it as the legacy JSONB store would
    # fail and abort the deploy-time migration (RUN_MIGRATIONS=1).
    class _Conn:
        async def fetchval(self, sql):
            assert "information_schema.columns" in sql and "'data'" in sql
            return False

    class _Acquire:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *exc):
            return False

    class _Pool:
        def acquire(self):
            return _Acquire()

    async def _pool():
        return _Pool()

    async def _must_not_read(*_args, **_kwargs):
        raise AssertionError("the columnar registry must not be read as the legacy JSONB store")

    import repositories.repos as repos

    monkeypatch.setattr(repos, "get_pool", _pool)
    monkeypatch.setattr(CampaignRepository, "find_many", _must_not_read)
    report = await legacy_migration.migrate_legacy_campaigns()
    assert report["legacy_total"] == 0 and report["verified"] is True
