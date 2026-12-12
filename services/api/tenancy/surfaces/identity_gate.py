"""WO-15 identity policy input: keep identities on unlinked surfaces apart.

Before the resolver scores a merge or links aliases, it asks this gate which
candidate entities the event may join. An entity may be joined only when
``identity_link`` is allowed between the event's tenant surface and **every**
surface the entity already spans, and between those surfaces and the surfaces
of the candidates already kept. Pairs are never implied through a third
surface, so the check is pairwise over the whole joined set.

A dropped candidate is not merged and does not receive this event's aliases:
the event resolves as if that entity did not exist (a new entity, or one of
the kept candidates), and the decision records the outcome ``restricted`` with
the ledger fields from the tenant surface contract.

The gate is inactive, and the resolver behaves exactly as before, when:

* ``FEATURE_TENANT_SURFACES`` is off or the registry cannot be read;
* the event carries no assigned surface (``context.tenant_surface.id``);
* a candidate entity has no recorded surface yet (history from before the
  feature). Such a candidate is kept; the surface index fills in as events
  resolve to it.

The per-entity surface index (``identity_entity_surfaces``) holds two sets of
tenant surface ids for a canonical entity. ``tenant_surface_ids`` is observed
activity: written only when an event resolves to the entity and when a merge
folds the merged entities' activity into the survivor. Population predicates
read only this set. ``reserved_surface_ids`` is the gate's policy reservation
(below); population predicates never read it, so a reservation never makes an
entity qualify for a surface it was not active on. The gate checks the union
of both. Every write is an atomic set union (no lost update between concurrent
resolutions, no truncation), and a merge folds both sets into the survivor's,
so a later gate check sees every surface the joined identity spans.

The check and the record are one step. After the pairwise check on a snapshot,
the gate reserves, on each kept candidate, every surface the joined identity
will span, with a compare-and-set against the entity's activity and
reservations as they stand at the write. A concurrent event that recorded a surface blocked with any of them
makes the reservation fail, and that candidate is dropped (``restricted``), so
two events on mutually blocked surfaces never both join one entity. Contended
reservations fail closed. A reservation is not released when the resolution
then does not join that candidate: the gate errs toward keeping identities
apart, and only surfaces the policy already allowed together are reserved.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from repositories.repos import BaseRepository
from shared.logger.logger import get_logger, metrics
from shared.tenant_surfaces.contracts import TenantSurfaceError, cross_surface_allowed
from tenancy.surfaces.assignment import registry_for_ingestion
from tenancy.surfaces.registry import SurfaceRegistry

logger = get_logger("aether.tenant_surfaces.identity_gate")

RESTRICTED_REASON_CODE = "cross_surface_restricted"
# Compare-and-set attempts before a contended reservation fails closed.
RESERVE_ATTEMPTS = 8
# Observed activity (population predicates read only this) and the gate's
# policy reservations (checked together with activity, never read as activity).
ACTIVITY_FIELD = "tenant_surface_ids"
RESERVED_FIELD = "reserved_surface_ids"
_FIELDS = (ACTIVITY_FIELD, RESERVED_FIELD)


def _union(*lists: Any) -> list[str]:
    out: list[str] = []
    for values in lists:
        for value in values or []:
            if isinstance(value, str) and value and value not in out:
                out.append(value)
    return out


class EntitySurfaceRepository(BaseRepository):
    """The tenant surfaces each canonical entity spans."""

    def __init__(self) -> None:
        super().__init__("identity_entity_surfaces")

    @staticmethod
    def key(tenant_id: str, entity_id: str) -> str:
        return f"{tenant_id}:{entity_id}"

    async def surfaces_for(self, tenant_id: str, entity_ids: list[str], *,
                           include_reserved: bool = False) -> dict[str, list[str]]:
        """Surfaces each entity was active on; with ``include_reserved``, also the
        gate's policy reservations (the set the gate checks)."""
        ids = [self.key(tenant_id, e) for e in entity_ids]
        if not ids:
            return {}
        pool = await self._ensure_pool()
        if pool is None:
            rows = {i: self._store[i] for i in ids if i in self._store}
        else:
            await self._ensure_table()
            fetched = await pool.fetch(f"SELECT id, data FROM {self.table_name} WHERE id = ANY($1::text[])", ids)
            rows = {r["id"]: (json.loads(r["data"]) if isinstance(r["data"], str) else dict(r["data"]))
                    for r in fetched}
        out: dict[str, list[str]] = {}
        for entity_id in entity_ids:
            row = rows.get(self.key(tenant_id, entity_id))
            if row and row.get("tenant_id") == tenant_id:
                out[entity_id] = _union(row.get(ACTIVITY_FIELD),
                                        row.get(RESERVED_FIELD) if include_reserved else None)
        return out

    async def reserved_for(self, tenant_id: str, entity_ids: list[str]) -> dict[str, list[str]]:
        """The gate's policy reservations alone, per entity (for folding on merge)."""
        both = await self.surfaces_for(tenant_id, entity_ids, include_reserved=True)
        activity = await self.surfaces_for(tenant_id, entity_ids)
        return {e: [s for s in both[e] if s not in activity.get(e, [])] for e in both}

    async def add(self, tenant_id: str, entity_id: str, tenant_surface_id: str) -> None:
        await self.add_many(tenant_id, entity_id, [tenant_surface_id])

    async def add_many(self, tenant_id: str, entity_id: str, tenant_surface_ids: list[str], *,
                       field: str = ACTIVITY_FIELD) -> None:
        """Union ``tenant_surface_ids`` into the entity's ``field`` set in one atomic write.

        Postgres does the union inside one ``INSERT ... ON CONFLICT DO UPDATE``,
        so two resolutions adding different surfaces both survive. In memory
        the read and write happen with no await between them.
        """
        if field not in _FIELDS:
            raise ValueError(f"unknown surface field {field!r}")
        additions = sorted({s for s in tenant_surface_ids if isinstance(s, str) and s})
        if not additions or not entity_id:
            return
        key = self.key(tenant_id, entity_id)
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(key)
            if row is not None and row.get("tenant_id") != tenant_id:
                return
            current = list((row or {}).get(field) or [])
            merged = current + [s for s in additions if s not in current]
            self._store[key] = {**(row or {}), "id": key, "tenant_id": tenant_id,
                                "canonical_entity_id": entity_id, field: merged}
            return
        await self._ensure_table()
        seed = {"id": key, "tenant_id": tenant_id, "canonical_entity_id": entity_id, field: additions}
        table = self.table_name
        await pool.execute(
            f"""INSERT INTO {table} (id, data, tenant_id, created_at, updated_at)
                VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                ON CONFLICT (id) DO UPDATE SET
                  data = jsonb_set({table}.data, '{{{field}}}', (
                    SELECT COALESCE(jsonb_agg(s ORDER BY s), '[]'::jsonb) FROM (
                      SELECT jsonb_array_elements_text(
                        COALESCE({table}.data->'{field}', '[]'::jsonb)) AS s
                      UNION SELECT unnest($4::text[])
                    ) u)),
                  updated_at = NOW()
                WHERE {table}.tenant_id = EXCLUDED.tenant_id""",
            key, json.dumps(seed), tenant_id, additions,
        )


    async def reserve_if_compatible(self, tenant_id: str, entity_id: str, tenant_surface_ids: list[str],
                                    compatible: Callable[[list[str]], bool]) -> bool:
        """Union ``tenant_surface_ids`` into the entity's policy reservations only
        if ``compatible`` accepts its activity and reservations as they stand at
        the moment of the write.

        A compare-and-set on both stored sets: a concurrent resolution that
        changed either first makes this one re-read and re-check, so two events
        on mutually blocked surfaces cannot both join the same entity. The
        activity set is never written here. Fails closed (False) after
        ``RESERVE_ATTEMPTS`` contended tries.
        """
        wanted = {s for s in tenant_surface_ids if isinstance(s, str) and s}
        if not wanted or not entity_id:
            return True
        key = self.key(tenant_id, entity_id)
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(key)
            if row is not None and row.get("tenant_id") != tenant_id:
                return False
            row = row or {}
            current = _union(row.get(ACTIVITY_FIELD), row.get(RESERVED_FIELD))
            if not compatible(current):
                return False
            if not wanted <= set(current):
                reserved = list(row.get(RESERVED_FIELD) or [])
                self._store[key] = {**row, "id": key, "tenant_id": tenant_id,
                                    "canonical_entity_id": entity_id,
                                    RESERVED_FIELD: reserved + sorted(wanted - set(current))}
            return True
        await self._ensure_table()
        table = self.table_name
        for _ in range(RESERVE_ATTEMPTS):
            found = await pool.fetchrow(f"SELECT data, tenant_id FROM {table} WHERE id = $1", key)
            if found is None:
                if not compatible([]):
                    return False
                seed = {"id": key, "tenant_id": tenant_id, "canonical_entity_id": entity_id,
                        RESERVED_FIELD: sorted(wanted)}
                inserted = await pool.fetchval(
                    f"""INSERT INTO {table} (id, data, tenant_id, created_at, updated_at)
                        VALUES ($1, $2::jsonb, $3, NOW(), NOW()) ON CONFLICT (id) DO NOTHING RETURNING id""",
                    key, json.dumps(seed), tenant_id)
                if inserted:
                    return True
                continue
            if found["tenant_id"] != tenant_id:
                return False
            data = json.loads(found["data"]) if isinstance(found["data"], str) else dict(found["data"])
            raw_activity, raw_reserved = data.get(ACTIVITY_FIELD), data.get(RESERVED_FIELD)
            current = _union(raw_activity, raw_reserved)
            if not compatible(current):
                return False
            if wanted <= set(current):
                return True
            updated = await pool.fetchval(
                f"""UPDATE {table}
                    SET data = jsonb_set(data, '{{{RESERVED_FIELD}}}', $2::jsonb), updated_at = NOW()
                    WHERE id = $1 AND tenant_id = $4
                      AND COALESCE(data->'{ACTIVITY_FIELD}', 'null'::jsonb) = $3::jsonb
                      AND COALESCE(data->'{RESERVED_FIELD}', 'null'::jsonb) = $5::jsonb
                    RETURNING id""",
                key, json.dumps(sorted(set(raw_reserved or []) | (wanted - set(current)))),
                json.dumps(raw_activity), tenant_id, json.dumps(raw_reserved))
            if updated:
                return True
        logger.warning("tenant surface reservation contended; failing closed",
                       extra={"tenant_id": tenant_id, "entity_id": entity_id})
        return False


