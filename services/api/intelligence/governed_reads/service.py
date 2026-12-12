"""Governed intelligence reads (WO-09).

Five tenant reads over existing authorities, each answering with its own state
and limitations rather than a silent empty list:

* **source health**: every SDK app (readiness chain) and provider connection,
  with its state and last evidence time;
* **connection detail**: one provider connection with its health report;
  credential references and configuration values are never returned;
* **coverage gaps**: per product 360 surface, the required slots missing and
  the authorities that could not be measured, plus blocked readiness stages;
* **lineage traversal**: an agent's ancestors and direct children from the
  persisted lineage fold, with the fold's disclosure;
* **graph changes**: the mutation ledger rows for one graph subject (offset,
  kind, edge, times), structure only: no fact payload properties.

A read is "governed" because the route authorizes it per request, records (or,
in ``enforce``, applies) the Effective Rights Resolver decision through
:func:`tenancy.rights_authority.projection_shadow.govern_read`, and is a named
Access Kit capability, audited when an agent calls it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

MAX_CONNECTIONS = 200
MAX_CHANGES = 200
_CONNECTION_FIELDS = ("connection_id", "provider_identity", "display_name", "state", "selected_accounts",
                      "created_at", "updated_at", "last_verified_at", "last_successful_sync_at")
_CHANGE_FIELDS = ("mutation_id", "ledger_offset", "aggregate_type", "aggregate_id", "operation",
                  "actor_kind", "subject_kind", "subject_id", "valid_from", "valid_to", "recorded_at",
                  "superseded_at", "source_event_id", "reason_code", "causality_class")
#: Structural keys copied from a version payload; fact properties never are.
_STRUCTURE_KEYS = ("edge_type", "vertex_type", "from_vertex_id", "to_vertex_id", "from_id", "to_id")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _state_value(value: Any) -> Any:
    return getattr(value, "value", value)


def _public_connection(connection: Any) -> dict[str, Any]:
    data = connection.model_dump() if hasattr(connection, "model_dump") else dict(connection or {})
    out = {k: _state_value(data.get(k)) for k in _CONNECTION_FIELDS if k in data}
    out["config_keys"] = sorted((data.get("config") or {}).keys())
    return out


async def _readiness(tenant_id: str) -> dict[str, Any]:
    from tenancy.activation.readiness import build_readiness, default_sources

    return await build_readiness(tenant_id, default_sources())


async def _connections(tenant_id: str) -> list[Any]:
    from connectors.provider_runtime.connection import ProviderConnectionRepository

    return await ProviderConnectionRepository().list_for_tenant(tenant_id, limit=MAX_CONNECTIONS + 1)


async def source_health(
    tenant_id: str, *,
    readiness: Optional[Callable[[str], Awaitable[dict[str, Any]]]] = None,
    connections: Optional[Callable[[str], Awaitable[list[Any]]]] = None,
) -> dict[str, Any]:
    limitations: list[str] = []
    try:
        chain = await (readiness or _readiness)(tenant_id)
    except Exception as exc:  # noqa: BLE001 - reported, never hidden
        chain, _ = {}, limitations.append(f"readiness_unavailable:{type(exc).__name__}")
    try:
        rows = list(await (connections or _connections)(tenant_id))
    except Exception as exc:  # noqa: BLE001
        rows, _ = [], limitations.append(f"provider_connections_unavailable:{type(exc).__name__}")
    if len(rows) > MAX_CONNECTIONS:
        rows, _ = rows[:MAX_CONNECTIONS], limitations.append("provider_connections_truncated")
    sources = [{"kind": "sdk_app", "id": app.get("sdk_id"), "platform": app.get("platform"),
                "state": app.get("status"), "last_evidence_at": app.get("last_heartbeat")}
               for app in chain.get("apps") or []]
    sources += [{"kind": "provider_connection", "id": c.get("connection_id"),
                 "provider": c.get("provider_identity"), "state": c.get("state"),
                 "last_evidence_at": c.get("last_successful_sync_at") or c.get("last_verified_at")}
                for c in (_public_connection(r) for r in rows)]
    unhealthy = [s for s in sources if str(s.get("state")) not in {"healthy", "active", "connected", "ready"}]
    return {
        "read": "source_health", "tenant_id": tenant_id, "generated_at": _now(),
        "state": "degraded" if limitations else ("empty" if not sources else "available"),
        "sources": sources, "not_healthy": len(unhealthy),
        "blocking_reasons": list(chain.get("blocking_reasons") or []),
        "limitations": limitations,
    }


async def connection_detail(
    tenant_id: str, connection_id: str, *,
    find: Optional[Callable[[str], Awaitable[Any]]] = None,
    health: Optional[Callable[[Any], Awaitable[Any]]] = None,
) -> Optional[dict[str, Any]]:
    """``None`` when the connection does not exist for this tenant (a 404)."""
    if find is None:
        from connectors.provider_runtime.connection import ProviderConnectionRepository

        find = ProviderConnectionRepository().find
    connection = await find(connection_id)
    if connection is None or getattr(connection, "tenant_id", None) != tenant_id:
        return None
    limitations: list[str] = []
    report: Any = None
    try:
        if health is None:
            from connectors.provider_runtime.routes import _get_health_engine

            health = _get_health_engine().report
        report = await health(connection)
        report = report.model_dump() if hasattr(report, "model_dump") else report
    except Exception as exc:  # noqa: BLE001
        limitations.append(f"health_unavailable:{type(exc).__name__}")
    return {
        "read": "connection_detail", "tenant_id": tenant_id, "generated_at": _now(),
        "state": "degraded" if limitations else "available",
        "connection": _public_connection(connection), "health": report, "limitations": limitations,
    }


async def coverage_gaps(
    tenant_id: str, *, readiness: Optional[Callable[[str], Awaitable[dict[str, Any]]]] = None,
) -> dict[str, Any]:
    try:
        chain = await (readiness or _readiness)(tenant_id)
    except Exception as exc:  # noqa: BLE001
        return {"read": "coverage_gaps", "tenant_id": tenant_id, "generated_at": _now(),
                "state": "degraded", "surfaces": [], "stages": [],
                "limitations": [f"readiness_unavailable:{type(exc).__name__}"]}
    surfaces = [
        {"surface_id": s.get("id"), "state": s.get("state"),
         "missing_required_slots": list(s.get("missing_required_slots") or []),
         "unmeasured_authorities": list(s.get("unmeasured_authorities") or []),
         "blocking_reason": s.get("blocking_reason")}
        for s in chain.get("surfaces") or []
        if s.get("missing_required_slots") or s.get("unmeasured_authorities") or s.get("state") != "ready"
    ]
    stages = [{"stage": st.get("id"), "state": st.get("state"), "blocking_reason": st.get("blocking_reason")}
              for st in chain.get("stages") or [] if st.get("state") != "ready"]
    return {
        "read": "coverage_gaps", "tenant_id": tenant_id, "generated_at": _now(),
        "state": "available" if (surfaces or stages) else "empty",
        "surfaces": surfaces, "stages": stages,
        "blocking_reasons": list(chain.get("blocking_reasons") or []), "limitations": [],
    }


async def lineage_traversal(tenant_id: str, agent_id: str, *, service: Any = None,
                            child_limit: int = 50) -> dict[str, Any]:
    if service is None:
        from actions.agent_lineage.service import get_service

        service = await get_service()
    node = await service.repo.node(tenant_id, agent_id)
    if node is None:
        return {"read": "lineage_traversal", "tenant_id": tenant_id, "generated_at": _now(),
                "agent_id": agent_id, "state": "unknown", "ancestors": [], "children": [],
                "limitations": ["agent_not_in_lineage_projection"]}
    ancestors = await service.ancestors(tenant_id, agent_id)
    children = await service.repo.children(tenant_id, agent_id, None, child_limit + 1)
    limitations = ["children_truncated"] if len(children) > child_limit else []
    if node.get("lineage_status") not in (None, "complete"):
        limitations.append(f"lineage_status:{node.get('lineage_status')}")
    return {
        "read": "lineage_traversal", "tenant_id": tenant_id, "generated_at": _now(),
        "agent_id": agent_id, "state": "degraded" if limitations else "available",
        "node": {k: v for k, v in node.items() if k != "path"},
        "ancestors": ancestors.get("items", []),
        "children": [{k: v for k, v in c.items() if k != "path"} for c in children[:child_limit]],
        "disclosure": ancestors.get("disclosure"), "limitations": limitations,
    }


async def graph_changes(tenant_id: str, subject_id: str, *, since_offset: Optional[int] = None,
                        limit: int = 50, ledger: Any = None) -> dict[str, Any]:
    limit = max(1, min(int(limit), MAX_CHANGES))
    if ledger is None:
        from repositories.graph_mutation_ledger import GraphMutationLedgerRepository

        ledger = GraphMutationLedgerRepository()
    try:
        # The subject's own node mutations and every edge touching it at either
        # endpoint (an edge's aggregate id is ``edge_type:from:to``).
        rows = await ledger.list_records(tenant_id, touching_vertex=subject_id, limit=limit + 1,
                                         since_offset=since_offset)
    except Exception as exc:  # noqa: BLE001
        return {"read": "graph_changes", "tenant_id": tenant_id, "generated_at": _now(),
                "subject_id": subject_id, "state": "degraded", "changes": [],
                "limitations": [f"ledger_unavailable:{type(exc).__name__}"]}
    page = rows[:limit]
    from shared.graph.graph import communication_graph_access

    # Edges projected from agent communication (and shared-resource vertices)
    # need ``agent_behavior``, as on every other graph read: without it their
    # ledger rows, which name both ends and the observation, are left out.
    hide_communication = not communication_graph_access()
    changes = []
    withheld = 0
    for row in page:
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        if hide_communication and _is_communication_change(payload):
            withheld += 1
            continue
        change = {k: row.get(k) for k in _CHANGE_FIELDS if row.get(k) is not None}
        structure = {k: payload[k] for k in _STRUCTURE_KEYS if isinstance(payload.get(k), (str, int))}
        if structure:
            change["structure"] = structure
        changes.append(change)
    return {
        "read": "graph_changes", "tenant_id": tenant_id, "generated_at": _now(),
        "subject_id": subject_id, "state": "available" if changes else "empty",
        "changes": changes,
        "next_since_offset": page[-1].get("ledger_offset") if len(rows) > limit and page else None,
        "limitations": ["structure_only_no_payloads"]
        + (["agent_communication_withheld"] if withheld else []),
    }


def _is_communication_change(payload: dict[str, Any]) -> bool:
    from shared.graph.graph import COMMUNICATION_PROVENANCE, VertexType

    props = payload.get("properties") if isinstance(payload.get("properties"), dict) else {}
    return (props.get("provenance") == COMMUNICATION_PROVENANCE
            or payload.get("provenance") == COMMUNICATION_PROVENANCE
            or payload.get("vertex_type") == VertexType.SHARED_RESOURCE)


__all__ = ["connection_detail", "coverage_gaps", "graph_changes", "lineage_traversal", "source_health"]
