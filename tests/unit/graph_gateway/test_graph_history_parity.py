"""C2: ledger/projection parity and replay reproducibility, measured per tenant."""

from __future__ import annotations

import pytest

from repositories.graph_mutation_ledger import (
    GraphMutationLedgerRepository,
    reset_graph_ledger_memory,
)
from shared.graph.graph import GraphClient, Vertex
from shared.graph.mutation_gateway import GraphMutationGateway
from shared.graph.mutation_intents import vertex_intent

TENANT = "tenant_parity"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    import config.settings as settings_module

    monkeypatch.setattr(
        settings_module.settings, "temporal_observatory",
        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="shadow"),
    )
    reset_graph_ledger_memory()
    yield
    reset_graph_ledger_memory()


async def _write(gateway, vertex_id):
    await gateway.apply(vertex_intent(
        Vertex(vertex_type="User", vertex_id=vertex_id, properties={"tenant_id": TENANT, "n": 1}),
        operation="node_created", tenant_id=TENANT,
    ))


@pytest.mark.asyncio
async def test_gateway_written_tenant_has_parity_and_a_reproducible_digest():
    from graph.temporal360.parity import verify_history_parity

    client, ledger = GraphClient(), GraphMutationLedgerRepository()
    gateway = GraphMutationGateway(graph_client=client, ledger=ledger)
    for vid in ("u1", "u2"):
        await _write(gateway, vid)
    result = await verify_history_parity(TENANT, graph_client=client, ledger=ledger)
    assert result["parity_verified"] and result["digest_verified"]
    assert result["ledger_rows"] == 2 and result["checkpoint_id"]


@pytest.mark.asyncio
async def test_a_write_around_the_gateway_breaks_parity():
    from graph.temporal360.parity import verify_history_parity

    client, ledger = GraphClient(), GraphMutationLedgerRepository()
    await _write(GraphMutationGateway(graph_client=client, ledger=ledger), "u1")
    await client.upsert_vertex(Vertex(vertex_type="User", vertex_id="sneaky",
                                      properties={"tenant_id": TENANT}))
    result = await verify_history_parity(TENANT, graph_client=client, ledger=ledger, record=False)
    assert result["parity_verified"] is False and result["digest_verified"] is True


@pytest.mark.asyncio
async def test_an_empty_ledger_never_counts_as_verified():
    from graph.temporal360.parity import verify_history_parity

    result = await verify_history_parity(TENANT, graph_client=GraphClient(),
                                         ledger=GraphMutationLedgerRepository())
    assert result["parity_verified"] is False and result["digest_verified"] is False
