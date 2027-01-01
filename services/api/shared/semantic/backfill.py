"""Rebuild and reconcile the semantic fact store from Bronze (C6).

New events reach ``semantic_facts`` from the stream projector, which never
fails an event because its fact could not be stored. This module is what makes
that safe: it reads Bronze in keyset pages, interprets each row exactly as the
stream projector does (the SDK or the provider interpreter), and compares the
result with the store.

* :func:`backfill_tenant` stores every fact (idempotent on the fact id).
* :func:`reconcile_tenant_facts` also reports which facts were missing, and
  stores only those.

Neither brings back what may no longer be processed: each row passes
:func:`ingestion.ingestion.readmission.replay_refusal` first, and refusals are
counted by reason. Rows whose payload was externalized by compaction are
counted, not skipped silently; rehydrating them is a separate pass.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from shared.semantic.store import SemanticFactStore

PAGE = 1000


def fact_from_bronze_payload(payload: dict[str, Any], tenant_id: str) -> Any:
    """The canonical fact one Bronze payload states, or ``None``."""
    from ingestion.ingestion.spine import is_provider_canonical_event
    from ingestion.ingestion.workers import _bus_payload_to_sdk_envelope
    from shared.semantic.normalize import fact_from_provider_event, fact_from_sdk_event

    if is_provider_canonical_event(payload):
        return fact_from_provider_event(payload) if payload.get("tenant_id") == tenant_id else None
    return fact_from_sdk_event(_bus_payload_to_sdk_envelope(payload), tenant_id=tenant_id)


async def _bronze_page(pool: Any, tenant_id: str, after: str, limit: int,
                       since: Optional[datetime], until: Optional[datetime]) -> list[dict[str, Any]]:
    if pool is None:
        from repositories.repos import _IN_MEMORY_STORES
        from shared.temporal.instant import coerce_utc_lenient

        def inside(row: dict[str, Any]) -> bool:
            received = coerce_utc_lenient(row.get("received_at"))
            return (since is None or (received is not None and received >= since)) and (
                until is None or (received is not None and received < until))

        rows = [{**row, "id": str(key)}
                for key, row in _IN_MEMORY_STORES.setdefault("bronze_sdk_events", {}).items()
                if row.get("tenant_id") == tenant_id and str(key) > after and inside(row)]
        return sorted(rows, key=lambda row: row["id"])[:limit]
    return await pool.fetch(
        "SELECT id, payload, payload_externalized FROM bronze_sdk_events "
        "WHERE tenant_id = $1 AND id > $2 "
        "AND ($4::timestamptz IS NULL OR received_at >= $4) "
        "AND ($5::timestamptz IS NULL OR received_at < $5) ORDER BY id LIMIT $3",
        tenant_id, after, limit, since, until)


async def _walk(tenant_id: str, *, pool: Any, store: SemanticFactStore, page: int,
                max_rows: Optional[int], since: Optional[datetime], until: Optional[datetime],
                only_missing: bool, write: bool) -> dict[str, int]:
    from ingestion.ingestion.readmission import replay_refusal

    after = ""
    counts = {"bronze_rows": 0, "facts_written": 0, "facts_missing": 0, "without_meaning": 0,
              "externalized": 0, "refused": 0, "more": 0}
    while True:
        room = page if max_rows is None else min(page, max_rows - counts["bronze_rows"])
        if room <= 0:
            counts["more"] = int(bool(await _bronze_page(pool, tenant_id, after, 1, since, until)))
            return counts
        rows = await _bronze_page(pool, tenant_id, after, room, since, until)
        if not rows:
            return counts
        candidates = []
        for stored in rows:
            row = dict(stored)
            counts["bronze_rows"] += 1
            if row.get("payload_externalized"):
                counts["externalized"] += 1
                continue
            payload = row.get("payload")
            payload = json.loads(payload) if isinstance(payload, str) else (payload or {})
            fact = fact_from_bronze_payload(payload, tenant_id)
            if fact is None:
                counts["without_meaning"] += 1
            else:
                candidates.append((fact, payload))
        if only_missing:
            present = await store.existing_ids(tenant_id, [fact.fact_id for fact, _ in candidates])
            candidates = [(fact, payload) for fact, payload in candidates if fact.fact_id not in present]
        facts = []
        for fact, payload in candidates:
            if await replay_refusal(tenant_id, payload, path="semantic_facts") is None:
                facts.append(fact)
            else:
                counts["refused"] += 1
        if only_missing:
            counts["facts_missing"] += len(facts)
        if write:
            counts["facts_written"] += await store.upsert_many(facts)
        after = str(rows[-1]["id"])


async def backfill_tenant(tenant_id: str, *, pool: Any = None, store: Optional[SemanticFactStore] = None,
                          page: int = PAGE, max_rows: Optional[int] = None) -> dict[str, int]:
    from repositories.repos import get_pool

    pool = pool or await get_pool()
    if pool is None:
        raise RuntimeError("semantic fact backfill needs a database pool")
    return await _walk(tenant_id, pool=pool, store=store or SemanticFactStore(pool), page=page,
                       max_rows=max_rows, since=None, until=None, only_missing=False, write=True)


async def reconcile_tenant_facts(
    tenant_id: str, *, since: Optional[datetime] = None, until: Optional[datetime] = None,
    repair: bool = True, pool: Any = None, store: Optional[SemanticFactStore] = None,
    page: int = PAGE, max_rows: Optional[int] = None,
) -> dict[str, int]:
    """Compare evidence received in ``[since, until)`` with its facts; store the missing ones.

    Rows without a receipt time (older than the column) are only seen by a pass
    without a window.

    ``facts_missing`` counts facts that should exist and did not. ``refused``
    counts missing facts whose event may no longer be processed: they stay
    missing on purpose. ``more`` is 1 when ``max_rows`` stopped the walk early.
    """
    from repositories.repos import get_pool

    pool = pool or await get_pool()
    return await _walk(tenant_id, pool=pool, store=store or SemanticFactStore(pool), page=page,
                       max_rows=max_rows, since=since, until=until, only_missing=True, write=repair)


async def tenants_with_evidence(since: datetime, *, pool: Any = None) -> list[str]:
    """Tenants whose evidence arrived since ``since``."""
    from repositories.repos import _IN_MEMORY_STORES, get_pool
    from shared.temporal.instant import coerce_utc_lenient

    pool = pool or await get_pool()
    if pool is None:
        return sorted({
            str(row["tenant_id"]) for row in _IN_MEMORY_STORES.get("bronze_sdk_events", {}).values()
            if row.get("tenant_id") and (coerce_utc_lenient(row.get("received_at")) or since) >= since
        })
    rows = await pool.fetch(
        "SELECT DISTINCT tenant_id FROM bronze_sdk_events "
        "WHERE received_at >= $1 AND tenant_id IS NOT NULL ORDER BY tenant_id", since)
    return [row["tenant_id"] for row in rows]


__all__ = [
    "backfill_tenant",
    "fact_from_bronze_payload",
    "reconcile_tenant_facts",
    "tenants_with_evidence",
]
