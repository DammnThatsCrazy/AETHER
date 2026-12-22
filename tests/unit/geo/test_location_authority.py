"""C3: one governed path from location observation to graph.

Decisions: nothing is written unless the tenant enabled the source and the
subject consented to ``location``; the graph holds country/region/city only;
finer detail is stored only with the tenant's fine-detail opt-in; a new value
for a single-valued role supersedes the old one (kept, edge expired).
"""

from __future__ import annotations

import uuid

import pytest

from repositories.graph_mutation_ledger import (
    GraphMutationLedgerRepository,
    reset_graph_ledger_memory,
)
from repositories.repos import reset_in_memory_stores
from shared.geo.models import Coordinate, LocationFact
from shared.graph.graph import GraphClient
from shared.graph.mutation_gateway import GraphMutationGateway

TENANT = "tenant_geo_c3"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    import config.settings as settings_module

    monkeypatch.setattr(
        settings_module.settings, "temporal_observatory",
        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="shadow"),
    )
    reset_in_memory_stores()
    reset_graph_ledger_memory()
    yield
    reset_in_memory_stores()
    reset_graph_ledger_memory()


async def _consent(subject_id: str, state: str = "granted") -> None:
    from governance.consent.authority import record_consent_receipt_envelope
    from governance.consent.control_plane import CanonicalConsentReceiptInput

    nonce = uuid.uuid4().hex
    await record_consent_receipt_envelope(CanonicalConsentReceiptInput(
        receipt_id=f"ccr_{nonce[:24]}", tenant_id=TENANT, subject_id=subject_id,
        anonymous_id=None, purposes=["location"], state=state, source="test",
        provider=None, policy_version="2026-07-18", jurisdiction_context=None, mode="opt_in",
        lawful_basis=None, granted_at="2026-09-01T00:00:00+00:00", denied_at=None,
        revoked_at=None, expires_at=None, gpc_observed=None, dnt_observed=None,
        provider_consent_id=None, integrity_hash="sha256:" + nonce,
        idempotency_key=f"consent-receipt:{nonce}", metadata={},
    ))


async def _policy(sources, fine=False):
    from graph.geo.location_policy import TenantLocationPolicy, TenantLocationPolicyRepository

    await TenantLocationPolicyRepository().save(TenantLocationPolicy(
        tenant_id=TENANT, enabled_sources=list(sources), fine_detail_enabled=fine))


def _fact(subject="person-1", role="network_egress", region=None, coordinate=None):
    from graph.geo.location_authority import city_region

    return LocationFact(
        location_id="tmp", tenant_id=TENANT, subject_type="entity", subject_id=subject,
        role=role, precision_class="precise" if coordinate else "city",
        region=region or city_region("US", "San Francisco", "CA"),
        coordinate=coordinate,
    )


def _wire():
    client, ledger = GraphClient(), GraphMutationLedgerRepository()
    return client, GraphMutationGateway(graph_client=client, ledger=ledger), ledger


@pytest.mark.asyncio
async def test_nothing_is_written_without_tenant_enablement_and_consent():
    from graph.geo.location_authority import record_location_fact

    client, gateway, _ = _wire()
    out = await record_location_fact(_fact(), source="network_egress",
                                     graph_client=client, gateway=gateway)
    assert (out.recorded, out.reason) == (False, "source_not_enabled")

    await _policy(["network_egress"])
    out = await record_location_fact(_fact(), source="network_egress",
                                     graph_client=client, gateway=gateway)
    assert (out.recorded, out.reason) == (False, "location_consent_missing")


