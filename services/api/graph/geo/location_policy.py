"""Tenant location policy: what may become a location fact, and how coarse (C3).

Decisions (contextual truth convergence plan, 2026-11-23):

* **Nothing is written unless explicitly allowed.** A location fact is recorded
  only when the tenant has enabled that source in its location policy AND the
  subject holds a granted ``location`` consent (the registry purpose that always
  requires explicit opt-in). Absent either, the observation is dropped and the
  decision says why.
* **The graph holds country / region / city only.** :func:`coarsen_for_graph`
  removes coordinates, coarse cells and named places before anything reaches
  the governed graph, whatever the permissions.
* **Finer detail stays in the location store**, and only when the tenant has
  opted in (``fine_detail_enabled``). It is shown only to a viewer holding
  ``location:fine_read`` (tenant admins hold every permission). Otherwise the
  stored fact is coarsened too, and the fine value is never persisted.
* **Place buckets below a minimum group size are suppressed.** The floor depends
  on how sensitive the role is, and rises with tenant size; tenants may raise
  it but never lower it (:func:`suppression_threshold`).
"""

from __future__ import annotations

import math
from typing import Any, Optional

from pydantic import BaseModel, Field

from repositories.repos import BaseRepository
from shared.geo.models import LocationFact

# The producers allowed to write location facts. ``agent_execution`` writes
# only agent subjects (a registered deployment's network place), never a
# person's location.
SOURCE_NETWORK_EGRESS = "network_egress"
SOURCE_COMMERCE_ADDRESS = "commerce_address"
SOURCE_CONTEXT_CAPSULE = "context_capsule"
SOURCE_DECLARED_ADDRESS = "declared_address"
SOURCE_AGENT_EXECUTION = "agent_execution"
LOCATION_SOURCES: tuple[str, ...] = (
    SOURCE_NETWORK_EGRESS,
    SOURCE_COMMERCE_ADDRESS,
    SOURCE_CONTEXT_CAPSULE,
    SOURCE_DECLARED_ADDRESS,
    SOURCE_AGENT_EXECUTION,
)

LOCATION_CONSENT_PURPOSE = "location"
FINE_DETAIL_PERMISSION = "location:fine_read"

# Precision the graph may ever carry.
GRAPH_PRECISION_CLASSES = ("country", "region", "city")
GRAPH_REGION_TYPES = frozenset({"continent", "country", "admin_region", "admin_subregion",
                                "metro_area", "city"})

# Minimum group size floors by role sensitivity.
_K_FLOOR_EGRESS = 5
_K_FLOOR_COMMERCE = 10
_K_FLOOR_RESIDENCE = 20
K_FLOOR_BY_ROLE: dict[str, int] = {
    "network_egress": _K_FLOOR_EGRESS,
    "agent_execution_region": _K_FLOOR_EGRESS,
    "observed_presence": _K_FLOOR_COMMERCE,
    "shipping_address": _K_FLOOR_COMMERCE,
    "billing_address": _K_FLOOR_COMMERCE,
    "commercial_destination": _K_FLOOR_COMMERCE,
    "venue_association": _K_FLOOR_COMMERCE,
    "trip_destination": _K_FLOOR_COMMERCE,
    "organization_registered": _K_FLOOR_COMMERCE,
    "workplace": _K_FLOOR_RESIDENCE,
    "likely_residence": _K_FLOOR_RESIDENCE,
    "primary_residence": _K_FLOOR_RESIDENCE,
    "declared_address": _K_FLOOR_RESIDENCE,
}
K_DEFAULT_FLOOR = _K_FLOOR_COMMERCE
K_SIZE_FRACTION = 0.001  # k rises by ~0.1% of the tenant's subjects
K_CAP = 25


class TenantLocationPolicy(BaseModel):
    """A tenant's explicit location choices (default: nothing enabled)."""

    tenant_id: str
    enabled_sources: list[str] = Field(default_factory=list)
    fine_detail_enabled: bool = False
    # Per-role minimum group size raises; values below the floor are ignored.
    suppression_k: dict[str, int] = Field(default_factory=dict)
    updated_by: Optional[str] = None
    updated_at: Optional[str] = None


