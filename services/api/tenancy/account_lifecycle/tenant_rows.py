"""Erase everything a deleted tenant still has stored, table by table.

The tables come from the database, not from a list someone has to keep: every
base table with a tenant column is visited. What happens to a table's rows is
its written rule in ``config/storage_policies.yaml``: rows kept by law (or by
``preserve``) stay and are counted, everything else is deleted. A table without
a rule is left alone and named, so the deletion is never called complete.
"""
from __future__ import annotations

from typing import Any, Optional

from shared.logger.logger import get_logger
from shared.storage.manager import load_storage_policies

logger = get_logger("aether.account_lifecycle.tenant_rows")

TENANT_COLUMNS = ("tenant_id", "tenant_scope", "tenant_ref")
# Needed after the tenant is gone: refuses exports built before the deletion.
KEPT_AS_FENCE = frozenset({"governance_revocation_epochs"})
# Kept under ``legal`` retention while the tenant exists, erased with its owner.
ERASED_WITH_OWNER = frozenset({"identity_scenario_execution_evidence"})
# Lake tables are created on first use, one per source, so not each has a rule.
LAKE_PREFIXES = ("bronze_", "silver_", "gold_")
_BATCH = 10_000
_PAGE = 500


class TenantLegalHoldError(RuntimeError):
    """A legal hold covers data this deletion would erase."""


async def active_holds(tenant_id: str) -> list[dict]:
    from repositories.repos import StorageLegalHoldRepository

    repo, holds = StorageLegalHoldRepository(), []
    while page := await repo.find_many(
        filters={"tenant_id": tenant_id, "status": "active"}, limit=_PAGE, offset=len(holds),
    ):
        holds += page
    return holds


async def refuse_if_wholly_held(tenant_id: str) -> None:
    """Raise when a legal hold covers the whole tenant, before anything is erased."""
    for hold in await active_holds(tenant_id):
        if not hold.get("resource_type") and not hold.get("subject_ref"):
            raise TenantLegalHoldError(f"legal hold {hold.get('hold_id')} covers the whole tenant")


def _why_kept(table: str, held: set[str]) -> Optional[str]:
    """Why this table's rows stay, or None when they are erased."""
    if table in KEPT_AS_FENCE:
        return "deletion fence"
    if table in held or "" in held:
        return "legal hold"
    if table in ERASED_WITH_OWNER:
        return None
    policy = load_storage_policies().get(table)
    if policy is None:
        return None if table.startswith(LAKE_PREFIXES) else "no storage policy"
    if policy.retention_class == "legal" or policy.delete_behavior == "preserve":
        return f"retention: {policy.retention_class}, {policy.delete_behavior}"
    return None


