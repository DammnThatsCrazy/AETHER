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
