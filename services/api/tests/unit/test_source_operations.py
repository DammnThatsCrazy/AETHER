"""What an operator sees after a source delivered: repeats, corrections, withdrawals, reach and history."""

from __future__ import annotations

import gc
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from connectors.integrations import source_operations as operations
from repositories.graph_mutation_ledger import reset_graph_ledger_memory
from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores
from tests.unit.test_source_inventory import SECRET, _seed

NOW = datetime(2027, 1, 5, 9, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean():
    from repositories import jobs_repo
    from shared.semantic.store import SemanticFactStore

    def clear():
        reset_in_memory_stores()
        reset_graph_ledger_memory()
        jobs_repo._MEM_JOBS.clear()
        SemanticFactStore._memory.clear()

    clear()
    yield
    clear()


async def test_recovery_covers_every_path_and_hides_error_texts():
    from repositories.jobs_repo import get_jobs_repository
    from journeys.comms.sync_runs import SyncRunRepository

    await get_jobs_repository().enqueue("t", "ingestion.replay", {"run": SECRET})
    await get_jobs_repository().enqueue("t", "export.generate", {})
    await get_jobs_repository().enqueue("other", "ingestion.replay", {})
    _IN_MEMORY_STORES.setdefault("event_outbox", {}).update({
        "1": {"tenant_id": "t", "status": "dead_letter", "created_at": "2027-01-01", "last_error": SECRET},
        "2": {"tenant_id": "t", "status": "retry", "created_at": "2027-01-02"},
        "3": {"tenant_id": "other", "status": "pending", "created_at": "2026-01-01"}})
    await SyncRunRepository().insert("r", {"tenant_id": "t", "status": "failed", "reconciliation_status": "drift"})
    found = await operations.recovery("t")
    assert list(found["jobs"]["types"]) == ["ingestion.replay"]
    assert found["jobs"]["types"]["ingestion.replay"]["by_state"] == {"queued": 1}
    assert found["event_outbox"]["by_state"] == {"dead_letter": 1, "retry": 1}
    assert found["event_outbox"]["oldest_waiting_at"] == "2027-01-02" and found["event_outbox"]["dead_letter"] == 1
    assert found["provider_syncs"]["drift"] == 1 and found["agent_graph"]["status"] == "read"
    assert SECRET not in str(found)


async def test_a_store_that_does_not_answer_is_unavailable_and_not_zero(monkeypatch):
    async def down(_tenant):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(operations, "_outbox", down)
    monkeypatch.setattr(operations, "_impacts", down)
    found = await operations.source_operations("t")
    assert found["recovery"]["event_outbox"] == {"status": "unavailable"}
    assert found["withdrawals"]["clean_up"] == {"status": "unavailable"}
    assert found["recovery"]["jobs"]["status"] == "read" and SECRET not in str(found)
    with pytest.raises(ValueError):
        await operations.source_operations("")


async def test_withdrawal_progress_counts_what_is_still_open():
    from tenancy.rights_authority.repositories import rights_impact_repository

    for key, state in (("a", "executed"), ("b", "pending"), ("c", "blocked")):
        await rights_impact_repository.insert(key, {
            "impact_id": key, "tenant_id": "t", "component_type": "graph", "remediation_state": state})
    shown = (await operations.withdrawals("t"))["clean_up"]
    assert shown["by_state"] == {"blocked": 1, "executed": 1, "pending": 1}
    assert shown["open_by_component"] == {"graph": 2} and shown["oldest_open_at"]


async def test_impact_follows_an_event_into_facts_and_graph():
    from repositories.graph_mutation_ledger import GraphMutationLedgerRepository
    from repositories.lake import BronzeRepository
    from shared.semantic.backfill import fact_from_bronze_payload
    from shared.semantic.store import SemanticFactStore

    def order(key, connection="c1"):
        return {"event_id": key, "event_type": "commerce.order.created", "event_family": "commerce", "tenant_id": "t",
                "provider": "shopify", "provider_identity": "shopify.orders.read", "source_record_id": key,
                "account_id": "a", "occurred_at": "2027-01-01T00:00:00Z", "observed_at": "2027-01-01T00:00:00Z",
                "data": {"order_id": key, "total": "5", "currency": "USD"}, "context": {"connection_id": connection}}

    bronze = BronzeRepository("sdk_events")
    for key, connection in (("e1", "c1"), ("e2", "c1"), ("e3", "c2")):
        await bronze.insert(key, {"tenant_id": "t", "event_id": key, "payload": order(key, connection)})
    await bronze.insert("cold", {"tenant_id": "t", "event_id": "cold", "payload_externalized": True})
    await SemanticFactStore().upsert_many([fact_from_bronze_payload(order("e1"), "t")])

    async def aggregates(_self, tenant, ids):
        assert tenant == "t" and set(ids) == {"e1", "e2", "e3"}
        return {"e1": {"n1", "n2"}, "e2": {"n2"}}

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(GraphMutationLedgerRepository, "aggregates_by_source_event", aggregates)
        found = await operations.impact("t")
    assert found["sources"] == [
        {"source_id": "provider_connection:c1", "events": 2, "semantic_facts": 1, "events_in_graph": 2, "graph_records": 2},
        {"source_id": "provider_connection:c2", "events": 1, "semantic_facts": 0, "events_in_graph": 0, "graph_records": 0}]
    assert found["events_in_cold_storage"] == 1 and found["complete"]


async def test_history_shows_the_sources_of_that_day_without_names(monkeypatch):
    from connectors.provider_runtime.connection import ProviderConnectionRepository

    await _seed()
    assert await operations.capture("t", now=NOW)
    assert not await operations.capture("t", now=NOW + timedelta(hours=5))  # one per day
    await ProviderConnectionRepository().delete("c1")
    assert await operations.capture("t", now=NOW + timedelta(days=1))
    then, today = [await operations.inventory_as_of("t", NOW + timedelta(hours=hours)) for hours in (1, 30)]
    assert then["count"] == 7 and today["count"] == 6 and then["taken_at"] == NOW.isoformat()
    assert SECRET not in str(then) and all(
        "label" not in item and "_rights_sources" not in item for item in then["items"])
    assert await operations.inventory_as_of("t", NOW - timedelta(seconds=1)) is None
    assert await operations.inventory_as_of("other", NOW + timedelta(days=9)) is None
    with pytest.raises(ValueError):
        await operations.inventory_as_of("t", datetime(2027, 1, 5))


@pytest.mark.skipif(not os.getenv("SOURCE_AUTHORITY_TEST_DSN"), reason="requires a migrated test PostgreSQL")
async def test_history_reach_and_recovery_hold_on_postgresql(monkeypatch):
    from uuid import uuid4

    import asyncpg

    from connectors.provider_runtime.connection import ProviderConnection, ProviderConnectionRepository
    from repositories import repos
    from repositories.graph_mutation_ledger import GraphMutationLedgerRepository
    from shared.graph.graph import Vertex, VertexType
    from shared.graph.mutation_intents import vertex_intent
    from shared.graph.mutation_gateway import get_mutation_gateway
    from config.settings import settings

    tenant, other = f"t-{uuid4().hex}", f"o-{uuid4().hex}"
    monkeypatch.setattr(settings, "temporal_observatory", replace(
        settings.temporal_observatory, mutation_gateway_mode="shadow"))
    async with asyncpg.create_pool(os.environ["SOURCE_AUTHORITY_TEST_DSN"], min_size=1, max_size=4) as pool:
        monkeypatch.setattr(repos, "_pool", pool)
        await ProviderConnectionRepository().upsert(ProviderConnection(
            connection_id=tenant, tenant_id=tenant, provider_identity="shopify.orders.read", config={}))
        assert await operations.capture(tenant, now=NOW) and not await operations.capture(tenant, now=NOW)
        then = await operations.inventory_as_of(tenant, NOW)
        assert then["count"] == 1 and then["items"][0]["connection_id"] == tenant
        assert await operations.inventory_as_of(tenant, NOW - timedelta(days=1)) is None
        await pool.execute(
            "INSERT INTO event_outbox (id, tenant_id, event_id, topic, partition_key, status) "
            "VALUES ($1, $2, $1, 'x', 'x', 'dead_letter')", f"e-{tenant}", tenant)
        assert (await operations.recovery(tenant))["event_outbox"]["dead_letter"] == 1
        await get_mutation_gateway().apply(vertex_intent(
            Vertex(VertexType.RESOURCE_PROVIDER_OBSERVED, f"n-{tenant}", {"tenant_id": tenant}),
            operation="node_versioned", tenant_id=tenant, actor_id="test", source_event_id="e1"))
        ledger = GraphMutationLedgerRepository()
        assert await ledger.aggregates_by_source_event(tenant, ["e1", "e2"]) == {"e1": {f"n-{tenant}"}}
        assert await ledger.aggregates_by_source_event(other, ["e1"]) == {}
        found = await operations.source_operations(tenant)
        assert found["impact"]["status"] == found["corrections"]["financial_reports"]["status"] == "read"
        for item in gc.get_objects():  # shared repositories keep the pool they first saw
            if isinstance(item, repos.BaseRepository) and item._pool is pool:
                item._pool = None


async def test_an_unreadable_store_is_never_kept_as_removed_sources(monkeypatch):
    from connectors.integrations import source_inventory

    async def down(_tenant):
        raise RuntimeError

    await _seed()
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(source_inventory.SYSTEMS, "financial_account", down)
        assert not await operations.capture("t", now=NOW)
    assert await operations.capture("t", now=NOW)


async def test_the_daily_pass_skips_closed_workspaces_drops_old_days_and_survives_one_failure(monkeypatch):
    from repositories.repos import AdminRepository

    await _seed()
    for key, status in (("t", "active"), ("closed", "suspended"), ("broken", "active")):
        await AdminRepository().insert(key, {"status": status})
    repository = operations.SourceSnapshotRepository()
    await repository.insert("old", {"tenant_id": "t", "taken_at": (NOW - timedelta(days=500)).isoformat()})
    capture, seen = operations.capture, []

    async def watched(tenant, *, now):
        seen.append(tenant)
        if tenant == "broken":
            raise RuntimeError
        return await capture(tenant, now=now)

    monkeypatch.setattr(operations, "capture", watched)
    assert await operations.capture_all(NOW) == 2  # the workspace and Olympus
    assert seen == ["broken", "olympus", "t"]
    assert await operations.snapshot_days("t") == [NOW.isoformat()]


async def test_a_day_after_the_last_source_was_removed_shows_none(monkeypatch):
    from connectors.integrations import source_inventory

    await _seed()
    assert await operations.capture("t", now=NOW)

    async def nothing(_tenant):
        return [], False

    monkeypatch.setattr(source_inventory, "SYSTEMS", dict.fromkeys(source_inventory.SYSTEMS, nothing))
    assert await operations.capture("t", now=NOW + timedelta(days=1))
    assert (await operations.inventory_as_of("t", NOW + timedelta(days=1)))["count"] == 0
    assert not await operations.capture("never-had-one", now=NOW)