@pytest.mark.asyncio
async def test_graph_gets_a_shared_city_and_a_tenant_edge_never_a_coordinate():
    from graph.geo.location_authority import record_location_fact
    from graph.geo.location_facts import location_fact_repo

    await _policy(["commerce_address"])
    await _consent("person-1")
    client, gateway, ledger = _wire()
    fact = _fact(role="shipping_address", coordinate=Coordinate(latitude=37.77, longitude=-122.42))
    out = await record_location_fact(fact, source="commerce_address",
                                     graph_client=client, gateway=gateway)
    assert out.recorded and out.graph_precision == "city" and out.graph_edges == 1

    region = await client.get_vertex("geo:city:US-CA:san-francisco")
    assert region.properties["tenant_id"] == "platform"
    edges = await client.get_edges("person-1", direction="out")
    (edge,) = [e for e in edges if e.edge_type == "LOCATED_AT"]
    assert edge.properties["tenant_id"] == TENANT and "coordinate" not in str(edge.properties)
    # Without the fine-detail opt-in the store is coarsened too.
    row = await location_fact_repo.find_by_id(out.location_id)
    assert row["coordinate"] is None and row["precision_state"] == "precision_reduced"
    # The location change is in the ledger, so history carries it.
    rows = await ledger.list_records(TENANT)
    assert any(r["operation"] == "edge_created" for r in rows)


@pytest.mark.asyncio
async def test_fine_detail_is_stored_only_with_opt_in_and_never_reaches_the_graph():
    from graph.geo.location_authority import record_location_fact
    from graph.geo.location_facts import location_fact_repo

    await _policy(["context_capsule"], fine=True)
    await _consent("person-1")
    client, gateway, _ = _wire()
    fact = _fact(role="observed_presence", coordinate=Coordinate(latitude=1.0, longitude=2.0))
    out = await record_location_fact(fact, source="context_capsule",
                                     graph_client=client, gateway=gateway)
    row = await location_fact_repo.find_by_id(out.location_id)
    assert row["coordinate"]["latitude"] == 1.0 and out.stored_precision == "precise"
    assert out.graph_precision == "city"
    edges = await client.get_edges("person-1", direction="out")
    assert all("latitude" not in str(e.properties) for e in edges)


@pytest.mark.asyncio
async def test_a_new_residence_supersedes_the_old_and_a_repeat_causes_no_churn():
    from graph.geo.location_authority import city_region, record_location_fact
    from graph.geo.location_facts import location_fact_repo

    await _policy(["declared_address"])
    await _consent("person-1")
    client, gateway, ledger = _wire()
    first = await record_location_fact(_fact(role="declared_address"), source="declared_address",
                                       graph_client=client, gateway=gateway)
    repeat = await record_location_fact(_fact(role="declared_address"), source="declared_address",
                                        graph_client=client, gateway=gateway)
    assert repeat.unchanged and repeat.graph_edges == 0
    rows_before = len(await ledger.list_records(TENANT))

    moved = await record_location_fact(
        _fact(role="declared_address", region=city_region("US", "Austin", "TX")),
        source="declared_address", graph_client=client, gateway=gateway)
    assert moved.superseded == [first.location_id]
    old = await location_fact_repo.find_by_id(first.location_id)
    assert old["lifecycle_state"] == "superseded" and old["superseded_by"] == moved.location_id
    live = [e for e in await client.get_edges("person-1", direction="out")
            if e.edge_type == "LOCATED_AT"]
    assert [e.to_vertex_id for e in live] == ["geo:city:US-TX:austin"]
    ops = [r["operation"] for r in (await ledger.list_records(TENANT))[rows_before:]]
    assert "edge_expired" in ops and "edge_created" in ops


@pytest.mark.asyncio
async def test_written_facts_carry_provenance_and_conflicts_are_marked():
    from datetime import datetime, timedelta, timezone

    from graph.geo.location_authority import city_region, freshness_state, record_location_fact
    from graph.geo.location_facts import location_fact_repo

    await _policy(["declared_address"])
    await _consent("person-1")
    client, gateway, _ = _wire()
    first = await record_location_fact(_fact(role="declared_address"), source="declared_address",
                                       graph_client=client, gateway=gateway)
    row = await location_fact_repo.find_by_id(first.location_id)
    assert row["confidence"] == 0.9 and row["observation_semantics"] == "self_declared"
    assert row["resolver_version"] == "c3-1" and row["rights_ref"].startswith("ccr_")
    assert row["conflict_state"] == "none"

    moved = await record_location_fact(
        _fact(role="declared_address", region=city_region("US", "Austin", "TX")),
        source="declared_address", graph_client=client, gateway=gateway)
    row = await location_fact_repo.find_by_id(moved.location_id)
    assert row["conflict_state"] == "superseded_disagreement"

    old = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
    assert freshness_state({"role": "network_egress", "last_recorded_at": old}) == "stale"
    assert freshness_state({"role": "declared_address", "last_recorded_at": old}) == "fresh"