def event_surface_id(event: dict[str, Any]) -> Optional[str]:
    context = event.get("context") if isinstance(event.get("context"), dict) else {}
    stamp = context.get("tenant_surface")
    if isinstance(stamp, dict) and isinstance(stamp.get("id"), str) and stamp["id"]:
        return stamp["id"]
    return None


@dataclass
class SurfaceGateResult:
    """Which candidates the event may join, and the ledger fields for the decision."""

    active: bool
    kept: list[str]
    dropped: list[str] = field(default_factory=list)
    event_surface_id: Optional[str] = None
    policy_version: Optional[str] = None
    blocked_pairs: list[tuple[str, str]] = field(default_factory=list)

    @property
    def restricted(self) -> bool:
        return bool(self.dropped)

    def ledger(self, *, supersedes_decision_id: Optional[str] = None) -> Optional[dict[str, Any]]:
        """``tenant_surface_ids``, ``policy_result``, ``policy_version``, ``supersedes_decision_id``,
        ``restricted_reason`` (contract ``decisionLedgerFields``), or None when the gate was inactive."""
        if not self.active:
            return None
        surfaces = sorted({self.event_surface_id, *(s for pair in self.blocked_pairs for s in pair)} - {None})
        return {
            "tenant_surface_ids": surfaces,
            "policy_result": "blocked" if self.restricted else "allowed",
            "policy_version": self.policy_version,
            "supersedes_decision_id": supersedes_decision_id,
            "restricted_reason": (
                "identity_link not allowed between "
                + "; ".join(f"{a} and {b}" for a, b in self.blocked_pairs)
            ) if self.restricted else None,
            "outcome": "restricted" if self.restricted else None,
            "dropped_entity_ids": list(self.dropped),
        }


