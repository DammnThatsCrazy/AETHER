"""Backfill the semantic fact store from Bronze (C6).

New events reach ``semantic_facts`` from the stream projector. Events ingested
before that, or a store rebuilt after a change, come from here: Bronze rows are
read in keyset pages, turned back into SDK envelopes exactly as the stream
projector does, normalized, and upserted (idempotent on the fact id). Rows whose
payload was externalized by compaction are counted and reported, not skipped
silently; rehydrating them is a separate pass.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from shared.semantic.store import SemanticFactStore

PAGE = 1000


async def backfill_tenant(tenant_id: str, *, pool: Any = None, store: Optional[SemanticFactStore] = None,
                          page: int = PAGE, max_rows: Optional[int] = None) -> dict[str, int]:
    from ingestion.ingestion.workers import _bus_payload_to_sdk_envelope
    from repositories.repos import get_pool
    from shared.semantic.normalize import fact_from_sdk_event

    pool = pool or await get_pool()
    if pool is None:
        raise RuntimeError("semantic fact backfill needs a database pool")
    store = store or SemanticFactStore(pool)
    after = ""
    counts = {"bronze_rows": 0, "facts_written": 0, "without_meaning": 0, "externalized": 0}
    while max_rows is None or counts["bronze_rows"] < max_rows:
        rows = await pool.fetch(
            "SELECT id, payload, payload_externalized FROM bronze_sdk_events "
            "WHERE tenant_id = $1 AND id > $2 ORDER BY id LIMIT $3", tenant_id, after, page)
        if not rows:
            break
        facts = []
        for row in rows:
            counts["bronze_rows"] += 1
            if row["payload_externalized"]:
                counts["externalized"] += 1
                continue
            payload = row["payload"]
            payload = json.loads(payload) if isinstance(payload, str) else (payload or {})
            fact = fact_from_sdk_event(_bus_payload_to_sdk_envelope(payload), tenant_id=tenant_id)
            if fact is None:
                counts["without_meaning"] += 1
            else:
                facts.append(fact)
        counts["facts_written"] += await store.upsert_many(facts)
        after = rows[-1]["id"]
    return counts


__all__ = ["backfill_tenant"]
