"""What a surface's location means: one shared declaration for every consumer.

Profile, Geographic360, the place dashboard, cluster geography, graph overlays
and exploration all answer "where", from different evidence. Each attaches a
``location_basis`` built here, so a reader can tell canonical location facts
from untyped graph properties or rollups, which roles were counted,
and how one place per subject was chosen. Two figures are comparable only when
their bases match.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

#: Canonical location facts written by the location authority (``locations``).
SOURCE_LOCATION_FACTS = "location_facts"
#: Country/region properties on graph nodes: no role, source or time is known.
SOURCE_GRAPH_NODE_PROPERTY = "graph_node_property"
#: The Gold ``location_history`` rollup: city rows classified by a producer
#: outside this service, with no location role.
SOURCE_GOLD_LOCATION_ROLLUP = "gold_location_history"

#: One place per subject: highest role priority, then most recent observation.
SELECTION_PRIMARY = "canonical_role_priority_then_observation_time"
#: Only facts of one requested role.
SELECTION_ROLE_FILTER = "single_role_filter"
#: Every association counted, so one subject can be in several places.
SELECTION_ALL_ASSOCIATIONS = "every_association"
#: Whatever value the property holds; nothing was chosen.
SELECTION_AS_STORED = "property_as_stored"
#: The rollup's own ``classification`` (e.g. ``primary``), as the rollup set it.
SELECTION_ROLLUP_CLASSIFICATION = "rollup_classification"

# Which roles best answer "where is the subject" when picking a primary.
ROLE_PRIORITY: dict[str, int] = {
    "primary_residence": 10,
    "likely_residence": 9,
    "declared_address": 8,
    "shipping_address": 7,
    "billing_address": 7,
    "organization_registered": 6,
    "workplace": 5,
    "agent_execution_region": 5,
    "observed_presence": 4,
    "commercial_destination": 3,
    "venue_association": 3,
    "trip_destination": 2,
    "network_egress": 1,
}


def _observed_key(row: Mapping[str, Any]) -> str:
    value = row.get("observed_at") or row.get("valid_from") or ""
    return str(value)


def primary_fact(rows: Iterable[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The primary fact among one subject's rows (:data:`SELECTION_PRIMARY`)."""
    pool = list(rows)
    if not pool:
        return None
    return max(pool, key=lambda r: (ROLE_PRIORITY.get(str(r.get("role") or ""), 0), _observed_key(r)))


def location_basis(
    source: str,
    *,
    selection: str,
    roles: Optional[Iterable[str]] = None,
    note: Optional[str] = None,
) -> dict[str, Any]:
    """The ``location_basis`` block a surface returns with its places.

    ``roles`` is ``None`` when the source carries no role (a graph property);
    an empty list means no located subject was read.
    """
    role_list = None if roles is None else sorted({r for r in roles if r})
    basis: dict[str, Any] = {
        "source": source,
        "selection": selection,
        "roles": role_list,
        "roles_known": role_list is not None,
        "roles_mixed": bool(role_list) and len(role_list) > 1,
        "current_presence_asserted": False,
        "authoritative_surface": "geographic360",
    }
    if note:
        basis["note"] = note
    return basis


__all__ = [
    "ROLE_PRIORITY",
    "SELECTION_ALL_ASSOCIATIONS",
    "SELECTION_AS_STORED",
    "SELECTION_PRIMARY",
    "SELECTION_ROLE_FILTER",
    "SELECTION_ROLLUP_CLASSIFICATION",
    "SOURCE_GOLD_LOCATION_ROLLUP",
    "SOURCE_GRAPH_NODE_PROPERTY",
    "SOURCE_LOCATION_FACTS",
    "location_basis",
    "primary_fact",
]
