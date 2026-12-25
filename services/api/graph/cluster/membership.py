"""Who is, or was, in a cluster: one answer for every cluster route.

A member is an entity of the tenant with a ``MEMBER_OF_CLUSTER`` or ``MEMBER_OF`` link to the cluster, in either
direction. The graph keeps a link after it ends, with the times it was recorded and ended, so the same read answers for
any moment and agrees with the replayed mutation ledger. Members are ordered by ID and a page goes on after the last
ID as of the same moment, so a change between two pages neither repeats nor drops anybody.
"""
from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from shared.common.common import BadRequestError
from shared.graph.graph import Edge, EdgeType, GraphClient, Vertex, tenant_of
from shared.temporal.instant import coerce_utc_lenient

#: Links that make an entity a member of a cluster.
MEMBER_EDGE_TYPES = frozenset({EdgeType.MEMBER_OF_CLUSTER, EdgeType.MEMBER_OF})
#: Vertices read with one query.
BATCH = 1000
_OVER = frozenset({"left", "expired"})


@dataclass(frozen=True)
class Member:
    vertex: Vertex
    links: list[Edge]


@dataclass(frozen=True)
class Membership:
    members: list[Member]
    as_of: datetime
    #: Links that led to no vertex this tenant may see: another tenant's, or one that no longer exists.
    unresolved: int

    @property
    def vertices(self) -> list[Vertex]:
        return [member.vertex for member in self.members]


def _at(value: Any) -> Optional[datetime]:
    return coerce_utc_lenient(value) if value else None


def _recorded(edge: Edge) -> Any:
    return edge.properties.get("recorded_at") or edge.created_at


def _holds(edge: Edge, tenant_id: str, at: datetime) -> bool:
    said = edge.properties
    if edge.edge_type not in MEMBER_EDGE_TYPES or tenant_of(said) not in (None, "", tenant_id):
        return False
    recorded, ended = _at(_recorded(edge)), _at(said.get("revoked_at"))
    if recorded is not None and recorded > at:
        return False
    if str(said.get("revoked", "")).lower() in ("true", "1") and (ended is None or ended <= at):
        return False
    starts, ends = _at(said.get("valid_from")), _at(said.get("valid_to"))
    return said.get("membership_state") not in _OVER and not (starts and starts > at) and not (ends and ends <= at)


async def members_of(graph: GraphClient, tenant_id: str, cluster_id: str, cluster_types: frozenset[str],
                     as_of: Optional[datetime] = None) -> Membership:
    """The members at one moment, now if none is given. ``cluster_types`` are the vertices that are groups themselves."""
    at = as_of or datetime.now(timezone.utc)
    links: dict[str, list[Edge]] = {}
    for edge in await graph.get_edges(cluster_id, direction="both", include_revoked=True):
        if _holds(edge, tenant_id, at):
            links.setdefault(edge.from_vertex_id if edge.to_vertex_id == cluster_id else edge.to_vertex_id, []).append(edge)
    ids = sorted(links)
    found: dict[str, Vertex] = {}
    for start in range(0, len(ids), BATCH):
        found.update((v.vertex_id, v) for v in await graph.get_vertices_by_ids(tenant_id, ids[start:start + BATCH]))
    return Membership(
        members=[Member(found[ref], sorted(links[ref], key=lambda e: (e.edge_type, str(_recorded(e)))))
                 for ref in ids if ref in found and found[ref].vertex_type not in cluster_types],
        as_of=at, unresolved=len(ids) - len(found))


def describe_link(edge: Edge) -> dict[str, Any]:
    """Where one link came from. What was not recorded is null."""
    said = edge.properties
    return {
        "predicate": edge.edge_type, "source": said.get("source_namespace") or said.get("source"),
        "basis": said.get("membership_basis"), "definition_version": said.get("definition_version"),
        "model_version": said.get("model_version"), "purpose": said.get("consent_purpose"),
        "source_event_id": said.get("source_event_id"), "confidence": confidence_of(edge),
        "valid_from": said.get("valid_from"), "valid_to": said.get("valid_to"), "recorded_at": _recorded(edge),
    }


def confidence_of(edge: Edge) -> Optional[float]:
    said = edge.properties.get("confidence")
    try:
        return None if said is None or isinstance(said, bool) else float(said)
    except (TypeError, ValueError):
        return None


def moment(as_of: Optional[str]) -> Optional[datetime]:
    if as_of is None:
        return None
    at = coerce_utc_lenient(as_of)
    if at is None:
        raise BadRequestError("as_of must be an ISO-8601 instant")
    return at


def position(cluster_id: str, after: str, at: datetime) -> str:
    return base64.urlsafe_b64encode(json.dumps([cluster_id, after, at.isoformat()]).encode()).decode()


def read_position(cluster_id: str, cursor: str) -> tuple[str, datetime]:
    """The last member already shown and the moment of the list. Anything else is refused, not started over."""
    try:
        cluster, after, at = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        at = coerce_utc_lenient(at)
    except (binascii.Error, UnicodeError, ValueError, TypeError):
        raise BadRequestError("this cursor cannot be read") from None
    if cluster != cluster_id or not isinstance(after, str) or at is None:
        raise BadRequestError("this cursor belongs to another list")
    return after, at
