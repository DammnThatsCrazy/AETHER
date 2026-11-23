"""C2: identity erasure tombstones the subject's own vertex in the ledger.

The tombstone (``node_tombstoned``, reason ``dsr_erasure``) is the mark
``graph_history_replay`` reads to serve history as structure only.
"""

from __future__ import annotations

import pytest

from repositories.graph_mutation_ledger import (
    GraphMutationLedgerRepository,
    reset_graph_ledger_memory,
)
from shared.graph.graph import GraphClient, Vertex

TENANT = "tenant_erase_c2"


@pytest.fixture(autouse=True)
def _reset():
    reset_graph_ledger_memory()
    yield
    reset_graph_ledger_memory()


@pytest.fixture
def graph(monkeypatch):
    import config.settings as settings_module
    import shared.graph.graph as graph_module

    monkeypatch.setattr(
        settings_module.settings, "temporal_observatory",
        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="shadow"),
    )
    client = GraphClient()
    monkeypatch.setattr(graph_module, "get_graph_client", lambda: client)
    return client


@pytest.mark.asyncio
async def test_subject_vertex_is_tombstoned_blanked_and_hidden_from_history(graph):
    from governance.consent.erasure_planes import _tombstone_subject_vertices
    from graph.temporal360.history_replay import GraphHistoryReplay

    await graph.upsert_vertex(Vertex(vertex_type="User", vertex_id="person-1", properties={
        "tenant_id": TENANT, "email": "p@example.test", "created_at": "2026-01-01T00:00:00Z",
    }))
    await graph.upsert_vertex(Vertex(vertex_type="User", vertex_id="other-tenant", properties={
        "tenant_id": "someone_else", "email": "x@example.test",
    }))

    assert await _tombstone_subject_vertices(TENANT, {"person-1", "other-tenant", "missing"}) == 1

    vertex = await graph.get_vertex("person-1")
    assert vertex.properties["erased"] is True and not vertex.properties.get("email")
    assert vertex.properties["created_at"] == "2026-01-01T00:00:00Z"
    assert (await graph.get_vertex("other-tenant")).properties["email"] == "x@example.test"

    ledger = GraphMutationLedgerRepository()
    (row,) = await ledger.list_erasure_records(TENANT)
    assert row["operation"] == "node_tombstoned" and row["actor_id"] == "dsr_erasure_job"

    # A retry finds the vertex already erased and writes nothing new.
    assert await _tombstone_subject_vertices(TENANT, {"person-1"}) == 0
    assert len(await ledger.list_erasure_records(TENANT)) == 1

    history = await GraphHistoryReplay(ledger).subject_history(TENANT, "person-1")
    assert history.redaction == {"policy": "structure_only", "vertices": 1, "edges": 0}


@pytest.fixture
def off_graph(monkeypatch):
    import config.settings as settings_module
    import shared.graph.graph as graph_module

    monkeypatch.setattr(
        settings_module.settings, "temporal_observatory",
        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="off"),
    )
    client = GraphClient()
    monkeypatch.setattr(graph_module, "get_graph_client", lambda: client)
    return client


@pytest.mark.asyncio
async def test_tombstone_is_ledgered_even_when_the_gateway_is_off(off_graph):
    """Codex #907: ledgered history can exist under off (writers force shadow)."""
    from governance.consent.erasure_planes import _tombstone_subject_vertices
    from graph.temporal360.history_replay import GraphHistoryReplay
    from shared.graph.mutation_gateway import GraphMutationGateway
    from shared.graph.mutation_intents import vertex_intent

    ledger = GraphMutationLedgerRepository()
    # A writer that forces shadow ledgers personal data while the global mode is off.
    await GraphMutationGateway(graph_client=off_graph, ledger=ledger).apply(vertex_intent(
        Vertex(vertex_type="User", vertex_id="person-2",
               properties={"tenant_id": TENANT, "email": "q@example.test"}),
        operation="node_created", tenant_id=TENANT,
    ), mode_override="shadow")

    assert await _tombstone_subject_vertices(TENANT, {"person-2"}) == 1
    (row,) = await ledger.list_erasure_records(TENANT)
    assert row["operation"] == "node_tombstoned"
    history = await GraphHistoryReplay(ledger).subject_history(TENANT, "person-2")
    assert "email" not in (history.vertex or {}) and history.redaction


@pytest.mark.asyncio
async def test_an_unrecorded_tombstone_raises_and_a_retry_repairs_it(off_graph, monkeypatch):
    from governance.consent import erasure_planes
    from repositories.graph_mutation_ledger import GraphMutationLedgerRepository as Ledger

    await off_graph.upsert_vertex(Vertex(vertex_type="User", vertex_id="person-3",
                                         properties={"tenant_id": TENANT, "email": "r@example.test"}))

    async def failing_append(self, record, fact_payload=None):
        raise RuntimeError("ledger unavailable")

    original = Ledger.append
    monkeypatch.setattr(Ledger, "append", failing_append)
    with pytest.raises(erasure_planes.ErasureTombstoneNotRecorded):
        await erasure_planes._tombstone_subject_vertices(TENANT, {"person-3"})
    # The vertex is already blanked, but with no recorded tombstone a retry writes it.
    assert (await off_graph.get_vertex("person-3")).properties["erased"] is True
    monkeypatch.setattr(Ledger, "append", original)
    assert await erasure_planes._tombstone_subject_vertices(TENANT, {"person-3"}) == 1
    assert len(await GraphMutationLedgerRepository().list_erasure_records(TENANT)) == 1


@pytest.mark.asyncio
async def test_an_unrecorded_delegation_tombstone_fails_before_grants_are_deleted(off_graph, monkeypatch):
    """Codex #907: delegation tombstones are verified like subject tombstones."""
    from governance.consent import erasure_planes
    from repositories.graph_mutation_ledger import GraphMutationLedgerRepository as Ledger

    grants = {"d-1": {"tenant_id": TENANT, "delegation_id": "d-1",
                      "grantor_entity_id": "person-9", "grantee_entity_id": "agent-1"}}

    async def failing_append(self, record, fact_payload=None):
        raise RuntimeError("ledger unavailable")

    original = Ledger.append
    monkeypatch.setattr(Ledger, "append", failing_append)
    with pytest.raises(erasure_planes.ErasureTombstoneNotRecorded):
        await erasure_planes._erase_delegation_projection(TENANT, grants)
    monkeypatch.setattr(Ledger, "append", original)
    await erasure_planes._erase_delegation_projection(TENANT, grants)
    assert len(await GraphMutationLedgerRepository().list_erasure_records(TENANT)) == 1