@pytest.mark.asyncio
async def test_superseding_one_role_keeps_an_edge_another_active_role_still_needs():
    # Codex review on #909: shipping and billing in one city share a LOCATED_AT
    # edge; moving only billing must not revoke it from the shipping fact.
    from graph.geo.location_authority import city_region, record_location_fact

    await _policy(["commerce_address"])
    await _consent("person-1")
    client, gateway, _ = _wire()
    await record_location_fact(_fact(role="shipping_address"), source="commerce_address",
                               graph_client=client, gateway=gateway)
    billing = await record_location_fact(_fact(role="billing_address"), source="commerce_address",
                                         graph_client=client, gateway=gateway)
    moved = await record_location_fact(
        _fact(role="billing_address", region=city_region("US", "Austin", "TX")),
        source="commerce_address", graph_client=client, gateway=gateway)
    assert moved.superseded == [billing.location_id]
    live = {e.to_vertex_id for e in await client.get_edges("person-1", direction="out")
            if e.edge_type == "LOCATED_AT"}
    assert live == {"geo:city:US-CA:san-francisco", "geo:city:US-TX:austin"}


@pytest.mark.asyncio
async def test_a_retry_finishes_a_projection_that_failed_after_the_store_write():
    # Codex review on #909: a graph failure after store.record must not leave
    # the fact active-but-unprojected forever behind the "unchanged" shortcut.
    from graph.geo.location_authority import record_location_fact

    await _policy(["declared_address"])
    await _consent("person-1")
    client, gateway, _ = _wire()

    class FailingGateway:
        async def apply(self, intent):
            raise RuntimeError("graph down")

    with pytest.raises(RuntimeError):
        await record_location_fact(_fact(role="declared_address"), source="declared_address",
                                   graph_client=client, gateway=FailingGateway())
    retry = await record_location_fact(_fact(role="declared_address"), source="declared_address",
                                       graph_client=client, gateway=gateway)
    assert not retry.unchanged and retry.graph_edges == 1
    assert [e.edge_type for e in await client.get_edges("person-1", direction="out")] == ["LOCATED_AT"]
    again = await record_location_fact(_fact(role="declared_address"), source="declared_address",
                                       graph_client=client, gateway=gateway)
    assert again.unchanged and again.graph_edges == 0


@pytest.mark.asyncio
async def test_retracting_a_created_fact_revokes_it_and_keeps_a_shared_edge():
    # Codex review on #909 (import rollback): a writer can withdraw the facts it
    # created; an edge another active fact needs stays.
    from graph.geo.location_authority import record_location_fact, retract_location_fact
    from graph.geo.location_facts import location_fact_repo

    await _policy(["commerce_address", "declared_address"])
    await _consent("person-1")
    client, gateway, _ = _wire()
    await record_location_fact(_fact(role="shipping_address"), source="commerce_address",
                               graph_client=client, gateway=gateway)
    declared = await record_location_fact(_fact(role="declared_address"), source="declared_address",
                                          graph_client=client, gateway=gateway)
    assert declared.created
    assert await retract_location_fact(TENANT, declared.location_id, reason="import_rolled_back",
                                       graph_client=client, gateway=gateway)
    assert (await location_fact_repo.find_by_id(declared.location_id))["lifecycle_state"] == "revoked"
    live = [e.to_vertex_id for e in await client.get_edges("person-1", direction="out")
            if e.edge_type == "LOCATED_AT"]
    assert set(live) == {"geo:city:US-CA:san-francisco"}  # shipping still needs it
    # Idempotent, and never across tenants.
    assert not await retract_location_fact(TENANT, declared.location_id, reason="again",
                                           graph_client=client, gateway=gateway)
    again = await record_location_fact(_fact(role="declared_address"), source="declared_address",
                                       graph_client=client, gateway=gateway)
    assert again.created
    assert not await retract_location_fact("other-tenant", again.location_id, reason="x",
                                           graph_client=client, gateway=gateway)