def _current(registry: SurfaceRegistry, tenant_surface_id: str):
    """The surface now standing for an id: a merged surface resolves to the one it was merged into."""
    surface, seen = registry.get(tenant_surface_id), set()
    while surface is not None and surface.state == "merged" and surface.merged_into and \
            surface.tenant_surface_id not in seen:
        seen.add(surface.tenant_surface_id)
        surface = registry.get(surface.merged_into)
    return surface


def pair_allowed(registry: SurfaceRegistry, a: str, b: str, operation: str = "identity_link") -> bool:
    """Whether surface ids ``a`` and ``b`` (merged ones followed) are allowed together for ``operation``."""
    s1, s2 = _current(registry, a), _current(registry, b)
    if s1 is None or s2 is None:
        return False  # an id the registry no longer knows is never assumed linkable
    try:
        return cross_surface_allowed(registry.policy, s1, s2, operation) == "allowed"
    except TenantSurfaceError:
        return False


def current_surface_id(registry: SurfaceRegistry, tenant_surface_id: str) -> Optional[str]:
    surface = _current(registry, tenant_surface_id)
    return surface.tenant_surface_id if surface is not None else None


_allowed = pair_allowed


def apply_gate(registry: SurfaceRegistry, event_surface: str, candidates: list[str],
               entity_surfaces: dict[str, list[str]]) -> SurfaceGateResult:
    """Keep candidates in order while every surface pair in the joined set allows ``identity_link``."""
    joined = {event_surface}
    result = SurfaceGateResult(active=True, kept=[], event_surface_id=event_surface,
                               policy_version=registry.policy.policy_version)
    for entity_id in candidates:
        surfaces = entity_surfaces.get(entity_id)
        if not surfaces:
            result.kept.append(entity_id)
            continue
        blocked = sorted({tuple(sorted((a, b))) for a in joined for b in surfaces
                          if a != b and not _allowed(registry, a, b)})
        if blocked:
            result.dropped.append(entity_id)
            result.blocked_pairs.extend(p for p in blocked if p not in result.blocked_pairs)
            continue
        result.kept.append(entity_id)
        joined.update(surfaces)
    return result


