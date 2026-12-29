"""Bounded, source-reported financial activity for the two agent ingestion paths."""
from __future__ import annotations

import re

from actions.agentic_observability.models import ObservationProvider
from graph.web3.seed import CHAIN_SEED
from shared.graph.edge_properties import build_edge_properties, make_edge_idempotency_key
from shared.graph.graph import Edge, EdgeType, Vertex, VertexType

_ACTIVITIES = {
    "agent_activity_observed": "Activity",
    "agentic_account_observed": "Account",
    "agentic_account_connected_observed": "Connection",
    "agentic_account_disconnected_observed": "Disconnection",
    "agent_trade_order_observed": "Order",
    "agent_trade_intent_observed": "Trade intent",
    "agent_trade_fill_observed": "Fill",
    "agent_trade_rejection_observed": "Trade rejection",
    "agent_position_observed": "Position",
    "agent_portfolio_snapshot_observed": "Portfolio",
    "agent_mcp_connection_observed": "MCP connection",
    "agent_tool_invocation_observed": "Tool invocation",
}
_ACTIVITY_NAMES = {
    "funding": "Funding",
    "erc20_transfer": "ERC-20 transfer",
    "spl_transfer": "SPL transfer",
    "x402_requirement": "Payment requirement",
}
_RAILS = frozenset({
    "wallet", "card", "x402", "stablecoin", "onchain", "perpetuals", "exchange",
    "ach", "sepa", "wire", "lightning", "onramp", "offramp", "bridge", "brokerage",
})
_NETWORKS = {
    alias.lower(): chain["chain_id"]
    for chain in CHAIN_SEED
    for alias in (chain["chain_id"], chain["canonical_name"], *chain.get("aliases", []))
}
_NETWORKS.update({
    f"eip155:{chain['evm_chain_id']}": chain["chain_id"]
    for chain in CHAIN_SEED if chain.get("evm_chain_id")
})
_NETWORKS.update({"solana:mainnet": "solana", "solana:mainnet-beta": "solana"})


def financial_mutations(
    *, tenant_id: str, agent_id: str, event_name: str, provider: str,
    source_event_id: str, observed_at: str, rail: str | None = None,
    network: str | None = None, server_name: str | None = None,
    tool_name: str | None = None, action: str | None = None, silver: bool = False,
) -> list[Vertex | Edge]:
    """Keep source IDs, amounts, wallet addresses and arbitrary symbols off shared vertices."""
    if not tenant_id or not agent_id or not source_event_id or event_name not in _ACTIVITIES:
        return []
    try:
        feed = ObservationProvider(provider)
    except ValueError:
        return []
    if not feed.category:
        return []

    # Bound both dimensions to known values. Unrecognized text stays in the fact.
    network_id = _NETWORKS.get(network.strip().lower()) if isinstance(network, str) else None
    rail_id = rail.strip().lower() if isinstance(rail, str) else ""
    if rail_id not in _RAILS:
        rail_id = ""
    common = {"tenantId": tenant_id, "tenant_id": tenant_id, "evidence_status": "source_reported"}
    mutations: list[Vertex | Edge] = []

    def link(vertex_type: str, vertex_id: str, edge_type: str, **fields: str) -> None:
        mutations.append(Vertex(vertex_type, vertex_id, {**common, **fields}))
        props = build_edge_properties(
            tenant_id, edge_type, agent_id, vertex_id,
            actor_kind="system" if silver else "agent",
            actor_id="silver_projector" if silver else agent_id,
            provenance="silver_projector" if silver else "agentic_observability",
            provenance_class="silver" if silver else "direct",
            valid_from=observed_at, source_event_id=source_event_id,
            evidence_status="source_reported", confidence=0.9,
        )
        props["idempotency_key"] = make_edge_idempotency_key(tenant_id, edge_type, agent_id, vertex_id)
        mutations.append(Edge(edge_type, agent_id, vertex_id, props))

    dimensions = {}
    if network_id:
        dimensions["network"] = network_id
    if rail_id:
        dimensions["rail"] = rail_id
    activity_key = event_name
    activity = _ACTIVITIES[event_name]
    if event_name == "agent_activity_observed" and action in _ACTIVITY_NAMES:
        activity_key, activity = action, _ACTIVITY_NAMES[action]
    label = " · ".join(filter(None, (
        feed.display_name, activity,
        rail_id.upper() if rail_id in {"ach", "sepa", "wire"} else None,
        network_id if network_id != feed.value else None,
    )))
    link(
        VertexType.AGENT_ACTIVITY,
        f"finance:{tenant_id}:{feed.value}:{activity_key}:{rail_id}:{network_id or ''}",
        EdgeType.AGENT_TRIGGERED_ACTIVITY, kind="financial_activity",
        provider=feed.value, provider_name=feed.display_name, economic_category=feed.category,
        display_name=label, activity=activity, **dimensions,
    )

    # Only explicit MCP evidence. A listed tool on a connection is not an invocation.
    if isinstance(server_name, str) and re.fullmatch(r"[a-zA-Z0-9_. -]{1,128}", server_name) and server_name.strip():
        link(VertexType.MCP_CONNECTION, f"mcp:{tenant_id}:{server_name}",
             EdgeType.AGENT_CONNECTED_VIA_MCP, server_name=server_name, display_name=server_name)
    if (event_name == "agent_tool_invocation_observed" and isinstance(tool_name, str)
            and re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", tool_name)):
        link(VertexType.AGENT_TOOL_OBS, f"tool:{tenant_id}:{tool_name}",
             EdgeType.AGENT_USED_TOOL_OBS, tool_name=tool_name, display_name=tool_name)
    return mutations
