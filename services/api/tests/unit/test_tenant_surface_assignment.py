"""WO-15 tenant surface assignment at ingestion: identifiers, stamping, the registry cache, and the V1 batch wiring."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from ingestion.ingestion import batch
from ingestion.ingestion.validation import EventValidationResult
from tenancy.surfaces import assignment
from tenancy.surfaces.assignment import RegistryCache, observed_identifiers, stamp_tenant_surface
from tenancy.surfaces.registry import SurfaceRegistry

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _registry() -> SurfaceRegistry:
    registry = SurfaceRegistry("t1")
    registry, shop = registry.propose("sdk_key", "shop.example.com", kind="web_storefront",
                                      environment="live", observed_at=T0, display_name="Shop")
    registry = registry.confirm(shop)
    registry, _ = registry.propose("page_host", "docs.example.com", kind="web_storefront",
                                   environment="live", observed_at=T0, display_name="Docs")
    return registry


def test_identifiers_come_from_the_declared_site_and_the_page_host_only():
    event = {"context": {"page": {"url": "https://Docs.Example.com/a?b=1"}, "origin": "https://evil.test"}}
    assert observed_identifiers(event, declared_site=" shop.example.com ") == {
        "sdk_key": "shop.example.com", "page_host": "docs.example.com"}
    assert observed_identifiers({"context": {"page": {"url": "not a url"}}}, declared_site=None) == {}
    assert observed_identifiers({"context": "bad"}, declared_site="") == {}


def test_stamp_prefers_the_sdk_key_and_cites_the_mapping_version():
    registry = _registry()
    event = {"context": {"page": {"url": "https://docs.example.com/"}}}
    stamped = stamp_tenant_surface(event, registry, at=T0, declared_site="shop.example.com")
    assert stamped == {"id": "ts_shop_example_com", "status": "resolved", "rule": "sdk_key",
                       "mapping_version": registry.mapping_version}
    assert event["context"]["tenant_surface"] == stamped
    assert event["context"]["page"] == {"url": "https://docs.example.com/"}


def test_stamp_reports_proposed_and_unresolved_and_skips_without_a_registry():
    registry = _registry()
    proposed = stamp_tenant_surface({"context": {"page": {"url": "https://docs.example.com/x"}}},
                                    registry, at=T0, declared_site=None)
    assert proposed["status"] == "proposed" and proposed["rule"] == "page_host"
    unknown = {"context": {}}
    unresolved = stamp_tenant_surface(unknown, registry, at=T0, declared_site="other.example.com")
    assert unresolved["status"] == "unresolved" and unresolved["id"] is None
    untouched = {"context": {}}
    assert stamp_tenant_surface(untouched, None, at=T0, declared_site="shop.example.com") is None
    assert "tenant_surface" not in untouched["context"]


class _Store:
    def __init__(self, registry, fail=False):
        self.registry, self.fail, self.loads = registry, fail, 0

    async def load(self, tenant_id):
        self.loads += 1
        if self.fail:
            raise RuntimeError("db down")
        return self.registry


def test_cache_reuses_within_ttl_reloads_after_expiry_or_invalidation():
    store = _Store(_registry())
    now = [100.0]
    cache = RegistryCache(store_factory=lambda: store, ttl_seconds=60, clock=lambda: now[0])
    first = asyncio.run(cache.get("t1"))
    asyncio.run(cache.get("t1"))
    assert store.loads == 1 and first is store.registry
    now[0] += 61
    asyncio.run(cache.get("t1"))
    assert store.loads == 2
    cache.invalidate("t1")
    asyncio.run(cache.get("t1"))
    assert store.loads == 3


def test_unreadable_registry_leaves_events_unassigned_and_is_not_cached():
    store = _Store(None, fail=True)
    cache = RegistryCache(store_factory=lambda: store, clock=lambda: 0.0)
    assert asyncio.run(cache.get("t1")) is None
    assert asyncio.run(cache.get("t1")) is None
    assert store.loads == 2


def test_flag_off_never_loads_a_registry(monkeypatch):
    store = _Store(_registry())
    monkeypatch.setattr(assignment, "_CACHE", RegistryCache(store_factory=lambda: store))
    monkeypatch.setattr(assignment, "surfaces_enabled", lambda: False)
    assert asyncio.run(assignment.registry_for_ingestion("t1")) is None
    assert store.loads == 0
    monkeypatch.setattr(assignment, "surfaces_enabled", lambda: True)
    assert asyncio.run(assignment.registry_for_ingestion("t1")) is store.registry


class _Cache:
    async def set_nx(self, key, value, ttl):
        return True

    async def delete(self, key):
        return None


class _Producer:
    def __init__(self):
        self.batches = []

    async def publish_batch(self, events):
        self.batches.append(list(events))


class _Bronze:
    def __init__(self, sink):
        self.sink = sink

    async def ingest(self, **kwargs):
        self.sink.append(kwargs["payload"])


async def _ingest_one(monkeypatch, surface_registry):
    producer, bronze_rows = _Producer(), []

    async def validate(**kwargs):
        payload = {"event_id": kwargs["sdk_event"].id, "event_type": "track", "anonymous_id": "anon-1",
                   "properties": {}, "context": {"page": {"url": "https://docs.example.com/p"}}}
        return EventValidationResult(allowed=True, reason_code=None, required_purpose=None,
                                     normalized_event=payload, deployment_id=None)

    async def process(**kwargs):
        return batch.EventResult(id=kwargs["sdk_event"].id, status="accepted")

    async def meter(*args, **kwargs):
        return SimpleNamespace(metered_event_id=None, evidence_id=None)

    async def registry_for(tenant_id):
        assert tenant_id == "t1"
        return surface_registry

    monkeypatch.setattr(batch, "get_registry", lambda: SimpleNamespace(cache=_Cache()))
    monkeypatch.setattr(batch, "validate_event", validate)
    monkeypatch.setattr(batch, "_process_single_event", process)
    monkeypatch.setattr(batch, "_apply_temporal_enforcement", lambda **kwargs: kwargs["result"])
    monkeypatch.setattr(batch, "BronzeRepository", lambda _name: _Bronze(bronze_rows))
    monkeypatch.setattr(batch, "_emit_sequence_integrity_meters", lambda *args: None)
    monkeypatch.setattr(batch, "meter_family_usage", meter)
    monkeypatch.setattr(batch, "registry_for_ingestion", registry_for)
    proposals = []

    async def propose(tenant_id, registry, **kwargs):
        proposals.append((tenant_id, registry, kwargs["declared_site"]))

    monkeypatch.setattr(batch, "propose_from_ingestion", propose)
    monkeypatch.setattr("ingestion.sdk_distribution.install_verifier.schedule_install_projection",
                        lambda *args, **kwargs: None)
    event = batch.BaseEvent(id="evt-surface-1", type="track", timestamp="2026-12-01T10:00:00+00:00",
                            sessionId="s1", anonymousId="anon-1", properties={"event": "viewed"})
    response = await batch.ingest_events(
        [event], tenant_id="t1", request_privacy=batch.RequestPrivacySignals(), server_context=None,
        granted_consents=frozenset(), sent_at=None, producer=producer, declared_site="shop.example.com")
    await asyncio.sleep(0)
    assert response.accepted == 1
    published = producer.batches[0][0].payload
    assert bronze_rows[0] is published
    assert proposals == [("t1", surface_registry, "shop.example.com")]
    return published


@pytest.mark.asyncio
async def test_v1_batch_stamps_the_published_and_bronze_payload(monkeypatch):
    registry = _registry()
    published = await _ingest_one(monkeypatch, registry)
    assert published["context"]["tenant_surface"] == {
        "id": "ts_shop_example_com", "status": "resolved", "rule": "sdk_key",
        "mapping_version": registry.mapping_version}


@pytest.mark.asyncio
async def test_v1_batch_without_a_registry_adds_nothing(monkeypatch):
    published = await _ingest_one(monkeypatch, None)
    assert "tenant_surface" not in published["context"]


class _SavingStore:
    def __init__(self, registry, fail=False):
        self.registry, self.fail, self.saves = registry, fail, []

    async def load(self, tenant_id):
        return self.registry

    async def save(self, before, after):
        if self.fail:
            raise assignment.TenantSurfaceError("claimed by another tenant")
        self.saves.append(after)
        self.registry = after
        return after


@pytest.fixture(autouse=False)
def fresh_proposals(monkeypatch):
    monkeypatch.setattr(assignment, "_PROPOSED", set())


def test_an_unheld_site_key_is_proposed_once_with_a_kind_from_the_platform(fresh_proposals):
    registry = _registry()
    store = _SavingStore(registry)
    sid = asyncio.run(assignment.propose_from_ingestion(
        "t1", registry, declared_site="app.example.com", credential_platform="ios", at=T0,
        store_factory=lambda: store))
    assert sid == "ts_app_example_com"
    proposed = store.registry.require(sid)
    assert (proposed.state, proposed.kind, proposed.environment) == ("proposed", "mobile_app", "live")
    again = asyncio.run(assignment.propose_from_ingestion(
        "t1", registry, declared_site=" app.example.com ", credential_platform="ios", at=T0,
        store_factory=lambda: store))
    assert again is None and len(store.saves) == 1
    assert assignment.proposal_kind("web") == "web_storefront"


def test_held_retired_or_missing_keys_are_never_proposed(fresh_proposals):
    registry = _registry()
    retired = registry.retire("ts_shop_example_com")
    store = _SavingStore(retired)
    for site in ("shop.example.com", None, "  "):
        assert asyncio.run(assignment.propose_from_ingestion(
            "t1", retired, declared_site=site, credential_platform=None, at=T0,
            store_factory=lambda: store)) is None
    assert asyncio.run(assignment.propose_from_ingestion(
        "t1", None, declared_site="new.example.com", credential_platform=None, at=T0,
        store_factory=lambda: store)) is None
    assert store.saves == []


def test_a_failed_proposal_never_raises_and_a_later_batch_retries(fresh_proposals):
    registry = _registry()
    store = _SavingStore(registry, fail=True)
    assert asyncio.run(assignment.propose_from_ingestion(
        "t1", registry, declared_site="new.example.com", credential_platform=None, at=T0,
        store_factory=lambda: store)) is None
    store.fail = False
    assert asyncio.run(assignment.propose_from_ingestion(
        "t1", registry, declared_site="new.example.com", credential_platform=None, at=T0,
        store_factory=lambda: store)) == "ts_new_example_com"
