"""Canonical location-fact store (geographic360 G4.5 — internal write plane).

The geographic360 provider is a **read-only** projection over canonical location
truth. It can only be honest once a governed store exists for that truth, and no
such store existed before G4.5 — the provider's default reader answered an
honest ``missing`` for every subject. This module closes that gap with the ONE
canonical location-fact repository, ``location_facts``:

* ``record`` writes one validated :class:`~shared.geo.models.LocationFact`
  (the *internal* write boundary — repositories only, deliberately no public
  route/consent surface; a future context-capsule ingestion path calls this).
* ``active_facts_for_subject`` reads a subject's current facts, tenant-scoped.
* ``revoke`` / ``revoke_facts_for_subject`` perform a **governed soft-revoke**
  (``lifecycle_state`` ``active`` -> ``revoked`` + ``revoked_at`` stamp — never a
  hard delete), which is exactly the shape the DSR eraser over location facts
  needs (the population-tables erasure gap the blueprint calls out).

Rows are ``LocationFact`` JSON dumps plus a small lifecycle envelope on top:
``lifecycle_state`` (``active`` | ``revoked``), ``recorded_by``,
``revoked_at`` / ``revoked_by`` / ``revoke_reason``. The ``BaseRepository``
backend is shared: in-memory dicts when ``AETHER_ENV=local``, an auto-created
asyncpg JSONB table in production — the same store the population plane uses.
``find_many`` filters on top-level keys, so ``tenant_id`` / ``subject_type`` /
``subject_id`` / ``lifecycle_state`` are stored at the row's top level (they are
already top-level on the dumped ``LocationFact``; ``lifecycle_state`` is added).

Coordinates never leave this store as a rendered value: geographic360 echoes a
``coordinate_present`` flag only, and a ``revoked`` row is invisible to reads.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.all_rows import ALL_ROWS, allows_all_rows
from shared.common.common import utc_now
from shared.geo.models import LocationFact
from shared.freshness.source_watermarks import advances_watermark

# Lifecycle state a stored location-fact row carries (soft-revoke envelope).
LOCATION_FACT_ACTIVE = "active"
LOCATION_FACT_REVOKED = "revoked"
LOCATION_FACT_SUPERSEDED = "superseded"

#: How many source observations a fact row keeps (``observation_ids``,
#: newest last). A re-record replaces ``source_observation_id`` with the
#: newer event, so these keep each earlier event's link to the place it was
#: observed at. Producers suppress unchanged repeats for an hour, so this
#: covers weeks of one place's observations.
LOCATION_FACT_OBSERVATION_LIMIT = 500

# Default actor stamped on an internal ``record`` (an ingestion authority, not a
# data subject). The DSR erasure stamps its own actor/reason at revoke time.
LOCATION_FACT_RECORD_ACTOR = "location_fact_authority"

# Top-level envelope keys a reader must never mistake for LocationFact content.
_LIFECYCLE_KEYS = (
    "lifecycle_state",
    "recorded_by",
    "revoked_at",
    "revoked_by",
    "revoke_reason",
)
_SUPERSESSION_KEYS = ("superseded_at", "superseded_by")


def _observed_sort_key(row: dict) -> str:
    """Chronological key for stored facts (observed_at, else valid/created)."""
    return str(row.get("observed_at") or row.get("valid_from") or row.get("created_at") or "")


class LocationFactRepository(BaseRepository):
    """Governed store for canonical ``LocationFact`` rows (table ``location_facts``).

    Backend-selected by the shared ``BaseRepository``: in-memory dicts when
    ``AETHER_ENV=local``, asyncpg JSONB table in production. Reads and revokes
    are tenant-scoped so one tenant can never see or erase another's facts.
    """

    def __init__(self) -> None:
        super().__init__("location_facts")

    @advances_watermark("geo_observations")
    async def record(
        self,
        fact: LocationFact,
        *,
        actor_id: str = LOCATION_FACT_RECORD_ACTOR,
    ) -> dict:
        """Write one canonical location fact (internal write boundary).

        Idempotent by ``location_id``. A re-record updates the row in place
        (never delete-then-insert, so the row's first-recorded instant and its
        history survive): the fact fields are replaced, ``last_recorded_at``
        moves forward, and a revoked or superseded row is reactivated with its
        lifecycle keys cleared. ``actor_id`` is stamped so the store's
        provenance is auditable without a public write surface.
        """
        data: dict[str, Any] = fact.model_dump(mode="json")
        now = utc_now().isoformat()
        data["lifecycle_state"] = LOCATION_FACT_ACTIVE
        data["recorded_by"] = actor_id
        data["last_recorded_at"] = now
        if data.get("normalization_version"):
            # This is the canonical fact-materialization instant, separate
            # from upstream observed_at and from the source's own schema.
            data["normalization_timestamp"] = now
        existing = await self.find_by_id(fact.location_id)
        data["observation_ids"] = _merge_observations(existing, data.get("source_observation_id"))
        if existing is not None:
            for key in _LIFECYCLE_KEYS + _SUPERSESSION_KEYS:
                data.setdefault(key, None)
            data["lifecycle_state"] = LOCATION_FACT_ACTIVE
            data["recorded_by"] = actor_id
            data["first_recorded_at"] = existing.get("first_recorded_at") or existing.get("created_at") or now
            return await self.update(fact.location_id, data)
        data["first_recorded_at"] = now
        return await self.insert(fact.location_id, data)

    async def link_observation(self, location_id: str, observation_id: str, *, tenant_id: str) -> bool:
        """Append one more source observation to an active fact row's ``observation_ids``.

        For an observation the producer did not re-record because it repeated
        the stored place: the fact is unchanged, only the link is added. It is
        one conditional write of ``observation_ids`` alone, guarded on the
        tenant and the active lifecycle at write time, so a revocation (a DSR
        erasure) that commits first is never overwritten by a stale snapshot.
        Returns whether the active row now links the observation.
        """
        if not (location_id and observation_id and tenant_id):
            return False
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(location_id)
            if row is None or row.get("tenant_id") != tenant_id or row.get("lifecycle_state") != LOCATION_FACT_ACTIVE:
                return False
            row["observation_ids"] = _merge_observations(row, observation_id)
            return True
        await self._ensure_table()
        # ``base``: the kept observations (or, for a row stored before they were
        # kept, its one source observation). The new id is appended unless it is
        # already there, and only the newest LOCATION_FACT_OBSERVATION_LIMIT stay.
        status = await pool.execute(
            f"""
            WITH cur AS (
                SELECT id, CASE
                    WHEN jsonb_typeof(data->'observation_ids') = 'array' THEN data->'observation_ids'
                    WHEN COALESCE(data->>'source_observation_id', '') <> ''
                        THEN jsonb_build_array(data->>'source_observation_id')
                    ELSE '[]'::jsonb END AS base
                FROM {self.table_name}
                WHERE id = $1 AND tenant_id = $2 AND data->>'lifecycle_state' = $4
                FOR UPDATE
            )
            UPDATE {self.table_name} AS t
            SET data = jsonb_set(t.data, '{{observation_ids}}', (
                    SELECT COALESCE(jsonb_agg(e.v ORDER BY e.o), '[]'::jsonb)
                    FROM jsonb_array_elements(
                        CASE WHEN cur.base ? $3 THEN cur.base ELSE cur.base || to_jsonb($3::text) END
                    ) WITH ORDINALITY AS e(v, o)
                    WHERE e.o > jsonb_array_length(
                        CASE WHEN cur.base ? $3 THEN cur.base ELSE cur.base || to_jsonb($3::text) END
                    ) - $5
                )),
                updated_at = NOW()
            FROM cur
            WHERE t.id = cur.id AND t.data->>'lifecycle_state' = $4
            """,
            location_id, tenant_id, observation_id, LOCATION_FACT_ACTIVE, LOCATION_FACT_OBSERVATION_LIMIT,
        )
        return str(status).endswith(" 1")

    async def facts_for_observation(
        self,
        tenant_id: str,
        observation_id: str,
        *,
        limit: int = 10,
    ) -> list[dict]:
        """Location facts one source observation (an event) was recorded into.

        Matches the row's current ``source_observation_id`` or any it kept in
        ``observation_ids``, so a later observation of the same place does not
        sever an earlier event's link. Active and superseded rows are returned
        (a superseded place was still where the event happened); revoked rows
        never are.
        """
        if not tenant_id or not observation_id:
            return []
        states = (LOCATION_FACT_ACTIVE, LOCATION_FACT_SUPERSEDED)
        pool = await self._ensure_pool()
        if pool is None:
            rows = [
                row for row in self._store.values()
                if row.get("tenant_id") == tenant_id
                and row.get("lifecycle_state") in states
                and (row.get("source_observation_id") == observation_id
                     or observation_id in (row.get("observation_ids") or ()))
            ]
            rows.sort(key=lambda row: str(row.get("location_id", "")))
            return rows[:limit]
        await self._ensure_table()
        rows = await pool.fetch(
            f"SELECT data FROM {self.table_name} "
            "WHERE tenant_id = $1 AND data->>'lifecycle_state' = ANY($2::text[]) "
            "AND (data->>'source_observation_id' = $3 OR data->'observation_ids' ? $3) "
            "ORDER BY id ASC LIMIT $4",
            tenant_id, list(states), observation_id, limit,
        )
        return [json.loads(row["data"]) for row in rows]

    async def supersede(
        self,
        location_id: str,
        *,
        superseded_by: str,
        tenant_id: str,
    ) -> Optional[dict]:
        """Close one active fact because a newer one replaced it (kept, not deleted)."""
        row = await self.find_by_id(location_id)
        if row is None or row.get("lifecycle_state") != LOCATION_FACT_ACTIVE:
            return row
        if row.get("tenant_id") != tenant_id:
            return None
        row.update({
            "lifecycle_state": LOCATION_FACT_SUPERSEDED,
            "superseded_at": utc_now().isoformat(),
            "superseded_by": superseded_by,
        })
        return await self.update(location_id, row)

    @allows_all_rows
    async def active_facts_for_subject(
        self,
        tenant_id: str,
        subject_type: str,
        subject_id: str,
        limit: int = ALL_ROWS,
    ) -> list[dict]:
        """Current (active) location facts for one subject, oldest -> newest.

        Revoked rows are invisible to reads — the soft-revoke honesty the DSR
        eraser relies on. ``subject_type`` is the geographic subject kind
        (``entity`` | ``population`` | ``source``).
        """
        rows = await self.find_many(
            filters={
                "tenant_id": tenant_id,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "lifecycle_state": LOCATION_FACT_ACTIVE,
            },
            limit=limit,
        )
        rows.sort(key=_observed_sort_key)
        return rows

    async def revoke(
        self,
        location_id: str,
        *,
        actor_id: str,
        reason: str,
        tenant_id: Optional[str] = None,
    ) -> Optional[dict]:
        """Governed soft-revoke of one fact row (never a hard delete).

        An active or superseded row can be revoked: a superseded row is still
        history that history reads show. Idempotent: revoking an
        already-revoked (or absent) row is a no-op.
        When ``tenant_id`` is given, a row belonging to another tenant is left
        untouched and ``None`` is returned (fail-closed defence in depth).
        """
        row = await self.find_by_id(location_id)
        if row is None or row.get("lifecycle_state") not in (LOCATION_FACT_ACTIVE, LOCATION_FACT_SUPERSEDED):
            return row
        if tenant_id is not None and row.get("tenant_id") != tenant_id:
            return None
        now = utc_now().isoformat()
        row.update({
            "lifecycle_state": LOCATION_FACT_REVOKED,
            "revoked_at": now,
            "revoked_by": actor_id,
            "revoke_reason": reason,
        })
        return await self.update(location_id, row)

    async def revoke_facts_for_subject(
        self,
        tenant_id: str,
        subject_type: str,
        subject_id: str,
        *,
        actor_id: str,
        reason: str,
    ) -> int:
        """Revoke every active *and superseded* location fact for one subject (DSR erasure).

        Superseded rows are a person's earlier places, which history reads
        (``observed_in_window``) show, so erasure covers them too. Returns the
        number of governed revokes executed — the store's own receipt for the
        DSR propagation step. Never crosses tenants.
        """
        rows = await self.active_facts_for_subject(tenant_id, subject_type, subject_id)
        rows += await self.find_many(
            filters={
                "tenant_id": tenant_id,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "lifecycle_state": LOCATION_FACT_SUPERSEDED,
            },
            limit=ALL_ROWS,
        )
        revoked = 0
        for row in rows:
            updated = await self.revoke(
                row["location_id"],
                actor_id=actor_id,
                reason=reason,
                tenant_id=tenant_id,
            )
            if updated is not None:
                revoked += 1
        return revoked


# Canonical singleton (mirrors ``population_repo`` / ``membership_repo``): one
# shared instance so reads through the geographic360 provider observe writes
# made through the internal boundary.
location_fact_repo = LocationFactRepository()

__all__ = [
    "LOCATION_FACT_ACTIVE",
    "LOCATION_FACT_OBSERVATION_LIMIT",
    "LOCATION_FACT_RECORD_ACTOR",
    "LOCATION_FACT_REVOKED",
    "LOCATION_FACT_SUPERSEDED",
    "LocationFactRepository",
    "location_fact_repo",
]


def _merge_observations(existing: Optional[dict], observation_id: Any) -> list[str]:
    """The row's kept source observations with ``observation_id`` appended."""
    kept: list[str] = []
    if isinstance(existing, dict):
        prior = existing.get("observation_ids")
        if isinstance(prior, list):
            kept = [str(item) for item in prior if isinstance(item, str) and item]
        elif isinstance(existing.get("source_observation_id"), str) and existing["source_observation_id"]:
            kept = [existing["source_observation_id"]]
    if isinstance(observation_id, str) and observation_id:
        kept = [item for item in kept if item != observation_id] + [observation_id]
    return kept[-LOCATION_FACT_OBSERVATION_LIMIT:]

