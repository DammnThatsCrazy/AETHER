"""WO-15 tenant surface registry: stored as tenant configuration, one row per tenant.

The registry holds the tenant's surfaces and its explicit cross-surface
allowances. Every change goes through the contract validators
(``shared.tenant_surfaces.contracts``) before it is saved. Identifiers are also
recorded in a claim index so no two tenants can claim the same identifier.

Operations (all pure on :class:`SurfaceRegistry`, persisted by
:class:`TenantSurfaceRegistryRepository`):

* ``propose``: Aether proposes a surface from an identifier it already observes.
  Traffic matched to it is assigned ``proposed``; nothing is dropped.
* ``confirm`` (optionally renaming), ``rename``, ``merge`` and ``retire``.
* ``allow_pair`` / ``revoke_pair``: explicit per-pair, per-operation allowances.

``mapping_version`` and ``policy_version`` are content hashes, so an
assignment or policy result can cite exactly the configuration that produced it.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Iterable, Optional

from repositories.repos import BaseRepository
from shared.tenant_surfaces.contracts import (
    ENVIRONMENTS,
    IDENTIFIER_TYPES,
    KINDS,
    POLICY_OPERATIONS,
    CrossSurfacePolicy,
    SurfaceIdentifier,
    TenantSurface,
    TenantSurfaceError,
    normalize_identifier,
    validate_registry,
)

# Surfaces per tenant; past this, proposals stop (the next action is to merge or retire).
MAX_SURFACES = 200
_SLUG = re.compile(r"[^a-z0-9]+")


def _iso(moment: Optional[datetime]) -> Optional[str]:
    return moment.isoformat() if moment is not None else None


def _parse(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise TenantSurfaceError("stored identifier dates must be timezone-aware")
    return moment


def _hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def surface_to_dict(surface: TenantSurface) -> dict[str, Any]:
    return {
        "tenant_surface_id": surface.tenant_surface_id,
        "display_name": surface.display_name,
        "kind": surface.kind,
        "environment": surface.environment,
        "state": surface.state,
        "merged_into": surface.merged_into,
        "identifiers": [
            {"identifier_type": i.identifier_type, "value": i.value,
             "effective_from": _iso(i.effective_from), "effective_to": _iso(i.effective_to)}
            for i in surface.identifiers
        ],
    }


def surface_from_dict(tenant_id: str, row: dict[str, Any]) -> TenantSurface:
    return TenantSurface(
        tenant_id=tenant_id,
        tenant_surface_id=row["tenant_surface_id"],
        display_name=row["display_name"],
        kind=row["kind"],
        environment=row["environment"],
        state=row.get("state") or "proposed",
        merged_into=row.get("merged_into"),
        identifiers=tuple(
            SurfaceIdentifier(i["identifier_type"], i["value"], _parse(i["effective_from"]),
                              _parse(i.get("effective_to")))
            for i in row.get("identifiers") or []
        ),
    )


@dataclass(frozen=True)
class SurfaceRegistry:
    tenant_id: str
    surfaces: tuple[TenantSurface, ...] = ()
    allowances: tuple[tuple[str, str, tuple[str, ...]], ...] = ()
    revision: int = 0

    # ── reads ────────────────────────────────────────────────────────────

    @property
    def mapping_version(self) -> str:
        assignable = sorted((surface_to_dict(s) for s in self.surfaces if s.assignable),
                            key=lambda r: r["tenant_surface_id"])
        return f"map-{_hash(assignable)}"

    @property
    def policy(self) -> CrossSurfacePolicy:
        allowed = {(a, b): frozenset(ops) for a, b, ops in self.allowances}
        return CrossSurfacePolicy(self.tenant_id, f"pol-{_hash(sorted(map(list, self.allowances)))}", allowed)

    def get(self, tenant_surface_id: str) -> Optional[TenantSurface]:
        return next((s for s in self.surfaces if s.tenant_surface_id == tenant_surface_id), None)

    def require(self, tenant_surface_id: str) -> TenantSurface:
        surface = self.get(tenant_surface_id)
        if surface is None:
            raise LookupError(f"unknown tenant surface {tenant_surface_id}")
        return surface

    def claimed_by(self, identifier_type: str, value: str, at: datetime) -> Optional[str]:
        normalized = normalize_identifier(identifier_type, value)
        for surface in self.surfaces:
            if surface.assignable and any(
                    i.identifier_type == identifier_type and i.value == normalized and i.active_at(at)
                    for i in surface.identifiers):
                return surface.tenant_surface_id
        return None

    def ever_held(self, identifier_type: str, value: str) -> bool:
        """Whether any surface, in any state and at any date, has held this identifier."""
        normalized = normalize_identifier(identifier_type, value)
        return any(i.identifier_type == identifier_type and i.value == normalized
                   for s in self.surfaces for i in s.identifiers)

    def errors(self, foreign_claims: Iterable[tuple[str, str]] = ()) -> list[str]:
        return validate_registry(self.tenant_id, self.surfaces, foreign_claims=foreign_claims)

    # ── changes (each returns a new registry) ────────────────────────────

    def _with(self, surfaces: Iterable[TenantSurface], allowances=None) -> "SurfaceRegistry":
        return SurfaceRegistry(self.tenant_id, tuple(surfaces),
                               self.allowances if allowances is None else tuple(allowances), self.revision + 1)

    def _replace(self, updated: TenantSurface) -> "SurfaceRegistry":
        return self._with(updated if s.tenant_surface_id == updated.tenant_surface_id else s
                          for s in self.surfaces)

    def propose(self, identifier_type: str, value: str, *, kind: str, environment: str,
                observed_at: datetime, display_name: Optional[str] = None) -> tuple["SurfaceRegistry", str]:
        """Propose a surface for an observed identifier; returns the existing claimant if any."""
        if identifier_type not in IDENTIFIER_TYPES:
            raise TenantSurfaceError(f"identifier type must be one of {list(IDENTIFIER_TYPES)}")
        if kind not in KINDS or environment not in ENVIRONMENTS:
            raise TenantSurfaceError("unknown kind or environment")
        normalized = normalize_identifier(identifier_type, value)
        existing = self.claimed_by(identifier_type, normalized, observed_at)
        if existing:
            return self, existing
        if len(self.surfaces) >= MAX_SURFACES:
            raise TenantSurfaceError(f"at most {MAX_SURFACES} surfaces; merge or retire some first")
        slug = _SLUG.sub("_", normalized.lower()).strip("_")[:40] or "surface"
        base = f"ts_{slug}" if slug[0].isalnum() else f"ts_s{slug}"
        sid = base
        n = 2
        while self.get(sid):
            sid = f"{base[:56]}_{n}"
            n += 1
        surface = TenantSurface(self.tenant_id, sid, display_name or normalized, kind, environment, "proposed",
                                (SurfaceIdentifier(identifier_type, normalized, observed_at),))
        return self._with([*self.surfaces, surface]), sid

    def confirm(self, tenant_surface_id: str, *, display_name: Optional[str] = None) -> "SurfaceRegistry":
        surface = self.require(tenant_surface_id)
        if surface.state != "proposed":
            raise TenantSurfaceError(f"only a proposed surface can be confirmed (state {surface.state})")
        return self._replace(replace(surface, state="confirmed", display_name=display_name or surface.display_name))

    def rename(self, tenant_surface_id: str, display_name: str) -> "SurfaceRegistry":
        return self._replace(replace(self.require(tenant_surface_id), display_name=display_name))

    def add_identifier(self, tenant_surface_id: str, identifier: SurfaceIdentifier) -> "SurfaceRegistry":
        surface = self.require(tenant_surface_id)
        if not surface.assignable:
            raise TenantSurfaceError("identifiers can only be added to a proposed or confirmed surface")
        return self._replace(replace(surface, identifiers=(*surface.identifiers, identifier)))

    def merge(self, source_id: str, target_id: str) -> "SurfaceRegistry":
        """Fold ``source`` into ``target``: its identifiers move, it is kept as ``merged``."""
        if source_id == target_id:
            raise TenantSurfaceError("a surface cannot be merged into itself")
        source, target = self.require(source_id), self.require(target_id)
        if not (source.assignable and target.assignable):
            raise TenantSurfaceError("both surfaces must be proposed or confirmed")
        if source.environment != target.environment:
            raise TenantSurfaceError("surfaces in different environments cannot be merged")
        moved = replace(target, identifiers=(*target.identifiers, *source.identifiers))
        folded = replace(source, state="merged", merged_into=target_id, identifiers=())
        allowances = []
        for a, b, ops in self.allowances:
            a2, b2 = (target_id if a == source_id else a), (target_id if b == source_id else b)
            if a2 != b2:
                allowances.append((*sorted((a2, b2)), ops))
        merged = SurfaceRegistry(self.tenant_id, self.surfaces, tuple(allowances), self.revision)
        return merged._with(moved if s.tenant_surface_id == target_id else folded if s.tenant_surface_id == source_id
                            else s for s in self.surfaces)._dedupe_allowances()

    def retire(self, tenant_surface_id: str) -> "SurfaceRegistry":
        surface = self.require(tenant_surface_id)
        allowances = [row for row in self.allowances if tenant_surface_id not in row[:2]]
        return self._with((replace(surface, state="retired") if s is surface else s for s in self.surfaces),
                          allowances)

    def allow_pair(self, s1: str, s2: str, operations: Iterable[str]) -> "SurfaceRegistry":
        a, b = self.require(s1), self.require(s2)
        ops = tuple(sorted(set(operations)))
        unknown = set(ops) - set(POLICY_OPERATIONS)
        if unknown:
            raise TenantSurfaceError(f"unknown policy operations {sorted(unknown)}")
        if a.tenant_surface_id == b.tenant_surface_id:
            raise TenantSurfaceError("a surface is always allowed with itself")
        if a.environment != b.environment:
            raise TenantSurfaceError("test and live surfaces are never paired")
        if not (a.assignable and b.assignable):
            raise TenantSurfaceError("only proposed or confirmed surfaces can be paired")
        key = tuple(sorted((s1, s2)))
        rest = [row for row in self.allowances if tuple(row[:2]) != key]
        return self._with(self.surfaces, [*rest, (*key, ops)] if ops else rest)

    def revoke_pair(self, s1: str, s2: str, operations: Optional[Iterable[str]] = None) -> "SurfaceRegistry":
        key = tuple(sorted((s1, s2)))
        current = next((set(row[2]) for row in self.allowances if tuple(row[:2]) == key), set())
        remaining = set() if operations is None else current - set(operations)
        rest = [row for row in self.allowances if tuple(row[:2]) != key]
        return self._with(self.surfaces, [*rest, (*key, tuple(sorted(remaining)))] if remaining else rest)

    def _dedupe_allowances(self) -> "SurfaceRegistry":
        merged: dict[tuple[str, str], set[str]] = {}
        for a, b, ops in self.allowances:
            merged.setdefault((a, b), set()).update(ops)
        rows = tuple((a, b, tuple(sorted(ops))) for (a, b), ops in sorted(merged.items()))
        return SurfaceRegistry(self.tenant_id, self.surfaces, rows, self.revision)

    # ── serialization ────────────────────────────────────────────────────

    def to_row(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "surfaces": [surface_to_dict(s) for s in self.surfaces],
            "allowances": [{"surfaces": [a, b], "operations": list(ops)} for a, b, ops in self.allowances],
            "revision": self.revision,
            "mapping_version": self.mapping_version,
            "policy_version": self.policy.policy_version,
        }

    @classmethod
    def from_row(cls, tenant_id: str, row: Optional[dict[str, Any]]) -> "SurfaceRegistry":
        if not row:
            return cls(tenant_id)
        if row.get("tenant_id") not in (None, tenant_id):
            raise TenantSurfaceError("registry row belongs to another tenant")
        return cls(
            tenant_id,
            tuple(surface_from_dict(tenant_id, r) for r in row.get("surfaces") or []),
            tuple((*sorted(r["surfaces"]), tuple(sorted(r["operations"]))) for r in row.get("allowances") or []),
            int(row.get("revision") or 0),
        )


class TenantSurfaceRegistryRepository(BaseRepository):
    """One row per tenant (table ``tenant_surface_registries``)."""

    def __init__(self) -> None:
        super().__init__("tenant_surface_registries")


class TenantSurfaceClaimRepository(BaseRepository):
    """Identifier claims across tenants (table ``tenant_surface_identifier_claims``).

    Keyed by ``{identifier_type}:{normalized value}``; holds the claiming tenant
    and ``asserted_revision``, the registry revision of the last save that
    created or adopted the claim.
    """

    def __init__(self) -> None:
        super().__init__("tenant_surface_identifier_claims")

    async def stamp(self, key: str, tenant_id: str, revision: int) -> bool:
        """Raise ``tenant_id``'s existing claim to at least ``revision`` (never
        lower it: saves finish their post-commit work out of order). False when
        the claim is gone or held by another tenant."""
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(key)
            if not isinstance(row, dict) or row.get("tenant_id") != tenant_id:
                return False
            row[ASSERTED_REVISION] = max(int(row.get(ASSERTED_REVISION) or 0), revision)
            return True
        await self._ensure_table()
        status = await pool.execute(
            f"""UPDATE {self.table_name} SET data = jsonb_set(data, '{{{ASSERTED_REVISION}}}',
                  to_jsonb(GREATEST(COALESCE((data->>'{ASSERTED_REVISION}')::bigint, 0), $3::bigint))),
                  updated_at = NOW()
                WHERE id = $1 AND tenant_id = $2""",
            key, tenant_id, revision)
        return str(status).split()[-1] != "0"

    async def delete_if_not_newer(self, key: str, tenant_id: str, revision: int) -> bool:
        """Delete ``tenant_id``'s claim unless a save newer than ``revision``
        adopted it since: one atomic conditional delete."""
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(key)
            if (isinstance(row, dict) and row.get("tenant_id") == tenant_id
                    and int(row.get(ASSERTED_REVISION) or 0) <= revision):
                del self._store[key]
                return True
            return False
        await self._ensure_table()
        status = await pool.execute(
            f"""DELETE FROM {self.table_name} WHERE id = $1 AND tenant_id = $2
                AND COALESCE((data->>'{ASSERTED_REVISION}')::bigint, 0) <= $3""",
            key, tenant_id, revision)
        return str(status).split()[-1] != "0"


ASSERTED_REVISION = "asserted_revision"


def claim_key(identifier_type: str, value: str) -> str:
    return f"{identifier_type}:{normalize_identifier(identifier_type, value)}"


@dataclass
class TenantSurfaceStore:
    """Load and save a tenant's registry with contract and cross-tenant checks.

    A save is a compare-and-set on ``revision`` so two admins editing at once
    cannot overwrite each other's change.
    """

    registries: Any = None
    claims: Any = None
    _cache: dict[str, SurfaceRegistry] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.registries = self.registries or TenantSurfaceRegistryRepository()
        self.claims = self.claims or TenantSurfaceClaimRepository()

    async def load(self, tenant_id: str) -> SurfaceRegistry:
        row = await self.registries.find_by_id(tenant_id)
        return SurfaceRegistry.from_row(tenant_id, row if isinstance(row, dict) else None)

    async def _foreign_claims(self, registry: SurfaceRegistry) -> list[tuple[str, str]]:
        foreign = []
        for surface in registry.surfaces:
            if not surface.assignable:
                continue
            for identifier in surface.identifiers:
                row = await self.claims.find_by_id(claim_key(identifier.identifier_type, identifier.value))
                if isinstance(row, dict) and row.get("tenant_id") not in (None, registry.tenant_id):
                    foreign.append((identifier.identifier_type, identifier.value))
        return foreign

    async def save(self, before: SurfaceRegistry, after: SurfaceRegistry) -> SurfaceRegistry:
        """Validate, reserve new identifier claims, then compare-and-set the registry.

        Claims are reserved first (create-only), so of two tenants racing for
        one identifier exactly one wins and the other's save fails before its
        registry is written. A registry write that loses its own race releases
        the claims it reserved.
        """
        if before.tenant_id != after.tenant_id:
            raise TenantSurfaceError("a registry change cannot move tenants")
        errors = after.errors(await self._foreign_claims(after))
        if errors:
            raise TenantSurfaceError("; ".join(errors))
        new, old = self._claim_keys(after), self._claim_keys(before)
        # The revision this save writes. Claims it creates or adopts carry it, so
        # the cleanup of an older save that retired the same identifier cannot
        # delete a claim this save now depends on.
        stamp = before.revision + 1
        reserved = await self._reserve_claims(after.tenant_id, sorted(new - old), revision=stamp)
        row = {**after.to_row(), "id": after.tenant_id}
        try:
            if before.revision == 0 and not await self.registries.find_by_id(after.tenant_id):
                # Two first saves can both see no row; only one create wins and the
                # loser must reload rather than overwrite it (insert is an upsert).
                saved = await self.registries.insert_if_absent(after.tenant_id, row, after.tenant_id)
            else:
                saved = await self.registries.replace_if_matches(after.tenant_id, row, after.tenant_id,
                                                                 {"revision": before.revision})
        except Exception:
            await self._rollback_claims(after.tenant_id, reserved)
            raise
        if not saved:
            await self._rollback_claims(after.tenant_id, reserved)
            raise TenantSurfaceError("the surface registry changed while saving; reload and retry")
        # A concurrent save of this tenant that lost may have released a claim
        # this save adopted rather than created; re-assert every claim it holds.
        await self._reserve_claims(after.tenant_id, sorted(new - old), revision=stamp,
                                   release_on_conflict=False)
        for key in sorted(old - new):
            # Conditional: a later save of this tenant that re-added the identifier
            # stamped the claim with its newer revision and keeps it.
            await self.claims.delete_if_not_newer(key, after.tenant_id, stamp)
        return after

    @staticmethod
    def _claim_keys(registry: SurfaceRegistry) -> set[str]:
        return {claim_key(i.identifier_type, i.value) for s in registry.surfaces if s.assignable
                for i in s.identifiers}

    async def _reserve_claims(self, tenant_id: str, keys: list[str], *, revision: int,
                              release_on_conflict: bool = True) -> list[str]:
        """Create each claim for ``tenant_id``, or adopt (stamp) this tenant's
        existing one; on any held by another tenant, undo and refuse."""
        reserved: list[str] = []
        for key in keys:
            holder: Any = None
            for _ in range(3):  # a claim released between the two calls is created again
                if await self.claims.insert_if_absent(
                        key, {"id": key, "tenant_id": tenant_id, ASSERTED_REVISION: revision}, tenant_id):
                    reserved.append(key)
                    holder = None
                    break
                holder = await self.claims.find_by_id(key)
                if not isinstance(holder, dict) or holder.get("tenant_id") in (None, tenant_id):
                    if await self.claims.stamp(key, tenant_id, revision):
                        holder = None
                        break
                    continue
                break
            if isinstance(holder, dict) and holder.get("tenant_id") not in (None, tenant_id):
                if not release_on_conflict:
                    continue  # the registry is already saved; a lost claim is not taken back
                await self._release_claims(tenant_id, reserved)
                identifier_type, _, value = key.partition(":")
                raise TenantSurfaceError(f"{identifier_type} {value!r} is claimed by another tenant")
        return reserved

    async def _rollback_claims(self, tenant_id: str, keys: list[str]) -> None:
        """Release a losing save's reservations, except any the stored (winning)
        registry of the same tenant now holds: that save adopted the claim."""
        try:
            held = self._claim_keys(await self.load(tenant_id))
        except Exception:  # noqa: BLE001 - when the winner cannot be read, keep the claims
            return
        await self._release_claims(tenant_id, [k for k in keys if k not in held])

    async def _release_claims(self, tenant_id: str, keys: list[str]) -> None:
        for key in keys:
            claim = await self.claims.find_by_id(key)
            if isinstance(claim, dict) and claim.get("tenant_id") == tenant_id:
                await self.claims.delete(key)


__all__ = [
    "MAX_SURFACES", "SurfaceRegistry", "TenantSurfaceClaimRepository", "TenantSurfaceRegistryRepository",
    "TenantSurfaceStore", "claim_key", "surface_from_dict", "surface_to_dict",
]
