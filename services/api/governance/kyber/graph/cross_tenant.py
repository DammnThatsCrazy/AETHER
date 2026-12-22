"""Cross-tenant entity search and inspection for Kyber operators.

Operators see every tenant's entities without stating a reason (decided in the
Kyber console design). The guarantees that make that acceptable:

* only Kyber operators holding ``kyber.graph.entities.cross_tenant.read`` reach
  it, through the same ``require_kyber_access`` decision every Kyber route
  records;
* every search and every entity view is written to the governance audit ledger
  (History) with the query or the tenant and entity viewed;
* results stay inside Kyber: this module is mounted only under ``/v1/kyber``,
  never exported to a tenant surface, and never written back into any tenant's
  data.

Search is a bounded scan of graph vertices (``scan_limit``); a cut scan is
reported as ``truncated`` with the number scanned, never as "no match".
"""

from __future__ import annotations

from typing import Any, Optional

from shared.graph.graph import tenant_of
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.kyber.graph.cross_tenant")

CROSS_TENANT_CAPABILITY = "kyber.graph.entities.cross_tenant.read"
DEFAULT_SCAN_LIMIT = 5000
MAX_RESULTS = 100
#: Properties searched and shown, in display priority.
_NAME_KEYS = ("display_name", "name", "email", "external_id", "title", "handle", "wallet_address")


def _properties(vertex: Any) -> dict[str, Any]:
    props = getattr(vertex, "properties", None)
    return dict(props) if isinstance(props, dict) else {}


def _display(vertex: Any) -> Optional[str]:
    props = _properties(vertex)
    for key in _NAME_KEYS:
        if props.get(key):
            return str(props[key])
    return None


def _view(vertex: Any, *, matched_on: Optional[str] = None) -> dict[str, Any]:
    props = _properties(vertex)
    return {
        "tenant_id": tenant_of(props),
        "vertex_id": getattr(vertex, "vertex_id", None),
        "vertex_type": getattr(vertex, "vertex_type", None),
        "display": _display(vertex),
        "matched_on": matched_on,
        "created_at": getattr(vertex, "created_at", None),
    }


async def search_entities(graph: Any, query: str, *, tenant_ids: list[str], limit: int = 25,
                          scan_limit: int = DEFAULT_SCAN_LIMIT) -> dict[str, Any]:
    """Entities whose id or a name-like property contains ``query``, across tenants.

    Every read is scoped to one tenant (``get_vertices_for_tenant``), walked in
    the order given, so the cap bounds each tenant's own rows and no tenant's
    entities are silently cut by another tenant sorting first. ``scan_limit``
    bounds the total vertices read; a cut walk is reported as ``truncated``.
    """
    needle = query.strip().lower()
    limit = max(1, min(int(limit), MAX_RESULTS))
    results: list[dict[str, Any]] = []
    tenants: set[str] = set()
    scanned = 0
    truncated = False
    for tenant_id in tenant_ids:
        if len(results) >= limit:
            break
        remaining = scan_limit - scanned
        if remaining <= 0:
            truncated = True
            break
        vertices = list(await graph.get_vertices_for_tenant(tenant_id, limit=remaining + 1))
        if len(vertices) > remaining:
            truncated = True
            vertices = vertices[:remaining]
        scanned += len(vertices)
        for vertex in vertices:
            props = _properties(vertex)
            if tenant_of(props) != tenant_id:
                continue
            matched = None
            if needle in str(getattr(vertex, "vertex_id", "")).lower():
                matched = "vertex_id"
            else:
                for key in _NAME_KEYS:
                    if props.get(key) and needle in str(props[key]).lower():
                        matched = key
                        break
            if matched:
                results.append(_view(vertex, matched_on=matched))
                tenants.add(tenant_id)
                if len(results) >= limit:
                    break
    metrics.increment("kyber_cross_tenant_entity_searches_total")
    return {
        "query": query,
        "results": results,
        "result_count": len(results),
        "tenant_count": len(tenants),
        "tenants_searched": len(tenant_ids),
        "scanned": scanned,
        "truncated": truncated,
    }


async def entity_view(graph: Any, tenant_id: str, vertex_id: str) -> dict[str, Any]:
    """One tenant's entity and its direct neighbours, for an operator."""
    vertex = await graph.get_vertex_for_tenant(tenant_id, vertex_id)
    if vertex is None:
        return {"found": False, "tenant_id": tenant_id, "vertex_id": vertex_id}
    neighbors = []
    try:
        for neighbor in list(await graph.get_neighbors(vertex_id))[:50]:
            if tenant_of(_properties(neighbor)) == tenant_id:
                neighbors.append(_view(neighbor))
    except Exception as exc:  # noqa: BLE001 - neighbours are best-effort context
        logger.warning("kyber: neighbours unavailable for %s: %s", vertex_id, type(exc).__name__)
    metrics.increment("kyber_cross_tenant_entity_views_total")
    return {"found": True, **_view(vertex), "properties": _properties(vertex), "neighbors": neighbors}


async def record_history(request: Any, *, action: str, tenant_id: Optional[str],
                         resource_id: Optional[str], metadata: dict[str, Any]) -> None:
    """Write the view to History (the governance audit ledger)."""
    from governance.security.audit_ledger import audit_ledger

    from governance.kyber.access.dependencies import current_kyber_context

    context = current_kyber_context(request)
    operator = (getattr(context, "operator_id", None)
                or getattr(getattr(request.state, "tenant", None), "user_id", None) or "unknown")
    await audit_ledger.record(
        actor_id=str(operator),
        actor_type="olympus_operator",
        event_type=f"kyber.cross_tenant_entity.{action}",
        resource_type="tenant_entity",
        action="read",
        outcome="allowed",
        tenant_id=tenant_id,
        resource_id=resource_id,
        metadata=metadata,
    )