async def gate_candidates(tenant_id: str, event: dict[str, Any], candidates: list[str], *,
                          entity_surfaces: Optional[EntitySurfaceRepository] = None,
                          registry: Optional[SurfaceRegistry] = None) -> SurfaceGateResult:
    """The surface gate for one resolution; inactive (keeps everything) when it cannot apply."""
    surface = event_surface_id(event)
    if surface is None:
        return SurfaceGateResult(active=False, kept=list(candidates))
    if registry is None:
        registry = await registry_for_ingestion(tenant_id)
    if registry is None:
        return SurfaceGateResult(active=False, kept=list(candidates))
    if not candidates:
        return SurfaceGateResult(active=True, kept=[], event_surface_id=surface,
                                 policy_version=registry.policy.policy_version)
    repo = entity_surfaces or EntitySurfaceRepository()
    snapshot = await repo.surfaces_for(tenant_id, list(candidates), include_reserved=True)
    result = apply_gate(registry, surface, list(candidates), snapshot)
    # The check above read a snapshot of activity and reservations. Reserve
    # (as policy, never as activity), on each kept candidate, every surface the
    # joined identity will span (the event's and the kept
    # candidates'), atomically against the entity's set as it is at write
    # time. A concurrent event that added a surface blocked with any of them
    # makes the reservation fail, and that candidate is dropped. Surfaces
    # already reserved on an earlier candidate stay reserved when a later one
    # is dropped: the gate errs toward keeping identities apart.
    joined = {surface}
    for entity_id in result.kept:
        joined.update(snapshot.get(entity_id, []))
    for entity_id in list(result.kept):
        seen: list[str] = []

        def compatible(current: list[str]) -> bool:
            seen[:] = current
            have = set(current)
            return all(_allowed(registry, x, y)
                       for x in have - joined for y in joined - have)

        if await repo.reserve_if_compatible(tenant_id, entity_id, sorted(joined), compatible):
            joined.update(seen)
            continue
        result.kept.remove(entity_id)
        result.dropped.append(entity_id)
        for x in set(seen) - joined:
            for y in joined - set(seen):
                pair = tuple(sorted((x, y)))
                if not _allowed(registry, x, y) and pair not in result.blocked_pairs:
                    result.blocked_pairs.append(pair)
    if result.restricted:
        metrics.increment("identity_cross_surface_restricted_total", labels={"tenant_id": tenant_id})
    return result


async def record_entity_surface(tenant_id: str, entity_id: str, event: dict[str, Any], *,
                                entity_surfaces: Optional[EntitySurfaceRepository] = None) -> None:
    """Add the event's surface to the entity's index (no-op without an assigned surface)."""
    surface = event_surface_id(event)
    if surface is None or not entity_id:
        return
    await (entity_surfaces or EntitySurfaceRepository()).add(tenant_id, entity_id, surface)


async def merge_entity_surfaces(tenant_id: str, survivor_id: str, merged_ids: list[str], *,
                                entity_surfaces: Optional[EntitySurfaceRepository] = None) -> None:
    """Fold the surfaces of entities merged into ``survivor_id`` into its sets.

    Alias lookups follow a merge tombstone to the survivor, so the survivor
    must carry every surface its fragments spanned; otherwise a surface blocked
    with a fragment's surface could later join through the survivor. Activity
    folds into activity and reservations into reservations, so a merge never
    turns a fragment's reservation into observed activity.
    """
    others = [e for e in merged_ids if e and e != survivor_id]
    if not others or not survivor_id:
        return
    repo = entity_surfaces or EntitySurfaceRepository()
    spans = await repo.surfaces_for(tenant_id, others)
    union = sorted({s for surfaces in spans.values() for s in surfaces})
    if union:
        await repo.add_many(tenant_id, survivor_id, union)
    reserved = await repo.reserved_for(tenant_id, others)
    held = sorted({s for surfaces in reserved.values() for s in surfaces})
    if held:
        await repo.add_many(tenant_id, survivor_id, held, field=RESERVED_FIELD)


__all__ = [
    "EntitySurfaceRepository", "RESTRICTED_REASON_CODE", "SurfaceGateResult", "apply_gate",
    "event_surface_id", "gate_candidates", "merge_entity_surfaces", "record_entity_surface",
]
