"""A person identity resolution finds is a graph vertex without registration.

A tenant may still register the person through ``POST /v1/entities``; that
adds a separate ``tenant_registered`` marker, and neither write overwrites
the other's marker.
"""

from __future__ import annotations

import pytest

from identity.identity.graph_writer import IdentityGraphWriter
from identity.identity.metrics import IdentityMetrics
from identity.identity.models import ConfidenceTier, IdentityResolutionDecision, MergeDecision
from identity.identity.repository import IdentityResolutionRepository
from shared.graph.graph import GraphClient, Vertex, VertexType
from shared.graph.mutation_gateway import GraphMutationGateway
from shared.graph.mutation_intents import vertex_intent

TENANT = "tenant-person-vertex"


async def _graph() -> GraphClient:
    graph = GraphClient()
    await graph.connect()
    return graph


def _writer(graph: GraphClient) -> IdentityGraphWriter:
    return IdentityGraphWriter(IdentityResolutionRepository(), IdentityMetrics(), graph_client=graph)


async def _register(graph: GraphClient, entity_id: str) -> None:
    """The same vertex write ``POST /v1/entities`` makes."""
    await GraphMutationGateway(graph_client=graph).apply(vertex_intent(
        Vertex(vertex_type=VertexType.ENTITY, vertex_id=entity_id, properties={
            "tenant_id": TENANT, "entity_type": "human", "display_name": "Registered",
            "tenant_registered": True, "registration_source": "tenant_api"}),
        operation="node_versioned", tenant_id=TENANT, actor_id="entities_api"))


@pytest.mark.asyncio
async def test_a_resolved_person_is_a_vertex_marked_identity_resolved():
    graph = await _graph()
    assert await _writer(graph).ensure_person_vertex(TENANT, "person-resolved")
    vertex = await graph.get_vertex_for_tenant(TENANT, "person-resolved")
    assert vertex is not None
    assert vertex.properties["identity_resolved"] is True
    assert "tenant_registered" not in vertex.properties


@pytest.mark.asyncio
@pytest.mark.parametrize("registered_first", [True, False])
async def test_registration_and_resolution_keep_both_markers(registered_first):
    graph = await _graph()
    entity_id = f"person-both-{registered_first}"
    if registered_first:
        await _register(graph, entity_id)
        await _writer(graph).ensure_person_vertex(TENANT, entity_id)
    else:
        await _writer(graph).ensure_person_vertex(TENANT, entity_id)
        await _register(graph, entity_id)
    props = (await graph.get_vertex_for_tenant(TENANT, entity_id)).properties
    assert (props["identity_resolved"], props["tenant_registered"]) == (True, True)
    assert props["registration_source"] == "tenant_api"
    assert props["display_name"] == "Registered"


@pytest.mark.asyncio
async def test_a_graph_outage_never_fails_resolution():
    class Broken:
        async def apply(self, _intent):
            raise RuntimeError("graph down")

    writer = IdentityGraphWriter(IdentityResolutionRepository(), IdentityMetrics(),
                                 mutation_gateway=Broken())
    assert await writer.ensure_person_vertex(TENANT, "person-x") is False


def _decision(entity_id: str, *, human: bool) -> IdentityResolutionDecision:
    return IdentityResolutionDecision(
        tenant_id=TENANT, canonical_entity_id=entity_id, decision=MergeDecision.CREATE,
        confidence=1.0, confidence_tier=ConfidenceTier.DETERMINISTIC,
        reason_codes=["deterministic_user_id"], subject_is_human=human)


@pytest.mark.asyncio
async def test_only_a_human_decision_projects_a_person_vertex():
    graph = await _graph()
    await _writer(graph).write_decision(_decision("person-h", human=True), ["evt-h"])
    await _writer(graph).write_decision(_decision("agent-or-org", human=False), ["evt-a"])
    assert (await graph.get_vertex_for_tenant(TENANT, "person-h")) is not None
    # An agent or organization never gets an Entity vertex from resolution, so
    # its own registration keeps the type it gives it.
    assert (await graph.get_vertex_for_tenant(TENANT, "agent-or-org")) is None

