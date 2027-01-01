"""The semantic fact store (C6): one indexed row per canonical fact.

Writers hand over :class:`SemanticFact` objects (from ``normalize.py``); rows are
idempotent on ``(tenant_id, fact_id)``, so replays and backfills are safe.
Readers count facts per actor for an action, optionally narrowed to an object
and a time window, which is what population qualification asks. Falls back to
memory when no database pool is configured.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from shared.semantic.fact import SemanticFact

TABLE = "semantic_facts"


def _row(fact: SemanticFact) -> dict[str, Any]:
    wire = fact.wire()
    value = fact.value
    return {
        "tenant_id": fact.tenant_id,
        "fact_id": fact.fact_id,
        "action": fact.action,
        "actor_kind": fact.actor.kind,
        "actor_id": fact.actor.ref.id if fact.actor.ref else None,
        "on_behalf_of_id": fact.actor.on_behalf_of.id if fact.actor.on_behalf_of else None,
        "object_kind": fact.object.kind,
        "object_id": fact.object.id,
        "value_amount": getattr(value, "amount", None) if value is not None else None,
        "value_currency": getattr(value, "currency", None) if value is not None else None,
        "occurred_at": fact.time.occurred_at,
        "observed_at": fact.time.observed_at,
        "source_type": fact.provenance.source_type,
        "source_record_id": fact.provenance.source_record_id,
        "binding": fact.binding,
        "data": wire,
    }


class SemanticFactStore:
    """Idempotent writes and bounded per-actor counts over ``semantic_facts``."""

    _memory: dict[tuple[str, str], dict[str, Any]] = {}

    def __init__(self, pool: Any = None) -> None:
        self._pool_override = pool

    async def _pool(self) -> Any:
        if self._pool_override is not None:
            return self._pool_override
        from repositories.repos import get_pool

        return await get_pool()

    async def upsert_many(self, facts: Iterable[SemanticFact]) -> int:
        rows = [_row(f) for f in facts if f is not None]
        if not rows:
            return 0
        pool = await self._pool()
        if pool is None:
            for row in rows:
                self._memory.setdefault((row["tenant_id"], row["fact_id"]), row)
            return len(rows)
        await pool.executemany(
            f"""
            INSERT INTO {TABLE} (tenant_id, fact_id, action, actor_kind, actor_id, on_behalf_of_id,
                object_kind, object_id, value_amount, value_currency, occurred_at, observed_at,
                source_type, source_record_id, binding, data)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::numeric,$10,$11,$12,$13,$14,$15,$16::jsonb)
            ON CONFLICT (tenant_id, fact_id) DO NOTHING
            """,
            [(r["tenant_id"], r["fact_id"], r["action"], r["actor_kind"], r["actor_id"],
              r["on_behalf_of_id"], r["object_kind"], r["object_id"],
              None if r["value_amount"] is None else str(r["value_amount"]), r["value_currency"],
              r["occurred_at"], r["observed_at"], r["source_type"], r["source_record_id"],
              r["binding"], json.dumps(r["data"], default=str)) for r in rows],
        )
        return len(rows)

    async def existing_ids(self, tenant_id: str, fact_ids: list[str]) -> set[str]:
        """Which of these facts are stored for the tenant."""
        if not fact_ids:
            return set()
        pool = await self._pool()
        if pool is None:
            return {fact_id for fact_id in fact_ids if (tenant_id, fact_id) in self._memory}
        rows = await pool.fetch(
            f"SELECT fact_id FROM {TABLE} WHERE tenant_id = $1 AND fact_id = ANY($2::text[])",
            tenant_id, list(fact_ids),
        )
        return {row["fact_id"] for row in rows}

    async def for_object(
        self, tenant_id: str, object_kind: str, object_id: str, *, known_at: datetime, limit: int,
    ) -> list[dict[str, Any]]:
        """Facts about one object that were known at ``known_at``, newest first."""
        pool = await self._pool()
        if pool is None:
            rows = [row for (tenant, _), row in self._memory.items()
                    if tenant == tenant_id and row["object_kind"] == object_kind and row["object_id"] == object_id
                    and (row["observed_at"] or row["occurred_at"]) <= known_at]
            return sorted(rows, key=lambda row: (row["occurred_at"], row["fact_id"]), reverse=True)[:limit]
        return [dict(row) for row in await pool.fetch(
            f"SELECT * FROM {TABLE} WHERE tenant_id = $1 AND object_id = $3 AND object_kind = $2 "
            "AND COALESCE(observed_at, occurred_at) <= $4 ORDER BY occurred_at DESC, fact_id DESC LIMIT $5",
            tenant_id, object_kind, object_id, known_at, limit)]

    async def valued_objects(
        self, tenant_id: str, actor_ids: list[str], *, known_at: datetime, limit: int,
    ) -> list[tuple[str, str]]:
        """Objects the actors gave or got a value on, known at ``known_at``, newest first."""
        wanted = sorted({str(actor) for actor in actor_ids if actor})
        if not tenant_id or not wanted:
            return []
        pool = await self._pool()
        if pool is None:
            newest: dict[tuple[str, str], datetime] = {}
            for (tenant, _), row in self._memory.items():
                if (tenant == tenant_id and (row["actor_id"] in wanted or row["on_behalf_of_id"] in wanted)
                        and row["value_amount"] is not None and row["object_id"]
                        and (row["observed_at"] or row["occurred_at"]) <= known_at):
                    key = row["object_kind"], row["object_id"]
                    newest[key] = max(newest.get(key, row["occurred_at"]), row["occurred_at"])
            return sorted(newest, key=lambda key: (newest[key], key), reverse=True)[:limit]
        return [(row["object_kind"], row["object_id"]) for row in await pool.fetch(
            f"SELECT object_kind, object_id FROM {TABLE} WHERE tenant_id = $1 "
            "AND (actor_id = ANY($2::text[]) OR on_behalf_of_id = ANY($2::text[])) AND value_amount IS NOT NULL "
            "AND object_id IS NOT NULL AND object_id <> '' AND COALESCE(observed_at, occurred_at) <= $3 "
            "GROUP BY object_kind, object_id ORDER BY MAX(occurred_at) DESC, object_kind DESC, object_id DESC LIMIT $4",
            tenant_id, wanted, known_at, limit)]

    async def count_by_actor(
        self, tenant_id: str, actor_ids: list[str], action: str, *,
        object_kind: Optional[str] = None, object_id: Optional[str] = None,
        within_days: Optional[int] = None, now: Optional[datetime] = None,
    ) -> dict[str, dict[str, Any]]:
        """``{actor_id: {"count": n, "fact_ids": [...up to 5]}}`` for actors with any match."""
        if not actor_ids:
            return {}
        since = None
        if within_days is not None:
            since = (now or datetime.now(timezone.utc)) - timedelta(days=within_days)
        pool = await self._pool()
        if pool is None:
            out: dict[str, dict[str, Any]] = {}
            wanted = set(actor_ids)
            for (tenant, _), row in self._memory.items():
                if tenant != tenant_id or row["actor_id"] not in wanted or row["action"] != action:
                    continue
                if object_kind and row["object_kind"] != object_kind:
                    continue
                if object_id and row["object_id"] != object_id:
                    continue
                if since is not None and row["occurred_at"] < since:
                    continue
                entry = out.setdefault(row["actor_id"], {"count": 0, "fact_ids": []})
                entry["count"] += 1
                if len(entry["fact_ids"]) < 5:
                    entry["fact_ids"].append(row["fact_id"])
            return out
        rows = await pool.fetch(
            f"""
            SELECT actor_id, COUNT(*) AS n, (ARRAY_AGG(fact_id ORDER BY occurred_at DESC))[1:5] AS ids
            FROM {TABLE}
            WHERE tenant_id = $1 AND actor_id = ANY($2::text[]) AND action = $3
              AND ($4::text IS NULL OR object_kind = $4)
              AND ($5::text IS NULL OR object_id = $5)
              AND ($6::timestamptz IS NULL OR occurred_at >= $6)
            GROUP BY actor_id
            """,
            tenant_id, list(actor_ids), action, object_kind, object_id, since,
        )
        return {r["actor_id"]: {"count": int(r["n"]), "fact_ids": list(r["ids"] or [])} for r in rows}

    async def activity_summary(
        self, tenant_id: str, actor_ids: list[str], *, until: Optional[datetime] = None,
    ) -> dict[str, Any]:
        """Canonical activity for actors: counts by action, source and object kind.

        Facts performed by the actors or on their behalf, optionally only those
        that occurred by ``until`` (an as-of read). Up to five newest fact ids.
        """
        wanted = sorted({str(a) for a in actor_ids if a})
        empty = {"total": 0, "byAction": {}, "bySource": {}, "byObjectKind": {},
                 "firstAt": None, "lastAt": None, "factIds": []}
        if not tenant_id or not wanted:
            return empty
        pool = await self._pool()
        if pool is None:
            rows = [row for (tenant, _), row in self._memory.items() if tenant == tenant_id
                    and (row["actor_id"] in wanted or row["on_behalf_of_id"] in wanted)
                    and (until is None or row["occurred_at"] <= until)]
            if not rows:
                return empty
            rows.sort(key=lambda r: r["occurred_at"])
            out = dict(empty, total=len(rows), byAction={}, bySource={}, byObjectKind={})
            for row in rows:
                for key, field in (("byAction", "action"), ("bySource", "source_type"),
                                   ("byObjectKind", "object_kind")):
                    out[key][row[field]] = out[key].get(row[field], 0) + 1
            out["firstAt"] = rows[0]["occurred_at"].isoformat()
            out["lastAt"] = rows[-1]["occurred_at"].isoformat()
            out["factIds"] = [r["fact_id"] for r in reversed(rows[-5:])]
            return out
        where = (f"FROM {TABLE} WHERE tenant_id = $1 AND (actor_id = ANY($2::text[]) "
                 "OR on_behalf_of_id = ANY($2::text[])) AND ($3::timestamptz IS NULL OR occurred_at <= $3)")
        groups = await pool.fetch(
            f"SELECT 'action' AS dim, action AS key, COUNT(*) AS n {where} GROUP BY action "
            f"UNION ALL SELECT 'source', source_type, COUNT(*) {where} GROUP BY source_type "
            f"UNION ALL SELECT 'kind', object_kind, COUNT(*) {where} GROUP BY object_kind",
            tenant_id, wanted, until,
        )
        if not groups:
            return empty
        span = await pool.fetchrow(
            f"SELECT MIN(occurred_at) AS first_at, MAX(occurred_at) AS last_at, "
            f"(ARRAY_AGG(fact_id ORDER BY occurred_at DESC))[1:5] AS ids {where}",
            tenant_id, wanted, until,
        )
        out = dict(empty, byAction={}, bySource={}, byObjectKind={})
        target = {"action": out["byAction"], "source": out["bySource"], "kind": out["byObjectKind"]}
        for g in groups:
            target[g["dim"]][g["key"]] = int(g["n"])
        out["total"] = sum(out["byAction"].values())
        out["firstAt"] = span["first_at"].isoformat() if span and span["first_at"] else None
        out["lastAt"] = span["last_at"].isoformat() if span and span["last_at"] else None
        out["factIds"] = list(span["ids"] or []) if span else []
        return out

    async def delete_import(self, tenant_id: str, import_id: str) -> int:
        """Remove a rolled-back import's facts (record ids are ``{import_id}:...``)."""
        if not tenant_id or not import_id:
            return 0
        prefix = f"{import_id}:"
        pool = await self._pool()
        if pool is None:
            doomed = [k for k, row in self._memory.items() if k[0] == tenant_id
                      and row["source_type"] == "import" and str(row["source_record_id"]).startswith(prefix)]
            for key in doomed:
                del self._memory[key]
            return len(doomed)
        status = await pool.execute(
            f"DELETE FROM {TABLE} WHERE tenant_id = $1 AND source_type = 'import' "
            "AND left(source_record_id, length($2)) = $2",
            tenant_id, prefix,
        )
        try:
            return int(str(status).rsplit(" ", 1)[-1])
        except ValueError:
            return 0

    async def erase_subject(self, tenant_id: str, refs: Iterable[str]) -> int:
        """Erasure: facts the subject performed, was acted for, or that were about it."""
        wanted = sorted({str(r) for r in refs if r})
        if not wanted:
            return 0
        pool = await self._pool()
        if pool is None:
            doomed = [k for k, row in self._memory.items() if k[0] == tenant_id and (
                row["actor_id"] in wanted or row["on_behalf_of_id"] in wanted or row["object_id"] in wanted)]
            for key in doomed:
                del self._memory[key]
            return len(doomed)
        status = await pool.execute(
            f"DELETE FROM {TABLE} WHERE tenant_id = $1 AND (actor_id = ANY($2::text[]) "
            "OR on_behalf_of_id = ANY($2::text[]) OR object_id = ANY($2::text[]))",
            tenant_id, wanted,
        )
        try:
            return int(str(status).rsplit(" ", 1)[-1])
        except ValueError:
            return 0


