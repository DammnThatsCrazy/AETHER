"""Rebuild provider catalog entries under qualified ids, then drop legacy rows.

Provider catalog products and offers used to be keyed by the provider's native
id; they are now keyed ``{provider}:{account}:{native_id}``
(``catalog_sources.qualified_catalog_id``). An ordinary sync does not rebuild
unchanged products: the provider runtime re-normalizes the stored raw record
with its original id, Bronze deduplicates the canonical event, and no outbox
row reaches the catalog writer. So this module replays the canonical
``commerce.product.updated`` events already stored in ``bronze_sdk_events``
(the same payload the outbox delivers) through
:func:`record_provider_product_event`, oldest first, and only after a clean
replay removes the legacy native-keyed provider rows for that tenant.

Run once per environment after migration ``20261123_commerce_catalog_qualified_ids``,
either as a durable job a tenant admin enqueues for their own catalog
(``POST /v1/jobs`` with ``job_type: commerce.catalog_backfill``; payload
``{"dry_run": true}`` counts only) or from a shell::

    python -m value.commerce.catalog_backfill            # every tenant
    python -m value.commerce.catalog_backfill --tenant T # one tenant
    python -m value.commerce.catalog_backfill --dry-run  # count only

Replays are idempotent (immutable revisions keyed by the event revision), so
running it again is safe.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from typing import Any, AsyncIterator, Optional

from shared.logger.logger import get_logger

logger = get_logger("aether.commerce.catalog_backfill")

_PAGE = 500
_EVENT_TYPE = "commerce.product.updated"
# A legacy (native-keyed) provider row is dropped only once a qualified row for
# the same provider and native id exists, so a product whose stored events
# expired under Bronze retention (nothing to replay) is never lost.
_LEGACY_DELETE = (
    "DELETE FROM {table} AS legacy WHERE legacy.tenant_id = $1 AND legacy.source_provider <> 'sdk' "
    "AND left(legacy.{key}, length(legacy.source_provider) + 1) <> legacy.source_provider || ':' "
    "AND EXISTS (SELECT 1 FROM {table} AS q WHERE q.tenant_id = legacy.tenant_id "
    "AND q.source_provider = legacy.source_provider AND q.data->>'native_id' = legacy.{key} "
    "AND left(q.{key}, length(q.source_provider) + 1) = q.source_provider || ':')"
)


def _payload(value: Any) -> Optional[dict[str, Any]]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, dict) or value.get("source_type") != "provider":
        return None
    return value


_UNRECOVERABLE = object()


async def _row_payload(row: dict, compactor: Any) -> Any:
    """A row's provider payload, hydrated when compaction externalized it.

    Returns ``None`` for a row that is not a provider event or that a DSR
    erasure tombstoned (removed on purpose), and ``_UNRECOVERABLE`` when an
    externalized payload cannot be read back, which blocks that tenant's
    legacy cleanup.
    """
    if row.get("tombstoned"):
        return None
    if not row.get("payload_externalized"):
        return _payload(row.get("payload"))
    try:
        if compactor is None:
            from shared.storage.compaction import BronzeObjectCompactor

            compactor = BronzeObjectCompactor()
        return _payload(await compactor.read_payload(row))
    except Exception as exc:  # noqa: BLE001 - any unreadable row blocks cleanup
        logger.warning(f"catalog backfill could not hydrate a Bronze row: {type(exc).__name__}")
        return _UNRECOVERABLE


async def _stored_product_events(
    tenant_id: Optional[str], compactor: Any = None,
) -> AsyncIterator[tuple[str, Any]]:
    """``(tenant_id, payload)`` for stored provider product events, oldest first.

    Paged by (received_at, id). Payloads compaction moved to object storage are
    hydrated; ``payload`` is ``_UNRECOVERABLE`` when that fails.
    """
    from repositories.repos import get_pool

    pool = await get_pool()
    if pool is None:
        from repositories.repos import _IN_MEMORY_STORES

        rows = [
            row for row in _IN_MEMORY_STORES.get("bronze_sdk_events", {}).values()
            if row.get("event_type") == _EVENT_TYPE and (tenant_id is None or row.get("tenant_id") == tenant_id)
        ]
        for row in sorted(rows, key=lambda r: (str(r.get("received_at") or ""), str(r.get("id") or ""))):
            payload = await _row_payload(row, compactor)
            if payload is not None:
                yield str(row.get("tenant_id") or ""), payload
        return
    cursor: tuple[str, str] = ("", "")
    while True:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, tenant_id, COALESCE(received_at::text, '') AS received_at, payload,
                       COALESCE(payload_externalized, FALSE) AS payload_externalized,
                       payload_descriptor_id,
                       COALESCE(data->>'tombstoned', 'false') = 'true' AS tombstoned
                FROM bronze_sdk_events
                WHERE event_type = $1 AND ($2::text IS NULL OR tenant_id = $2)
                  AND (COALESCE(received_at::text, ''), id) > ($3, $4)
                ORDER BY COALESCE(received_at::text, ''), id
                LIMIT $5
                """,
                _EVENT_TYPE, tenant_id, cursor[0], cursor[1], _PAGE,
            )
        if not rows:
            return
        for row in rows:
            record = dict(row)
            payload = await _row_payload(record, compactor)
            if payload is not None:
                yield str(record.get("tenant_id") or ""), payload
        cursor = (rows[-1]["received_at"] or "", rows[-1]["id"])


