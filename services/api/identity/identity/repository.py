"""Persistence layer for the identity resolution subsystem.

All queries are tenant-scoped. Sensitive alias values are stored as hashes.
Merge and split events are append-only. Audit records are append-only.

Backed by ``BaseRepository`` (local=in-memory, production=asyncpg/PostgreSQL).
The identity tables are migration-owned with NAMED columns
(``20260612_identity_resolution_tables``, ``20260619_identity_suppression``,
``20260715_identity_merge_correctness``) — none of the nine resolution tables
has the ``data`` JSONB bag the default BaseRepository mode reads and writes, so
every store runs in explicit-column mode (``_jsonb_mode = False``): record keys
bind to their migrated columns, keys the migration has no column for are kept
in the table's ``payload`` JSONB (``data`` for ``identity_suppression_rules``),
and the few historical record keys whose column is spelled differently are
mapped through ``_column_renames``. Reads return the same flat record shape.
``source_identities`` / ``identity_claims`` have no migration and stay on the
JSONB bag.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Optional

from shared.common.all_rows import ALL_ROWS, allows_all_rows
from shared.common.common import utc_now
from repositories.repos import BaseRepository

from .models import (
    ConfidenceTier,
    ConflictStatus,
    EdgeType,
    EntityType,
    IdentityAlias,
    IdentityClaimRecord,
    IdentityCluster,
    IdentityConflict,
    IdentityEdge,
    IdentityMergeEvent,
    IdentityResolutionAuditRecord,
    IdentitySignalObservation,
    IdentitySignalType,
    IdentitySubject,
    IdentitySplitEvent,
    MergeDecision,
    SourceIdentityRecord,
    SubjectStatus,
    ProjectionRestatementJobRecord,
)

_MERGE_REVISION_LOCK: asyncio.Lock | None = None
_MERGE_REVISION_LOCK_LOOP: asyncio.AbstractEventLoop | None = None


def _merge_revision_lock() -> asyncio.Lock:
    global _MERGE_REVISION_LOCK, _MERGE_REVISION_LOCK_LOOP
    loop = asyncio.get_running_loop()
    if _MERGE_REVISION_LOCK is None or _MERGE_REVISION_LOCK_LOOP is not loop:
        _MERGE_REVISION_LOCK = asyncio.Lock()
        _MERGE_REVISION_LOCK_LOOP = loop
    return _MERGE_REVISION_LOCK


# ── Concrete table repositories ───────────────────────────────────────────────


class _IdentitySubjectStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"

    def __init__(self) -> None:
        super().__init__("identity_subjects")


class _IdentityAliasStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"
    _column_renames = {"alias_value_hash": "alias_hash"}

    def __init__(self) -> None:
        super().__init__("identity_aliases")


class _IdentitySignalObservationStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"
    _column_renames = {"signal_value_hash": "signal_hash"}

    def __init__(self) -> None:
        super().__init__("identity_signal_observations")


class _IdentityClusterStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"
    _column_renames = {"status": "cluster_status"}

    def __init__(self) -> None:
        super().__init__("identity_clusters_v2")


class _IdentityEdgeStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"
    _column_renames = {
        "source_entity_id": "from_entity_id",
        "target_entity_id": "to_entity_id",
    }

    def __init__(self) -> None:
        super().__init__("identity_edges")


class _IdentityMergeEventStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"

    def __init__(self) -> None:
        super().__init__("identity_merge_events")


class _IdentitySplitEventStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"

    def __init__(self) -> None:
        super().__init__("identity_split_events")


class _IdentityConflictStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"

    def __init__(self) -> None:
        super().__init__("identity_conflicts")


class _IdentityAuditStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "payload"

    def __init__(self) -> None:
        super().__init__("identity_resolution_audit")


class _IdentitySuppressionStore(BaseRepository):
    _jsonb_mode = False
    _payload_column = "data"

    def __init__(self) -> None:
        super().__init__("identity_suppression_rules")


class _SourceIdentityStore(BaseRepository):
    def __init__(self) -> None:
        super().__init__("source_identities")


class _IdentityClaimStore(BaseRepository):
    def __init__(self) -> None:
        super().__init__("identity_claims")


# ── Main repository facade ────────────────────────────────────────────────────


class IdentityResolutionRepository:
    """Unified repository for all identity-resolution persistence operations."""

    def __init__(self) -> None:
        self._subjects = _IdentitySubjectStore()
        self._aliases = _IdentityAliasStore()
        self._observations = _IdentitySignalObservationStore()
        self._clusters = _IdentityClusterStore()
        self._edges = _IdentityEdgeStore()
        self._merges = _IdentityMergeEventStore()
        self._splits = _IdentitySplitEventStore()
        self._conflicts = _IdentityConflictStore()
        self._audit = _IdentityAuditStore()
        self._suppressions = _IdentitySuppressionStore()
        self._source_identities = _SourceIdentityStore()
        self._claims = _IdentityClaimStore()

    # ── Subjects ──────────────────────────────────────────────────────────

    async def create_subject(
        self,
        tenant_id: str,
        canonical_entity_id: str,
        entity_type: "EntityType | str" = EntityType.HUMAN,
        metadata: Optional[dict] = None,
        subject_id: Optional[str] = None,
    ) -> dict:
        now = utc_now().isoformat()
        subject_id = subject_id or str(uuid.uuid4())
        etype = entity_type.value if isinstance(entity_type, EntityType) else str(entity_type)
        return await self._subjects.insert(
            subject_id,
            {
                "id": subject_id,
                "tenant_id": tenant_id,
                "canonical_entity_id": canonical_entity_id,
                "entity_type": etype,
                "status": SubjectStatus.ACTIVE.value,
                "first_seen_at": now,
                "last_seen_at": now,
                "metadata": metadata or {},
            },
        )

    async def ensure_provisional_source_subject(
        self,
        *,
        tenant_id: str,
        source_identity_id: str,
        source_kind: str,
        source_namespace: str,
    ) -> dict:
        """Ensure one isolated provisional person subject for imported evidence.

        IDs are deterministic from tenant + source identity so connector retries
        converge. This method deliberately creates no aliases, identity edges,
        or cross-source links: a provisional subject is an addressable profile
        candidate, not a merge decision.
        """
        material = f"aether:provisional:{tenant_id}:{source_identity_id}"
        canonical_entity_id = str(uuid.uuid5(uuid.NAMESPACE_URL, material))
        subject_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{material}:subject"))
        existing = await self.get_subject_by_canonical_entity_id(tenant_id, canonical_entity_id)
        if existing is not None:
            return existing
        return await self.create_subject(
            tenant_id,
            canonical_entity_id,
            EntityType.HUMAN,
            metadata={
                "identity_state": "provisional",
                "source_identity_id": source_identity_id,
                "source_kind": source_kind,
                "source_namespace": source_namespace,
            },
            subject_id=subject_id,
        )

    async def get_subject_by_canonical_entity_id(
        self, tenant_id: str, canonical_entity_id: str
    ) -> Optional[dict]:
        rows = await self._subjects.find_many(
            filters={"tenant_id": tenant_id, "canonical_entity_id": canonical_entity_id},
            limit=1,
        )
        return rows[0] if rows else None

    async def update_subject_last_seen(self, subject_id: str) -> None:
        row = await self._subjects.find_by_id(subject_id)
        if row:
            row["last_seen_at"] = utc_now().isoformat()
            await self._subjects.update(subject_id, row)

    async def mark_subject_merged(self, subject_id: str, into_entity_id: str) -> None:
        """Tombstone a subject by ROW id. Deprecated for merge flows — callers
        merge by canonical entity id and must use
        :meth:`mark_subject_merged_by_canonical_id` instead (both resolver
        paths pass canonical ids, so a row-id lookup silently no-ops)."""
        row = await self._subjects.find_by_id(subject_id)
        if row:
            row["status"] = SubjectStatus.MERGED.value
            row["merged_into_entity_id"] = into_entity_id
            await self._subjects.update(subject_id, row)

    async def mark_subject_merged_by_canonical_id(
        self, tenant_id: str, canonical_entity_id: str, into_entity_id: str
    ) -> dict:
        """Tombstone the subject for a CANONICAL entity id (idempotent).

        This is what merge flows must call: both resolver call sites operate on
        canonical entity ids, not subject row ids. If no subject row exists for
        the merged entity (e.g. it was only ever an alias owner), a tombstone
        row is created so the merge is durably recorded and survivor-redirect
        can follow it.
        """
        row = await self.get_subject_by_canonical_entity_id(tenant_id, canonical_entity_id)
        if row is None:
            row = await self.create_subject(tenant_id, canonical_entity_id)
        row["status"] = SubjectStatus.MERGED.value
        row["merged_into_entity_id"] = into_entity_id
        return await self._subjects.update(row["id"], row)

    async def restore_subject(
        self,
        tenant_id: str,
        canonical_entity_id: str,
        entity_type: "EntityType | str" = EntityType.HUMAN,
    ) -> dict:
        """Reactivate (or create) an ACTIVE subject for a canonical entity.

        Used by fragment-aware identity repair when a split restores a
        pre-merge entity: the pre-merge subject may currently be tombstoned
        (``status == MERGED`` with ``merged_into_entity_id`` set). Restoring
        clears the tombstone so the entity is a live identity again. If no row
        exists yet, an active one is created. Tenant-scoped and idempotent.
        """
        row = await self.get_subject_by_canonical_entity_id(tenant_id, canonical_entity_id)
        if row is None:
            return await self.create_subject(tenant_id, canonical_entity_id, entity_type)
        row["status"] = SubjectStatus.ACTIVE.value
        row["merged_into_entity_id"] = None
        row["last_seen_at"] = utc_now().isoformat()
        return await self._subjects.update(row["id"], row)

    async def resolve_surviving_canonical_entity_id(
        self, tenant_id: str, canonical_entity_id: str, max_hops: int = 10
    ) -> str:
        """Follow merge tombstones to the surviving canonical entity id.

        Tenant-scoped, with a visited-set cycle guard and a hop bound so a
        corrupted chain can never loop forever. Returns the input id unchanged
        when the subject is active, missing, or has no ``merged_into_entity_id``.
        """
        current = canonical_entity_id
        visited: set[str] = set()
        for _ in range(max(1, max_hops)):
            if current in visited:
                break  # cycle — stop at the last safe id
            visited.add(current)
            row = await self.get_subject_by_canonical_entity_id(tenant_id, current)
            if row is None or row.get("status") != SubjectStatus.MERGED.value:
                return current
            nxt = row.get("merged_into_entity_id")
            if not nxt or nxt == current:
                return current
            current = nxt
        return current

    # ── Aliases ───────────────────────────────────────────────────────────

    @staticmethod
    def _alias_type_str(alias_type: "IdentitySignalType | str") -> str:
        return alias_type.value if isinstance(alias_type, IdentitySignalType) else str(alias_type)

    @staticmethod
    def _confidence_tier_str(tier: "ConfidenceTier | str") -> str:
        return tier.value if isinstance(tier, ConfidenceTier) else str(tier)

    async def find_aliases_by_signal(
        self,
        tenant_id: str,
        alias_type: "IdentitySignalType | str",
        alias_value_hash: str,
        *,
        include_revoked: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict]:
        rows = await self._aliases.find_many(
            filters={
                "tenant_id": tenant_id,
                "alias_type": self._alias_type_str(alias_type),
                "alias_value_hash": alias_value_hash,
            },
            limit=limit,
            offset=offset,
        )
        # Keep the default candidate-lookup behavior; resolver hard-veto
        # evaluation may explicitly inspect revoked tenant-local rows.
        return rows if include_revoked else [r for r in rows if not r.get("revoked_at")]

    async def find_entities_by_alias(
        self,
        tenant_id: str,
        alias_type: "IdentitySignalType | str",
        alias_value_hash: str,
    ) -> list[str]:
        """Return canonical entity IDs that own a given alias hash (tenant-scoped)."""
        aliases = await self.find_aliases_by_signal(tenant_id, alias_type, alias_value_hash)
        return list({a["canonical_entity_id"] for a in aliases})

    # Backwards-compat alias
    async def find_subjects_by_alias(
        self,
        tenant_id: str,
        alias_type: "IdentitySignalType | str",
        alias_value_hash: str,
    ) -> list[str]:
        return await self.find_entities_by_alias(tenant_id, alias_type, alias_value_hash)

    async def upsert_alias(
        self,
        tenant_id: str,
        canonical_entity_id: str,
        alias_type: "IdentitySignalType | str",
        alias_value_hash: str = "",
        alias_display_value_redacted: str = "",
        source: str = "",
        source_event_id: str = "",
        source_platform: str = "",
        confidence: float = 1.0,
        confidence_tier: "ConfidenceTier | str" = ConfidenceTier.DETERMINISTIC,
        consent_snapshot: Optional[dict] = None,
        # convenience alias used by tests
        alias_hash: str = "",
    ) -> dict:
        hash_val = alias_value_hash or alias_hash
        now = utc_now().isoformat()
        type_str = self._alias_type_str(alias_type)
        tier_str = self._confidence_tier_str(confidence_tier)

        # Check for existing active alias
        existing = await self.find_aliases_by_signal(tenant_id, alias_type, hash_val)
        for row in existing:
            if row["canonical_entity_id"] == canonical_entity_id:
                row["last_seen_at"] = now
                return await self._aliases.update(row["id"], row)

        alias_id = str(uuid.uuid4())
        return await self._aliases.insert(
            alias_id,
            {
                "id": alias_id,
                "tenant_id": tenant_id,
                "canonical_entity_id": canonical_entity_id,
                "alias_type": type_str,
                "alias_value_hash": hash_val,
                "alias_display_value_redacted": alias_display_value_redacted,
                "source": source,
                "source_event_id": source_event_id,
                "source_platform": source_platform,
                "confidence": confidence,
                "confidence_tier": tier_str,
                "consent_snapshot": consent_snapshot,
                "first_seen_at": now,
                "last_seen_at": now,
                "revoked_at": None,
            },
        )

    async def get_alias_by_id(self, alias_id: str) -> Optional[dict]:
        """Fetch a single alias row by its id (raw, includes revoked).

        Returns the row unfiltered so callers (e.g. fragment-split validation)
        can inspect ``tenant_id`` / ``canonical_entity_id`` / ``revoked_at``
        directly and enforce their own tenant + ownership checks.
        """
        return await self._aliases.find_by_id(alias_id)

    async def revoke_alias(self, alias_id: str) -> Optional[dict]:
        row = await self._aliases.find_by_id(alias_id)
        if row is None or row.get("revoked_at"):
            return row
        row["revoked_at"] = utc_now().isoformat()
        return await self._aliases.update(alias_id, row)

    async def get_aliases_for_entity(
        self, tenant_id: str, canonical_entity_id: str, include_revoked: bool = False
    ) -> list[dict]:
        """Convenience alias for get_entity_aliases (tenant-scoped)."""
        return await self.get_entity_aliases(tenant_id, canonical_entity_id, include_revoked)

    async def get_subject_by_entity_id(
        self, tenant_id: str, canonical_entity_id: str
    ) -> Optional[dict]:
        """Find a subject record by tenant + canonical_entity_id."""
        return await self.get_subject_by_canonical_entity_id(tenant_id, canonical_entity_id)

    async def get_entity_aliases(
        self, tenant_id: str, canonical_entity_id: str, include_revoked: bool = False
    ) -> list[dict]:
        rows = await self._aliases.find_many(
            filters={"tenant_id": tenant_id, "canonical_entity_id": canonical_entity_id},
            limit=ALL_ROWS,
        )
        if not include_revoked:
            rows = [r for r in rows if not r.get("revoked_at")]
        return rows

    # ── Signal observations ───────────────────────────────────────────────

    async def create_signal_observation(
        self,
        tenant_id: str,
        source_event_id: str,
        source_platform: str,
        source_sdk: str,
        signal_type: IdentitySignalType,
        signal_value_hash: str,
        raw_value_redacted: str = "",
        observed_at: str = "",
        consent_snapshot: Optional[dict] = None,
        context: Optional[dict] = None,
        canonical_entity_id: Optional[str] = None,
    ) -> dict:
        # SDK/outbox delivery is at-least-once. A stable observation id makes
        # resolver retries a replacement of the same event evidence rather
        # than an additional signal row.
        obs_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"aether:identity-observation:{tenant_id}:{source_event_id}:"
                f"{signal_type.value}:{signal_value_hash}",
            )
        )
        now = utc_now().isoformat()
        return await self._observations.insert(
            obs_id,
            {
                "id": obs_id,
                "tenant_id": tenant_id,
                "canonical_entity_id": canonical_entity_id,
                "source_event_id": source_event_id,
                "source_platform": source_platform,
                "source_sdk": source_sdk,
                "signal_type": signal_type.value,
                # Written under both keys: `signal_hash` is the migration column name;
                # `signal_value_hash` preserves the historical JSONB key readers use.
                "signal_hash": signal_value_hash,
                "signal_value_hash": signal_value_hash,
                "raw_value_redacted": raw_value_redacted,
                "observed_at": observed_at or now,
                "consent_snapshot": consent_snapshot,
                "context": context or {},
            },
        )

    async def set_observations_canonical_entity(
        self, tenant_id: str, source_event_id: str, canonical_entity_id: str
    ) -> int:
        """Link an event's persisted observations to the entity it resolved to.

        Observations are written before the canonical entity is known (signals
        are persisted at step 4, resolution happens at step 8), so the resolver
        calls this once the entity id is known. Without it,
        ``get_observations_for_entity`` (which filters on ``canonical_entity_id``)
        can never match and entity-scoped recompute is broken.
        """
        rows = await self._observations.find_many(
            filters={"tenant_id": tenant_id, "source_event_id": source_event_id},
            limit=ALL_ROWS,
        )
        updated = 0
        for row in rows:
            if row.get("canonical_entity_id") == canonical_entity_id:
                continue
            row["canonical_entity_id"] = canonical_entity_id
            await self._observations.update(row["id"], row)
            updated += 1
        return updated

    async def get_observation_by_id(self, observation_id: str) -> Optional[dict]:
        """Fetch a single signal observation by its id (raw row)."""
        return await self._observations.find_by_id(observation_id)

    async def relink_observations_to_entity(
        self, tenant_id: str, observation_ids: list[str], canonical_entity_id: str
    ) -> list[str]:
        """Relink specific observations (by id) to a canonical entity.

        Unlike :meth:`set_observations_canonical_entity` (which relinks every
        observation of an *event*), this targets an explicit list of observation
        ids — the primitive fragment-aware identity repair needs to move only the
        observations named in a split fragment. Tenant-scoped and idempotent:
        rows already pointing at ``canonical_entity_id``, of another tenant, or
        not found are skipped. Returns the ids actually moved.
        """
        moved: list[str] = []
        for obs_id in observation_ids:
            row = await self._observations.find_by_id(obs_id)
            if row is None or row.get("tenant_id") != tenant_id:
                continue
            if row.get("canonical_entity_id") == canonical_entity_id:
                continue
            row["canonical_entity_id"] = canonical_entity_id
            await self._observations.update(obs_id, row)
            moved.append(obs_id)
        return moved

    # ── Clusters ──────────────────────────────────────────────────────────

    async def get_cluster_for_tenant(
        self, tenant_id: str, cluster_id: str
    ) -> Optional[dict]:
        """Read one exact cluster without exposing a different tenant's row."""
        row = await self._clusters.find_by_id(cluster_id)
        if not isinstance(row, dict):
            return None
        if row.get("tenant_id") != tenant_id or row.get("id") != cluster_id:
            return None
        return row

    async def upsert_cluster(
        self,
        tenant_id: str,
        canonical_entity_id: str,
        confidence: float,
        reason_codes: list[str],
    ) -> dict:
        existing_rows = await self._clusters.find_many(
            filters={"tenant_id": tenant_id, "canonical_entity_id": canonical_entity_id},
            limit=1,
        )
        now = utc_now().isoformat()

        if existing_rows:
            row = existing_rows[0]
            row["confidence"] = confidence
            row["reason_codes"] = reason_codes
            row["cluster_version"] = row.get("cluster_version", 1) + 1
            return await self._clusters.update(row["id"], row)

        cluster_id = str(uuid.uuid4())
        return await self._clusters.insert(
            cluster_id,
            {
                "id": cluster_id,
                "tenant_id": tenant_id,
                "canonical_entity_id": canonical_entity_id,
                "cluster_version": 1,
                "status": "active",
                "confidence": confidence,
                "reason_codes": reason_codes,
            },
        )

    # ── Edges ─────────────────────────────────────────────────────────────

    async def create_identity_edge(
        self,
        tenant_id: str,
        source_entity_id: str,
        target_entity_id: str,
        edge_type: EdgeType,
        confidence: float,
        confidence_tier: ConfidenceTier,
        reason_codes: list[str],
        source_event_ids: list[str],
        consent_snapshot: Optional[dict] = None,
    ) -> dict:
        # Idempotency: find existing active edge
        existing = await self._edges.find_many(
            filters={
                "tenant_id": tenant_id,
                "source_entity_id": source_entity_id,
                "target_entity_id": target_entity_id,
                "edge_type": edge_type.value,
            },
            limit=1,
        )
        active = [r for r in existing if not r.get("revoked_at")]
        if active:
            return active[0]  # idempotent

        edge_id = str(uuid.uuid4())
        return await self._edges.insert(
            edge_id,
            {
                "id": edge_id,
                "tenant_id": tenant_id,
                "source_entity_id": source_entity_id,
                "target_entity_id": target_entity_id,
                "edge_type": edge_type.value,
                "confidence": confidence,
                "confidence_tier": confidence_tier.value,
                "reason_codes": reason_codes,
                "source_event_ids": source_event_ids,
                "consent_snapshot": consent_snapshot,
                "revoked_at": None,
            },
        )

    async def revoke_identity_edge(self, edge_id: str) -> Optional[dict]:
        row = await self._edges.find_by_id(edge_id)
        if row is None or row.get("revoked_at"):
            return row
        row["revoked_at"] = utc_now().isoformat()
        return await self._edges.update(edge_id, row)

    async def get_entity_graph(self, tenant_id: str, canonical_entity_id: str) -> list[dict]:
        as_source = await self._edges.find_many(
            filters={"tenant_id": tenant_id, "source_entity_id": canonical_entity_id},
            limit=ALL_ROWS,
        )
        as_target = await self._edges.find_many(
            filters={"tenant_id": tenant_id, "target_entity_id": canonical_entity_id},
            limit=ALL_ROWS,
        )
        seen: set[str] = set()
        result: list[dict] = []
        for e in (*as_source, *as_target):
            eid = e.get("id", "")
            if eid not in seen:
                seen.add(eid)
                result.append(e)
        return result

    async def revoke_edges_for_merge(
        self, tenant_id: str, from_entity_id: str, edge_type: EdgeType
    ) -> list[str]:
        edges = await self._edges.find_many(
            filters={
                "tenant_id": tenant_id,
                "source_entity_id": from_entity_id,
                "edge_type": edge_type.value,
            },
            limit=ALL_ROWS,
        )
        revoked_ids: list[str] = []
        for e in edges:
            if not e.get("revoked_at"):
                await self.revoke_identity_edge(e["id"])
                revoked_ids.append(e["id"])
        return revoked_ids

    @allows_all_rows
    async def list_identity_edges(
        self, tenant_id: str, limit: int = ALL_ROWS, include_revoked: bool = True
    ) -> list[dict]:
        """List identity edges for a tenant (read-only, tenant-scoped).

        Used by the repo↔graph reconciliation job to enumerate a tenant's
        edges in a single bounded pass rather than per-entity. Returns raw edge
        rows; revoked edges are included unless ``include_revoked`` is False so
        callers can diff active-vs-revoked state themselves. Never cross-tenant:
        the underlying store is filtered on ``tenant_id``.
        """
        rows = await self._edges.find_many(filters={"tenant_id": tenant_id}, limit=limit)
        if not include_revoked:
            rows = [r for r in rows if not r.get("revoked_at")]
        return rows

    # ── Merge events (append-only) ────────────────────────────────────────

    async def create_merge_event(
        self,
        tenant_id: str,
        from_entity_id: str,
        into_entity_id: str,
        resulting_entity_id: str,
        confidence: float,
        confidence_tier: ConfidenceTier,
        reason_codes: list[str],
        source_event_ids: list[str],
        actor_type: str,
        actor_id: str,
        merge_event_id: Optional[str] = None,
    ) -> dict:
        merge_id = merge_event_id or str(uuid.uuid4())
        existing = await self._merges.find_by_id(merge_id)
        if existing is not None:
            if (
                existing.get("tenant_id") != tenant_id
                or existing.get("from_entity_id") != from_entity_id
                or existing.get("into_entity_id") != into_entity_id
            ):
                raise ValueError("operator merge idempotency key is bound to another merge")
            return existing
        return await self._merges.insert(
            merge_id,
            {
                "id": merge_id,
                "tenant_id": tenant_id,
                "from_entity_id": from_entity_id,
                "into_entity_id": into_entity_id,
                "resulting_entity_id": resulting_entity_id,
                "confidence": confidence,
                "confidence_tier": confidence_tier.value,
                "reason_codes": reason_codes,
                "source_event_ids": source_event_ids,
                "actor_type": actor_type,
                "actor_id": actor_id,
            },
        )

    async def advance_resolution_revision_for_merge_once(
        self,
        *,
        tenant_id: str,
        canonical_entity_id: str,
        merge_event_id: str,
    ) -> tuple[Optional[int], Optional[int]]:
        """Persist one revision transition atomically with its merge marker.

        The merge event is the durable idempotency marker. A retry either sees
        the previously committed transition or advances the subject once and
        stores the before/after values in the same transaction.
        """
        pool = await self._subjects._ensure_pool()
        if pool is None:
            async with _merge_revision_lock():
                merge = self._merges._store.get(merge_event_id)
                if (
                    not merge
                    or merge.get("tenant_id") != tenant_id
                    or merge.get("into_entity_id") != canonical_entity_id
                ):
                    return None, None
                if merge.get("resolution_revision_after") is not None:
                    return merge.get("resolution_revision_before"), merge.get(
                        "resolution_revision_after"
                    )
                subjects = [
                    row
                    for row in self._subjects._store.values()
                    if row.get("tenant_id") == tenant_id
                    and row.get("canonical_entity_id") == canonical_entity_id
                ]
                if not subjects:
                    return None, None
                subject = subjects[0]
                raw_before = subject.get("resolution_revision")
                before = int(raw_before) if raw_before is not None else None
                after = (before or 0) + 1
                subject["resolution_revision"] = after
                subject["updated_at"] = utc_now().isoformat()
                merge["resolution_revision_before"] = before
                merge["resolution_revision_after"] = after
                merge["updated_at"] = utc_now().isoformat()
                self._subjects._store[str(subject["id"])] = subject
                self._merges._store[merge_event_id] = merge
                return before, after

        await self._subjects._ensure_table()
        await self._merges._ensure_table()
        async with pool.acquire() as conn:
            async with conn.transaction():
                merge_row = await conn.fetchrow(
                    "SELECT data FROM identity_merge_events WHERE id = $1 AND tenant_id = $2 FOR UPDATE",
                    merge_event_id,
                    tenant_id,
                )
                if merge_row is None:
                    return None, None
                merge = merge_row["data"]
                if isinstance(merge, str):
                    import json

                    merge = json.loads(merge)
                if merge.get("into_entity_id") != canonical_entity_id:
                    return None, None
                if merge.get("resolution_revision_after") is not None:
                    return merge.get("resolution_revision_before"), merge.get(
                        "resolution_revision_after"
                    )
                subject_row = await conn.fetchrow(
                    "SELECT id, data FROM identity_subjects WHERE tenant_id = $1 AND data->>'canonical_entity_id' = $2 FOR UPDATE",
                    tenant_id,
                    canonical_entity_id,
                )
                if subject_row is None:
                    return None, None
                subject = subject_row["data"]
                if isinstance(subject, str):
                    import json

                    subject = json.loads(subject)
                raw_before = subject.get("resolution_revision")
                before = int(raw_before) if raw_before is not None else None
                after = (before or 0) + 1
                subject["resolution_revision"] = after
                merge["resolution_revision_before"] = before
                merge["resolution_revision_after"] = after
                import json

                await conn.execute(
                    "UPDATE identity_subjects SET data = $1::jsonb, updated_at = NOW() WHERE id = $2 AND tenant_id = $3",
                    json.dumps(subject, default=str),
                    subject_row["id"],
                    tenant_id,
                )
                await conn.execute(
                    "UPDATE identity_merge_events SET data = $1::jsonb, updated_at = NOW() WHERE id = $2 AND tenant_id = $3",
                    json.dumps(merge, default=str),
                    merge_event_id,
                    tenant_id,
                )
                return before, after

    async def get_merge_event_by_id(self, tenant_id: str, merge_event_id: str) -> Optional[dict]:
        """Fetch a merge event by id, tenant-scoped.

        Fragment-aware repair's ``restore_pre_merge_entity`` mode reads the
        merge event's ``from_entity_id`` to recover the pre-merge canonical
        entity id. Returns None if the event is missing or belongs to another
        tenant (never leak cross-tenant merge history).
        """
        row = await self._merges.find_by_id(merge_event_id)
        if row is None or row.get("tenant_id") != tenant_id:
            return None
        return row

    async def persist_operator_merge_result(
        self,
        *,
        tenant_id: str,
        merge_event_id: str,
        decision: dict[str, Any],
    ) -> dict[str, Any]:
        """Persist the completed operator decision on its unique merge event."""
        row = await self.get_merge_event_by_id(tenant_id, merge_event_id)
        if row is None:
            raise ValueError("operator merge event is unavailable")
        existing = row.get("operator_decision_result")
        if existing is not None and (
            existing.get("restatement_status") == "queued" and existing.get("restatement_job_id")
        ):
            return existing
        safe = {
            key: decision[key]
            for key in (
                "canonical_entity_id",
                "decision",
                "confidence",
                "confidence_tier",
                "reason_codes",
                "candidate_entity_ids",
                "audit_id",
                "resolution_revision_before",
                "resolution_revision_after",
                "graph_edges_written",
                "restatement_status",
                "restatement_job_id",
                "restatement_error",
            )
            if key in decision
        }
        row["operator_decision_result"] = safe
        await self._merges.update(merge_event_id, row)
        return safe

    async def get_merge_history(
        self, tenant_id: str, canonical_entity_id: str, limit: int = 50
    ) -> list[dict]:
        as_from = await self._merges.find_many(
            filters={"tenant_id": tenant_id, "from_entity_id": canonical_entity_id},
            limit=limit,
        )
        as_into = await self._merges.find_many(
            filters={"tenant_id": tenant_id, "into_entity_id": canonical_entity_id},
            limit=limit,
        )
        seen: set[str] = set()
        result: list[dict] = []
        for m in (*as_from, *as_into):
            mid = m.get("id", "")
            if mid not in seen:
                seen.add(mid)
                result.append(m)
        result.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return result[:limit]

    # ── Split events (append-only) ────────────────────────────────────────

    async def create_split_event(
        self,
        tenant_id: str,
        original_entity_id: str,
        resulting_entity_ids: list[str],
        reason: str,
        actor_type: str,
        actor_id: str,
        source_merge_event_id: Optional[str] = None,
        fragment: Optional[dict] = None,
        mode: Optional[str] = None,
    ) -> dict:
        """Append an immutable split event.

        ``fragment`` and ``mode`` are additive: fragment-aware identity repair
        records exactly which aliases/observations were moved and under which
        split mode so the operation is fully auditable and reversible. Both
        default to None, preserving the original (non-fragment) call sites.
        """
        split_id = str(uuid.uuid4())
        return await self._splits.insert(
            split_id,
            {
                "id": split_id,
                "tenant_id": tenant_id,
                "original_entity_id": original_entity_id,
                "resulting_entity_ids": resulting_entity_ids,
                "reason": reason,
                "actor_type": actor_type,
                "actor_id": actor_id,
                "source_merge_event_id": source_merge_event_id,
                "fragment": fragment or {},
                "mode": mode,
            },
        )

    async def get_split_event_by_id(self, tenant_id: str, split_event_id: str) -> Optional[dict]:
        """Read one durable split event without crossing tenant boundaries."""
        row = await self._splits.find_by_id(split_event_id)
        if row is None or row.get("tenant_id") != tenant_id:
            return None
        return row

    async def get_split_history(
        self, tenant_id: str, canonical_entity_id: str, limit: int = 50
    ) -> list[dict]:
        return await self._splits.find_many(
            filters={"tenant_id": tenant_id, "original_entity_id": canonical_entity_id},
            limit=limit,
        )

    @allows_all_rows
    async def get_recent_merges(self, tenant_id: str, limit: int = 50) -> list[dict]:
        """All merge events for a tenant (no entity filter) — used for operator audit."""
        rows = await self._merges.find_many(filters={"tenant_id": tenant_id}, limit=limit)
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows[:limit]

    @allows_all_rows
    async def get_recent_splits(self, tenant_id: str, limit: int = 50) -> list[dict]:
        """All split events for a tenant (no entity filter) — used for operator audit."""
        rows = await self._splits.find_many(filters={"tenant_id": tenant_id}, limit=limit)
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows[:limit]

    # ── Conflicts ─────────────────────────────────────────────────────────

    async def create_conflict(
        self,
        tenant_id: str,
        candidate_entity_ids: list[str],
        candidate_aliases: list[dict],
        conflict_type: str,
        confidence: float,
        reason_codes: list[str],
    ) -> dict:
        conflict_id = str(uuid.uuid4())
        return await self._conflicts.insert(
            conflict_id,
            {
                "id": conflict_id,
                "tenant_id": tenant_id,
                "candidate_entity_ids": candidate_entity_ids,
                "candidate_aliases": candidate_aliases,
                "conflict_type": conflict_type,
                "confidence": confidence,
                "reason_codes": reason_codes,
                "status": ConflictStatus.OPEN.value,
                "resolved_at": None,
                "resolved_by": None,
            },
        )

    async def get_conflicts(
        self,
        tenant_id: str,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if status:
            filters["status"] = status
        return await self._conflicts.find_many(filters=filters, limit=limit)

    async def resolve_conflict(
        self,
        conflict_id: str,
        resolved_by: str,
        tenant_id: str,
    ) -> Optional[dict]:
        row = await self._conflicts.find_by_id(conflict_id)
        if row is None or row.get("tenant_id") != tenant_id:
            return None
        row["status"] = ConflictStatus.RESOLVED.value
        row["resolved_at"] = utc_now().isoformat()
        row["resolved_by"] = resolved_by
        return await self._conflicts.update(conflict_id, row)

    # ── Audit records (append-only) ───────────────────────────────────────

    async def create_audit_record(
        self,
        tenant_id: str,
        decision: str,
        canonical_entity_id: str,
        candidate_entity_ids: list[str],
        confidence: float,
        confidence_tier: "ConfidenceTier | str",
        reason_codes: list[str],
        source_event_ids: list[str],
        policy_result: str,
        consent_snapshot: Optional[dict] = None,
        resolution_revision_before: Optional[int] = None,
        resolution_revision_after: Optional[int] = None,
        audit_id: Optional[str] = None,
    ) -> dict:
        audit_id = audit_id or str(uuid.uuid4())
        existing = await self._audit.find_by_id(audit_id)
        if existing is not None:
            if (
                existing.get("tenant_id") != tenant_id
                or existing.get("canonical_entity_id") != canonical_entity_id
                or existing.get("candidate_entity_ids") != candidate_entity_ids
            ):
                raise ValueError("identity audit idempotency key is bound to another decision")
            return existing
        tier_str = self._confidence_tier_str(confidence_tier)
        return await self._audit.insert(
            audit_id,
            {
                "id": audit_id,
                "tenant_id": tenant_id,
                "decision": decision,
                "canonical_entity_id": canonical_entity_id,
                "candidate_entity_ids": candidate_entity_ids,
                "confidence": confidence,
                "confidence_tier": tier_str,
                "reason_codes": reason_codes,
                "source_event_ids": source_event_ids,
                "policy_result": policy_result,
                "consent_snapshot": consent_snapshot,
                "resolution_revision_before": resolution_revision_before,
                "resolution_revision_after": resolution_revision_after,
            },
        )

    async def get_entity_audit(
        self, tenant_id: str, canonical_entity_id: str, limit: int = 100
    ) -> list[dict]:
        return await self._audit.find_many(
            filters={"tenant_id": tenant_id, "canonical_entity_id": canonical_entity_id},
            limit=limit,
        )

    async def get_audit_for_entity(
        self, tenant_id: str, canonical_entity_id: str, limit: int = 100
    ) -> list[dict]:
        """Convenience alias for get_entity_audit."""
        return await self.get_entity_audit(tenant_id, canonical_entity_id, limit)

    # ── Signal observation lookups ────────────────────────────────────────

    @allows_all_rows
    async def get_observations_for_entity(
        self, tenant_id: str, canonical_entity_id: str, limit: int = ALL_ROWS
    ) -> list[dict]:
        return await self._observations.find_many(
            filters={"tenant_id": tenant_id, "canonical_entity_id": canonical_entity_id},
            limit=limit,
        )

    @allows_all_rows
    async def get_event_ids_for_canonical_entity(
        self, tenant_id: str, canonical_entity_id: str, limit: int = ALL_ROWS
    ) -> list[str]:
        """Return source event IDs currently owned by an entity or its fragments.

        Merge tombstones retain observations on their original fragment. Walk
        reverse merge edges from the requested survivor so activity reads keep
        the complete history; a split moves only the selected observations back
        to the restored fragment and is reflected on the next query.
        """
        merges = await self._merges.find_many(filters={"tenant_id": tenant_id}, limit=limit)
        owned = {canonical_entity_id}
        changed = True
        while changed:
            changed = False
            for merge in merges:
                if merge.get("into_entity_id") in owned:
                    source = str(merge.get("from_entity_id") or "")
                    if source and source not in owned:
                        owned.add(source)
                        changed = True

        event_ids: set[str] = set()
        for entity_id in owned:
            rows = await self._observations.find_many(
                filters={
                    "tenant_id": tenant_id,
                    "canonical_entity_id": entity_id,
                },
                limit=limit,
            )
            event_ids.update(
                str(row.get("source_event_id")) for row in rows if row.get("source_event_id")
            )
        return sorted(event_ids)[:limit]

    @allows_all_rows
    async def get_observations_for_events(
        self, tenant_id: str, event_ids: list[str], limit: int = ALL_ROWS
    ) -> list[dict]:
        results: list[dict] = []
        seen: set[str] = set()
        for evt_id in event_ids[:50]:
            rows = await self._observations.find_many(
                filters={"tenant_id": tenant_id, "source_event_id": evt_id},
                limit=20,
            )
            for r in rows:
                rid = r.get("id", "")
                if rid not in seen:
                    seen.add(rid)
                    results.append(r)
        return results[:limit]

    # ── Suppression rules ─────────────────────────────────────────────────

    async def create_suppression_rule(
        self,
        tenant_id: str,
        identifier_hash: str,
        identifier_type: str,
        reason: str,
        created_by: str,
        subject_id: Optional[str] = None,
        rule_type: str = "suppress",
        expires_at: Optional[str] = None,
    ) -> dict:
        existing = await self._suppressions.find_many(
            filters={
                "tenant_id": tenant_id,
                "identifier_type": identifier_type,
                "identifier_hash": identifier_hash,
            },
            limit=5,
        )
        now = utc_now().isoformat()
        active = [
            r
            for r in existing
            if not r.get("revoked_at")
            and (not r.get("expires_at") or r.get("expires_at", "") > now)
        ]
        if active:
            return active[0]
        rule_id = str(uuid.uuid4())
        return await self._suppressions.insert(
            rule_id,
            {
                "id": rule_id,
                "tenant_id": tenant_id,
                "identifier_hash": identifier_hash,
                "identifier_type": identifier_type,
                "subject_id": subject_id,
                "rule_type": rule_type,
                "reason": reason,
                "created_by": created_by,
                "created_at": utc_now().isoformat(),
                "expires_at": expires_at,
                "revoked_at": None,
            },
        )

    async def check_suppression(
        self,
        tenant_id: str,
        identifier_type: str,
        identifier_hash: str,
    ) -> bool:
        """Return True if this identifier hash is suppressed for the tenant."""
        rules = await self._suppressions.find_many(
            filters={
                "tenant_id": tenant_id,
                "identifier_type": identifier_type,
                "identifier_hash": identifier_hash,
            },
            limit=5,
        )
        now = utc_now().isoformat()
        for r in rules:
            if r.get("revoked_at"):
                continue
            expires = r.get("expires_at")
            if expires and expires < now:
                continue
            return True
        return False

    async def revoke_suppression_rule(self, tenant_id: str, suppression_id: str) -> Optional[dict]:
        row = await self._suppressions.find_by_id(suppression_id)
        if row is None or row.get("tenant_id") != tenant_id:
            return None
        row["revoked_at"] = utc_now().isoformat()
        return await self._suppressions.update(suppression_id, row)

    async def get_suppressions(self, tenant_id: str, limit: int = 50) -> list[dict]:
        all_rules = await self._suppressions.find_many(
            filters={"tenant_id": tenant_id}, limit=limit * 2
        )
        now = utc_now().isoformat()
        active = [
            r
            for r in all_rules
            if not r.get("revoked_at")
            and (not r.get("expires_at") or r.get("expires_at", "") > now)
        ]
        return active[:limit]

    async def ping(self) -> bool:
        """Health check — verify the repo layer is responsive."""
        try:
            await self._subjects.count({"tenant_id": "__ping__"})
            return True
        except Exception:
            return False

    async def create_source_identity(self, record: SourceIdentityRecord) -> dict:
        """Create a source identity record."""
        source_id = str(uuid.uuid4())
        return await self._source_identities.insert(
            source_id,
            {
                "id": source_id,
                "tenant_id": record.tenant_id,
                "source_system_id": record.source_system_id,
                "source_kind": record.source_kind,
                "source_namespace": record.source_namespace,
                "external_id": record.external_id,
                "anonymous_id": record.anonymous_id,
                "user_id": record.user_id,
                "device_id": record.device_id,
                "installation_id": record.installation_id,
                "session_id": record.session_id,
                "account_id": record.account_id,
                "agent_id": record.agent_id,
                "runtime_id": record.runtime_id,
                "source_record_id": record.source_record_id,
                "canonical_entity_id": record.canonical_entity_id,
                "status": "unresolved",
                "first_seen_at": record.created_at,
                "last_seen_at": record.created_at,
                "created_at": record.created_at,
                "updated_at": record.created_at,
            },
        )

    async def update_source_identity(self, record: SourceIdentityRecord) -> dict:
        """Update an existing source identity record (full identifier merge)."""
        row = await self._source_identities.find_by_id(record.id)
        if row is None:
            return await self.create_source_identity(record)
        # Merge all identifiers (idempotent upsert)
        if record.user_id:
            row["user_id"] = record.user_id
        if record.external_id:
            row["external_id"] = record.external_id
        if record.device_id:
            row["device_id"] = record.device_id
        if record.installation_id:
            row["installation_id"] = record.installation_id
        if record.session_id:
            row["session_id"] = record.session_id
        if record.account_id:
            row["account_id"] = record.account_id
        if record.agent_id:
            row["agent_id"] = record.agent_id
        if record.runtime_id:
            row["runtime_id"] = record.runtime_id
        if record.source_record_id:
            row["source_record_id"] = record.source_record_id
        if record.anonymous_id:
            row["anonymous_id"] = record.anonymous_id
        row["last_seen_at"] = record.last_seen_at
        row["updated_at"] = record.updated_at
        if record.canonical_entity_id:
            row["canonical_entity_id"] = record.canonical_entity_id
        row["status"] = record.status
        return await self._source_identities.update(record.id, row)

    async def get_source_identity(self, source_identity_id: str) -> Optional[dict]:
        """Get a source identity by ID."""
        return await self._source_identities.find_by_id(source_identity_id)

    async def get_source_identity_for_tenant(
        self, tenant_id: str, source_identity_id: str
    ) -> Optional[dict]:
        """Get a source identity only through an exact tenant + ID query.

        ``get_source_identity`` remains available for existing repository
        callers that rely on the globally unique record key. Tenant-bound
        projection paths use this method so a foreign row is excluded in the
        authority query itself, then rechecked before it is returned.
        """
        rows = await self._source_identities.find_many(
            filters={"tenant_id": tenant_id, "id": source_identity_id},
            limit=2,
        )
        for row in rows:
            if (
                isinstance(row, dict)
                and row.get("tenant_id") == tenant_id
                and str(row.get("id") or "") == source_identity_id
            ):
                return row
        return None

    async def find_source_identity_by_identifier(
        self,
        tenant_id: str,
        identifier_type: str,
        identifier_value: str,
        source_namespace: Optional[str] = None,
    ) -> Optional[dict]:
        """Find a source identity by identifier within its tenant and namespace.

        When a namespace is supplied, the identifier remains source-scoped.
        Omitting it preserves the legacy tenant-wide lookup for callers that
        explicitly need a cross-source search.
        """
        filters = {"tenant_id": tenant_id}
        if source_namespace is not None:
            filters["source_namespace"] = source_namespace
        filters[identifier_type] = identifier_value
        rows = await self._source_identities.find_many(filters=filters, limit=1)
        return rows[0] if rows else None

    async def list_source_identities_by_identifier(
        self, tenant_id: str, identifier_type: str, identifier_value: str, *, limit: int = 20,
    ) -> list[dict]:
        """Every source identity in one tenant carrying an identifier, across
        source namespaces. Bounded; used to surface review candidates, never to
        merge."""
        return await self._source_identities.find_many(
            filters={"tenant_id": tenant_id, identifier_type: identifier_value},
            limit=max(1, min(int(limit), 100)),
        )

    async def get_claims_for_source(self, source_identity_id: str) -> list[dict]:
        """Get all claims for a source identity."""
        filters = {"source_identity_id": source_identity_id}
        return await self._claims.find_many(filters=filters, limit=ALL_ROWS)

    async def find_claims_by_value(
        self,
        tenant_id: str,
        claim_type: str,
        normalized_value: str,
        *,
        status: str = "active",
        limit: int = 100,
    ) -> list[dict]:
        """Find matching claims inside one tenant, preserving their provenance."""
        return await self._claims.find_many(
            filters={
                "tenant_id": tenant_id,
                "claim_type": claim_type,
                "normalized_value": normalized_value,
                "status": status,
            },
            limit=limit,
        )

    async def find_claim(
        self,
        tenant_id: str,
        source_identity_id: str,
        claim_type: str,
        normalized_value: str,
        source_record_id: Optional[str] = None,
    ) -> Optional[dict]:
        """Find an existing claim by source + type + value."""
        filters = {
            "tenant_id": tenant_id,
            "source_identity_id": source_identity_id,
            "claim_type": claim_type,
            "normalized_value": normalized_value,
        }
        if source_record_id is not None:
            filters["source_record_id"] = source_record_id
        rows = await self._claims.find_many(filters=filters, limit=1)
        return rows[0] if rows else None

    async def create_claim(self, record: IdentityClaimRecord) -> dict:
        """Create an identity claim record."""
        claim_id = str(uuid.uuid4())
        return await self._claims.insert(
            claim_id,
            {
                "id": claim_id,
                "tenant_id": record.tenant_id,
                "source_identity_id": record.source_identity_id,
                "source_record_id": record.source_record_id,
                "import_id": record.import_id,
                "import_commit_id": record.import_commit_id,
                "claim_type": record.claim_type,
                "normalized_value": record.normalized_value,
                "raw_value": record.raw_value,
                "verification_status": record.verification_status,
                "confidence_hint": record.confidence_hint,
                "occurred_at": record.occurred_at,
                "ingested_at": record.ingested_at,
                "expires_at": record.expires_at,
                "pii_classification": record.pii_classification,
                "status": record.status,
                "created_at": record.created_at,
                "updated_at": record.created_at,
            },
        )

    async def update_claim(self, record: IdentityClaimRecord) -> dict:
        """Update an existing claim record."""
        row = await self._claims.find_by_id(record.id)
        if row is None:
            return await self.create_claim(record)
        row["status"] = record.status
        row["verification_status"] = record.verification_status
        row["confidence_hint"] = record.confidence_hint
        row["expires_at"] = record.expires_at
        if record.import_id is not None:
            row["import_id"] = record.import_id
        if record.import_commit_id is not None:
            row["import_commit_id"] = record.import_commit_id
        row["updated_at"] = record.updated_at
        return await self._claims.update(record.id, row)

    async def update_claim_provider_provenance(
        self,
        tenant_id: str,
        claim_id: str,
        *,
        raw_checksum: str,
        raw_schema_version: str,
    ) -> Optional[dict]:
        """Bind provider claim evidence to the exact accepted raw envelope."""
        if not raw_checksum or not raw_schema_version:
            return None
        row = await self._claims.find_by_id(claim_id)
        if row is None or row.get("tenant_id") != tenant_id:
            return None
        row["provider_raw_checksum"] = raw_checksum
        row["provider_raw_schema_version"] = raw_schema_version
        return await self._claims.update(claim_id, row)

    # ── Health / metrics helpers ──────────────────────────────────────────

    async def get_identity_health(self, tenant_id: str) -> dict:
        total_subjects = await self._subjects.count({"tenant_id": tenant_id})
        total_aliases = await self._aliases.count({"tenant_id": tenant_id})
        total_clusters = await self._clusters.count({"tenant_id": tenant_id})
        open_conflicts = await self._conflicts.count(
            {"tenant_id": tenant_id, "status": ConflictStatus.OPEN.value}
        )
        recent_merges = await self._merges.find_many(filters={"tenant_id": tenant_id}, limit=10)
        recent_splits = await self._splits.find_many(filters={"tenant_id": tenant_id}, limit=10)
        return {
            "tenant_id": tenant_id,
            "total_entities": total_subjects,  # canonical name for API
            "total_subjects": total_subjects,
            "total_aliases": total_aliases,
            "total_clusters": total_clusters,
            "open_conflicts": open_conflicts,
            "recent_merges": len(recent_merges),
            "recent_splits": len(recent_splits),
        }