async def record_sdk_envelope(envelope: dict[str, Any], tenant_id: str,
                              store: Optional[SemanticFactStore] = None) -> int:
    """Normalize one SDK envelope and store its fact (0 when it has no meaning)."""
    from shared.semantic.normalize import fact_from_sdk_event

    fact = fact_from_sdk_event(envelope, tenant_id=tenant_id)
    return await (store or SemanticFactStore()).upsert_many([fact] if fact else [])


async def record_provider_event(payload: dict[str, Any],
                                store: Optional[SemanticFactStore] = None) -> int:
    """Normalize one canonical provider event and store its fact (WO-03)."""
    from shared.semantic.normalize import fact_from_provider_event

    fact = fact_from_provider_event(payload)
    return await (store or SemanticFactStore()).upsert_many([fact] if fact else [])


async def record_import_records(records: list[dict[str, Any]], *, tenant_id: str, import_id: str,
                                committed_at: Any, store: Optional[SemanticFactStore] = None) -> int:
    """Interpret and store a committed import's records (WO-03); returns rows written."""
    from shared.semantic.normalize import fact_from_import_record

    facts = [f for f in (fact_from_import_record(r, tenant_id=tenant_id, import_id=import_id,
                                                 committed_at=committed_at) for r in records) if f]
    return await (store or SemanticFactStore()).upsert_many(facts)


async def record_access_interaction(metadata: dict[str, Any], *, tenant_id: str, record_id: str,
                                    actor_id: Optional[str], actor_type: Optional[str],
                                    occurred_at: Any, store: Optional[SemanticFactStore] = None) -> int:
    """Interpret and store one audited MCP / CLI interaction (WO-03)."""
    from shared.semantic.normalize import fact_from_access_interaction

    fact = fact_from_access_interaction(metadata, tenant_id=tenant_id, record_id=record_id,
                                        actor_id=actor_id, actor_type=actor_type,
                                        occurred_at=occurred_at)
    return await (store or SemanticFactStore()).upsert_many([fact] if fact else [])


__all__ = [
    "SemanticFactStore",
    "TABLE",
    "record_access_interaction",
    "record_import_records",
    "record_provider_event",
    "record_sdk_envelope",
]
