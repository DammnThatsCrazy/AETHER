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

The check, the reservations and the merge are serialized across the whole
candidate set, not per entity. The gate takes a join lease on every candidate
its snapshot keeps (in sorted order) and re-reads and re-checks under it; the
resolver holds the leases (``join_lease_scope``) until its merge commits.
While a lease is held, any other resolution's reservation on that entity waits
and, past ``LEASE_WAIT_ATTEMPTS``, fails closed, so two resolutions cannot each
add a surface to a different candidate that one merge then joins. A candidate
whose lease stays held, or that was merged into another entity meanwhile
(``merged_into``), is dropped with the outcome ``restricted``. A lease left by
a resolution that died expires after ``LEASE_TTL_SECONDS`` and is taken over.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Optional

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
# The join lease: while a resolution checks, reserves and merges a candidate
# set, it holds this lease on every candidate in it, and no other resolution
# can reserve a surface on them. A lease left by a crashed resolution is taken
# over once it expires.
LEASE_FIELD = "join_lease"
# Set on an entity merged into another, so a resolution that picked it as a
# candidate before the merge committed does not join the stale fragment.
MERGED_FIELD = "merged_into"
LEASE_TTL_SECONDS = 30.0
# Waits (doubling, capped) for another resolution's lease before failing closed.
LEASE_WAIT_ATTEMPTS = 12
_LEASE_WAIT_FIRST, _LEASE_WAIT_CAP = 0.01, 0.25


def _lease_wait(attempt: int) -> float:
    return min(_LEASE_WAIT_FIRST * (2 ** attempt), _LEASE_WAIT_CAP)