async def _drop_legacy_rows(tenant_ids: set[str]) -> int:
    from repositories.repos import get_pool
    from value.commerce import product_offer_catalog as catalog

    removed = 0
    pool = await get_pool()
    if pool is None:
        for store in (catalog._LOCAL_OFFERS, catalog._LOCAL_PRODUCTS):
            id_field = "offer_id" if store is catalog._LOCAL_OFFERS else "product_id"
            replaced = {
                (row.get("tenant_id"), row.get("source_provider"), row.get("native_id"))
                for row in store.values()
                if str(row.get(id_field) or "").startswith(f"{row.get('source_provider') or ''}:")
            }
            for key in list(store):
                row = store[key]
                provider = row.get("source_provider") or ""
                if (row.get("tenant_id") in tenant_ids and provider != "sdk"
                        and not str(row.get(id_field) or "").startswith(f"{provider}:")
                        and (row.get("tenant_id"), provider, row.get(id_field)) in replaced):
                    del store[key]
                    removed += 1
        return removed
    async with pool.acquire() as conn:
        for tenant_id in sorted(tenant_ids):
            for table, key in (("commerce_catalog_offers", "offer_id"), ("commerce_catalog_products", "product_id")):
                status = await conn.execute(_LEGACY_DELETE.format(table=table, key=key), tenant_id)
                removed += int(str(status).split()[-1] or 0)
    return removed


async def backfill_provider_catalog(tenant_id: Optional[str] = None, *, dry_run: bool = False) -> dict[str, Any]:
    """Replay stored provider product events; drop legacy rows of clean tenants."""
    from value.commerce.catalog_sources import record_provider_product_event

    replayed = written = 0
    failed: dict[str, int] = {}
    tenants: set[str] = set()
    async for row_tenant, payload in _stored_product_events(tenant_id):
        if payload is _UNRECOVERABLE:
            # A product event exists but cannot be read back: its legacy rows
            # must not be dropped, since nothing would rebuild them.
            tenants.add(row_tenant)
            failed[row_tenant] = failed.get(row_tenant, 0) + 1
            continue
        tenant = str(payload.get("tenant_id") or row_tenant)
        tenants.add(tenant)
        replayed += 1
        if dry_run:
            continue
        try:
            written += await record_provider_product_event(payload)
        except Exception as exc:  # noqa: BLE001 - one bad event must not hide the rest
            failed[tenant] = failed.get(tenant, 0) + 1
            logger.warning(f"catalog backfill replay failed for tenant {tenant}: {type(exc).__name__}: {exc}")
    clean = {tenant for tenant in tenants if tenant and tenant not in failed}
    removed = 0 if dry_run else await _drop_legacy_rows(clean)
    return {
        "events_replayed": replayed,
        "revisions_written": written,
        "tenants": len(tenants),
        "tenants_failed": sorted(failed),
        "legacy_rows_removed": removed,
        "dry_run": dry_run,
    }


CATALOG_BACKFILL_JOB_TYPE = "commerce.catalog_backfill"


def register_catalog_backfill_handler() -> None:
    """Register the tenant-invocable backfill job (idempotent).

    The job only ever replays and cleans the calling tenant's own catalog, so a
    tenant admin may run it for themselves.
    """
    from workers.jobs.handlers import HANDLER_REGISTRY, JobOutcome, register_handler

    if CATALOG_BACKFILL_JOB_TYPE in HANDLER_REGISTRY:
        return

    @register_handler(CATALOG_BACKFILL_JOB_TYPE, tenant_invocable=True)
    async def _handle(payload, ctx):
        result = await backfill_provider_catalog(ctx.tenant_id, dry_run=bool((payload or {}).get("dry_run")))
        if result["tenants_failed"]:
            return JobOutcome(status="failed", result=result, error="some stored product events failed to replay")
        return JobOutcome(status="succeeded", result=result)


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild provider catalog entries under qualified ids.")
    parser.add_argument("--tenant", help="limit to one tenant")
    parser.add_argument("--dry-run", action="store_true", help="count stored events; write nothing")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(backfill_provider_catalog(args.tenant, dry_run=args.dry_run))))


if __name__ == "__main__":
    main()
