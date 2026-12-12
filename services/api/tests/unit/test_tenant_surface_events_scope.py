"""WO-15: Population scope "events on S" over effective assignments."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from repositories.repos import AnalyticsRepository, analytics_event_record_id, reset_in_memory_stores
from shared.common.common import NotFoundError
from tenancy.surfaces import routes
from tenancy.surfaces.backfill import sync_analytics_row
from tenancy.surfaces.registry import SurfaceRegistry

TENANT = "tenant_surface_events"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
US, EU = "ts_us_example_com", "ts_eu_example_com"


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


def _registry() -> SurfaceRegistry:
    registry = SurfaceRegistry(TENANT)
    for site in ("us.example.com", "eu.example.com"):
        registry, sid = registry.propose("sdk_key", site, kind="web_storefront", environment="live",
                                         observed_at=T0)
        registry = registry.confirm(sid)
    return registry


class _Store:
    def __init__(self, registry):
        self.registry = registry

    async def load(self, _tenant):
        return self.registry


def _request():
    tenant = SimpleNamespace(tenant_id=TENANT, require_permission=lambda _p: None)
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant))


async def _seed(event_id, surface, status="resolved", occurred="2026-12-02T00:00:00.000000Z"):
    row = {"tenant_id": TENANT, "event_id": event_id, "occurred_at": occurred,
           "tenant_surface_id": surface, "tenant_surface_status": status}
    await AnalyticsRepository(None)._events.insert(analytics_event_record_id(TENANT, event_id), row)


@pytest.mark.asyncio
async def test_a_correction_moves_the_event_between_scopes(monkeypatch):
    monkeypatch.setattr(routes, "_store", lambda: _Store(_registry()))
    await _seed("e1", US)
    await _seed("e2", US)
    await _seed("e3", US, status="conflicting")
    assert await sync_analytics_row(TENANT, "e2", {"id": EU, "status": "resolved"}) is True
    assert await sync_analytics_row(TENANT, "missing", {"id": EU, "status": "resolved"}) is False

    us = (await routes.surface_events(_request(), US)).data
    eu = (await routes.surface_events(_request(), EU)).data
    assert us["count"] == 1 and eu["count"] == 1 and not us["truncated"]


@pytest.mark.asyncio
async def test_a_merged_surface_counts_with_its_target_and_unknown_is_404(monkeypatch):
    monkeypatch.setattr(routes, "_store", lambda: _Store(_registry().merge(EU, US)))
    await _seed("e1", US)
    await _seed("e2", EU)
    data = (await routes.surface_events(_request(), US)).data
    assert data["count"] == 2 and data["includes_merged"] == [EU]
    with pytest.raises(NotFoundError):
        await routes.surface_events(_request(), "ts_missing")


@pytest.mark.asyncio
async def test_the_limit_reports_truncation(monkeypatch):
    monkeypatch.setattr(routes, "_store", lambda: _Store(_registry()))
    for n in range(3):
        await _seed(f"e{n}", US)
    data = (await routes.surface_events(_request(), US, limit=2)).data
    assert data["count"] == 2 and data["truncated"] is True


@pytest.mark.asyncio
async def test_a_chain_of_merges_counts_every_surface_under_the_last_target(monkeypatch):
    registry = _registry()
    registry, app = registry.propose("sdk_key", "app.example.com", kind="web_storefront", environment="live",
                                     observed_at=T0)
    registry = registry.confirm(app)
    # EU -> US, then US -> APP: EU still says merged_into=US, but it counts under APP.
    monkeypatch.setattr(routes, "_store", lambda: _Store(registry.merge(EU, US).merge(US, app)))
    await _seed("e1", US)
    await _seed("e2", EU)
    await _seed("e3", app)
    data = (await routes.surface_events(_request(), app)).data
    assert data["count"] == 3 and sorted(data["includes_merged"]) == sorted([US, EU])
