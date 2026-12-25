"""C3: producers write coarse, consented location facts; summaries suppress small places."""

from __future__ import annotations

import pytest

from repositories.graph_mutation_ledger import reset_graph_ledger_memory
from repositories.repos import reset_in_memory_stores

from test_location_authority import TENANT, _consent, _policy  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    import config.settings as settings_module
    import shared.graph.graph as graph_module
    from graph.geo import location_producers
    from shared.graph.graph import GraphClient

    monkeypatch.setattr(
        settings_module.settings, "temporal_observatory",
        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="shadow"),
    )
    client = GraphClient()
    monkeypatch.setattr(graph_module, "get_graph_client", lambda: client)
    monkeypatch.setattr(location_producers, "_recent", location_producers._RecentSeen())
    reset_in_memory_stores()
    reset_graph_ledger_memory()
    yield client
    reset_in_memory_stores()
    reset_graph_ledger_memory()


def test_coarse_address_never_reads_street_or_postcode():
    from shared.geo.coarse_address import coarse_address

    out = coarse_address({"line1": "1 Main St", "postal_code": "94105", "city": "San Francisco",
                          "state": "CA", "country": "us"})
    assert out == {"country": "US", "region": "CA", "city": "San Francisco"}
    assert coarse_address({"country": "United States"}) is None


@pytest.mark.asyncio
async def test_network_egress_is_keyed_to_the_canonical_entity(monkeypatch):
    from graph.geo import location_producers
    from graph.geo.location_facts import location_fact_repo
    from identity.identity import profile_identity

    async def entity_for(tenant_id, user_id, **_):
        return "entity-7" if user_id == "u-7" else None

    monkeypatch.setattr(profile_identity, "canonical_entity_for_sdk_user", entity_for)
    await _policy(["network_egress"])
    await _consent("u-7")  # consent is recorded under the SDK user id
    payload = {"user_id": "u-7", "event_id": "e-1", "timestamp": "2026-11-23T10:00:00Z",
               "server_context": {"country_code": "DE", "region_code": "BE", "city": "Berlin",
                                  "provider": "maxmind"}}
    out = await location_producers.record_network_egress(payload, TENANT)
    assert out.recorded and out.graph_precision == "city"
    rows = await location_fact_repo.active_facts_for_subject(TENANT, "entity", "entity-7")
    assert [r["role"] for r in rows] == ["network_egress"]
    # The same place again inside the window does no work at all.
    assert await location_producers.record_network_egress(payload, TENANT) is None


@pytest.mark.asyncio
async def test_network_egress_is_skipped_when_the_tenant_did_not_enable_it():
    from graph.geo import location_producers

    payload = {"user_id": "u-7", "server_context": {"country_code": "DE"}}
    assert await location_producers.record_network_egress(payload, TENANT) is None


@pytest.mark.asyncio
async def test_commerce_billing_location_uses_the_resolved_customer(monkeypatch):
    from graph.geo import location_producers

    async def resolve(tenant_id, customer_id):
        return "entity-9" if customer_id == "cus_123" else None

    monkeypatch.setattr(location_producers, "_entity_for_provider_customer", resolve)
    await _policy(["commerce_address"])
    await _consent("entity-9")
    payload = {"source": "stripe", "event_id": "ch_1:paid", "observed_at": "2026-11-23T10:00:00Z",
               "data": {"customer_ref": "cus_123", "customer_locations": {
                   "billing_address": {"country": "GB", "region": "ENG", "city": "London"}}}}
    (out,) = await location_producers.record_commerce_order_addresses(payload, TENANT)
    assert out.recorded and out.graph_precision == "city"


