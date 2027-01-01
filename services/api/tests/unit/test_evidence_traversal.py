"""One record can be followed from its source to the profile and back, and a second pass restates the same graph."""

from __future__ import annotations

from dataclasses import replace

import pytest

from config.settings import settings
from repositories.graph_mutation_ledger import GraphMutationLedgerRepository, reset_graph_ledger_memory
from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores
from shared.graph.graph import Vertex, VertexType, get_graph_client
from tests.unit.test_agent_access_canonical_spine import (
    _FEED_PATH,
    _bus_payload_to_sdk_envelope,
    _client,
    _feed_item,
)

T = "tenant-a"


@pytest.fixture(autouse=True)
async def _clean(monkeypatch):
    from shared.semantic.store import SemanticFactStore

    def clear():
        reset_in_memory_stores()
        reset_graph_ledger_memory()
        SemanticFactStore._memory.clear()

    clear()
    monkeypatch.setattr(settings, "temporal_observatory", replace(
        settings.temporal_observatory, mutation_gateway_mode="shadow"))
    await get_graph_client().connect()
    yield
    clear()


async def _report(**fields):
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=_client().app), base_url="http://test") as client:
        response = await client.post(_FEED_PATH, json=_feed_item(**fields))
    assert response.status_code == 201, response.text
    return response.json()["observation_id"]


async def _project(event_ids=None):
    """What the relay and the projectors do with the stored events, in the given order."""
    from ingestion.silver.dispatcher import SilverDispatcher
    from ingestion.silver.projectors.silver_graph_projector import SilverGraphProjector

    stored = {row["event_id"]: row["payload"] for row in _IN_MEMORY_STORES["bronze_sdk_events"].values()}
    for key in event_ids or stored:
        event = _bus_payload_to_sdk_envelope(stored[key])
        for result in (await SilverDispatcher().project_with_outcome(event)).results:
            await SilverGraphProjector().maybe_emit(result, event)


async def _store_facts(tenant):
    from shared.semantic.backfill import fact_from_bronze_payload
    from shared.semantic.store import SemanticFactStore

    await SemanticFactStore().upsert_many([
        fact for row in _IN_MEMORY_STORES["bronze_sdk_events"].values()
        if (fact := fact_from_bronze_payload(row["payload"], tenant))])


async def _series():
    return [vertex for vertex in await get_graph_client().get_vertices_for_tenant(T, limit=100)
            if vertex.properties.get("kind") == "financial_activity"]


async def _graph():
    """Everything the projection states. Without write times and without ``has_corrections``, which
    only says whether a later write has to look corrections up."""
    client = get_graph_client()
    nodes = await client.get_vertices_for_tenant(T, limit=100)
    edges = [edge for node in nodes for edge in await client.get_edges(node.vertex_id, direction="out")]
    kept = ("report_id", "record_id", "corrects_record_id", "observed_at", "reported_sample")
    return ({node.vertex_id: {name: node.properties.get(name) for name in kept} for node in nodes},
            {(edge.from_vertex_id, edge.edge_type, edge.to_vertex_id) for edge in edges})


async def test_a_financial_report_is_traceable_in_both_directions():
    from governance.consent.authority import ConsentReceiptRepository
    from repositories.lake import BronzeRepository
    from shared.semantic.store import SemanticFactStore

    await get_graph_client().add_vertex(Vertex(VertexType.USER, "user-1", {"tenantId": T}))
    await ConsentReceiptRepository().record("r", T, "financial_activity", "granted", subject_id="user-1", mode="opt_in")
    event = await _report(subject={"kind": "human", "id": "user-1"})
    await _project()
    await _store_facts(T)

    # Source to graph, and the person's own edge to it.
    nodes = await GraphMutationLedgerRepository().aggregates_by_source_event(T, [event])
    series, = await _series()
    assert series.vertex_id in nodes[event] and series.properties["report_id"] == event
    assert [edge.to_vertex_id for edge in await get_graph_client().get_edges("user-1", direction="out")] == [
        series.vertex_id]
    # Graph and fact back to the stored report, its connector, revision and rights source.
    stored, = await BronzeRepository("sdk_events").find_many(
        filters={"tenant_id": T, "event_id": series.properties["report_id"]})
    fact, = SemanticFactStore._memory.values()
    origin = fact["data"]["provenance"]
    assert (origin["eventId"], origin["connectionId"], origin["revision"], origin["rightsSource"]) == (
        stored["event_id"], "desk", "1" * 64, "financial_feed:desk")
    assert stored["payload"]["properties"]["mcpFeed"]["metrics"] == {"funding_rate": "-0.000123456789"}