class TenantLocationPolicyRepository(BaseRepository):
    """One row per tenant (table ``tenant_location_policies``)."""

    def __init__(self) -> None:
        super().__init__("tenant_location_policies")

    async def for_tenant(self, tenant_id: str) -> TenantLocationPolicy:
        row = await self.find_by_id(tenant_id)
        if not row:
            return TenantLocationPolicy(tenant_id=tenant_id)
        return TenantLocationPolicy.model_validate(
            {k: v for k, v in row.items() if k in TenantLocationPolicy.model_fields}
        )

    async def save(self, policy: TenantLocationPolicy) -> TenantLocationPolicy:
        data = policy.model_dump()
        if await self.find_by_id(policy.tenant_id):
            await self.update(policy.tenant_id, data)
        else:
            await self.insert(policy.tenant_id, data)
        return policy


def validate_policy(policy: TenantLocationPolicy) -> list[str]:
    """Reasons a policy is invalid (empty when valid)."""
    problems = [f"unknown source {s!r}" for s in policy.enabled_sources if s not in LOCATION_SOURCES]
    for role, k in policy.suppression_k.items():
        if role not in K_FLOOR_BY_ROLE:
            problems.append(f"unknown role {role!r}")
        elif not isinstance(k, int) or k > 1000:
            problems.append(f"suppression_k for {role!r} must be an integer up to 1000")
    return problems


def suppression_threshold(
    role: Optional[str],
    tenant_subjects: int,
    policy: Optional[TenantLocationPolicy] = None,
) -> int:
    """Minimum distinct subjects a place bucket needs before it is shown.

    ``max(role floor, min(cap, ceil(0.1% of tenant subjects)))``, then raised to
    the tenant's own setting when that is higher. Never below the role floor.
    """
    floor = K_FLOOR_BY_ROLE.get(role or "", K_DEFAULT_FLOOR)
    scaled = min(K_CAP, math.ceil(max(0, tenant_subjects) * K_SIZE_FRACTION))
    k = max(floor, scaled)
    if policy is not None:
        k = max(k, int(policy.suppression_k.get(role or "", 0) or 0))
    return k


def suppress_buckets(
    counts: dict[str, int],
    *,
    role: Optional[str],
    tenant_subjects: int,
    policy: Optional[TenantLocationPolicy] = None,
) -> dict[str, Any]:
    """Apply the threshold: buckets below k read ``suppressed``, never zero."""
    k = suppression_threshold(role, tenant_subjects, policy)
    shown = {key: n for key, n in counts.items() if n >= k}
    hidden = sorted(key for key, n in counts.items() if n < k)
    return {
        "k": k,
        "buckets": [{"key": key, "subjects": n} for key, n in sorted(shown.items())],
        "suppressed": [{"key": key, "subjects": "suppressed"} for key in hidden],
    }


def _is_fine(fact: LocationFact) -> bool:
    return (
        fact.precision_class not in GRAPH_PRECISION_CLASSES
        or fact.coordinate is not None
        or bool(fact.coarse_cell)
        or fact.place is not None
    )


def coarsen(fact: LocationFact) -> LocationFact:
    """The country / region / city view of a fact (no coordinate, cell or place).

    A fact whose only resolution was a place or coordinate keeps the place's
    country as a country-level fact; one with nothing coarse left is ``suppressed``.
    """
    if not _is_fine(fact):
        return fact
    precision = fact.precision_class if fact.precision_class in GRAPH_PRECISION_CLASSES else None
    region = fact.region
    if region is not None and region.region_type not in GRAPH_REGION_TYPES:
        region = None
    if precision is None:
        if region is not None:
            precision = {"country": "country", "city": "city", "metro_area": "city"}.get(
                region.region_type, "region")
        elif fact.place is not None and fact.place.country_code:
            precision = "country"
        else:
            precision = "country"
    update: dict[str, Any] = {
        "coordinate": None,
        "coarse_cell": None,
        "place": None,
        "region": region,
        "precision_class": precision,
        "precision_state": "precision_reduced",
    }
    if region is None and fact.jurisdiction is None:
        update["precision_state"] = "suppressed"
    return fact.model_copy(update=update)


coarsen_for_graph = coarsen


__all__ = [
    "FINE_DETAIL_PERMISSION",
    "GRAPH_PRECISION_CLASSES",
    "K_FLOOR_BY_ROLE",
    "LOCATION_CONSENT_PURPOSE",
    "LOCATION_SOURCES",
    "SOURCE_COMMERCE_ADDRESS",
    "SOURCE_CONTEXT_CAPSULE",
    "SOURCE_DECLARED_ADDRESS",
    "SOURCE_NETWORK_EGRESS",
    "TenantLocationPolicy",
    "TenantLocationPolicyRepository",
    "coarsen",
    "coarsen_for_graph",
    "suppress_buckets",
    "suppression_threshold",
    "validate_policy",
]