def test_stripe_normalizer_carries_customer_ref_and_coarse_billing_only():
    from connectors.providers.stripe_payments.normalizer import StripeChargeNormalizer
    from shared.integration_contracts.events import make_raw_record

    raw = make_raw_record(
        provider_identity="stripe.api.payments_read", provider_record_id="ch_1",
        provider_record_type="charge", tenant_id=TENANT, account_id="stripe:acct_1",
        provider_occurred_at="2026-11-23T10:00:00+00:00",
        payload={"id": "ch_1", "status": "succeeded", "currency": "usd", "amount": 1200,
                 "customer": "cus_123", "billing_details": {"email": "a@example.test", "address": {
                     "line1": "1 Main St", "postal_code": "94105", "city": "San Francisco",
                     "state": "CA", "country": "US"}}},
    )
    (event,) = StripeChargeNormalizer().normalize(raw).events
    assert event.data["customer_ref"] == "cus_123"
    assert event.data["customer_locations"] == {"billing_address": {
        "country": "US", "region": "CA", "city": "San Francisco"}}
    assert "94105" not in str(event.data) and "Main St" not in str(event.data)


@pytest.mark.asyncio
async def test_place_summary_suppresses_buckets_below_the_role_floor():
    from graph.geo.location_authority import city_region
    from graph.geo.location_producers import record_address
    from graph.geo.location_summary import place_entities, place_summary

    await _policy(["declared_address", "commerce_address"])
    for i in range(22):
        await _consent(f"e{i}")
        await record_address(TENANT, entity_id=f"e{i}", role="shipping_address",
                             address={"country": "US", "region": "CA", "city": "San Francisco"},
                             source="commerce_address", provider="test")
    for i in range(3):
        await _consent(f"f{i}")
        await record_address(TENANT, entity_id=f"f{i}", role="shipping_address",
                             address={"country": "FR"}, source="commerce_address", provider="test")

    world = await place_summary(TENANT)
    assert world["suppression"]["k"] == 10  # shipping floor, small tenant
    assert [c["geo_id"] for c in world["children"]] == ["geo:country:US"]
    assert world["suppression"]["suppressed_buckets"] == 1  # FR has 3 < 10

    state = await place_summary(TENANT, level="state", geo_id="geo:admin_region:US-CA")
    assert state["children"][0]["geo_id"] == city_region("US", "San Francisco", "CA").region_id
    people = await place_entities(TENANT, level="country", geo_id="geo:country:FR")
    assert people == {"entities": [], "total": "suppressed", "suppression": {"k": 10},
                      "truncated": False, "basis": "current", "roles": [], "current_presence_asserted": False}
    assert (await place_entities(TENANT, level="country", geo_id="geo:country:US"))["total"] == 22


def test_threshold_rises_with_tenant_size_and_honours_tenant_raises_only():
    from graph.geo.location_policy import TenantLocationPolicy, suppression_threshold

    assert suppression_threshold("network_egress", 100) == 5
    assert suppression_threshold("network_egress", 12_000) == 12
    assert suppression_threshold("declared_address", 1_000_000) == 25
    policy = TenantLocationPolicy(tenant_id=TENANT, suppression_k={"network_egress": 2})
    assert suppression_threshold("network_egress", 100, policy) == 5  # cannot go below floor
    policy.suppression_k["network_egress"] = 40
    assert suppression_threshold("network_egress", 100, policy) == 40


@pytest.mark.asyncio
async def test_provider_customer_resolves_through_the_source_identity_registry(monkeypatch):
    """The producer looks the customer up by its external id (not a made-up kwarg)."""
    from types import SimpleNamespace

    from graph.geo import location_producers
    from identity.identity import source_identity_registry, source_subject_scope

    seen = {}

    async def find(self, tenant_id, source_namespace=None, **identifiers):
        seen.update(identifiers)
        return SimpleNamespace(id="src-1") if identifiers.get("external_id") == "6001" else None

    async def resolve(self, tenant_id, source_identity_id):
        return SimpleNamespace(state="available", canonical_entity_id="entity-42")

    monkeypatch.setattr(source_identity_registry.SourceIdentityRegistry,
                        "find_existing_source_identity", find)
    monkeypatch.setattr(source_subject_scope.RepositorySourceSubjectScopeReader, "resolve", resolve)
    assert await location_producers._entity_for_provider_customer(TENANT, "6001") == "entity-42"
    assert seen == {"external_id": "6001"}
    assert await location_producers._entity_for_provider_customer(TENANT, "nope") is None