def _held_by_other(row: Optional[dict[str, Any]], holder: Optional[str], now: float) -> bool:
    lease = (row or {}).get(LEASE_FIELD)
    if not isinstance(lease, dict) or not lease.get("holder"):
        return False
    try:
        expires_at = float(lease.get("expires_at") or 0)
    except (TypeError, ValueError):
        expires_at = 0.0
    return lease["holder"] != holder and expires_at > now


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

    async def mark_merged(self, tenant_id: str, entity_id: str, survivor_id: str) -> None:
        """Record that ``entity_id`` was merged into ``survivor_id``."""
        key = self.key(tenant_id, entity_id)
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(key)
            if row is not None and row.get("tenant_id") != tenant_id:
                return
            self._store[key] = {**(row or {}), "id": key, "tenant_id": tenant_id,
                                "canonical_entity_id": entity_id, MERGED_FIELD: survivor_id}
            return
        await self._ensure_table()
        table = self.table_name
        seed = {"id": key, "tenant_id": tenant_id, "canonical_entity_id": entity_id, MERGED_FIELD: survivor_id}
        await pool.execute(
            f"""INSERT INTO {table} (id, data, tenant_id, created_at, updated_at)
                VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                ON CONFLICT (id) DO UPDATE SET
                  data = jsonb_set({table}.data, '{{{MERGED_FIELD}}}', to_jsonb($4::text)), updated_at = NOW()
                WHERE {table}.tenant_id = EXCLUDED.tenant_id""",
            key, json.dumps(seed), tenant_id, survivor_id)

    async def clear_merged(self, tenant_id: str, entity_id: str) -> None:
        """Drop ``entity_id``'s merge tombstone (the identity was restored)."""
        key = self.key(tenant_id, entity_id)
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(key)
            if row is not None and row.get("tenant_id") == tenant_id:
                row.pop(MERGED_FIELD, None)
            return
        await self._ensure_table()
        await pool.execute(
            f"""UPDATE {self.table_name} SET data = data - '{MERGED_FIELD}', updated_at = NOW()
                WHERE id = $1 AND tenant_id = $2 AND data ? '{MERGED_FIELD}'""",
            key, tenant_id)

    async def merged_into_for(self, tenant_id: str, entity_ids: list[str]) -> dict[str, str]:
        """The entities among ``entity_ids`` already merged into another, with their survivor."""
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
        out: dict[str, str] = {}
        for entity_id in entity_ids:
            row = rows.get(self.key(tenant_id, entity_id))
            if row and row.get("tenant_id") == tenant_id and isinstance(row.get(MERGED_FIELD), str):
                out[entity_id] = row[MERGED_FIELD]
        return out

    async def acquire_lease(self, tenant_id: str, entity_id: str, holder: str, *,
                            ttl: float = LEASE_TTL_SECONDS) -> bool:
        """Take the entity's join lease for ``holder`` in one atomic write, when it is
        free, already ``holder``'s, or expired. False while another resolution holds it."""
        key = self.key(tenant_id, entity_id)
        now = time.time()
        lease = {"holder": holder, "expires_at": now + ttl}
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(key)
            if row is not None and row.get("tenant_id") != tenant_id:
                return False
            if _held_by_other(row, holder, now):
                return False
            self._store[key] = {**(row or {}), "id": key, "tenant_id": tenant_id,
                                "canonical_entity_id": entity_id, LEASE_FIELD: lease}
            return True
        await self._ensure_table()
        table = self.table_name
        seed = {"id": key, "tenant_id": tenant_id, "canonical_entity_id": entity_id, LEASE_FIELD: lease}
        taken = await pool.fetchval(
            f"""INSERT INTO {table} (id, data, tenant_id, created_at, updated_at)
                VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                ON CONFLICT (id) DO UPDATE SET
                  data = jsonb_set({table}.data, '{{{LEASE_FIELD}}}', $4::jsonb), updated_at = NOW()
                WHERE {table}.tenant_id = EXCLUDED.tenant_id
                  AND ({table}.data->'{LEASE_FIELD}'->>'holder' IS NULL
                       OR {table}.data->'{LEASE_FIELD}'->>'holder' = $5
                       OR COALESCE(({table}.data->'{LEASE_FIELD}'->>'expires_at')::float8, 0) <= $6)
                RETURNING id""",
            key, json.dumps(seed), tenant_id, json.dumps(lease), holder, now)
        return bool(taken)

    async def release_lease(self, tenant_id: str, entity_id: str, holder: str) -> None:
        """Clear the entity's join lease if ``holder`` still holds it."""
        key = self.key(tenant_id, entity_id)
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(key)
            lease = (row or {}).get(LEASE_FIELD)
            if row is not None and row.get("tenant_id") == tenant_id and \
                    isinstance(lease, dict) and lease.get("holder") == holder:
                self._store[key] = {k: v for k, v in row.items() if k != LEASE_FIELD}
            return
        await self._ensure_table()
        await pool.execute(
            f"""UPDATE {self.table_name} SET data = data - '{LEASE_FIELD}', updated_at = NOW()
                WHERE id = $1 AND tenant_id = $2 AND data->'{LEASE_FIELD}'->>'holder' = $3""",
            key, tenant_id, holder)

    async def reserve_if_compatible(self, tenant_id: str, entity_id: str, tenant_surface_ids: list[str],
                                    compatible: Callable[[list[str]], bool], *,
                                    holder: Optional[str] = None) -> bool:
        """Union ``tenant_surface_ids`` into the entity's policy reservations only
        if ``compatible`` accepts its activity and reservations as they stand at
        the moment of the write.

        A compare-and-set on both stored sets: a concurrent resolution that
        changed either first makes this one re-read and re-check, so two events
        on mutually blocked surfaces cannot both join the same entity. The
        activity set is never written here. Fails closed (False) after
        ``RESERVE_ATTEMPTS`` contended tries.

        While another resolution holds the entity's join lease (``holder`` is
        this resolution's), the reservation waits for it, and fails closed if
        the lease is not released or expired in time.
        """
        wanted = {s for s in tenant_surface_ids if isinstance(s, str) and s}
        if not wanted or not entity_id:
            return True
        key = self.key(tenant_id, entity_id)
        pool = await self._ensure_pool()
        if pool is None:
            for attempt in range(LEASE_WAIT_ATTEMPTS + 1):
                if not _held_by_other(self._store.get(key), holder, time.time()):
                    break
                if attempt == LEASE_WAIT_ATTEMPTS:
                    logger.warning("tenant surface reservation waited out a join lease; failing closed",
                                   extra={"tenant_id": tenant_id, "entity_id": entity_id})
                    return False
                await asyncio.sleep(_lease_wait(attempt))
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
        attempts = waits = 0
        while attempts < RESERVE_ATTEMPTS:
            attempts += 1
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
            now = time.time()
            if _held_by_other(data, holder, now):
                if waits == LEASE_WAIT_ATTEMPTS:
                    logger.warning("tenant surface reservation waited out a join lease; failing closed",
                                   extra={"tenant_id": tenant_id, "entity_id": entity_id})
                    return False
                await asyncio.sleep(_lease_wait(waits))
                waits += 1
                attempts -= 1  # waiting for a lease is not a compare-and-set contention
                continue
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
                      AND (data->'{LEASE_FIELD}'->>'holder' IS NULL
                           OR data->'{LEASE_FIELD}'->>'holder' = $6
                           OR COALESCE((data->'{LEASE_FIELD}'->>'expires_at')::float8, 0) <= $7)
                    RETURNING id""",
                key, json.dumps(sorted(set(raw_reserved or []) | (wanted - set(current)))),
                json.dumps(raw_activity), tenant_id, json.dumps(raw_reserved), holder or "", now)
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
    # Candidates dropped because another resolution held them past the wait.
    contended: list[str] = field(default_factory=list)
    lease_holder: Optional[str] = None
    leased: list[str] = field(default_factory=list)
    lease_repo: Optional["EntitySurfaceRepository"] = field(default=None, repr=False, compare=False)
    tenant_id: Optional[str] = None

    @property
    def restricted(self) -> bool:
        return bool(self.dropped)

    async def release(self) -> None:
        """Release the join leases this resolution holds (idempotent)."""
        leased, self.leased = list(self.leased), []
        if not leased or self.lease_repo is None or not self.lease_holder:
            return
        for entity_id in leased:
            try:
                await self.lease_repo.release_lease(self.tenant_id or "", entity_id, self.lease_holder)
            except Exception:  # an unreleased lease expires; never fail the resolution over it
                logger.warning("tenant surface join lease release failed; it will expire",
                               extra={"tenant_id": self.tenant_id, "entity_id": entity_id})

    def ledger(self, *, supersedes_decision_id: Optional[str] = None) -> Optional[dict[str, Any]]:
        """``tenant_surface_ids``, ``policy_result``, ``policy_version``, ``supersedes_decision_id``,
        ``restricted_reason`` (contract ``decisionLedgerFields``), or None when the gate was inactive."""
        if not self.active:
            return None
        surfaces = sorted({self.event_surface_id, *(s for pair in self.blocked_pairs for s in pair)} - {None})
        reasons = []
        if self.blocked_pairs:
            reasons.append("identity_link not allowed between "
                           + "; ".join(f"{a} and {b}" for a, b in self.blocked_pairs))
        if self.contended:
            reasons.append("a concurrent resolution held or merged " + ", ".join(self.contended))
        return {
            "tenant_surface_ids": surfaces,
            "policy_result": "blocked" if self.restricted else "allowed",
            "policy_version": self.policy_version,
            "supersedes_decision_id": supersedes_decision_id,
            "restricted_reason": "; ".join(reasons) if self.restricted else None,
            "outcome": "restricted" if self.restricted else None,
            "dropped_entity_ids": list(self.dropped),
        }


# The gate results whose join leases the enclosing resolution releases.
_HELD: ContextVar[Optional[list[SurfaceGateResult]]] = ContextVar("tenant_surface_join_leases", default=None)


@asynccontextmanager
async def join_lease_scope() -> AsyncIterator[None]:
    """Hold the join leases any gate check in this block takes until the block
    ends (the resolution's merge is committed), then release them."""
    token = _HELD.set([])
    try:
        yield
    finally:
        held = _HELD.get() or []
        _HELD.reset(token)
        for result in held:
            await result.release()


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
    first = apply_gate(registry, surface, list(candidates), snapshot)
    # Serialize the check, the reservation and the merge across the whole
    # candidate set: take the join lease on every candidate the snapshot keeps
    # (in a fixed order, so two resolutions never wait on each other in a
    # cycle) and hold it until the resolution's merge is committed. While it is
    # held no other resolution can reserve a surface on any of them, so the set
    # this check approves is the set the merge joins. A candidate whose lease
    # another resolution holds past the wait is dropped (fail closed).
    holder = uuid.uuid4().hex
    leased: list[str] = []
    contended: list[str] = []
    for entity_id in sorted(set(first.kept)):
        for attempt in range(LEASE_WAIT_ATTEMPTS + 1):
            if await repo.acquire_lease(tenant_id, entity_id, holder):
                leased.append(entity_id)
                break
            if attempt == LEASE_WAIT_ATTEMPTS:
                contended.append(entity_id)
                break
            await asyncio.sleep(_lease_wait(attempt))
    # A candidate merged into another entity while this resolution waited is a
    # stale fragment: joining it would bypass the survivor's surfaces.
    merged = await repo.merged_into_for(tenant_id, leased) if leased else {}
    for entity_id in merged:
        leased.remove(entity_id)
        contended.append(entity_id)
        await repo.release_lease(tenant_id, entity_id, holder)
    order = [e for e in candidates if e in leased]
    # Re-read under the leases and check again: the snapshot may predate a
    # surface another resolution reserved before the lease was taken.
    if leased:
        snapshot = await repo.surfaces_for(tenant_id, order, include_reserved=True)
    result = apply_gate(registry, surface, order, snapshot)
    for entity_id in candidates:
        if entity_id in first.dropped and entity_id not in result.dropped:
            result.dropped.append(entity_id)
    result.blocked_pairs.extend(p for p in first.blocked_pairs if p not in result.blocked_pairs)
    result.dropped.extend(e for e in contended if e not in result.dropped)
    result.contended = contended
    result.tenant_id, result.lease_holder, result.lease_repo = tenant_id, holder, repo
    result.leased = list(leased)
    held = _HELD.get()
    if held is not None:
        held.append(result)
    for entity_id in leased:
        if entity_id not in result.kept:
            await repo.release_lease(tenant_id, entity_id, holder)
            result.leased.remove(entity_id)
    # Reserve (as policy, never as activity), on each kept candidate, every
    # surface the joined identity will span (the event's and the kept
    # candidates'), atomically against the entity's set as it is at write
    # time. Under the lease this cannot be contended by another resolution;
    # the compare-and-set still guards writers that take no lease. A failed
    # reservation drops that candidate. Surfaces already reserved on an
    # earlier candidate stay reserved when a later one is dropped: the gate
    # errs toward keeping identities apart.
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

        if await repo.reserve_if_compatible(tenant_id, entity_id, sorted(joined), compatible,
                                            holder=holder):
            joined.update(seen)
            continue
        result.kept.remove(entity_id)
        result.dropped.append(entity_id)
        if entity_id in result.leased:
            await repo.release_lease(tenant_id, entity_id, holder)
            result.leased.remove(entity_id)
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
    for entity_id in others:
        await repo.mark_merged(tenant_id, entity_id, survivor_id)


async def restore_entity_surfaces(tenant_id: str, entity_id: str, *,
                                  entity_surfaces: Optional[EntitySurfaceRepository] = None) -> None:
    """Clear the merge tombstone of an identity restored by a merge repair.

    The gate drops candidates marked ``merged_into`` as stale fragments, so a
    restored identity must lose the mark or it could never resolve again. Its
    own surface sets were never removed; the survivor keeps the union, which
    only makes the survivor stricter.
    """
    if not tenant_id or not entity_id:
        return
    repo = entity_surfaces or EntitySurfaceRepository()
    await repo.clear_merged(tenant_id, entity_id)


__all__ = [
    "EntitySurfaceRepository", "RESTRICTED_REASON_CODE", "SurfaceGateResult", "apply_gate",
    "event_surface_id", "gate_candidates", "join_lease_scope", "merge_entity_surfaces",
    "record_entity_surface", "restore_entity_surfaces",
]