async def test_a_correction_replaces_the_report_in_the_graph_and_a_replay_does_not_undo_it():
    sample = dict(provider="history", public_sample=True)
    first = await _report(**sample, metrics={"price": "1"})
    # The corrected record carries an earlier time than the one it replaces.
    second = await _report(**sample, metrics={"price": "2"}, record_id="2" * 64, supersedes_record_id="1" * 64,
                           observed_at="2026-05-01T11:59:00Z")
    await _project([first, second])
    shown, = await _series()
    assert shown.properties["report_id"] == second and '"price": "2"' in shown.properties["reported_sample"]
    await _project([first])
    assert (await _series())[0].properties["report_id"] == second
    # A later record of the same source is shown as before.
    third = await _report(**sample, metrics={"price": "3"}, record_id="3" * 64, observed_at="2026-05-01T12:05:00Z")
    await _project([third, first, second])
    assert (await _series())[0].properties["report_id"] == third


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 0, 2), (0, 2, 1, 0, 1, 2)])
async def test_projecting_the_stored_events_again_restates_the_same_graph(order):
    sample = dict(provider="history", public_sample=True)
    reports = [await _report(**sample),
               await _report(**sample, record_id="2" * 64, supersedes_record_id="1" * 64, metrics={"funding_rate": "2"}),
               await _report(**sample, record_id="4" * 64, observed_at="2026-05-01T12:30:00Z")]
    await _project(reports)
    before = await _graph()
    assert before[0] and before[1]
    # An empty graph, filled from Bronze alone.
    await get_graph_client().connect()
    assert not await _series()
    await _project([reports[index] for index in order])
    assert await _graph() == before


async def test_a_shop_order_is_followed_from_the_raw_record_to_the_profile(monkeypatch):
    from config.settings import Environment
    from connectors.integrations.data_rights.models import DataRightsGrant, GrantStatus
    from connectors.integrations.data_rights.service import data_rights_service
    from connectors.provider_runtime.bridge import EventBridge
    from connectors.provider_runtime.raw_store import RawProviderRecordStore
    from connectors.providers.shopify.plugin import ShopifyOrdersPlugin
    from identity.profile.profile360_provider import canonical_activity_dimension, source_standing_dimension
    from repositories.lake import BronzeRepository
    from shared.semantic.normalize import fact_from_sdk_event
    from shared.semantic.store import SemanticFactStore
    from tests.provider_runtime import test_shopify_runtime_golden_path as golden_path

    tenant = "tenant-golden"
    monkeypatch.setattr(settings, "env", Environment.LOCAL)
    monkeypatch.setattr(data_rights_service._repository, "_local_grants", {"g": DataRightsGrant(
        data_rights_grant_id="g", tenant_id=tenant, source_id="provider-account:conn-golden:shop-golden",
        connector_id=ShopifyOrdersPlugin().identity().key, connector_class="tenant_byod_data",
        source_relationship="organization_system", data_category="customer", data_sensitivity="sensitive_pii",
        raw_data_owner="tenant", tenant_lake_allowed=True, tenant_graph_allowed=True, tenant_insights_allowed=True,
        legal_basis="contract", granted_by_user_id="a", granted_at="2026-01-01T00:00:00+00:00",
        status=GrantStatus.ACTIVE, audit_event_id="a")})
    make = golden_path.make_raw_record
    monkeypatch.setattr(golden_path, "make_raw_record", lambda **fields: make(**{
        **fields, "payload": {**fields["payload"], "updated_at": fields["payload"]["created_at"]}}))
    scheduler, connection, _ = await golden_path._scheduler(
        raw_store=RawProviderRecordStore(repository=BronzeRepository("provider_records")), bridge=EventBridge())
    assert (await scheduler.run_sync(connection))["status"] == "completed"
    await _store_facts(tenant)
    fact, = SemanticFactStore._memory.values()
    origin = fact["data"]["provenance"]

    # Back from the fact: event, raw record, connection and the grant it was admitted under.
    event, = await BronzeRepository("sdk_events").find_many(filters={"tenant_id": tenant, "event_id": origin["eventId"]})
    raw, = [row["payload"] for row in await BronzeRepository("provider_records").find_many(filters={"tenant_id": tenant})]
    assert event["payload"]["source_record_id"] == fact["source_record_id"] == raw["record_id"]
    assert raw["connection_id"] == origin["connectionId"] == connection.connection_id
    assert raw["metadata"]["aether_rights_admission"]["source_grant_ref"] == "g"

    # Forward: the person's own checkout names the same order, so the profile sees both sources.
    web = fact_from_sdk_event({
        "id": "m1", "type": "order_completed", "timestamp": "2026-10-01T10:00:00Z",
        "receivedAt": "2026-10-01T10:00:00Z", "userId": "user-1", "context": {}, "properties": {
            "orderId": "771", "commerceOrderRef": fact["object_id"], "revenue": "24.50", "currency": "USD"}},
        tenant_id=tenant)
    await SemanticFactStore().upsert_many([web])
    assert (web.object.kind, web.object.id) == (fact["object_kind"], fact["object_id"])
    assert (await canonical_activity_dimension(tenant, ["user-1"], None))["total"] == 1
    standing = await source_standing_dimension(tenant, ["user-1"], None)
    assert standing["state"] == "observed" and standing["objects"] == 1 and standing["disputed"] == []
    assert (await source_standing_dimension("other", ["user-1"], None))["state"] == "unknown"
