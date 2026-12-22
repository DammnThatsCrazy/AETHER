"""WO-15 step 2g: tenant surface assignment on the provider and correlation intake paths."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest import mock

import pytest

from actions.agent_correlation.mappers import AccountBinding
from actions.agent_correlation.service import observation_tenant_surface
from connectors.provider_runtime.acquisition import ProviderAccountRecord, ProviderAccountRepository
from connectors.provider_runtime.bridge import EventBridge
from repositories import repos
from shared.integration_contracts.correlation import CorrelationObservation
from shared.integration_contracts.events import make_aether_event
from tenancy.surfaces import assignment
from tenancy.surfaces.assignment import assign_observed
from tenancy.surfaces.registry import SurfaceRegistry

TENANT = "tenant-1"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
US_SHOP = "northstar-us.myshopify.com"


def _registry(*, confirm: bool = True) -> SurfaceRegistry:
    registry = SurfaceRegistry(TENANT)
    registry, sid = registry.propose("provider_source_account", US_SHOP, kind="web_storefront",
                                     environment="live", observed_at=T0)
    return registry.confirm(sid) if confirm else registry


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


def _registry_for(monkeypatch: pytest.MonkeyPatch, registry):
    async def loader(_tenant):
        return registry

    monkeypatch.setattr(assignment, "registry_for_ingestion", loader)


def _event(event_id: str, *, account_id: str, connection_id: str = "conn_1", realm: str | None = None):
    event = make_aether_event(
        provider_identity="shopify.orders.catalog",
        event_type="commerce.order.created",
        event_family="commerce",
        tenant_id=TENANT,
        source_record_id=f"raw_{event_id}",
        data={"order_id": event_id},
        observed_at="2026-12-02T00:00:00+00:00",
        account_id=account_id,
        context={"acquisition_mode": "webhook", "connection_id": connection_id,
                 **({"source_account_realm": realm} if realm else {})},
    )
    return event.model_copy(update={"event_id": event_id})


async def _ingest(events) -> list[dict]:
    with mock.patch(
        "ingestion.ingestion.validation.evaluate_ingress_decision", return_value=(True, None, [])
    ):
        await EventBridge().ingest_events(TENANT, events)
    return [row["payload"] for row in repos._IN_MEMORY_STORES.get("event_outbox", {}).values()]


def test_assign_observed_is_none_without_a_registry_and_names_the_rule():
    assert assign_observed(None, {"provider_source_account": US_SHOP}, at=T0) is None
    stamp = assign_observed(_registry(), {"provider_source_account": "NorthStar-US.myshopify.com"}, at=T0)
    assert stamp["id"] == "ts_northstar_us_myshopify_com"
    assert stamp["status"] == "resolved"
    assert stamp["rule"] == "provider_source_account"
    assert assign_observed(_registry(), {}, at=T0)["status"] == "unknown"


@pytest.mark.asyncio
async def test_provider_events_are_assigned_by_the_account_shop_domain(monkeypatch):
    _registry_for(monkeypatch, _registry())
    await ProviderAccountRepository().upsert(ProviderAccountRecord(
        account_id="conn_1:123", tenant_id=TENANT, connection_id="conn_1",
        provider_identity="shopify.orders.catalog", external_id="123", metadata={"shop_domain": US_SHOP},
    ))
    payloads = await _ingest([_event("evt_1", account_id="123"), _event("evt_2", account_id="999")])
    by_id = {p["event_id"]: p["context"]["tenant_surface"] for p in payloads}
    assert by_id["evt_1"]["id"] == "ts_northstar_us_myshopify_com"
    assert by_id["evt_1"]["rule"] == "provider_source_account"
    # An account with no record falls back to its provider id, which no surface holds.
    assert by_id["evt_2"]["status"] == "unresolved"
    assert by_id["evt_2"]["id"] is None


@pytest.mark.asyncio
async def test_a_test_realm_event_never_lands_on_the_live_surface(monkeypatch):
    _registry_for(monkeypatch, _registry())
    await ProviderAccountRepository().upsert(ProviderAccountRecord(
        account_id="conn_1:123", tenant_id=TENANT, connection_id="conn_1",
        provider_identity="shopify.orders.catalog", external_id="123", metadata={"shop_domain": US_SHOP},
    ))
    payloads = await _ingest([_event("evt_t", account_id="123", realm="test"),
                              _event("evt_l", account_id="123", realm="live")])
    by_id = {p["event_id"]: p["context"]["tenant_surface"] for p in payloads}
    assert by_id["evt_l"]["id"] == "ts_northstar_us_myshopify_com"
    assert by_id["evt_t"]["id"] != "ts_northstar_us_myshopify_com"


@pytest.mark.asyncio
async def test_provider_events_from_another_tenants_account_record_use_the_raw_id(monkeypatch):
    _registry_for(monkeypatch, _registry())
    await ProviderAccountRepository().upsert(ProviderAccountRecord(
        account_id="conn_1:123", tenant_id="someone-else", connection_id="conn_1",
        provider_identity="shopify.orders.catalog", external_id="123", metadata={"shop_domain": US_SHOP},
    ))
    payloads = await _ingest([_event("evt_1", account_id="123")])
    assert payloads[0]["context"]["tenant_surface"]["status"] == "unresolved"


@pytest.mark.asyncio
async def test_provider_events_are_not_stamped_while_the_feature_is_off(monkeypatch):
    _registry_for(monkeypatch, None)
    payloads = await _ingest([_event("evt_1", account_id="123")])
    assert "tenant_surface" not in payloads[0]["context"]


def _observation(family: str = "shopify") -> CorrelationObservation:
    return CorrelationObservation(
        tenant_id=TENANT, observation_id=f"{family}:order:1", source_role="system_of_record",
        provider_family=family, occurred_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )


def test_correlation_observations_use_the_bound_account_and_realm():
    defaults = {"shopify": AccountBinding(US_SHOP, "live")}
    stamp = observation_tenant_surface(_observation(), defaults, _registry())
    assert stamp["id"] == "ts_northstar_us_myshopify_com"
    assert stamp["status"] == "resolved"
    # The same account bound in the test realm never matches a live surface.
    test_realm = observation_tenant_surface(_observation(), {"shopify": AccountBinding(US_SHOP, "test")},
                                            _registry())
    assert test_realm["status"] == "unresolved"


def test_correlation_observations_without_a_bound_account_are_unknown():
    assert observation_tenant_surface(_observation("aether_mcp"), {}, _registry())["status"] == "unknown"
    assert observation_tenant_surface(_observation(), {}, None) is None


def test_a_proposed_surface_assigns_as_proposed():
    defaults = {"shopify": AccountBinding(US_SHOP, "live")}
    assert observation_tenant_surface(_observation(), defaults, _registry(confirm=False))["status"] == "proposed"


def test_a_correlation_observation_is_assigned_from_the_account_it_names():
    # A Stripe Connect event naming account B is B's surface, not the family default A.
    from shared.integration_contracts.correlation import ObservedObjectRef

    registry = SurfaceRegistry(TENANT)
    surfaces = {}
    for account in ("acct_a", "acct_b"):
        registry, sid = registry.propose("provider_source_account", account, kind="web_storefront",
                                         environment="live", observed_at=T0)
        registry = registry.confirm(sid)
        surfaces[account] = sid
    obs = CorrelationObservation(
        tenant_id=TENANT, observation_id="stripe:evt_1", source_role="system_of_record",
        provider_family="stripe", occurred_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        object_refs=(ObservedObjectRef(provider_family="stripe", source_account_realm="live",
                                       source_account_key="acct_b", object_type="charge", object_id="ch_1"),),
    )
    defaults = {"stripe": AccountBinding("acct_a", "live")}
    assert observation_tenant_surface(obs, defaults, registry)["id"] == surfaces["acct_b"]
    # With several verified accounts and no default, the named account still decides.
    assert observation_tenant_surface(obs, {}, registry)["id"] == surfaces["acct_b"]