async def erase_tenant_rows(tenant_id: str, *, handled: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Erase the tenant's rows everywhere except ``handled`` tables.

    Returns ``{"erased": {table: rows}, "kept": {table: {"rows", "reason"}}}``
    for tables that had rows. Safe to repeat.
    """
    if not tenant_id:
        raise ValueError("a tenant erasure needs a tenant")
    from repositories.repos import get_pool

    held = {str(h.get("resource_type") or "") for h in await active_holds(tenant_id)}
    pool = await get_pool()
    report = (
        _erase_in_memory(tenant_id, handled, held) if pool is None
        else await _erase_in_postgres(pool, tenant_id, handled, held)
    )
    logger.info(
        "tenant rows erased: tenant=%s tables=%d rows=%d kept_tables=%d",
        tenant_id, len(report["erased"]), sum(report["erased"].values()), len(report["kept"]),
    )
    return report


def raise_if_held(report: dict[str, Any]) -> None:
    held = sorted(t for t, kept in report["kept"].items() if kept["reason"] == "legal hold")
    if held:
        raise TenantLegalHoldError(f"legal hold on {', '.join(held)}; the rest is erased, retry once it is released")


def undecided(report: dict[str, Any]) -> list[str]:
    """Tables left alone for a reason nobody decided: the deletion is not complete."""
    return sorted(t for t, kept in report["kept"].items() if kept["reason"] in {"no storage policy", "still referenced"})


def _erase_in_memory(tenant_id: str, handled: frozenset[str], held: set[str]) -> dict[str, Any]:
    from ingestion.silver import writer as silver_writer
    from repositories.repos import _IN_MEMORY_STORES
    from repositories.typed_repo import _TYPED_IN_MEMORY_STORES

    def owned(row: Any) -> bool:
        return isinstance(row, dict) and tenant_id in (row.get(c) for c in (*TENANT_COLUMNS, "tenantId"))

    report: dict[str, Any] = {"erased": {}, "kept": {}}
    stores: list[tuple[str, Any]] = [
        *_IN_MEMORY_STORES.items(), *silver_writer._local_tables.items(), *_TYPED_IN_MEMORY_STORES.items(),
    ]
    for table, store in stores:
        if table in handled:
            continue
        rows = list(store.values()) if isinstance(store, dict) else list(store)
        count = sum(map(owned, rows))
        if not count:
            continue
        if reason := _why_kept(table, held):
            report["kept"][table] = {"rows": count, "reason": reason}
            continue
        if isinstance(store, dict):
            for key in [k for k, row in store.items() if owned(row)]:
                del store[key]
        else:
            store[:] = [row for row in store if not owned(row)]
        report["erased"][table] = report["erased"].get(table, 0) + count
    return report


def _owned_sql(columns: set[str]) -> str:
    """Rows of tenant $1. Older JSONB rows name the tenant only inside ``data``."""
    column = next(c for c in TENANT_COLUMNS if c in columns)
    sql = f't."{column}" = $1'
    if "data" in columns:
        sql += (f" OR (COALESCE(t.\"{column}\", '') = '' AND "
                "(t.data->>'tenant_id' = $1 OR t.data->>'tenantId' = $1))")
    return f"({sql})"


def _children_first(tables: list[str], links: list[dict]) -> list[str]:
    """Tables ordered so that one is visited after every table that refers to it."""
    referrers: dict[str, set[str]] = {t: set() for t in tables}
    for link in links:
        if link["child"] != link["parent"] and link["parent"] in referrers and link["child"] in referrers:
            referrers[link["parent"]].add(link["child"])
    ordered: list[str] = []
    while referrers:
        # A cycle has no first table: take the next by name, and the rows its
        # partner still refers to are left and reported.
        ready = sorted(t for t, kids in referrers.items() if not kids & referrers.keys()) or [min(referrers)]
        for table in ready:
            del referrers[table]
        ordered += ready
    return ordered


async def _erase_in_postgres(pool: Any, tenant_id: str, handled: frozenset[str], held: set[str]) -> dict[str, Any]:
    columns: dict[str, set[str]] = {}
    for row in await pool.fetch(
        "SELECT c.table_name, c.column_name FROM information_schema.columns c "
        "JOIN information_schema.tables t USING (table_schema, table_name) "
        "WHERE c.table_schema = current_schema() AND t.table_type = 'BASE TABLE' "
        "AND (c.column_name = ANY($1::text[]) OR (c.column_name = 'data' AND c.data_type = 'jsonb'))",
        list(TENANT_COLUMNS),
    ):
        columns.setdefault(row["table_name"], set()).add(row["column_name"])
    columns = {t: cols for t, cols in columns.items() if cols & set(TENANT_COLUMNS) and t not in handled}
    links = [dict(row) for row in await pool.fetch(
        "SELECT child.relname AS child, parent.relname AS parent, con.confdeltype::text AS on_delete, "
        "ARRAY(SELECT a.attname::text FROM unnest(con.conkey) WITH ORDINALITY k(n, i) "
        "JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.n ORDER BY k.i) AS child_columns, "
        "ARRAY(SELECT a.attname::text FROM unnest(con.confkey) WITH ORDINALITY k(n, i) "
        "JOIN pg_attribute a ON a.attrelid = con.confrelid AND a.attnum = k.n ORDER BY k.i) AS parent_columns "
        "FROM pg_constraint con JOIN pg_class child ON child.oid = con.conrelid "
        "JOIN pg_class parent ON parent.oid = con.confrelid "
        "WHERE con.contype = 'f' AND con.connamespace = current_schema()::regnamespace"
    )]
    report: dict[str, Any] = {"erased": {}, "kept": {}}
    for table in _children_first(sorted(columns), links):
        owned = _owned_sql(columns[table])
        reason = _why_kept(table, held)
        if reason is None:
            if erased := await _delete_rows(pool, table, owned, _unreferenced_sql(table, links, columns), tenant_id):
                report["erased"][table] = erased
        left = await pool.fetchval(f'SELECT count(*) FROM "{table}" t WHERE {owned}', tenant_id)
        if left:
            report["kept"][table] = {"rows": left, "reason": reason or ""}
    for table, kept in report["kept"].items():
        kept["reason"] = kept["reason"] or _why_left(table, links, report["kept"])
    return report


def _why_left(table: str, links: list[dict], kept: dict[str, dict]) -> str:
    names = sorted({link["child"] for link in links if link["parent"] == table and link["child"] in kept})
    return f"named by kept rows in {', '.join(names)}" if names else "still referenced"


def _unreferenced_sql(table: str, links: list[dict], columns: dict[str, set[str]]) -> str:
    """Skip a row that something kept still points at.

    Tables that refer to this one were visited first, so a row still there is
    one that stays. Deleting its parent would fail, or cascade and take the
    kept record with it. A cascade into a table without a tenant column is how
    that table's rows are meant to go.
    """
    clauses = []
    for link in links:
        if link["parent"] != table or link["child"] == table:
            continue
        if link["on_delete"] in "nd" or (link["on_delete"] == "c" and link["child"] not in columns):
            continue
        match = " AND ".join(
            f'r."{c}" = t."{p}"' for c, p in zip(link["child_columns"], link["parent_columns"], strict=True)
        )
        clauses.append(f' AND NOT EXISTS (SELECT 1 FROM "{link["child"]}" r WHERE {match})')
    return "".join(clauses)


async def _delete_rows(pool: Any, table: str, owned: str, unreferenced: str, tenant_id: str) -> int:
    """Delete in batches, so one large table never outlasts the statement timeout."""
    total = 0
    while True:
        async with pool.acquire() as conn, conn.transaction():
            # Lets the append-only proof tables go with their owner.
            await conn.execute("SELECT set_config('aether.tenant_erasure', 'on', true)")
            result = await conn.execute(
                f'DELETE FROM "{table}" WHERE ctid = ANY(ARRAY('
                f'SELECT t.ctid FROM "{table}" t WHERE {owned}{unreferenced} LIMIT {_BATCH}))',
                tenant_id,
            )
        count = int(result.split()[-1])
        total += count
        if count < _BATCH:
            return total


async def erase_tenant_objects(tenant_id: str) -> int:
    """Delete the tenant's stored files: uploads, exports, reports, packed events.

    Runs before the rows go, because the rows are what say where a file is.
    """
    from ingestion.data_exchange.storage import tenant_object_prefix
    from repositories.repos import StorageDescriptorRepository
    from shared.storage.object_store import get_object_store

    repo, descriptors = StorageDescriptorRepository(), []
    while page := await repo.find_many(filters={"tenant_id": tenant_id}, limit=_PAGE, offset=len(descriptors)):
        descriptors += page
    packed = {str(d["locator"]) for d in descriptors if d.get("locator") and not d.get("tombstoned")}
    try:
        store = get_object_store()
    except (ValueError, RuntimeError):
        if packed:
            raise
        return 0  # no object storage here, so no file was ever written
    prefixes = [tenant_object_prefix(tenant_id)] + [
        f"{name}/{tenant_id}/" for name, policy in load_storage_policies().items() if policy.allow_object_externalization
    ]
    keys = packed.union(*(store.list(prefix) for prefix in prefixes))
    return sum(1 for key in sorted(keys) if store.delete(key))


async def erase_tenant_caches(tenant_id: str) -> int:
    from dependencies.providers import get_registry
    from repositories.repos import analytics_query_cache_pattern
    from shared.cache.cache import CacheKey

    cache, removed = get_registry().cache, 0
    for pattern in (
        f"aether:graph:query:{tenant_id}:*", f"aether:graph:facets:{tenant_id}:*",
        f"aether:graph:replay:{tenant_id}:*", analytics_query_cache_pattern(tenant_id),
        CacheKey.profile(tenant_id, "*"), CacheKey.consent(tenant_id, "*"),
    ):
        removed += int(await cache.delete_pattern(pattern) or 0)
    return removed
