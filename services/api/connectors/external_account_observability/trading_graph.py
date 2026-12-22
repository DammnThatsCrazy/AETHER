"""Graph relationships for reported trading activity.

Only relationships reach the graph: who acted on a portfolio, who owns it, which
platforms its reports named, which instruments and wallets it referenced, and
human-to-agent or agent-to-agent delegation. Tickets, amounts, prices and thesis
text stay in the underlying observation. Every edge is keyed by the relationship,
not by the report, so repeated reports never look like more orders.
"""

from __future__ import annotations

import hashlib
from typing import Any

from connectors.external_account_observability.trading import TradingObservation
from shared.graph.edge_properties import build_edge_properties
from shared.graph.graph import Edge, EdgeType, Vertex, VertexType, tenant_vertex_id

_PROVENANCE = "trading_observation"
_GROUP_VERTEX = {
    "app": (VertexType.APP, "app"),
    "protocol": (VertexType.PROTOCOL, "protocol"),
    "market_venue": (VertexType.MARKET_VENUE, "market_venue"),
}


def portfolio_vertex_id(tenant_id: str, portfolio_id: str) -> str:
    digest = hashlib.sha256(f"{tenant_id}|{portfolio_id}".encode()).hexdigest()[:24]
    return f"trading_account:reported:{digest}"


def party_vertex_id(kind: str, party_id: str) -> str:
    return f"entity:human:{party_id}" if kind == "human" else f"agent:{party_id}"


def platform_vertex(platform: dict[str, Any]) -> tuple[VertexType, str]:
    vtype, prefix = _GROUP_VERTEX.get(platform.get("group", ""), (VertexType.VENUE, "venue"))
    return vtype, f"{prefix}:{platform['platform_id']}"


def build_trading_mutations(
    tenant_id: str,
    obs: TradingObservation,
    observation_id: str,
    route: list[dict[str, Any]],
) -> tuple[list[Vertex], list[Edge]]:
    account = portfolio_vertex_id(tenant_id, obs.portfolio_id)
    actor = party_vertex_id(obs.actor.kind, obs.actor.id)
    owner = party_vertex_id(obs.owner.kind, obs.owner.id)
    vertices: list[Vertex] = [
        Vertex(vertex_id=account, vertex_type=VertexType.TRADING_ACCOUNT, properties={
            "tenant_id": tenant_id, "reported": "true", "execution_by_aether": "false",
        }),
    ]
    edges: list[Edge] = []

    def edge(edge_type: str, src: str, dst: str, **extra: Any) -> None:
        rel = f"rel:{edge_type}:{src}:{dst}"
        edges.append(Edge(
            edge_type=edge_type, from_vertex_id=src, to_vertex_id=dst,
            properties=build_edge_properties(
                tenant_id=tenant_id, edge_type=edge_type, from_vertex_id=src, to_vertex_id=dst,
                actor_kind=obs.actor.kind, actor_id=obs.actor.id, provenance=_PROVENANCE,
                valid_from=obs.observed_at, source_event_id=rel,
                consent_purpose="financial_activity", provenance_class="silver",
                first_observation_id=observation_id, mode=obs.mode,
                market_family=obs.market_family, **extra,
            ),
        ))

    edge(EdgeType.ACTED_ON_PORTFOLIO, actor, account, operating_mode=obs.operating_mode,
         desk_role=(obs.desk.role if obs.desk and obs.desk.role else ""))
    edge(EdgeType.OWNS_REPORTED_PORTFOLIO, owner, account)
    if obs.principal is not None:
        delegated = EdgeType.DELEGATES_TRADING_TO if obs.principal.kind == "human" else EdgeType.DELEGATED_TO
        edge(delegated, owner, actor, delegation_id=obs.delegation_id or "")
    for step in route:
        if step.get("status") != "known":
            continue
        vtype, bare = platform_vertex(step["platform"])
        vid = tenant_vertex_id(tenant_id, bare)
        vertices.append(Vertex(vertex_id=vid, vertex_type=vtype, properties={
            "platform_id": step["platform"]["platform_id"], "category": step["platform"]["category"],
        }))
        edge(EdgeType.PORTFOLIO_ROUTED_VIA, account, vid, route_role=step["role"])
    if obs.instrument is not None:
        inst = obs.instrument
        # A market's outcomes (yes / no) are different contracts, so the outcome
        # is part of the identity; otherwise opposing contracts share a vertex.
        key = ((f"{inst.market_id}:{inst.outcome}" if inst.outcome else inst.market_id) if inst.market_id
               else (f"{inst.chain_id}:{inst.address}" if inst.address else inst.symbol))
        inst_vid = tenant_vertex_id(tenant_id, f"instrument:{inst.asset_class}:{key}")
        vertices.append(Vertex(vertex_id=inst_vid, vertex_type=VertexType.INSTRUMENT,
                               properties={"asset_class": inst.asset_class}))
        edge(EdgeType.PORTFOLIO_REFERENCES_INSTRUMENT, account, inst_vid)
    wallet = obs.details.get("wallet_address")
    chain = obs.details.get("chain_id") or (obs.instrument.chain_id if obs.instrument else None)
    if wallet and chain:
        wallet_vid = tenant_vertex_id(tenant_id, f"wallet:{chain}:{wallet}")
        vertices.append(Vertex(vertex_id=wallet_vid, vertex_type=VertexType.WALLET,
                               properties={"chain_id": str(chain)}))
        edge(EdgeType.PORTFOLIO_USES_WALLET, account, wallet_vid)
    return vertices, edges
