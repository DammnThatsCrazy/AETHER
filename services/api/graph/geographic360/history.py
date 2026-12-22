"""Geographic 360 "as of": where the graph said a subject was at τ (C3).

Geographic 360 composes on the historical state Temporal 360 selects; it owns
no knowledge-time engine. For an ``as_of`` request the subject's location edges
(``LOCATED_AT`` / ``UNDER_JURISDICTION``) are reconstructed from the mutation
ledger by :meth:`GraphHistoryReplay.subject_state` and mapped onto the same
stored-fact shape the current reader uses, so render caps and suppression apply
identically. An erased location keeps its structure and renders ``suppressed``.
"""

from __future__ import annotations

from typing import Any, Optional

LOCATION_EDGE_TYPES = frozenset({"LOCATED_AT", "UNDER_JURISDICTION"})


def _live(edge: Any) -> bool:
    revoked = (edge.properties or {}).get("revoked")
    return not (revoked is True or str(revoked).lower() == "true")


async def historical_view(
    tenant_id: str,
    subject_kind: str,
    subject_id: str,
    as_of: str,
    *,
    replay: Any = None,
    graph_client: Any = None,
):
    """A :class:`GeographicView` reconstructed from graph history at ``as_of``."""
    from graph.geographic360.provider import (
        GeographicPosture,
        GeographicView,
        STATE_SUPPRESSED,
        _row_from_stored_fact,
    )
    from graph.temporal360.history_replay import GraphHistoryReplay, REDACTION_POLICY
    from shared.graph.graph import get_graph_client

    replay = replay or GraphHistoryReplay()
    client = graph_client or get_graph_client()
    state = await replay.subject_state(tenant_id, subject_id, as_of=as_of)
    edges = [
        e for e in state.state.edges
        if e.from_vertex_id == subject_id and e.edge_type in LOCATION_EDGE_TYPES and _live(e)
    ]
    if not edges:
        return GeographicView(
            kind=subject_kind, id=subject_id, posture=None,
            missing_reason="graph history records no location for this subject as of the instant",
        )
    stored_rows: list[dict] = []
    for edge in edges:
        props = dict(edge.properties or {})
        region_vertex = await client.get_vertex(edge.to_vertex_id)
        place = dict(region_vertex.properties or {}) if region_vertex is not None else {}
        erased = props.get("redacted") == REDACTION_POLICY
        target = {
            "region_id": edge.to_vertex_id,
            "region_type": place.get("region_type") or props.get("region_type"),
            "name": place.get("name"),
            "country_code": place.get("country_code"),
            "parent_region_id": place.get("parent_region_id"),
            "geo_reference": place.get("geo_reference"),
        }
        row: dict[str, Any] = {
            "location_id": f"history:{edge.edge_type}:{edge.to_vertex_id}",
            "role": props.get("location_role") or "observed_presence",
            "precision_class": props.get("precision_class") or "country",
            "precision_state": STATE_SUPPRESSED if erased else (props.get("precision_state") or "full"),
            "observed_at": props.get("valid_from") or props.get("created_at"),
            "valid_from": props.get("valid_from"),
            "provider": "graph_history",
            "evidence_refs": props.get("evidence_refs") or [],
        }
        if edge.edge_type == "LOCATED_AT":
            row["region"] = target
        else:
            row["jurisdiction"] = {"jurisdiction_id": edge.to_vertex_id,
                                   "name": place.get("name"), "kind": place.get("kind")}
        stored_rows.append(row)
    facts = tuple(_row_from_stored_fact(r) for r in stored_rows)
    return GeographicView(
        kind=subject_kind, id=subject_id, missing_reason=None,
        posture=GeographicPosture(subject_type=subject_kind, subject_id=subject_id, facts=facts),
    )


def as_of_anchor(request: Any) -> Optional[str]:
    """The knowledge instant an ``as_of`` request names, if any."""
    time_range = getattr(request, "timeRange", None)
    anchor = getattr(time_range, "from_", None) if time_range is not None else None
    return anchor or getattr(request, "asOf", None)


__all__ = ["LOCATION_EDGE_TYPES", "as_of_anchor", "historical_view"]
