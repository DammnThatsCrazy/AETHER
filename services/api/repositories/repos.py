"""
Aether Backend — Repository Pattern
Each service accesses data stores through repository classes that abstract
query logic from business logic.

Backend selection:
- AETHER_ENV=local → in-memory dicts (no database required)
- AETHER_ENV=staging/production → asyncpg PostgreSQL with connection pooling
  Set DATABASE_URL env var to the PostgreSQL connection string.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import os
import re
import uuid
from abc import ABC
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from typing import Any, Callable, Iterable, Optional, TypeVar

from shared.common.all_rows import ALL_ROWS, allows_all_rows
from shared.cache.cache import TTL, CacheClient, CacheKey
from shared.common.common import ConflictError, NotFoundError, utc_now
from shared.graph.graph import (
    Edge, EdgeType, GraphClient, Vertex, VertexType, tenant_of, user_vertex_id,
)
from shared.logger.logger import get_logger
from shared.privacy.named_people import named_in_properties, properties_name_sql
from shared.temporal.instant import coerce_utc_lenient
from shared.freshness.source_watermarks import advances_watermark

logger = get_logger("aether.repository")

T = TypeVar("T", bound=dict)

# Optional asyncpg import
try:
    import asyncpg
    ASYNCPG_AVAILABLE = True
except ImportError:
    asyncpg = None  # type: ignore[assignment]
    ASYNCPG_AVAILABLE = False


def _is_local_env() -> bool:
    return os.getenv("AETHER_ENV", "local").lower() == "local"


def _database_url() -> str:
    return os.getenv("DATABASE_URL", "")


# Shared connection pool (singleton, guarded by lock to prevent race conditions)
_pool: Optional[Any] = None
_pool_lock = asyncio.Lock()

# Strict table name validation (alphanumeric + underscores only)
_TABLE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


async def _init_connection(conn: Any) -> None:
    """Per-connection init: set PostgreSQL-side timeouts and application name."""
    await conn.execute("SET statement_timeout = '30s'")
    await conn.execute("SET idle_in_transaction_session_timeout = '60s'")
    await conn.execute("SET application_name = 'aether-backend'")


async def get_pool() -> Any:
    """Get or create the shared asyncpg connection pool (thread-safe)."""
    global _pool
    if _pool is not None:
        return _pool

    async with _pool_lock:
        # Double-check after acquiring lock
        if _pool is not None:
            return _pool

        url = _database_url()
        if not url:
            if _is_local_env():
                return None
            raise RuntimeError(
                "DATABASE_URL not set. Required in non-local environments. "
                "Set AETHER_ENV=local for in-memory fallback."
            )
        if not ASYNCPG_AVAILABLE:
            if _is_local_env():
                logger.warning("asyncpg not installed — using in-memory repositories")
                return None
            raise RuntimeError("asyncpg required for production: pip install asyncpg>=0.29")

        from config.settings import settings as _settings
        db_cfg = _settings.timescaledb
        _pool = await asyncpg.create_pool(
            url,
            min_size=db_cfg.pool_min,
            max_size=db_cfg.pool_max,
            command_timeout=30,
            statement_cache_size=100,
            init=_init_connection,
        )
        logger.info(
            f"Database pool created (asyncpg, {url.split('@')[-1] if '@' in url else url}, "
            f"min={db_cfg.pool_min} max={db_cfg.pool_max})"
        )
        return _pool


async def close_pool() -> None:
    global _pool
    if _pool:
        await _pool.close()
        _pool = None
        logger.info("Database pool closed")


# ═══════════════════════════════════════════════════════════════════════════
# BASE REPOSITORY — auto-selects PostgreSQL or in-memory
# ═══════════════════════════════════════════════════════════════════════════

# Shared in-memory backing stores keyed by table_name.
#
# Without this, each BaseRepository instance owns a private `_store`. Routes
# that hold module-level repo singletons (services/api/value/flows/routes.py,
# services/api/identity/entities/routes.py, services/api/actions/agent/user_agents.py, etc.) would
# write into their own copies, and Profile360Aggregator — which constructs
# its own repos — would never observe writes made through the canonical
# routes when AETHER_ENV=local (no Postgres). Sharing a dict per table makes
# the in-memory backend behave like a real database for cross-module reads.
_IN_MEMORY_STORES: dict[str, dict[str, dict]] = {}


def reset_in_memory_stores() -> None:
    """Test helper: empty every in-memory backing store.

    Production code uses Postgres; the in-memory backend is local/dev-only.
    Tests that need isolated state can call this from their fixtures.

    Each table dict is cleared *in place* and the registry mapping is kept.
    Module-level repository singletons (e.g. ``_recommendations`` in
    services/api/intelligence/intelligence/routes.py) cache a reference to their table dict at
    import time. Dropping the registry mapping would orphan those references:
    the singleton would keep writing into a detached dict that a subsequent
    reset can no longer see, leaking state across tests. Clearing in place and
    retaining the (now-empty) mapping keeps every singleton's store reachable
    and resettable, while preserving the one-dict-per-table sharing the
    in-memory backend relies on (see ``_IN_MEMORY_STORES`` docstring).
    """
    for store in _IN_MEMORY_STORES.values():
        store.clear()


def _jsonb_text(value: Any) -> str:
    """Render a filter value the way PostgreSQL's ``->>`` operator renders it.

    ``data->>'k'`` returns the JSON value as text using *JSON* spelling, not
    Python's. ``str(True)`` is ``'True'``; jsonb yields ``'true'``. Binding the
    Python spelling meant a boolean filter matched **nothing** — and it failed
    silently, because an empty result set is indistinguishable from "there are
    no such rows".

    That is not hypothetical. Every boolean filter in this repository was
    affected: ``kyber_containment_switches`` (so a frozen platform reported
    itself unfrozen and no containment switch was ever readable), the stablecoin
    registry, the notification delivery router, and the commerce active-record
    lookup. All four returned ``[]`` forever on PostgreSQL, and all four passed
    their tests, because the in-memory backend compares Python objects directly
    and ``True == True`` holds there. The two backends silently disagreed.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


# ── Explicit-column (``_jsonb_mode = False``) schema awareness ──────────────
# Those repositories write straight into migration-owned columns, so the
# values they bind must match each column's Postgres type: asyncpg rejects an
# ISO-8601 *string* for a ``timestamptz`` column and a Python list for a
# ``text[]`` column that is cast to jsonb. The column set/type map is
# introspected once per table from ``information_schema`` and cached here.
_EXPLICIT_COLUMN_TYPES: dict[str, dict[str, str]] = {}
#: Per table, the ``NOT NULL`` columns that carry a server default. A ``None``
#: for one of these is omitted from the write (the default / current value
#: applies) instead of binding an explicit NULL that violates the constraint.
_EXPLICIT_DEFAULTED_NOT_NULL: dict[str, frozenset[str]] = {}

#: Bookkeeping columns ``BaseRepository.insert``/``update`` stamp on every
#: record. A migration-owned explicit-column table may lack them (e.g.
#: ``notification_intelligence_events`` has ``detected_at``/``updated_at`` but
#: no ``created_at``); they are dropped from the write rather than failing it.
_AUTO_STAMP_COLUMNS = frozenset({"created_at", "updated_at"})

_JSON_DATA_TYPES = frozenset({"json", "jsonb"})
_TIMESTAMPTZ_DATA_TYPE = "timestamp with time zone"


def _explicit_bind(data_type: Optional[str], value: Any) -> tuple[Any, str]:
    """``(bound value, SQL cast suffix)`` for one explicit-column write.

    ``data_type`` is the column's ``information_schema`` type, or ``None`` when
    the schema is unknown (introspection unavailable) — then the legacy rule
    (dict/list → jsonb) applies unchanged.
    """
    if data_type is None:
        if isinstance(value, (dict, list)):
            return json.dumps(value, default=str), "::jsonb"
        return value, ""
    if data_type in _JSON_DATA_TYPES:
        if isinstance(value, (dict, list)):
            return json.dumps(value, default=str), f"::{data_type}"
        # None, or JSON text read back through ``SELECT *`` (asyncpg returns
        # json/jsonb as ``str`` without a codec) — bind as-is.
        return value, f"::{data_type}"
    if data_type == _TIMESTAMPTZ_DATA_TYPE and isinstance(value, str):
        # ``insert``/``update`` stamp ISO strings and ``_row_to_dict`` renders
        # read-back datetimes as ISO strings; asyncpg needs a datetime.
        parsed = coerce_utc_lenient(value)
        return (parsed if parsed is not None else value), ""
    # ARRAY columns take the Python list directly; scalars bind as-is.
    return value, ""


def _explicit_filter_param(data_type: Optional[str], value: Any) -> Any:
    """Bind an equality-filter value against an explicit column's type."""
    if data_type == "boolean":
        if isinstance(value, bool):
            return value
        return _jsonb_text(value).strip().lower() == "true"
    if data_type == _TIMESTAMPTZ_DATA_TYPE and isinstance(value, str):
        parsed = coerce_utc_lenient(value)
        return parsed if parsed is not None else value
    return _jsonb_text(value)


def _row_tenant(record: dict) -> str:
    """The tenant a record names, in either spelling; ``""`` for none."""
    return tenant_of(record) or ""


def _no_rows(status: Any) -> bool:
    """True for an asyncpg ``INSERT 0 0`` / ``UPDATE 0`` command status."""
    return isinstance(status, str) and status.endswith(" 0")


def _matches_filters(row: dict, filters: dict) -> bool:
    """In-memory equivalent of the SQL find_many predicate.

    Most filter keys use straight equality (mirroring `data->>'key' = $n`).
    `tenant_id=None` (or `""`) is special-cased to match legacy unscoped
    rows where the column is NULL or empty — exactly mirroring the SQL
    branch's `(tenant_id IS NULL OR tenant_id = '')`. Without this, the
    Profile 360 aggregator's legacy pass would drop blank-tenant rows
    when running on the in-memory backend even though Postgres returns
    them, leaving the two backends inconsistent.
    """
    for key, value in filters.items():
        if key == "tenant_id" and value in (None, ""):
            actual = row.get("tenant_id")
            if actual not in (None, ""):
                return False
            continue
        if row.get(key) != value:
            return False
    return True


class BaseRepository(ABC):
    """
    Base for relational repositories.

    Production: asyncpg queries against PostgreSQL (auto-creates table).
    Local: in-memory dicts for development, shared across instances of the
    same table so route-level singletons and the Profile 360 aggregator
    observe one consistent view.

    Subclasses whose migration creates explicit named columns (instead of a
    single ``data JSONB`` bag) set ``_jsonb_mode = False``.  The CRUD helpers
    then use ``SELECT *`` / direct column references instead of
    ``SELECT data`` / ``data->>'key'``.
    """

    _jsonb_mode: bool = True
    _default_sort: str = "created_at"
    #: Explicit-column mode only: the JSONB column that holds record keys the
    #: migrated table has no column for (e.g. ``payload``). ``None`` keeps
    #: unknown keys as columns, so an unexpected key fails loudly.
    _payload_column: Optional[str] = None
    #: Explicit-column mode only: record key → migrated column name, for
    #: records whose historical key differs from the migration's column.
    _column_renames: dict[str, str] = {}
    #: ``insert``/``update`` only replace a row owned by the writing tenant
    #: (``COALESCE(tenant_id, '')`` must equal the record's tenant). ``False``
    #: only for tables whose rows are not tenant-owned.
    _tenant_guard: bool = True

    def __init__(self, table_name: str) -> None:
        self.table_name = table_name
        # All instances of a given table share the same dict so writes by one
        # singleton are visible to another (see _IN_MEMORY_STORES docstring).
        self._store: dict[str, dict] = _IN_MEMORY_STORES.setdefault(table_name, {})
        self._pool: Optional[Any] = None
        self._table_ensured = False

    async def _ensure_pool(self) -> Optional[Any]:
        if self._pool is None:
            self._pool = await get_pool()
        return self._pool

    async def _ensure_table(self) -> None:
        """Auto-create JSONB table if it doesn't exist."""
        if self._table_ensured:
            return
        pool = await self._ensure_pool()
        if pool is None:
            self._table_ensured = True
            return
        if not self._jsonb_mode:
            self._table_ensured = True
            return
        safe_name = self.table_name.replace("-", "_").replace(" ", "_")
        if not _TABLE_NAME_RE.match(safe_name):
            raise ValueError(f"Invalid table name: {safe_name!r} — must be alphanumeric/underscores only")
        # Postgres ``CREATE TABLE/INDEX IF NOT EXISTS`` is NOT concurrency-safe:
        # two sessions creating the same relation at once both pass the
        # existence check and the loser fails on ``pg_class_relname_nsp_index``
        # (the API and every worker loop start with their own repository
        # instances, so this raced on every fresh deploy). The bootstrap
        # therefore runs under a per-table transaction-scoped advisory lock —
        # the pattern ``_PostgresGraphBackend.ensure_schema`` uses — and is
        # skipped entirely when the table already exists: a migration-owned
        # table (e.g. ``reward_delivery_jobs`` from
        # ``20260828_reward_delivery_tables``) keeps exactly the schema and
        # indexes Alembic gave it instead of gaining a duplicate runtime index.
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                    f"aether.base_repository.ensure_table:{safe_name}",
                )
                exists = await conn.fetchval(
                    "SELECT to_regclass($1) IS NOT NULL", safe_name
                )
                if not exists:
                    await conn.execute(f"""
                        CREATE TABLE IF NOT EXISTS {safe_name} (
                            id TEXT PRIMARY KEY,
                            data JSONB NOT NULL DEFAULT '{{}}',
                            tenant_id TEXT,
                            created_at TIMESTAMPTZ DEFAULT NOW(),
                            updated_at TIMESTAMPTZ DEFAULT NOW()
                        )
                    """)
                    await conn.execute(f"""
                        CREATE INDEX IF NOT EXISTS idx_{safe_name}_tenant
                        ON {safe_name} (tenant_id)
                    """)
        self._table_ensured = True

    async def _explicit_column_types(self, pool: Any) -> dict[str, str]:
        """``{column: data_type}`` of an explicit-column table (cached).

        Empty when the table is not visible (callers then fall back to the
        legacy untyped binding rather than guessing).
        """
        cached = _EXPLICIT_COLUMN_TYPES.get(self.table_name)
        if cached is not None:
            return cached
        rows = await pool.fetch(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_name = $1 AND table_schema = current_schema()",
            self.table_name,
        )
        types = {r["column_name"]: r["data_type"] for r in rows or []}
        if types:
            _EXPLICIT_COLUMN_TYPES[self.table_name] = types
            _EXPLICIT_DEFAULTED_NOT_NULL[self.table_name] = frozenset(
                r["column_name"] for r in rows
                if r.get("is_nullable") == "NO" and r.get("column_default") is not None
            )
        return types

    def _explicit_column_for(self, key: str) -> str:
        return self._column_renames.get(key, key)

    def _explicit_record(self, row: Any, column_types: dict[str, str]) -> dict:
        """Materialise an explicit-column row as the repository's record dict.

        Datetimes render as ISO strings (``_row_to_dict``); json/jsonb columns
        are decoded (asyncpg returns them as text without a codec); the
        ``_payload_column`` bag is unpacked underneath the real columns; and
        each renamed record key (``_column_renames``) is exposed alongside its
        column so callers keep reading the key they wrote.
        """
        record = self._row_to_dict(row)
        for col, data_type in column_types.items():
            value = record.get(col)
            if data_type in _JSON_DATA_TYPES and isinstance(value, str):
                try:
                    record[col] = json.loads(value)
                except ValueError:
                    pass
        payload_col = self._payload_column
        if payload_col and payload_col in record:
            bag = record.pop(payload_col)
            if isinstance(bag, dict):
                for key, value in bag.items():
                    record.setdefault(key, value)
        for key, col in self._column_renames.items():
            if col in record:
                record[key] = record[col]
        return record

    def _explicit_write_columns(
        self, data: dict, column_types: dict[str, str]
    ) -> list[tuple[str, Any]]:
        """Map a record dict onto the migrated columns, ``[(column, value)]``.

        * record keys are renamed through ``_column_renames``; when both the
          record key and its column name are present the column name wins;
        * ``created_at``/``updated_at`` stamps the table lacks are dropped;
        * keys with no column go into ``_payload_column`` when the repository
          declares one (otherwise they are kept, so Postgres rejects the
          unknown column loudly rather than the data vanishing);
        * ``None`` for a ``NOT NULL`` column with a server default is omitted.
        """
        if not column_types:
            return [(k, v) for k, v in data.items()]
        defaulted = _EXPLICIT_DEFAULTED_NOT_NULL.get(self.table_name, frozenset())
        payload_col = self._payload_column
        if payload_col not in column_types:
            payload_col = None
        columns: dict[str, Any] = {}
        overflow: dict[str, Any] = {}
        for key, value in data.items():
            if payload_col and key == payload_col:
                if isinstance(value, dict):
                    overflow = {**value, **overflow}
                continue
            col = self._explicit_column_for(key)
            if col in column_types:
                if col != key and col in data:
                    continue
                if value is None and col in defaulted:
                    continue
                columns[col] = value
            elif key in _AUTO_STAMP_COLUMNS:
                continue
            elif payload_col:
                overflow[key] = value
            else:
                columns[key] = value
        if payload_col:
            columns[payload_col] = overflow
        return list(columns.items())

    def _explicit_predicate(
        self, key: str, idx: int, value: Any, column_types: dict[str, str]
    ) -> tuple[str, Any]:
        """``(SQL condition, bound param)`` for an explicit-mode equality filter."""
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", key):
            raise ValueError(f"Invalid filter key: {key!r}")
        col = self._explicit_column_for(key)
        payload_col = self._payload_column
        if (
            column_types
            and col not in column_types
            and payload_col
            and payload_col in column_types
        ):
            if value is None:
                return f"{payload_col}->>'{key}' IS NULL", None
            return f"{payload_col}->>'{key}' = ${idx}", _jsonb_text(value)
        if value is None:
            return f"{col} IS NULL", None
        return f"{col} = ${idx}", _explicit_filter_param(column_types.get(col), value)

    @staticmethod
    def _row_to_dict(row: Any) -> dict:
        """Convert an asyncpg Record to a plain dict, serialising datetimes."""
        result = dict(row)
        for k, v in result.items():
            if hasattr(v, "isoformat"):
                result[k] = v.isoformat()
        return result

    async def find_by_id(self, record_id: str) -> Optional[dict]:
        pool = await self._ensure_pool()
        if pool is None:
            return self._store.get(record_id)
        await self._ensure_table()
        if self._jsonb_mode:
            row = await pool.fetchrow(
                f"SELECT data FROM {self.table_name} WHERE id = $1", record_id
            )
            if row is None:
                return None
            return json.loads(row["data"])
        column_types = await self._explicit_column_types(pool)
        row = await pool.fetchrow(
            f"SELECT * FROM {self.table_name} WHERE id = $1", record_id
        )
        if row is None:
            return None
        return self._explicit_record(row, column_types)

    async def find_by_id_or_fail(self, record_id: str) -> dict:
        record = await self.find_by_id(record_id)
        if record is None:
            raise NotFoundError(self.table_name)
        return record

    @allows_all_rows
    async def find_many(
        self,
        filters: Optional[dict[str, Any]] = None,
        limit: int = 50,
        offset: int = 0,
        sort_by: Optional[str] = None,
        sort_order: str = "desc",
    ) -> list[dict]:
        # ``None`` means "the table's natural order": ``_default_sort``. A
        # hard-coded ``created_at`` default silently overrode subclasses whose
        # table has no such column (notification_intelligence_events sorts by
        # ``detected_at``), so every unsorted query there failed in Postgres.
        sort_by = sort_by or self._default_sort
        pool = await self._ensure_pool()
        if pool is None:
            # In-memory fallback
            results = list(self._store.values())
            if filters:
                results = [
                    r for r in results
                    if _matches_filters(r, filters)
                ]
            reverse = sort_order == "desc"
            results.sort(key=lambda r: r.get(sort_by, ""), reverse=reverse)
            return results[offset: offset + limit]

        await self._ensure_table()
        column_types = (
            {} if self._jsonb_mode else await self._explicit_column_types(pool)
        )
        # Build filter conditions
        conditions = ["1=1"]
        params: list[Any] = []
        idx = 1
        if filters:
            for key, value in filters.items():
                # `tenant_id=None` / `""` is the canonical way to request
                # legacy unscoped rows — pre-multi-tenant data that was
                # inserted before the tenant column existed. Emit a literal
                # IS NULL OR = '' predicate so those rows remain reachable
                # for callers that need to merge them with current-tenant
                # results (e.g. Profile360Aggregator._scoped_find_many).
                if key == "tenant_id" and value in (None, ""):
                    conditions.append("(tenant_id IS NULL OR tenant_id = '')")
                    continue
                if key == "tenant_id":
                    conditions.append(f"tenant_id = ${idx}")
                elif self._jsonb_mode:
                    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", key):
                        raise ValueError(f"Invalid filter key: {key!r}")
                    if value is None:
                        # `data->>'k'` is SQL NULL both when the key is absent
                        # and when it holds JSON null, and NULL equals nothing —
                        # so `= $n` could never have matched either.
                        conditions.append(f"data->>'{key}' IS NULL")
                        continue
                    conditions.append(f"data->>'{key}' = ${idx}")
                else:
                    condition, param = self._explicit_predicate(
                        key, idx, value, column_types
                    )
                    conditions.append(condition)
                    if value is not None:
                        params.append(param)
                        idx += 1
                    continue
                params.append(_jsonb_text(value))
                idx += 1

        direction = "DESC" if sort_order == "desc" else "ASC"
        allowed_sorts = {"created_at", "updated_at", "detected_at"}
        safe_sort = sort_by if sort_by in allowed_sorts else self._default_sort
        if column_types and safe_sort not in column_types:
            # An explicit caller sort key the migrated table does not have
            # (e.g. ``created_at`` on notification_intelligence_events).
            safe_sort = self._default_sort
        select_expr = "data" if self._jsonb_mode else "*"
        # Rows written in the same instant need a fixed order, or a row can be
        # missed between two pages.
        tie_break = f", id {direction}" if self._jsonb_mode else ""
        query = f"""
            SELECT {select_expr} FROM {self.table_name}
            WHERE {' AND '.join(conditions)}
            ORDER BY {safe_sort} {direction}{tie_break}
            LIMIT ${idx} OFFSET ${idx + 1}
        """
        params.extend([limit, offset])
        rows = await pool.fetch(query, *params)
        if self._jsonb_mode:
            return [json.loads(row["data"]) for row in rows]
        return [self._explicit_record(row, column_types) for row in rows]

    async def find_by_ids(self, record_ids: Iterable[str]) -> list[dict]:
        """The stored records of these IDs, read together. JSONB tables only."""
        if not self._jsonb_mode:
            raise NotImplementedError("find_by_ids supports JSONB repositories only")
        wanted = list(dict.fromkeys(record_ids))
        if not wanted:
            return []
        pool = await self._ensure_pool()
        if pool is None:
            return [self._store[each] for each in wanted if each in self._store]
        await self._ensure_table()
        rows = await pool.fetch(f"SELECT data FROM {self.table_name} WHERE id = ANY($1::text[])", wanted)
        return [json.loads(row["data"]) for row in rows]

    async def find_many_in(self, tenant_id: str, field: str, values: Iterable[str], *, each: int,
                           ignore_case: bool = False) -> list[dict]:
        """One tenant's rows whose ``field`` is one of ``values``: the newest ``each`` per value, in one read.

        JSONB tables only. A caller that asks per record must not cost one query per record.
        With ``ignore_case``, rows match in any spelling and the caller checks what it got.
        """
        if not self._jsonb_mode or not tenant_id:
            raise NotImplementedError("find_many_in needs a JSONB repository and a tenant")
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", field):
            raise ValueError(f"Invalid filter key: {field!r}")
        wanted = list(dict.fromkeys(value.lower() if ignore_case else value for value in values))
        if not wanted:
            return []
        pool = await self._ensure_pool()
        if pool is None:
            groups: dict[str, list[dict]] = {value: [] for value in wanted}
            for row in self._store.values():
                value = str(row.get(field) or "").lower() if ignore_case else row.get(field)
                if row.get("tenant_id") == tenant_id and value in groups:
                    groups[value].append(row)
            return [row for group in groups.values()
                    for row in sorted(group, key=lambda r: (str(r.get("created_at") or ""), str(r.get("id") or "")), reverse=True)[:each]]
        await self._ensure_table()
        stored = f"lower(data->>'{field}')" if ignore_case else f"data->>'{field}'"
        rows = await pool.fetch(
            f"SELECT found.data FROM unnest($2::text[]) AS wanted(value) CROSS JOIN LATERAL ("
            f"SELECT data, created_at, id FROM {self.table_name} WHERE tenant_id = $1 AND {stored} = wanted.value "
            f"ORDER BY created_at DESC, id DESC LIMIT $3) AS found", tenant_id, wanted, each)
        return [json.loads(row["data"]) for row in rows]

    async def find_page_desc(
        self,
        filters: Optional[dict[str, Any]] = None,
        *,
        before: Optional[tuple[str, str]] = None,
        limit: int = 100,
        condition: Optional[tuple[str, Any, Callable[[dict], bool]]] = None,
    ) -> list[dict]:
        """Keyset page, newest first by ``(created_at, id)``, strictly below ``before``.

        ``before`` is the ``(created_at, id)`` of the last row of the previous
        page, so equal timestamps never skip or repeat a row. JSONB tables
        only: ``insert`` always writes ``created_at`` as ISO-8601 UTC, so its
        text order is its time order. Filters are equality filters, as in
        ``find_many``. ``condition`` is one more test, for repository code only:
        SQL with a ``{param}`` place, its value, and the same test in Python.
        """
        if not self._jsonb_mode:
            raise NotImplementedError("find_page_desc supports JSONB repositories only")
        limit = max(1, min(int(limit), 1000))
        pool = await self._ensure_pool()
        if pool is None:
            rows = [r for r in self._store.values() if (not filters or _matches_filters(r, filters))
                    and (condition is None or condition[2](r))]

            def position(row: dict) -> tuple[str, str]:
                return (str(row.get("created_at") or ""), str(row.get("id") or ""))

            rows.sort(key=position, reverse=True)
            if before is not None:
                rows = [r for r in rows if position(r) < (str(before[0]), str(before[1]))]
            return rows[:limit]

        await self._ensure_table()
        conditions = ["1=1"]
        params: list[Any] = []
        idx = 1
        for key, value in (filters or {}).items():
            if key == "tenant_id":
                conditions.append(f"tenant_id = ${idx}")
            else:
                if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", key):
                    raise ValueError(f"Invalid filter key: {key!r}")
                if value is None:
                    conditions.append(f"data->>'{key}' IS NULL")
                    continue
                conditions.append(f"data->>'{key}' = ${idx}")
            params.append(_jsonb_text(value) if key != "tenant_id" else value)
            idx += 1
        if condition is not None:
            conditions.append(condition[0].replace("{param}", f"${idx}"))
            params.append(condition[1])
            idx += 1
        if before is not None:
            conditions.append(f"(COALESCE(data->>'created_at', ''), id) < (${idx}, ${idx + 1})")
            params.extend([str(before[0]), str(before[1])])
            idx += 2
        query = f"""
            SELECT data FROM {self.table_name}
            WHERE {' AND '.join(conditions)}
            ORDER BY COALESCE(data->>'created_at', '') DESC, id DESC
            LIMIT ${idx}
        """
        params.append(limit)
        rows = await pool.fetch(query, *params)
        return [json.loads(row["data"]) for row in rows]

    async def count(self, filters: Optional[dict[str, Any]] = None) -> int:
        pool = await self._ensure_pool()
        if pool is None:
            if not filters:
                return len(self._store)
            return len([
                r for r in self._store.values()
                if _matches_filters(r, filters)
            ])

        await self._ensure_table()
        column_types = (
            {} if self._jsonb_mode else await self._explicit_column_types(pool)
        )
        conditions = ["1=1"]
        params: list[Any] = []
        idx = 1
        if filters:
            for key, value in filters.items():
                # See find_many: tenant_id=None/'' matches legacy unscoped rows.
                if key == "tenant_id" and value in (None, ""):
                    conditions.append("(tenant_id IS NULL OR tenant_id = '')")
                    continue
                if key == "tenant_id":
                    conditions.append(f"tenant_id = ${idx}")
                elif self._jsonb_mode:
                    if value is None:
                        conditions.append(f"data->>'{key}' IS NULL")
                        continue
                    conditions.append(f"data->>'{key}' = ${idx}")
                else:
                    condition, param = self._explicit_predicate(
                        key, idx, value, column_types
                    )
                    conditions.append(condition)
                    if value is not None:
                        params.append(param)
                        idx += 1
                    continue
                params.append(_jsonb_text(value))
                idx += 1

        row = await pool.fetchrow(
            f"SELECT COUNT(*) as cnt FROM {self.table_name} WHERE {' AND '.join(conditions)}",
            *params,
        )
        return row["cnt"] if row else 0

    @allows_all_rows
    async def distinct_tenant_ids(self, limit: int = ALL_ROWS) -> list[str]:
        """Distinct tenant_ids present in this table (cross-tenant enumeration).

        Supervised workers that must reconcile/poll *every* tenant (rather than a
        single process-wide default) use this to discover their working set from
        real persisted state. Legacy unscoped rows (``tenant_id`` null/empty) are
        excluded — they are not tenants. Order is deterministic (ascending
        tenant_id) for reproducible passes.
        """
        pool = await self._ensure_pool()
        if pool is None:
            seen: list[str] = []
            for row in self._store.values():
                tid = row.get("tenant_id")
                if tid and tid not in seen:
                    seen.append(tid)
            return seen[:limit]
        await self._ensure_table()
        rows = await pool.fetch(
            f"SELECT DISTINCT tenant_id FROM {self.table_name} "
            "WHERE tenant_id IS NOT NULL AND tenant_id <> '' "
            "ORDER BY tenant_id LIMIT $1",
            limit,
        )
        return [r["tenant_id"] for r in rows]

    def _unavailable(self) -> ConflictError:
        # The generic conflict text: it must not tell a caller that the id
        # exists in another tenant.
        return ConflictError()

    async def insert(self, record_id: str, data: dict) -> dict:
        """Create ``record_id`` or replace it when the stored row has the same tenant.

        The tenant is read from ``tenant_id`` or ``tenantId``. A row owned by a
        different tenant (or by none, when the record names one) is never
        replaced: the write raises ``ConflictError`` instead.
        """
        now = utc_now().isoformat()
        data["id"] = record_id
        data["created_at"] = now
        data["updated_at"] = now
        tenant_id = _row_tenant(data)

        pool = await self._ensure_pool()
        if pool is None:
            existing = self._store.get(record_id)
            if self._tenant_guard and existing is not None and _row_tenant(existing) != tenant_id:
                raise self._unavailable()
            self._store[record_id] = data
            logger.info(f"INSERT {self.table_name} id={record_id} (in-memory)")
            return data

        await self._ensure_table()
        if self._jsonb_mode:
            owner_check = (
                f" WHERE COALESCE({self.table_name}.tenant_id, '') = EXCLUDED.tenant_id"
                if self._tenant_guard else ""
            )
            status = await pool.execute(
                f"""INSERT INTO {self.table_name} (id, data, tenant_id, created_at, updated_at)
                    VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                    ON CONFLICT (id) DO UPDATE SET data = $2::jsonb, updated_at = NOW()"""
                + owner_check,
                record_id, json.dumps(data, default=str), tenant_id,
            )
        else:
            column_types = await self._explicit_column_types(pool)
            cols: list[str] = []
            vals: list[Any] = []
            casts: list[str] = []
            for col, val in self._explicit_write_columns(data, column_types):
                if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", col):
                    raise ValueError(f"Invalid column name: {col!r}")
                bound, cast = _explicit_bind(
                    column_types.get(col) if column_types else None, val
                )
                cols.append(col)
                vals.append(bound)
                casts.append(cast)
            col_list = ", ".join(cols)
            placeholders = ", ".join(
                f"${i + 1}{casts[i]}" for i in range(len(cols))
            )
            update_set = ", ".join(
                f"{c} = EXCLUDED.{c}" for c in cols if c != "id"
            )
            owner_check = ""
            if self._tenant_guard and "tenant_id" in column_types:
                vals.append(tenant_id)
                owner_check = (
                    f" WHERE COALESCE({self.table_name}.tenant_id, '') = ${len(vals)}"
                )
            status = await pool.execute(
                f"""INSERT INTO {self.table_name} ({col_list})
                    VALUES ({placeholders})
                    ON CONFLICT (id) DO UPDATE SET {update_set}""" + owner_check,
                *vals,
            )
        if _no_rows(status):
            raise self._unavailable()
        logger.info(f"INSERT {self.table_name} id={record_id}")
        return data

    async def insert_tenant_scoped(
        self, record_id: str, data: dict, tenant_id: str
    ) -> dict:
        """Insert or replace a record only when the ID is owned by this tenant.

        The conflict predicate is enforced by PostgreSQL itself so concurrent
        writes cannot turn a tenant-local identifier into a cross-tenant
        overwrite. The in-memory adapter performs the same ownership check.
        """
        if not tenant_id or data.get("tenant_id") != tenant_id:
            raise ValueError("tenant-scoped insert requires matching tenant data")
        now = utc_now().isoformat()
        data["id"] = record_id
        data["created_at"] = now
        data["updated_at"] = now

        pool = await self._ensure_pool()
        if pool is None:
            existing = self._store.get(record_id)
            if existing is not None and existing.get("tenant_id") != tenant_id:
                raise self._unavailable()
            self._store[record_id] = data
            logger.info(f"TENANT UPSERT {self.table_name} id={record_id} (in-memory)")
            return data

        await self._ensure_table()
        if self._jsonb_mode:
            status = await pool.execute(
                f"""INSERT INTO {self.table_name} (id, data, tenant_id, created_at, updated_at)
                    VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                    ON CONFLICT (id) DO UPDATE
                    SET data = EXCLUDED.data, updated_at = NOW()
                    WHERE {self.table_name}.tenant_id = EXCLUDED.tenant_id""",
                record_id, json.dumps(data, default=str), tenant_id,
            )
        else:
            column_types = await self._explicit_column_types(pool)
            cols: list[str] = []
            vals: list[Any] = []
            casts: list[str] = []
            for col, val in self._explicit_write_columns(data, column_types):
                if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", col):
                    raise ValueError(f"Invalid column name: {col!r}")
                bound, cast = _explicit_bind(column_types.get(col) if column_types else None, val)
                cols.append(col)
                vals.append(bound)
                casts.append(cast)
            col_list = ", ".join(cols)
            placeholders = ", ".join(f"${i + 1}{casts[i]}" for i in range(len(cols)))
            update_set = ", ".join(
                f"{col} = EXCLUDED.{col}" for col in cols if col != "id"
            )
            status = await pool.execute(
                f"""INSERT INTO {self.table_name} ({col_list})
                    VALUES ({placeholders})
                    ON CONFLICT (id) DO UPDATE SET {update_set}
                    WHERE {self.table_name}.tenant_id = EXCLUDED.tenant_id""",
                *vals,
            )
        if status.endswith(" 0"):
            raise self._unavailable()
        logger.info(f"TENANT UPSERT {self.table_name} id={record_id}")
        return data

    async def insert_if_absent(self, record_id: str, data: dict, tenant_id: str) -> bool:
        """Create a tenant-owned row only if ``record_id`` does not exist yet.

        Returns ``False`` (writing nothing) when any row already holds the id,
        whoever owns it, so a caller that lost a create race re-reads instead of
        replacing the winner. JSONB-mode tables only.
        """
        if not tenant_id or data.get("tenant_id") != tenant_id:
            raise ValueError("tenant-scoped insert requires matching tenant data")
        if not self._jsonb_mode:
            raise NotImplementedError("insert_if_absent supports JSONB-mode tables only")
        now = utc_now().isoformat()
        data["id"] = record_id
        data["created_at"] = data.get("created_at") or now
        data["updated_at"] = now

        pool = await self._ensure_pool()
        if pool is None:
            if record_id in self._store:
                return False
            self._store[record_id] = data
            logger.info(f"INSERT IF ABSENT {self.table_name} id={record_id} (in-memory)")
            return True

        await self._ensure_table()
        status = await pool.execute(
            f"INSERT INTO {self.table_name} (id, data, tenant_id, created_at, updated_at) "
            f"VALUES ($1, $2::jsonb, $3, NOW(), NOW()) ON CONFLICT (id) DO NOTHING",
            record_id, json.dumps(data, default=str), tenant_id,
        )
        inserted = not _no_rows(status)
        logger.info(f"INSERT IF ABSENT {self.table_name} id={record_id} inserted={inserted}")
        return inserted

    async def replace_if_matches(
        self, record_id: str, data: dict, tenant_id: str, expected: dict[str, Any]
    ) -> bool:
        """Atomically replace a tenant-owned row only if it still matches ``expected``.

        ``expected`` is a subset of the stored record (for example
        ``{"revision": 3}``); the replace is skipped, and ``False`` returned, when
        the row is missing, owned by another tenant, or no longer contains every
        expected key/value. Two writers that read the same row therefore cannot
        both win: the loser sees ``False`` and re-reads. Unlike
        ``insert_tenant_scoped`` this never rewrites the stored ``created_at``
        (the caller's ``data`` carries it), only ``updated_at``.

        JSONB-mode tables only; the match is a single ``data @> expected``
        predicate inside the UPDATE, so it is atomic in PostgreSQL. The
        in-memory adapter has no await between the check and the write.
        """
        if not tenant_id or data.get("tenant_id") != tenant_id:
            raise ValueError("tenant-scoped replace requires matching tenant data")
        if not self._jsonb_mode:
            raise NotImplementedError("replace_if_matches supports JSONB-mode tables only")
        data["id"] = record_id
        data["updated_at"] = utc_now().isoformat()

        pool = await self._ensure_pool()
        if pool is None:
            existing = self._store.get(record_id)
            if existing is None or existing.get("tenant_id") != tenant_id:
                return False
            if any(existing.get(key) != value for key, value in expected.items()):
                return False
            self._store[record_id] = data
            logger.info(f"CONDITIONAL REPLACE {self.table_name} id={record_id} (in-memory)")
            return True

        await self._ensure_table()
        status = await pool.execute(
            f"UPDATE {self.table_name} SET data = $1::jsonb, updated_at = NOW() "
            f"WHERE id = $2 AND tenant_id = $3 AND data @> $4::jsonb",
            json.dumps(data, default=str), record_id, tenant_id,
            json.dumps(expected, default=str),
        )
        replaced = not _no_rows(status)
        logger.info(f"CONDITIONAL REPLACE {self.table_name} id={record_id} replaced={replaced}")
        return replaced

    async def update(self, record_id: str, data: dict) -> dict:
        """Merge ``data`` into ``record_id``; only the owning tenant's row changes.

        The writing tenant is the one ``data`` names, else the stored record's.
        """
        existing = await self.find_by_id_or_fail(record_id)
        owner = _row_tenant(existing)
        tenant_id = _row_tenant(data) or owner

        pool = await self._ensure_pool()
        if pool is None:
            if self._tenant_guard and tenant_id != owner:
                raise self._unavailable()
            existing.update(data)
            existing["updated_at"] = utc_now().isoformat()
            self._store[record_id] = existing
            logger.info(f"UPDATE {self.table_name} id={record_id} (in-memory)")
            return existing

        existing.update(data)
        existing["updated_at"] = utc_now().isoformat()
        if self._jsonb_mode:
            owner_check = (
                " AND COALESCE(tenant_id, '') = $3" if self._tenant_guard else ""
            )
            params: list[Any] = [json.dumps(existing, default=str), record_id]
            if self._tenant_guard:
                params.append(tenant_id)
            status = await pool.execute(
                f"UPDATE {self.table_name} SET data = $1::jsonb, updated_at = NOW() "
                f"WHERE id = $2{owner_check}",
                *params,
            )
        else:
            column_types = await self._explicit_column_types(pool)
            set_parts: list[str] = []
            vals: list[Any] = []
            idx = 1
            for col, val in self._explicit_write_columns(existing, column_types):
                if col == "id":
                    continue
                if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", col):
                    raise ValueError(f"Invalid column name: {col!r}")
                bound, cast = _explicit_bind(
                    column_types.get(col) if column_types else None, val
                )
                set_parts.append(f"{col} = ${idx}{cast}")
                vals.append(bound)
                idx += 1
            vals.append(record_id)
            owner_check = ""
            if self._tenant_guard and "tenant_id" in column_types:
                vals.append(tenant_id)
                owner_check = f" AND COALESCE(tenant_id, '') = ${idx + 1}"
            status = await pool.execute(
                f"UPDATE {self.table_name} SET {', '.join(set_parts)} "
                f"WHERE id = ${idx}{owner_check}",
                *vals,
            )
        if _no_rows(status):
            raise self._unavailable()
        logger.info(f"UPDATE {self.table_name} id={record_id}")
        return existing

    async def delete(self, record_id: str) -> bool:
        pool = await self._ensure_pool()
        if pool is None:
            if record_id in self._store:
                del self._store[record_id]
                logger.info(f"DELETE {self.table_name} id={record_id} (in-memory)")
                return True
            return False

        result = await pool.execute(
            f"DELETE FROM {self.table_name} WHERE id = $1", record_id
        )
        deleted = result.endswith("1")
        if deleted:
            logger.info(f"DELETE {self.table_name} id={record_id}")
        return deleted

    async def delete_for_tenant_where(
        self, tenant_id: str, field: str, values: Any,
    ) -> int:
        """Hard-delete ``tenant_id``'s rows whose ``field`` equals any of ``values``.

        The DSR-erasure primitive: ONE set-based statement whose predicate
        ALWAYS includes ``tenant_id = $1`` (an empty tenant raises, never an
        unscoped delete), so one tenant's erasure can never touch another
        tenant's rows even when the subject identifier collides. Idempotent: a
        retry deletes nothing and returns 0. ``field`` is a record key — JSONB
        tables match ``data->>'field'``; explicit-column tables bind the migrated
        column (``_column_renames`` applied) or, for a key the migration has no
        column for, ``<_payload_column>->>'field'``. Values compare as text.

        Returns the number of rows deleted.
        """
        if not tenant_id:
            raise ValueError("delete_for_tenant_where requires a tenant_id")
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", field):
            raise ValueError(f"Invalid field: {field!r}")
        wanted = sorted({str(v) for v in (values or ()) if v not in (None, "")})
        if not wanted:
            return 0
        pool = await self._ensure_pool()
        if pool is None:
            wanted_set = set(wanted)
            doomed = [
                key for key, row in self._store.items()
                if row.get("tenant_id") == tenant_id
                and row.get(field) is not None
                and str(row.get(field)) in wanted_set
            ]
            for key in doomed:
                del self._store[key]
            if doomed:
                logger.info(
                    f"DELETE {self.table_name} tenant={tenant_id} {field} "
                    f"count={len(doomed)} (in-memory)"
                )
            return len(doomed)

        await self._ensure_table()
        if self._jsonb_mode:
            target = f"data->>'{field}'"
        else:
            column_types = await self._explicit_column_types(pool)
            col = self._explicit_column_for(field)
            payload_col = self._payload_column
            if column_types and col not in column_types and payload_col \
                    and payload_col in column_types:
                target = f"{payload_col}->>'{field}'"
            else:
                target = f"{col}::text"
        result = await pool.execute(
            f"DELETE FROM {self.table_name} "
            f"WHERE tenant_id = $1 AND {target} = ANY($2::text[])",
            tenant_id, wanted,
        )
        try:
            count = int(str(result).split()[-1])
        except (ValueError, IndexError):
            count = 0
        if count:
            logger.info(
                f"DELETE {self.table_name} tenant={tenant_id} {field} count={count}"
            )
        return count

    async def delete_by_entity(self, entity_field: str, entity_id: str) -> int:
        """Delete all records where a JSONB field matches the given entity ID.

        Used by DSAR cascading deletion to remove all records for a user/entity
        across any table. Returns count of deleted records.

        Args:
            entity_field: JSONB field name (e.g., 'user_id', 'entity_id', 'owner_entity_id')
            entity_id: The entity value to match.

        Returns:
            Number of records deleted.
        """
        pool = await self._ensure_pool()
        if pool is None:
            # In-memory: filter and delete matching records
            to_delete = [
                k for k, v in self._store.items()
                if v.get(entity_field) == entity_id
            ]
            for k in to_delete:
                del self._store[k]
            if to_delete:
                logger.info(
                    f"DELETE {self.table_name} {entity_field}={entity_id} "
                    f"count={len(to_delete)} (in-memory)"
                )
            return len(to_delete)

        await self._ensure_table()
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", entity_field):
            raise ValueError(f"Invalid entity_field: {entity_field!r}")
        if self._jsonb_mode:
            where_clause = f"data->>'{entity_field}' = $1"
            param: Any = entity_id
        else:
            where_clause, param = self._explicit_predicate(
                entity_field, 1, entity_id,
                await self._explicit_column_types(pool),
            )
        result = await pool.execute(
            f"DELETE FROM {self.table_name} WHERE {where_clause}",
            param,
        )
        # result is like "DELETE 5"
        count = int(result.split()[-1]) if result else 0
        if count > 0:
            logger.info(
                f"DELETE {self.table_name} {entity_field}={entity_id} count={count}"
            )
        return count


class TenantOwnedRepository(BaseRepository):
    """A repository whose rows belong to the tenant that wrote them.

    ``BaseRepository`` ids are global, so two tenants writing the same id would
    overwrite each other, and a plain ``find_by_id`` / ``find_many`` returns every
    tenant's rows. This subclass closes both gaps:

    * ``upsert`` stamps ``tenant_id`` on the row and refuses to overwrite a row
      another tenant owns (a ``ConflictError`` that does not say whose it is).
    * reads only work on an instance bound to a tenant with ``for_tenant``; they
      then see that tenant's rows, plus the rows of any ``_shared_tenants`` (platform
      reference data such as the seeded chain registry). An unbound instance raises
      instead of returning everything, so a call site that forgets to bind fails
      loudly.
    """

    _bound_tenant: Optional[str] = None
    #: Tenants whose rows every bound tenant may read (platform-seeded reference data).
    _shared_tenants: tuple[str, ...] = ()

    def for_tenant(self, tenant_id: str) -> "TenantOwnedRepository":
        """Return a view of this repository that reads only ``tenant_id``'s rows."""
        if not tenant_id:
            raise ValueError("for_tenant requires a non-empty tenant_id")
        view = copy.copy(self)
        view._bound_tenant = tenant_id
        return view

    def _visible_tenants(self) -> list[str]:
        if not self._bound_tenant:
            raise RuntimeError(
                f"{type(self).__name__} reads are tenant-scoped: call "
                f".for_tenant(tenant_id) first"
            )
        return list(dict.fromkeys((self._bound_tenant, *self._shared_tenants)))

    def _owner(self, tenant_id: Optional[str]) -> str:
        """Tenant a write is stamped with: explicit, else the bound tenant, else the platform."""
        return tenant_id or self._bound_tenant or "system"

    async def find_by_id(self, record_id: str) -> Optional[dict]:
        visible = self._visible_tenants()
        row = await super().find_by_id(record_id)
        if row is None or row.get("tenant_id") not in visible:
            return None
        return row

    @allows_all_rows
    async def find_many(
        self,
        filters: Optional[dict[str, Any]] = None,
        limit: int = 50,
        offset: int = 0,
        sort_by: Optional[str] = None,
        sort_order: str = "desc",
    ) -> list[dict]:
        visible = self._visible_tenants()
        if len(visible) == 1:
            return await super().find_many(
                filters={**(filters or {}), "tenant_id": visible[0]},
                limit=limit, offset=offset, sort_by=sort_by, sort_order=sort_order,
            )
        key = sort_by or self._default_sort
        merged: list[dict] = []
        for tenant_id in visible:
            merged.extend(await super().find_many(
                filters={**(filters or {}), "tenant_id": tenant_id},
                limit=offset + limit, offset=0, sort_by=sort_by, sort_order=sort_order,
            ))
        merged.sort(key=lambda r: str(r.get(key, "")), reverse=sort_order == "desc")
        return merged[offset: offset + limit]

    async def count(self, filters: Optional[dict[str, Any]] = None) -> int:
        total = 0
        for tenant_id in self._visible_tenants():
            total += await super().count({**(filters or {}), "tenant_id": tenant_id})
        return total

    async def upsert(self, record_id: str, data: dict, tenant_id: str) -> dict:
        """Create ``record_id`` for ``tenant_id``, or merge into the tenant's own row.

        The original ``created_at`` survives a re-registration.
        """
        if not tenant_id:
            raise ValueError("upsert requires a tenant_id")
        existing = await BaseRepository.find_by_id(self, record_id)
        if existing is not None and existing.get("tenant_id") != tenant_id:
            raise self._unavailable()
        row = {**data, "tenant_id": tenant_id}
        if existing is not None:
            return await self.for_tenant(tenant_id).update(record_id, row)
        return await self.insert(record_id, row)


# ═══════════════════════════════════════════════════════════════════════════
# IDENTITY REPOSITORY (Neptune graph + TimescaleDB)
# ═══════════════════════════════════════════════════════════════════════════

class IdentityRepository:
    """Manages user profiles in both the graph and relational store."""

    def __init__(self, graph: GraphClient, cache: CacheClient) -> None:
        self.graph = graph
        self.cache = cache
        self._profiles = _ProfileStore()

    async def get_profile(self, tenant_id: str, user_id: str) -> Optional[dict]:
        key = CacheKey.profile(tenant_id, user_id)
        cached = await self.cache.get_json(key)
        if cached:
            return cached

        profile = await self._profiles.find_by_id(tenant_record_id(tenant_id, user_id))
        if profile is None or profile.get("tenant_id") != tenant_id:
            return None
        await self.cache.set_json(key, profile, TTL.PROFILE)
        return profile

    async def upsert_profile(self, tenant_id: str, user_id: str, data: dict) -> dict:
        record_id = tenant_record_id(tenant_id, user_id)
        row = {**data, "tenant_id": tenant_id, "user_id": user_id}
        if await self._profiles.find_by_id(record_id):
            profile = await self._profiles.update(record_id, row)
        else:
            profile = await self._profiles.insert(record_id, row)

        from shared.graph.mutation_gateway import GraphMutationGateway
        from shared.graph.mutation_intents import vertex_intent

        vertex = Vertex(
            vertex_type=VertexType.USER,
            vertex_id=user_vertex_id(tenant_id, user_id),
            properties={**data, "tenant_id": tenant_id, "user_id": user_id},
        )
        await GraphMutationGateway(graph_client=self.graph).apply(vertex_intent(
            vertex, operation="node_versioned",
            tenant_id=tenant_id, actor_id="identity_repository",
        ))
        await self.cache.delete(CacheKey.profile(tenant_id, user_id))
        return profile

    async def merge_identities(
        self,
        tenant_id: str,
        primary_id: str,
        secondary_id: str,
    ) -> dict:
        """Merge two user profiles into one (identity resolution)."""
        primary_key = tenant_record_id(tenant_id, primary_id)
        secondary_key = tenant_record_id(tenant_id, secondary_id)
        primary = await self._profiles.find_by_id_or_fail(primary_key)
        secondary = await self._profiles.find_by_id_or_fail(secondary_key)

        for key, value in secondary.items():
            if key not in primary or primary[key] is None:
                primary[key] = value

        await self._profiles.update(primary_key, primary)
        await self._profiles.delete(secondary_key)

        from shared.graph.mutation_gateway import GraphMutationGateway
        from shared.graph.mutation_intents import edge_intent

        secondary_vertex = user_vertex_id(tenant_id, secondary_id)
        edge = Edge(
            edge_type=EdgeType.RESOLVED_AS,
            from_vertex_id=secondary_vertex,
            to_vertex_id=user_vertex_id(tenant_id, primary_id),
            properties={"tenant_id": tenant_id, "merged_at": utc_now().isoformat()},
        )
        await GraphMutationGateway(graph_client=self.graph).apply(edge_intent(
            edge, operation="identity_merged",
            tenant_id=tenant_id, actor_id="identity_repository",
            subject_kind="entity", subject_id=secondary_vertex,
            reason_code="profile_merge", causality_class="declared_reason",
        ))

        await self.cache.delete(CacheKey.profile(tenant_id, primary_id))
        await self.cache.delete(CacheKey.profile(tenant_id, secondary_id))
        return primary

    async def get_graph_neighbors(self, user_id: str, tenant_id: str) -> list[dict]:
        neighbors = await self.graph.get_neighbors(
            user_vertex_id(tenant_id, user_id), direction="out",
        )
        return [
            {"id": v.vertex_id, "type": v.vertex_type, "properties": v.properties}
            for v in neighbors
            if tenant_of(v.properties) == tenant_id
        ]


# ═══════════════════════════════════════════════════════════════════════════
# ANALYTICS REPOSITORY (TimescaleDB + Redis caching)
# ═══════════════════════════════════════════════════════════════════════════

#
# The ``events`` and ``sessions`` JSONB tables are written by the
# ``analytics_event_recorder`` projector (services/api/ingestion/ingestion/workers.py), which
# the ``stream-ingestion-projection`` consumer subscribes on
# SDK_EVENTS_VALIDATED. Each processed SDK event becomes one ``events`` row
# keyed by ``analytics_event_record_id(tenant_id, event_id)`` and advances one
# ``sessions`` row keyed by ``analytics_session_record_id(tenant_id,
# session_id)``. Both ids are tenant-scoped digests, so an at-least-once
# redelivery lands on the same row and two tenants never share a row.

ANALYTICS_EVENT_RECORD_TYPE = "analytics_event"
ANALYTICS_SESSION_RECORD_TYPE = "analytics_session"
# The dashboard summary window; ``period`` in the response names it.
ANALYTICS_SUMMARY_WINDOW = timedelta(hours=24)
ANALYTICS_SUMMARY_TOP_EVENT_TYPES = 10
# Event types a session rollup counts as views (``page_views``): web page
# views and mobile screen views.
ANALYTICS_VIEW_EVENT_TYPES = ("page", "screen")
# Lifetime of a tenant's query-cache generation token. Every write to the
# tenant's event store replaces the token; it only needs to outlive the cached
# results it versions (``TTL.MEDIUM``). A missing token reads as generation
# ``"0"``, never as a token a write issued, so an expired/evicted token cannot
# resurrect results cached before a write.
ANALYTICS_QUERY_GENERATION_TTL = TTL.DAY
_ANALYTICS_QUERY_GENERATION_UNSET = "0"

# Query keys that are request plumbing, never row predicates. ``limit`` rides
# ``EventQuery.model_dump()``; treating it as ``data->>'limit' = '1'`` made
# every limited query match nothing. ``tenant_id`` is bound from the
# authenticated request and must not be overridable by query parameters.
_ANALYTICS_NON_FILTER_KEYS = frozenset({"limit", "offset", "tenant_id"})
# The session-rollup filters ``AnalyticsRepository.query_sessions`` accepts.
_ANALYTICS_SESSION_FILTER_KEYS = frozenset({"session_id", "user_id", "anonymous_id"})
_FILTER_KEY_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CANONICAL_TS_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def _tenant_scoped_digest(prefix: str, tenant_id: str, natural_id: str) -> str:
    digest = hashlib.sha256(f"{tenant_id}\x1f{natural_id}".encode()).hexdigest()
    return f"{prefix}_{digest[:32]}"


def tenant_record_id(tenant_id: str, natural_id: str) -> str:
    """Row id for a record whose natural id is unique only inside one tenant."""
    if not tenant_id:
        raise ValueError("a tenant-scoped record id requires a tenant_id")
    return f"{tenant_id}:{natural_id}"


def analytics_event_record_id(tenant_id: str, event_id: str) -> str:
    """Deterministic, tenant-scoped ``events`` row id for an SDK event."""
    return _tenant_scoped_digest("evt", tenant_id, event_id)


def analytics_session_record_id(tenant_id: str, session_id: str) -> str:
    """Deterministic, tenant-scoped ``sessions`` row id for an SDK session."""
    return _tenant_scoped_digest("ses", tenant_id, session_id)


def analytics_query_cache_pattern(tenant_id: str) -> str:
    """Cache-key pattern covering every cached ``query_events`` result of one
    tenant (the trailing ``:`` keeps tenant ``t1`` from matching ``t10``)."""
    return CacheKey.analytics_query(tenant_id, "*")


def canonical_utc_timestamp(value: Any, *, end_of_day: bool = False) -> Optional[str]:
    """Render ``value`` as fixed-width UTC ISO-8601 (``YYYY-MM-DDTHH:MM:SS.ffffffZ``).

    Stored ``occurred_at`` values and query bounds share this spelling, so a
    plain text comparison on ``data->>'occurred_at'`` is a chronological
    comparison. A date-only bound (``YYYY-MM-DD``) covers the whole day:
    midnight for a start bound, the last microsecond for an end bound. Naive
    values are taken as UTC. Returns ``None`` for empty input and raises
    ``ValueError`` for anything unparseable.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if _DATE_ONLY_RE.match(text):
            parsed = datetime.fromisoformat(text)
            if end_of_day:
                # The day's last microsecond; ``+ 1 day`` overflows on 9999-12-31.
                parsed = datetime.combine(parsed.date(), time.max)
        else:
            if text.endswith(("Z", "z")):
                text = text[:-1] + "+00:00"
            parsed = datetime.fromisoformat(text)
    parsed = coerce_utc_lenient(parsed)
    return parsed.astimezone(timezone.utc).strftime(_CANONICAL_TS_FORMAT)


def instant_sort_key(value: Any) -> str:
    """A sort key that orders ISO timestamps by instant, whatever their offset.

    ``2026-12-20T10:00:00+02:00`` sorts before ``2026-12-20T09:00:00Z``, as it
    happened first; unparseable or missing values sort first.
    """
    try:
        return canonical_utc_timestamp(value) or ""
    except (TypeError, ValueError):
        return ""


def _as_utc_datetime(value: Any) -> Optional[datetime]:
    """Best-effort parse of a stored timestamp (``None`` when unparseable)."""
    try:
        canonical = canonical_utc_timestamp(value)
    except (TypeError, ValueError):
        return None
    if canonical is None:
        return None
    return coerce_utc_lenient(canonical)


class _QueryFlight:
    """One in-progress :meth:`AnalyticsRepository.query_events` store read."""

    __slots__ = ("future", "waiters")

    def __init__(self, future: asyncio.Future) -> None:
        self.future = future
        self.waiters = 0


_SILVER_TABLE_RE = re.compile(r"silver_[a-z0-9_]+")


def _decoded_silver_rows(records: Iterable[Any], columns: dict[str, str]) -> list[dict]:
    """Silver rows with their JSON columns as objects. The driver returns them as text."""
    names = [name for name, kind in columns.items() if kind in ("json", "jsonb")]
    rows = [dict(record) for record in records]
    for row in rows:
        for name in names:
            if isinstance(row.get(name), str):
                row[name] = json.loads(row[name])
    return rows


class AnalyticsRepository:
    """Query engine for dashboards — uses TimescaleDB with Redis query caching."""

    def __init__(self, cache: CacheClient) -> None:
        self.cache = cache
        self._events = _EventStore()
        self._sessions = _SessionStore()
        # Single-flight: cache key -> the in-progress store read for it.
        self._inflight_queries: dict[str, _QueryFlight] = {}

    async def _query_generation(self, tenant_id: str) -> str:
        token = await self.cache.get_json(CacheKey.analytics_query_generation(tenant_id))
        return str(token) if token else _ANALYTICS_QUERY_GENERATION_UNSET

    async def invalidate_query_cache(self, tenant_id: str) -> None:
        """Retire every cached :meth:`query_events` result of ``tenant_id``.

        Replaces the tenant's generation token with a fresh random one; the
        token is part of every cached result's key, so the next read of any
        query misses and old entries age out under their own TTL (no key scan
        on the write path). Call it only AFTER the write it covers is
        committed: a read that raced the write then either saw the write or
        cached its result under the retired token, which nothing reads again.
        Other tenants' caches are untouched. Raises on a cache failure.
        """
        await self.cache.set_json(
            CacheKey.analytics_query_generation(tenant_id),
            uuid.uuid4().hex,
            ANALYTICS_QUERY_GENERATION_TTL,
        )

    async def _invalidate_after_write(self, tenant_id: Any) -> None:
        """Best-effort :meth:`invalidate_query_cache` after a committed write.

        The row is already durable, so a cache outage must not fail (and
        retry / dead-letter) the write; staleness is then bounded by the
        cached results' ``TTL.MEDIUM``.
        """
        if not tenant_id:
            return
        try:
            await self.invalidate_query_cache(str(tenant_id))
        except Exception as exc:
            logger.warning(
                "analytics query cache invalidation failed for tenant %s: %s", tenant_id, exc
            )

    @allows_all_rows
    async def query_events(
        self,
        tenant_id: str,
        query_params: dict,
        limit: int = 100,
    ) -> list[dict]:
        """Tenant-scoped event query.

        Equality filters (``event_type``, ``user_id``, ``session_id``, ...)
        match the recorded row fields; ``start_date`` / ``end_date`` bound the
        event's canonical ``occurred_at`` (inclusive; a date-only bound covers
        the whole day). Non-empty results are cached for ``TTL.MEDIUM`` under
        the tenant's current query generation, which every newly recorded
        event replaces (:meth:`invalidate_query_cache`), so a new event is
        visible on the next read rather than after the TTL. An empty result is
        never cached, so a caller polling for an event that is still in
        flight sees it on the first read after it lands. Concurrent identical
        misses in this process share one store read (single-flight), so an
        invalidation does not stampede the event store.
        """
        params = dict(query_params or {})
        canonical_entity_id = params.pop("canonical_entity_id", None)
        occurred_from = canonical_utc_timestamp(params.pop("start_date", None))
        occurred_to = canonical_utc_timestamp(
            params.pop("end_date", None), end_of_day=True
        )
        for key in _ANALYTICS_NON_FILTER_KEYS:
            params.pop(key, None)
        # Cache key must include `limit` — without it, a /sessions?limit=1 call
        # would otherwise serve its 1-event result to /platforms, /protocols,
        # /devices, /rewards (all of which call with the same {user_id} filter
        # but larger limits), making the rollups undercount.
        generation = await self._query_generation(tenant_id)
        cache_key = CacheKey.analytics_query(
            tenant_id,
            CacheKey.hash_query(
                f"{sorted(params.items())}|canonical={canonical_entity_id or ''}"
                f"|from={occurred_from}"
                f"|to={occurred_to}|limit={limit}|gen={generation}"
            ),
        )
        cached = await self.cache.get_json(cache_key)
        if cached:
            return cached

        while (flight := self._inflight_queries.get(cache_key)) is not None:
            # Another reader is already fetching this exact result: share it.
            flight.waiters += 1
            try:
                shared = await asyncio.shield(flight.future)
            except asyncio.CancelledError:
                if not flight.future.cancelled():
                    raise  # this reader itself was cancelled
                continue  # the fetching reader was cancelled; take over
            # Every sharer gets its own copy, so a mutation cannot leak across.
            return copy.deepcopy(shared)

        flight = _QueryFlight(asyncio.get_running_loop().create_future())
        self._inflight_queries[cache_key] = flight
        try:
            results = await self._events.query(
                tenant_id,
                params,
                canonical_entity_id=(
                    str(canonical_entity_id) if canonical_entity_id else None
                ),
                occurred_from=occurred_from,
                occurred_to=occurred_to,
                limit=limit,
            )
            if results:
                await self.cache.set_json(cache_key, results, TTL.MEDIUM)
        except asyncio.CancelledError:
            flight.future.cancel()
            raise
        except Exception as exc:
            flight.future.set_exception(exc)
            flight.future.exception()  # sharers re-raise it; never "unretrieved"
            raise
        else:
            flight.future.set_result(results)
        finally:
            self._inflight_queries.pop(cache_key, None)
        return copy.deepcopy(results) if flight.waiters else results

    @advances_watermark("analytics_events")
    async def record_event(self, event_id: str, data: dict) -> dict:
        """Raw upsert under a caller-chosen id (fixtures and legacy callers).

        The ingestion projector uses :meth:`record_processed_event`, which is
        idempotent under redelivery and maintains the session rollup. Retires
        the row tenant's cached query results.
        """
        row = await self._events.insert(event_id, data)
        await self._invalidate_after_write((data or {}).get("tenant_id"))
        return row

    @advances_watermark("analytics_events")
    async def record_processed_event(self, record: dict) -> bool:
        """Insert a processed SDK event once and advance its session rollup.

        ``record`` must carry ``tenant_id`` and ``event_id``; its row id is
        :func:`analytics_event_record_id`. Returns ``True`` when the event was
        newly recorded and ``False`` for a redelivery of an already-recorded
        event, which changes nothing. On PostgreSQL the event insert and the
        session increment commit in one transaction, so a session's
        ``event_count`` counts each event exactly once. A newly recorded event
        then retires the tenant's cached query results (best-effort; see
        :meth:`_invalidate_after_write`).
        """
        tenant_id = str(record.get("tenant_id") or "")
        event_id = str(record.get("event_id") or "")
        if not tenant_id or not event_id:
            raise ValueError("analytics event record requires tenant_id and event_id")
        record_id = analytics_event_record_id(tenant_id, event_id)
        session_id = record.get("session_id")
        session_record_id = (
            analytics_session_record_id(tenant_id, str(session_id)) if session_id else None
        )
        now = utc_now().isoformat()
        row = {
            **record,
            "record_type": ANALYTICS_EVENT_RECORD_TYPE,
            "id": record_id,
            "created_at": now,
            "updated_at": now,
        }

        pool = await self._events._ensure_pool()
        if pool is None:
            if record_id in self._events._store:
                return False
            self._events._store[record_id] = row
            if session_record_id:
                self._sessions.advance_in_memory(session_record_id, row, now)
            await self._invalidate_after_write(tenant_id)
            return True

        await self._events._ensure_table()
        if session_record_id:
            await self._sessions._ensure_table()
        async with pool.acquire() as conn:
            async with conn.transaction():
                inserted = await conn.fetchval(
                    f"""INSERT INTO {self._events.table_name}
                        (id, data, tenant_id, created_at, updated_at)
                        VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                        ON CONFLICT (id) DO NOTHING
                        RETURNING id""",
                    record_id, json.dumps(row, default=str), tenant_id,
                )
                if inserted is None:
                    return False
                if session_record_id:
                    await self._sessions.advance_sql(conn, session_record_id, row, now)
        # After COMMIT: a read racing the insert must not re-cache the pre-insert
        # result under the new generation.
        await self._invalidate_after_write(tenant_id)
        return True

    async def query_sessions(
        self,
        tenant_id: str,
        query_params: Optional[dict] = None,
        limit: int = 50,
    ) -> list[dict]:
        """Tenant-scoped analytics session rollups, most recently active first.

        Reads the ``sessions`` rollups :meth:`record_processed_event` maintains
        (one row per SDK ``session_id``). Filters are exact matches on
        ``session_id`` / ``user_id`` / ``anonymous_id``; other keys are
        ignored and ``tenant_id`` is never overridable. Each row carries
        ``session_id``, ``user_id`` / ``anonymous_id`` (when known),
        ``first_seen_at`` / ``last_seen_at`` (canonical UTC event times),
        ``event_count``, ``page_views`` (``page`` / ``screen`` events; a rollup
        written before the counter existed counts only views since),
        ``last_event_type`` and the derived ``duration`` in seconds
        (``last_seen_at - first_seen_at``). Not cached: a rollup changes on
        every event of its session.
        """
        equals = {
            key: value
            for key, value in (query_params or {}).items()
            if key in _ANALYTICS_SESSION_FILTER_KEYS and value is not None
        }
        rows = await self._sessions.list_for_tenant(tenant_id, equals, limit=limit)
        for row in rows:
            row.setdefault("page_views", 0)
            first = _as_utc_datetime(row.get("first_seen_at"))
            last = _as_utc_datetime(row.get("last_seen_at"))
            row["duration"] = (
                max((last - first).total_seconds(), 0.0) if first and last else None
            )
        return rows

    async def query_silver(
        self, table: str, filters: dict[str, Any], *, limit: int = 50
    ) -> list[dict]:
        """Tenant-scoped rows of one Silver fact table, newest ``occurred_at`` first.

        ``filters`` are exact matches on the table's columns and must include
        ``tenant_id``; an unknown table or column raises ``ValueError`` rather
        than silently widening the read. Rows are those the Silver writer
        persisted (``services/api/ingestion/silver/writer.py``): the table itself with a
        database, the writer's per-table store without one.
        """
        if not _SILVER_TABLE_RE.fullmatch(table or ""):
            raise ValueError(f"not a Silver fact table: {table!r}")
        equals = {key: value for key, value in (filters or {}).items() if value is not None}
        if not equals.get("tenant_id"):
            raise ValueError("a Silver query must be scoped to a tenant")
        limit = max(1, min(int(limit), 1000))

        from ingestion.silver import writer as silver_writer

        pool = await get_pool()
        if pool is None:
            store = silver_writer._local_tables.get(table, {})
            rows = [
                dict(row) for row in store.values()
                if all(str(row.get(key)) == str(value) for key, value in equals.items())
            ]
            # Newest first; rows without a readable time sort last.
            rows.sort(key=lambda row: (
                (instant := _as_utc_datetime(row.get("occurred_at"))) is not None,
                instant.timestamp() if instant else 0.0,
            ), reverse=True)
            return rows[:limit]

        columns = dict(await silver_writer.SilverFactWriter()._table_columns(pool, table))
        if not columns:
            raise ValueError(f"unknown Silver table: {table}")
        unknown = sorted(set(equals) - set(columns))
        if unknown:
            raise ValueError(f"unknown {table} columns: {', '.join(unknown)}")
        keys = sorted(equals)
        where = " AND ".join(f"{key}::text = ${index + 1}" for index, key in enumerate(keys))
        order = " ORDER BY occurred_at DESC" if "occurred_at" in columns else ""
        records = await pool.fetch(
            f"SELECT * FROM {table} WHERE {where}{order} LIMIT {limit}",
            *[str(equals[key]) for key in keys],
        )
        return _decoded_silver_rows(records, columns)

    async def count_silver_by_day(
        self, table: str, filters: dict[str, Any], start: datetime, end: datetime,
    ) -> dict[datetime, int]:
        """How many of a tenant's facts happened on each UTC day in ``[start, end)``; a day without any is left out."""
        if not _SILVER_TABLE_RE.fullmatch(table or ""):
            raise ValueError(f"not a Silver fact table: {table!r}")
        if not filters.get("tenant_id"):
            raise ValueError("a Silver query must be scoped to a tenant")
        from ingestion.silver import writer as silver_writer

        pool = await get_pool()
        if pool is None:
            days: Counter[datetime] = Counter()
            for row in silver_writer._local_tables.get(table, {}).values():
                at = _as_utc_datetime(row.get("occurred_at"))
                if at is not None and start <= at < end and all(str(row.get(k)) == str(v) for k, v in filters.items()):
                    days[at.replace(hour=0, minute=0, second=0, microsecond=0)] += 1
            return dict(days)
        columns = dict(await silver_writer.SilverFactWriter()._table_columns(pool, table))
        if unknown := sorted(set(filters) - set(columns)):
            raise ValueError(f"unknown {table} columns: {', '.join(unknown)}")
        keys = sorted(filters)
        where = " AND ".join(f"{key}::text = ${i}" for i, key in enumerate(keys, start=3))
        rows = await pool.fetch(
            f"SELECT date_trunc('day', occurred_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS day, COUNT(*) AS found "
            f"FROM {table} WHERE occurred_at >= $1 AND occurred_at < $2 AND {where} GROUP BY 1",
            start, end, *(str(filters[key]) for key in keys))
        return {row["day"].astimezone(timezone.utc): row["found"] for row in rows}

    async def query_silver_page(
        self, table: str, filters: dict[str, Any], *, limit: int = 50,
        cursor: Optional[str] = None, before: Optional[datetime] = None,
    ) -> tuple[list[dict], Optional[str], bool]:
        """Page one tenant-scoped Silver fact query with a fact-key cursor, newest first.

        A list as a filter's value means any one of them.
        ``before`` leaves out facts at or after that instant."""
        if not _SILVER_TABLE_RE.fullmatch(table or ""):
            raise ValueError(f"not a Silver fact table: {table!r}")
        equals = {key: value for key, value in (filters or {}).items() if value is not None}
        if not equals.get("tenant_id"):
            raise ValueError("a Silver query must be scoped to a tenant")
        page_limit = max(1, min(int(limit), 1000))
        query_fingerprint = hashlib.sha256(json.dumps(
            [table, equals, *([before.isoformat()] if before else [])],
            sort_keys=True, separators=(",", ":"), default=str,
        ).encode("utf-8")).hexdigest()[:20]
        cursor_state: Optional[dict[str, str]] = None
        if cursor is not None:
            try:
                padded = cursor + "=" * (-len(cursor) % 4)
                decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
            except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
                raise ValueError("invalid Silver page cursor") from exc
            if (
                not isinstance(decoded, dict)
                or decoded.get("v") != 1
                or decoded.get("q") != query_fingerprint
                or not isinstance(decoded.get("occurred_at"), str)
                or not isinstance(decoded.get("fact_id"), str)
            ):
                raise ValueError("Silver page cursor does not match this query")
            cursor_state = decoded

        from ingestion.silver import writer as silver_writer

        pool = await get_pool()
        if pool is None:
            rows = [
                dict(row) for row in silver_writer._local_tables.get(table, {}).values()
                if all(str(row.get(key)) in ([str(v) for v in value] if isinstance(value, list) else (str(value),))
                       for key, value in equals.items())
            ]
            utc_min = datetime(1, 1, 1, tzinfo=timezone.utc)

            def local_key(row: dict) -> tuple[datetime, str]:
                instant = _as_utc_datetime(row.get("occurred_at")) or utc_min
                fact_id = str(row.get("fact_id") or row.get("source_event_id") or "")
                return instant, fact_id

            if before is not None:
                rows = [row for row in rows if local_key(row)[0] < before]
            rows.sort(key=local_key, reverse=True)
            if cursor_state is not None:
                after_instant = _as_utc_datetime(cursor_state["occurred_at"])
                if after_instant is None:
                    raise ValueError("Silver page cursor has an invalid timestamp")
                after_key = (after_instant, cursor_state["fact_id"])
                rows = [row for row in rows if local_key(row) < after_key]
            truncated = len(rows) > page_limit
            page = rows[:page_limit]
        else:
            columns = dict(await silver_writer.SilverFactWriter()._table_columns(pool, table))
            if not columns:
                raise ValueError(f"unknown Silver table: {table}")
            unknown = sorted(set(equals) - set(columns))
            if unknown:
                raise ValueError(f"unknown {table} columns: {', '.join(unknown)}")
            if "occurred_at" not in columns or "fact_id" not in columns:
                raise ValueError(f"{table} lacks the stable keys required for paged reads")
            keys = sorted(equals)
            clauses = [f"{key}::text = " + (f"ANY(${index + 1}::text[])" if isinstance(equals[key], list) else f"${index + 1}")
                       for index, key in enumerate(keys)]
            params: list[Any] = [[str(v) for v in equals[key]] if isinstance(equals[key], list) else str(equals[key]) for key in keys]
            if before is not None:
                params.append(before)
                clauses.append(f"occurred_at < ${len(params)}")
            if cursor_state is not None:
                instant = _as_utc_datetime(cursor_state["occurred_at"])
                try:
                    fact_id = uuid.UUID(cursor_state["fact_id"])
                except (ValueError, AttributeError) as exc:
                    raise ValueError("Silver page cursor has an invalid fact id") from exc
                if instant is None:
                    raise ValueError("Silver page cursor has an invalid timestamp")
                timestamp_param = len(params) + 1
                fact_param = len(params) + 2
                clauses.append(f"(occurred_at, fact_id) < (${timestamp_param}, ${fact_param})")
                params.extend([instant, fact_id])
            params.append(page_limit + 1)
            where = " AND ".join(clauses)
            records = await pool.fetch(
                f"SELECT * FROM {table} WHERE {where} "
                f"ORDER BY occurred_at DESC, fact_id DESC LIMIT ${len(params)}",
                *params,
            )
            fetched = _decoded_silver_rows(records, columns)
            truncated = len(fetched) > page_limit
            page = fetched[:page_limit]

        next_cursor = None
        if truncated and page:
            last = page[-1]
            instant = _as_utc_datetime(last.get("occurred_at"))
            fact_id = str(last.get("fact_id") or last.get("source_event_id") or "")
            if instant is None or not fact_id:
                raise ValueError("Silver row lacks cursor keys for paged recovery")
            token = json.dumps({
                "v": 1,
                "q": query_fingerprint,
                "occurred_at": instant.isoformat(),
                "fact_id": fact_id,
            }, sort_keys=True, separators=(",", ":")).encode("utf-8")
            next_cursor = base64.urlsafe_b64encode(token).decode("ascii").rstrip("=")
        return page, next_cursor, truncated

    async def agent_work_before(
        self, tenant_id: str, before: datetime, *, decisions: Iterable[str] = (), tasks: Iterable[str] = (),
    ) -> set[tuple[Optional[str], Optional[str], str]]:
        """Agent, run and reference of the named decisions, and tasks without one, that have a fact older than ``before``."""
        from ingestion.silver import writer as silver_writer

        table, wanted, named = "silver_agent_execution_facts", sorted(set(decisions)), sorted(set(tasks))
        if not tenant_id:
            raise ValueError("a Silver query must be scoped to a tenant")
        pool = await get_pool()
        if pool is None:
            old = [row for row in silver_writer._local_tables.get(table, {}).values() if str(row.get("tenant_id")) == tenant_id
                   and (at := _as_utc_datetime(row.get("occurred_at"))) is not None and at < before]
            return ({(row.get("agent_id"), row.get("run_id"), row["decision_ref"]) for row in old if row.get("decision_ref") in wanted}
                    | {(row.get("agent_id"), row.get("run_id"), row["task_ref"]) for row in old
                       if not row.get("decision_ref") and row.get("task_ref") in named})
        found: set[tuple[Optional[str], Optional[str], str]] = set()
        for refs, column, extra in ((wanted, "decision_ref", ""), (named, "task_ref", "AND decision_ref IS NULL")):
            if refs:
                found |= {tuple(row) for row in await pool.fetch(
                    f"SELECT DISTINCT agent_id, run_id, {column} FROM {table} "
                    f"WHERE tenant_id = $1 AND {column} = ANY($2::text[]) AND occurred_at < $3 {extra}", tenant_id, refs, before)}
        return found

    async def agent_tasks_before(self, tenant_id: str, before: datetime, tasks: Iterable[str]) -> set[tuple[Optional[str], Optional[str], str]]:
        """Agent, run and reference of the named tasks that have any fact older than ``before``."""
        from ingestion.silver import writer as silver_writer

        table, named = "silver_agent_execution_facts", sorted(set(tasks))
        if not tenant_id:
            raise ValueError("a Silver query must be scoped to a tenant")
        pool = await get_pool()
        if pool is None:
            wanted = set(named)
            return {(row.get("agent_id"), row.get("run_id"), row["task_ref"]) for row in silver_writer._local_tables.get(table, {}).values()
                    if str(row.get("tenant_id")) == tenant_id and row.get("task_ref") in wanted
                    and (at := _as_utc_datetime(row.get("occurred_at"))) is not None and at < before}
        if not named:
            return set()
        return {tuple(row) for row in await pool.fetch(
            f"SELECT DISTINCT agent_id, run_id, task_ref FROM {table} "
            "WHERE tenant_id = $1 AND task_ref = ANY($2::text[]) AND occurred_at < $3", tenant_id, named, before)}

    async def get_event(self, event_id: str, tenant_id: Optional[str] = None) -> dict:
        """Fetch one event.

        With ``tenant_id`` the lookup first resolves the tenant-scoped record
        id the projector writes, so another tenant's event is unreachable by
        construction; a raw id is the fallback for rows written through
        :meth:`record_event`.
        """
        if tenant_id:
            record = await self._events.find_by_id(
                analytics_event_record_id(tenant_id, event_id)
            )
            if record is not None:
                return record
        return await self._events.find_by_id_or_fail(event_id)

    async def dashboard_summary(self, tenant_id: str | None = None) -> dict:
        """Summary of the last 24h of processed events.

        Computed from the store by aggregate queries bounded by the tenant
        index and the 24h ``created_at`` window (when the event was processed,
        which is server-authoritative, unlike the SDK timestamp):
        ``total_events`` rows, ``total_sessions`` sessions seen in the window,
        ``unique_users`` distinct ``user_id`` (falling back to
        ``anonymous_id`` for unidentified visitors) and the ten most frequent
        ``event_type`` values. ``tenant_id=None`` summarises every tenant (the
        Kyber cross-tenant scope).
        """
        since = utc_now() - ANALYTICS_SUMMARY_WINDOW
        events = await self._events.summary(
            tenant_id, since, top_n=ANALYTICS_SUMMARY_TOP_EVENT_TYPES
        )
        sessions = await self._sessions.count_active(tenant_id, since)
        return {
            "period": "24h",
            "total_events": events["total_events"],
            "total_sessions": sessions,
            "unique_users": events["unique_users"],
            "top_event_types": events["top_event_types"],
        }

    async def erase_subject(
        self,
        tenant_id: str,
        user_id: Optional[str],
        anonymous_id: Optional[str] = None,
    ) -> dict[str, int]:
        """DSR erasure of one data subject from the analytics event store.

        Hard-deletes (the tenant-erasure semantics for these tables) every
        ``events`` row in ``tenant_id`` whose ``user_id`` equals ``user_id`` or,
        when the request carries it, whose ``anonymous_id`` equals
        ``anonymous_id``, or whose properties name the subject, and every analytics ``sessions`` rollup attributed to
        either identity (following the semantic plane's precedent: a row the
        subject is part of is deleted, not partially kept). A session rollup
        that is attributed to ANOTHER identity but counted some of the
        subject's events is recomputed from its remaining events (or deleted
        when none remain), so no aggregate keeps the erased contribution.

        Tenant-scoped on every statement and idempotent: a re-run erases 0.
        Returns ``events_deleted``, ``sessions_deleted`` and
        ``sessions_recomputed``. On PostgreSQL all statements commit in one
        transaction.
        """
        if not tenant_id:
            raise ValueError("analytics erasure requires tenant_id")
        user_id = user_id or None
        anonymous_id = anonymous_id or None
        if user_id is None and anonymous_id is None:
            raise ValueError("analytics erasure requires user_id or anonymous_id")

        pool = await self._events._ensure_pool()
        if pool is None:
            return self._erase_subject_in_memory(tenant_id, user_id, anonymous_id)

        await self._events._ensure_table()
        await self._sessions._ensure_table()
        events_table = self._events.table_name
        sessions_table = self._sessions.table_name
        subject_predicate = "(data->>'user_id' = $2 OR data->>'anonymous_id' = $3)"
        named = properties_name_sql("data->'properties'", "ARRAY[$2::text]")
        async with pool.acquire() as conn:
            async with conn.transaction():
                erased = await conn.fetch(
                    f"""DELETE FROM {events_table}
                        WHERE tenant_id = $1 AND ({subject_predicate} OR {named})
                        RETURNING data->>'session_id' AS session_id""",
                    tenant_id, user_id, anonymous_id,
                )
                deleted_sessions = await conn.fetch(
                    f"""DELETE FROM {sessions_table}
                        WHERE tenant_id = $1 AND data->>'record_type' = $4
                          AND {subject_predicate}
                        RETURNING data->>'session_id' AS session_id""",
                    tenant_id, user_id, anonymous_id, ANALYTICS_SESSION_RECORD_TYPE,
                )
                touched = {r["session_id"] for r in erased if r["session_id"]}
                touched -= {r["session_id"] for r in deleted_sessions}
                sessions_deleted = len(deleted_sessions)
                recomputed = 0
                now = utc_now().isoformat()
                for session_id in sorted(touched):
                    record_id = analytics_session_record_id(tenant_id, session_id)
                    remaining = await conn.fetchrow(
                        f"""SELECT COUNT(*) AS n,
                                   COUNT(*) FILTER (
                                       WHERE data->>'event_type' = ANY($3::text[])
                                   ) AS page_views,
                                   MIN(data->>'occurred_at') AS first_seen_at,
                                   MAX(data->>'occurred_at') AS last_seen_at
                            FROM {events_table}
                            WHERE tenant_id = $1 AND data->>'session_id' = $2""",
                        tenant_id, session_id, list(ANALYTICS_VIEW_EVENT_TYPES),
                    )
                    if not remaining or int(remaining["n"]) == 0:
                        status = await conn.execute(
                            f"""DELETE FROM {sessions_table}
                                WHERE id = $1 AND tenant_id = $2
                                  AND data->>'record_type' = $3""",
                            record_id, tenant_id, ANALYTICS_SESSION_RECORD_TYPE,
                        )
                        sessions_deleted += int(status.split()[-1]) if status else 0
                        continue
                    status = await conn.execute(
                        f"""UPDATE {sessions_table} SET data = data || jsonb_build_object(
                                'event_count', $3::bigint,
                                'first_seen_at', $4::text,
                                'last_seen_at', $5::text,
                                'updated_at', $6::text,
                                'page_views', $8::bigint)
                            WHERE id = $1 AND tenant_id = $2
                              AND data->>'record_type' = $7""",
                        record_id, tenant_id, int(remaining["n"]),
                        remaining["first_seen_at"], remaining["last_seen_at"], now,
                        ANALYTICS_SESSION_RECORD_TYPE, int(remaining["page_views"]),
                    )
                    recomputed += int(status.split()[-1]) if status else 0
        return {
            "events_deleted": len(erased),
            "sessions_deleted": sessions_deleted,
            "sessions_recomputed": recomputed,
        }

    def _erase_subject_in_memory(
        self, tenant_id: str, user_id: Optional[str], anonymous_id: Optional[str]
    ) -> dict[str, int]:
        def _is_subject(row: dict) -> bool:
            return bool(
                (user_id and row.get("user_id") == user_id)
                or (anonymous_id and row.get("anonymous_id") == anonymous_id)
                or user_id in named_in_properties(row.get("properties"))
            )

        events = self._events._store
        sessions = self._sessions._store
        doomed = [
            key for key, row in events.items()
            if row.get("tenant_id") == tenant_id and _is_subject(row)
        ]
        touched = {events[key].get("session_id") for key in doomed} - {None, ""}
        for key in doomed:
            del events[key]
        doomed_sessions = [
            key for key, row in sessions.items()
            if row.get("record_type") == ANALYTICS_SESSION_RECORD_TYPE
            and row.get("tenant_id") == tenant_id
            and _is_subject(row)
        ]
        for key in doomed_sessions:
            touched.discard(sessions[key].get("session_id"))
            del sessions[key]
        sessions_deleted = len(doomed_sessions)
        recomputed = 0
        for session_id in touched:
            record_id = analytics_session_record_id(tenant_id, session_id)
            session = sessions.get(record_id)
            if session is None or session.get("tenant_id") != tenant_id:
                continue
            remaining_rows = [
                row for row in events.values()
                if row.get("tenant_id") == tenant_id and row.get("session_id") == session_id
            ]
            if not remaining_rows:
                del sessions[record_id]
                sessions_deleted += 1
                continue
            remaining = [row.get("occurred_at") or "" for row in remaining_rows]
            session.update({
                "event_count": len(remaining),
                "page_views": sum(
                    1 for row in remaining_rows
                    if row.get("event_type") in ANALYTICS_VIEW_EVENT_TYPES
                ),
                "first_seen_at": min(remaining),
                "last_seen_at": max(remaining),
            })
            recomputed += 1
        return {
            "events_deleted": len(doomed),
            "sessions_deleted": sessions_deleted,
            "sessions_recomputed": recomputed,
        }


# ═══════════════════════════════════════════════════════════════════════════
# CAMPAIGN REPOSITORY
# ═══════════════════════════════════════════════════════════════════════════

class CampaignRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("campaigns")


# ═══════════════════════════════════════════════════════════════════════════
# CONSENT REPOSITORY (DynamoDB-backed)
# ═══════════════════════════════════════════════════════════════════════════

class ConsentRepository(BaseRepository):
    """
    Consent records and data subject requests.
    In production backed by DynamoDB for single-digit-ms reads.
    """
    def __init__(self) -> None:
        super().__init__("consent_records")

    async def get_consent(self, tenant_id: str, user_id: str) -> Optional[dict]:
        records = await self.find_many(
            filters={"tenant_id": tenant_id, "user_id": user_id}, limit=1
        )
        return records[0] if records else None


# ═══════════════════════════════════════════════════════════════════════════
# NOTIFICATION REPOSITORY
# ═══════════════════════════════════════════════════════════════════════════

class WebhookRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("webhooks")


class AlertRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("alerts")


class EnterpriseInquiryRepository(BaseRepository):
    """Enterprise contact inquiries (pre-sales lead data).

    Deliberately NOT tenant-scoped: a prospect may not yet hold a tenant, and
    the row is the durable record of an inbound sales inquiry. It is excluded
    from TENANT_SCOPED_REPOSITORY_REGISTRY (services/api/tenancy/account_lifecycle/
    storage_registry.py) so the account-erasure workflow never deletes it.
    """
    def __init__(self) -> None:
        super().__init__("enterprise_inquiries")


# ═══════════════════════════════════════════════════════════════════════════
# ADMIN REPOSITORY (DynamoDB-backed)
# ═══════════════════════════════════════════════════════════════════════════

class AdminRepository(BaseRepository):
    """Tenant management, billing, API key records."""
    # Tenant records are platform state, not rows a tenant owns.
    _tenant_guard = False

    def __init__(self) -> None:
        super().__init__("tenants")

    async def is_suspended(self, tenant_id: str) -> bool:
        """Scheduled work for a tenant stops here, for example while its deletion waits."""
        return ((await self.find_by_id(tenant_id)) or {}).get("status") == "suspended"


class APIKeyRepository(BaseRepository):
    """API key storage (hashed keys in production)."""
    def __init__(self) -> None:
        super().__init__("api_keys")


class FirstAdminBootstrapRepository(BaseRepository):
    """Durable single-use claim for the staging first-admin bootstrap.

    The claim is keyed by environment and inserted with ``DO NOTHING`` so
    concurrent requests cannot mint two first-admin credentials.  The marker
    binds the request to its key hash and metadata. Only an identical request
    can resume after an interrupted write; a different request remains
    fail-closed.
    """

    _tenant_guard = False

    def __init__(self) -> None:
        super().__init__("first_admin_bootstrap")

    async def claim(
        self,
        environment: str,
        *,
        email: str,
        tenant_id: str,
        key_hash: str,
        name: str,
        plan_tier: str,
    ) -> bool:
        record_id = environment.strip().lower()
        data = {
            "environment": record_id,
            "email": email.lower(),
            "tenant_id": tenant_id,
            "key_hash": key_hash,
            "name": name,
            "plan_tier": plan_tier,
        }
        pool = await self._ensure_pool()
        if pool is None:
            if record_id in self._store:
                return False
            await self.insert(record_id, data)
            return True

        await self._ensure_table()
        now = utc_now().isoformat()
        data["id"] = record_id
        data["created_at"] = now
        data["updated_at"] = now
        row = await pool.fetchrow(
            f"""INSERT INTO {self.table_name}
                (id, data, tenant_id, created_at, updated_at)
                VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                ON CONFLICT (id) DO NOTHING
                RETURNING id""",
            record_id,
            json.dumps(data, default=str),
            tenant_id,
        )
        return row is not None


class UserRepository(BaseRepository):
    """User records for email+password and SSO sign-ups.

    Each row represents a verified user. Pending (unverified) registrations
    are also stored here under the id `pending:{email}` until OTP verification
    completes, at which point the pending row is deleted and a permanent user
    row is written with a UUID id.
    """
    # A user is a global principal: an SSO re-invite moves it to another tenant.
    _tenant_guard = False

    def __init__(self) -> None:
        super().__init__("users")

    async def find_by_email(self, email: str) -> Optional[dict]:
        results = await self.find_many(
            filters={"email": email.lower(), "status": "active"}, limit=1
        )
        return results[0] if results else None

    async def find_by_auth0_sub(self, sub: str) -> Optional[dict]:
        results = await self.find_many(
            filters={"auth0_sub": sub, "status": "active"}, limit=1
        )
        return results[0] if results else None


# ═══════════════════════════════════════════════════════════════════════════
# PRIVATE CONCRETE STORES (used by composite repos above)
# ═══════════════════════════════════════════════════════════════════════════

class _ProfileStore(BaseRepository):
    def __init__(self) -> None:
        super().__init__("profiles")


def _row_created_at(row: dict) -> Optional[datetime]:
    return _as_utc_datetime(row.get("created_at"))


class _EventStore(BaseRepository):
    """Processed analytics events (JSONB ``events`` table)."""

    def __init__(self) -> None:
        super().__init__("events")

    async def query(
        self,
        tenant_id: str,
        equals: dict[str, Any],
        *,
        canonical_entity_id: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict]:
        """Tenant-scoped equality + ``occurred_at`` range query, newest first.

        An empty ``tenant_id`` returns nothing: analytics rows are never read
        outside a tenant scope through this path. ``occurred_from`` /
        ``occurred_to`` are canonical UTC strings (see
        :func:`canonical_utc_timestamp`); rows without ``occurred_at`` never
        satisfy a range bound.
        """
        if not tenant_id:
            return []
        for key in equals:
            if not _FILTER_KEY_RE.fullmatch(key):
                raise ValueError(f"Invalid filter key: {key!r}")

        pool = await self._ensure_pool()
        if pool is None:
            filters = {**equals, "tenant_id": tenant_id}
            canonical_event_ids: set[str] = set()
            if canonical_entity_id:
                from identity.identity.repository import IdentityResolutionRepository

                canonical_event_ids = set(
                    await IdentityResolutionRepository().get_event_ids_for_canonical_entity(
                        tenant_id, canonical_entity_id
                    )
                )
            rows = [
                r for r in self._store.values()
                if _matches_filters(r, filters)
                and (
                    not canonical_entity_id
                    or r.get("canonical_entity_id") == canonical_entity_id
                    or r.get("user_id") == canonical_entity_id
                    or str(r.get("event_id") or "") in canonical_event_ids
                )
            ]
            if occurred_from is not None:
                rows = [r for r in rows if (r.get("occurred_at") or "") >= occurred_from]
            if occurred_to is not None:
                rows = [
                    r for r in rows
                    if r.get("occurred_at") and r["occurred_at"] <= occurred_to
                ]
            rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
            return rows[:limit]

        await self._ensure_table()
        conditions = ["tenant_id = $1"]
        params: list[Any] = [tenant_id]
        if canonical_entity_id:
            params.append(canonical_entity_id)
            conditions.append(
                "(data->>'canonical_entity_id' = $2 OR data->>'user_id' = $2 "
                "OR data->>'event_id' IN ("
                "WITH RECURSIVE identity_scope(entity_id) AS ("
                "SELECT $2::text UNION "
                "SELECT merges.from_entity_id FROM identity_merge_events merges "
                "JOIN identity_scope scope ON merges.into_entity_id = scope.entity_id "
                "WHERE merges.tenant_id = $1"
                ") SELECT observations.source_event_id "
                "FROM identity_signal_observations observations "
                "WHERE observations.tenant_id = $1 "
                "AND observations.canonical_entity_id IN "
                "(SELECT entity_id FROM identity_scope)))"
            )
        for key, value in equals.items():
            if value is None:
                conditions.append(f"data->>'{key}' IS NULL")
                continue
            params.append(_jsonb_text(value))
            conditions.append(f"data->>'{key}' = ${len(params)}")
        if occurred_from is not None:
            params.append(occurred_from)
            conditions.append(f"data->>'occurred_at' >= ${len(params)}")
        if occurred_to is not None:
            params.append(occurred_to)
            conditions.append(f"data->>'occurred_at' <= ${len(params)}")
        params.append(limit)
        rows = await pool.fetch(
            f"""SELECT data FROM {self.table_name}
                WHERE {' AND '.join(conditions)}
                ORDER BY created_at DESC
                LIMIT ${len(params)}""",
            *params,
        )
        return [json.loads(row["data"]) for row in rows]

    async def summary(
        self, tenant_id: Optional[str], since: datetime, *, top_n: int
    ) -> dict:
        """Event count, distinct users and top event types since ``since``.

        Two aggregate statements over the tenant's rows inside the window;
        both are bounded by the ``tenant_id`` index and the ``created_at``
        window rather than returning rows to the application.
        """
        pool = await self._ensure_pool()
        if pool is None:
            rows = [
                r for r in self._store.values()
                if (not tenant_id or r.get("tenant_id") == tenant_id)
                and (_row_created_at(r) or since) >= since
            ]
            users = {
                r.get("user_id") or r.get("anonymous_id")
                for r in rows
                if r.get("user_id") or r.get("anonymous_id")
            }
            counts = Counter(r.get("event_type") for r in rows if r.get("event_type"))
            ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:top_n]
            return {
                "total_events": len(rows),
                "unique_users": len(users),
                "top_event_types": [
                    {"event_type": et, "count": n} for et, n in ranked
                ],
            }

        await self._ensure_table()
        where = "created_at >= $1"
        params: list[Any] = [since]
        if tenant_id:
            where += " AND tenant_id = $2"
            params.append(tenant_id)
        totals = await pool.fetchrow(
            f"""SELECT COUNT(*) AS total_events,
                       COUNT(DISTINCT COALESCE(
                           NULLIF(data->>'user_id', ''),
                           NULLIF(data->>'anonymous_id', '')
                       )) AS unique_users
                FROM {self.table_name} WHERE {where}""",
            *params,
        )
        top = await pool.fetch(
            f"""SELECT data->>'event_type' AS event_type, COUNT(*) AS count
                FROM {self.table_name}
                WHERE {where} AND COALESCE(data->>'event_type', '') <> ''
                GROUP BY 1 ORDER BY 2 DESC, 1 ASC
                LIMIT ${len(params) + 1}""",
            *params, top_n,
        )
        return {
            "total_events": int(totals["total_events"]) if totals else 0,
            "unique_users": int(totals["unique_users"]) if totals else 0,
            "top_event_types": [
                {"event_type": r["event_type"], "count": int(r["count"])} for r in top
            ],
        }


class _SessionStore(BaseRepository):
    """Per-session rollup of processed analytics events.

    The ``sessions`` table is shared with the fraud ``SessionRepository``, so
    analytics rows carry ``record_type = 'analytics_session'`` and every
    analytics read filters on it.
    """

    def __init__(self) -> None:
        super().__init__("sessions")

    @classmethod
    def _session_fields(cls, event: dict) -> dict:
        fields = {
            "tenant_id": event["tenant_id"],
            "session_id": event["session_id"],
            "last_event_type": event.get("event_type"),
        }
        for key in ("user_id", "anonymous_id", "device_timezone"):
            if event.get(key):
                fields[key] = event[key]
        # The zone the person's own events reported. An agent acting in the
        # session (validated or only claimed) moves ``device_timezone`` but
        # never this one, so a person's timezone, heatmap and routine can read
        # where they were.
        if event.get("device_timezone") and cls._is_person_event(event):
            fields["person_device_timezone"] = event["device_timezone"]
        # The session's latest platform and device, so a session list read
        # from rollups shows what an event-sampled one did.
        props = event.get("properties") if isinstance(event.get("properties"), dict) else {}
        for key in ("platform", "device_id"):
            value = event.get(key) or props.get(key)
            if isinstance(value, str) and value:
                fields[key] = value[:256]
        return fields

    @staticmethod
    def _view_increment(event: dict) -> int:
        return 1 if event.get("event_type") in ANALYTICS_VIEW_EVENT_TYPES else 0

    @staticmethod
    def _automated_increment(event: dict) -> int:
        """1 when a validated agent performed the event (``shared.activity.actor``).

        Sessions keep how many of their events automation performed, so a
        person's activity patterns can leave the agent's work out.
        """
        actor = event.get("actor")
        return 1 if isinstance(actor, dict) and actor.get("automation") == "automated" else 0

    @staticmethod
    def _unknown_actor_increment(event: dict) -> int:
        """1 when the client claimed an agent the registry did not validate.

        Such an event is neither verifiably the person's nor verifiably an
        agent's, so it is counted apart and kept out of person-only evidence.
        """
        actor = event.get("actor")
        return 1 if isinstance(actor, dict) and actor.get("automation") == "unknown" else 0

    @classmethod
    def _is_person_event(cls, event: dict) -> bool:
        return not (cls._automated_increment(event) or cls._unknown_actor_increment(event))

    def advance_in_memory(self, record_id: str, event: dict, now: str) -> None:
        seen_at = event.get("occurred_at") or canonical_utc_timestamp(now)
        views = self._view_increment(event)
        automated = self._automated_increment(event)
        unknown = self._unknown_actor_increment(event)
        person = not (automated or unknown)
        existing = self._store.get(record_id)
        if existing is None:
            self._store[record_id] = {
                **self._session_fields(event),
                "record_type": ANALYTICS_SESSION_RECORD_TYPE,
                "id": record_id,
                "first_seen_at": seen_at,
                "person_first_seen_at": seen_at if person else None,
                "person_last_seen_at": seen_at if person else None,
                "last_seen_at": seen_at,
                "event_count": 1,
                "automated_event_count": automated,
                "unknown_actor_event_count": unknown,
                "page_views": views,
                "created_at": now,
                "updated_at": now,
            }
            return
        existing.update(self._session_fields(event))
        existing["first_seen_at"] = min(existing.get("first_seen_at") or seen_at, seen_at)
        if person:
            existing["person_first_seen_at"] = min(existing.get("person_first_seen_at") or seen_at, seen_at)
            existing["person_last_seen_at"] = max(existing.get("person_last_seen_at") or seen_at, seen_at)
        existing["last_seen_at"] = max(existing.get("last_seen_at") or seen_at, seen_at)
        existing["event_count"] = int(existing.get("event_count") or 0) + 1
        existing["automated_event_count"] = int(existing.get("automated_event_count") or 0) + automated
        existing["unknown_actor_event_count"] = int(existing.get("unknown_actor_event_count") or 0) + unknown
        existing["page_views"] = int(existing.get("page_views") or 0) + views
        existing["updated_at"] = now

    async def advance_sql(self, conn: Any, record_id: str, event: dict, now: str) -> None:
        """Upsert the session row and count one newly recorded event.

        Runs on the caller's connection inside the event-insert transaction.
        ``first_seen_at`` / ``last_seen_at`` are canonical UTC strings, so
        ``LEAST`` / ``GREATEST`` on text are chronological; the tenant guard
        keeps an (astronomically unlikely) digest collision from crossing
        tenants.
        """
        seen_at = event.get("occurred_at") or canonical_utc_timestamp(now)
        views = self._view_increment(event)
        automated = self._automated_increment(event)
        unknown = self._unknown_actor_increment(event)
        person = not (automated or unknown)
        fields = self._session_fields(event)
        initial = {
            **fields,
            "record_type": ANALYTICS_SESSION_RECORD_TYPE,
            "id": record_id,
            "first_seen_at": seen_at,
            "person_first_seen_at": seen_at if person else None,
            "person_last_seen_at": seen_at if person else None,
            "last_seen_at": seen_at,
            "event_count": 1,
            "automated_event_count": automated,
            "unknown_actor_event_count": unknown,
            "page_views": views,
            "created_at": now,
            "updated_at": now,
        }
        await conn.execute(
            f"""INSERT INTO {self.table_name} AS s
                    (id, data, tenant_id, created_at, updated_at)
                VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                ON CONFLICT (id) DO UPDATE SET
                    data = s.data || $4::jsonb || jsonb_build_object(
                        'first_seen_at', LEAST(s.data->>'first_seen_at', $5::text),
                        'last_seen_at', GREATEST(s.data->>'last_seen_at', $5::text),
                        'event_count', COALESCE((s.data->>'event_count')::bigint, 0) + 1,
                        'page_views', COALESCE((s.data->>'page_views')::bigint, 0) + $7::bigint,
                        'automated_event_count',
                            COALESCE((s.data->>'automated_event_count')::bigint, 0) + $8::bigint,
                        'unknown_actor_event_count',
                            COALESCE((s.data->>'unknown_actor_event_count')::bigint, 0) + $9::bigint,
                        'person_first_seen_at', CASE WHEN $8::bigint + $9::bigint = 0
                            THEN LEAST(s.data->>'person_first_seen_at', $5::text)
                            ELSE s.data->>'person_first_seen_at' END,
                        'person_last_seen_at', CASE WHEN $8::bigint + $9::bigint = 0
                            THEN GREATEST(s.data->>'person_last_seen_at', $5::text)
                            ELSE s.data->>'person_last_seen_at' END,
                        'updated_at', $6::text
                    ),
                    updated_at = NOW()
                WHERE s.tenant_id = EXCLUDED.tenant_id""",
            record_id,
            json.dumps(initial, default=str),
            fields["tenant_id"],
            json.dumps(fields, default=str),
            seen_at,
            now,
            views,
            automated,
            unknown,
        )

    @allows_all_rows
    async def list_for_tenant(
        self, tenant_id: str, equals: dict[str, Any], *, limit: int = 50
    ) -> list[dict]:
        """Tenant-scoped analytics session rollups, most recently active first.

        Only ``record_type = 'analytics_session'`` rows are read (the table is
        shared with the fraud ``SessionRepository``). An empty ``tenant_id``
        returns nothing. ``equals`` holds exact-match filters on row fields.
        """
        if not tenant_id:
            return []
        for key in equals:
            if not _FILTER_KEY_RE.fullmatch(key):
                raise ValueError(f"Invalid filter key: {key!r}")
        pool = await self._ensure_pool()
        if pool is None:
            filters = {
                **equals,
                "tenant_id": tenant_id,
                "record_type": ANALYTICS_SESSION_RECORD_TYPE,
            }
            rows = [r for r in self._store.values() if _matches_filters(r, filters)]
            rows.sort(
                key=lambda r: (r.get("last_seen_at") or "", r.get("id") or ""),
                reverse=True,
            )
            return [dict(r) for r in rows[:limit]]

        await self._ensure_table()
        conditions = ["tenant_id = $1", "data->>'record_type' = $2"]
        params: list[Any] = [tenant_id, ANALYTICS_SESSION_RECORD_TYPE]
        for key, value in equals.items():
            if value is None:
                conditions.append(f"data->>'{key}' IS NULL")
                continue
            params.append(_jsonb_text(value))
            conditions.append(f"data->>'{key}' = ${len(params)}")
        params.append(limit)
        rows = await pool.fetch(
            f"""SELECT data FROM {self.table_name}
                WHERE {' AND '.join(conditions)}
                ORDER BY data->>'last_seen_at' DESC NULLS LAST, id DESC
                LIMIT ${len(params)}""",
            *params,
        )
        return [json.loads(row["data"]) for row in rows]

    async def count_active(self, tenant_id: Optional[str], since: datetime) -> int:
        """Analytics sessions with activity processed since ``since``."""
        pool = await self._ensure_pool()
        if pool is None:
            return sum(
                1 for r in self._store.values()
                if r.get("record_type") == ANALYTICS_SESSION_RECORD_TYPE
                and (not tenant_id or r.get("tenant_id") == tenant_id)
                and (_as_utc_datetime(r.get("updated_at")) or since) >= since
            )
        await self._ensure_table()
        where = "updated_at >= $1 AND data->>'record_type' = $2"
        params: list[Any] = [since, ANALYTICS_SESSION_RECORD_TYPE]
        if tenant_id:
            where += " AND tenant_id = $3"
            params.append(tenant_id)
        row = await pool.fetchrow(
            f"SELECT COUNT(*) AS cnt FROM {self.table_name} WHERE {where}", *params
        )
        return int(row["cnt"]) if row else 0


# ═══════════════════════════════════════════════════════════════════════════
# PROFILE 360 — MULTI-ENTITY / DELEGATION / FLOWS / BEHAVIOR (additive)
# ═══════════════════════════════════════════════════════════════════════════
#
# These repositories layer on top of the existing IdentityRepository without
# disturbing it. They use the same JSONB-backed BaseRepository pattern so they
# work in both the in-memory local mode and production PostgreSQL.
#
# Tables auto-created on first use:
#   entities              — humans, agents, organizations, system actors
#   identity_clusters     — multiple identifiers per entity
#   agent_configs         — user/org-owned LLM agents (config + ownership)
#   agent_executions      — execution log with reasoning / confidence
#   delegations           — scoped, time-bound, revocable permissions
#   wallets               — owned wallets per entity
#   assets                — token / nft / fiat / credit catalog
#   transfers             — financial flows attributed to actor + agent + event
#   behavior_profiles     — derived: automation_ratio, decision_latency, etc.
#   journey_chains        — cross-journey memory links
# ═══════════════════════════════════════════════════════════════════════════


class EntityRepository(BaseRepository):
    """Multi-entity identity: humans, agents, organizations, system actors.

    Existing IdentityRepository profile rows continue to work unchanged. New
    code paths upsert here too; the entity_id is the canonical reference for
    delegation, flows, behavior, and the Profile 360 graph extensions.
    """

    VALID_TYPES = ("human", "agent", "organization", "system")

    def __init__(self) -> None:
        super().__init__("entities")

    async def create_entity(
        self,
        entity_id: str,
        tenant_id: str,
        entity_type: str,
        display_name: str = "",
        parent_entity_id: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        if entity_type not in self.VALID_TYPES:
            from shared.common.common import BadRequestError
            raise BadRequestError(
                f"Invalid entity_type: {entity_type}. Must be one of {self.VALID_TYPES}"
            )
        return await self.insert(entity_id, {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "entity_type": entity_type,
            "display_name": display_name,
            "parent_entity_id": parent_entity_id,
            "metadata": metadata or {},
        })

    async def find_many_for_tenant_entity_ids(
        self,
        tenant_id: str,
        entity_ids: set[str] | list[str] | tuple[str, ...],
    ) -> tuple[list[dict], bool]:
        """Resolve a bounded set of canonical entity IDs within one tenant.

        The returned truncation flag is conservative: more rows than requested IDs
        indicates duplicate entity identifiers or an unexpected repository shape, so
        callers must not select one row as canonical.
        """
        if not tenant_id:
            raise ValueError("find_many_for_tenant_entity_ids requires a tenant_id")
        requested = sorted(
            {value.strip() for value in entity_ids if isinstance(value, str) and value.strip()}
        )
        if not requested:
            return [], False

        limit = len(requested) + 1
        requested_set = set(requested)
        pool = await self._ensure_pool()
        if pool is None:
            rows = [
                row
                for row in self._store.values()
                if row.get("tenant_id") == tenant_id
                and row.get("entity_id") in requested_set
            ]
            rows.sort(key=lambda row: str(row.get("entity_id", "")))
            return rows[:limit], len(rows) > len(requested)

        await self._ensure_table()
        rows = await pool.fetch(
            "SELECT data FROM entities "
            "WHERE tenant_id = $1 AND data->>'entity_id' = ANY($2::text[]) "
            "ORDER BY id ASC LIMIT $3",
            tenant_id,
            requested,
            limit,
        )
        records = [json.loads(row["data"]) for row in rows]
        return records, len(records) > len(requested)

    @allows_all_rows
    async def list_by_tenant(
        self, tenant_id: str, entity_type: Optional[str] = None, limit: int = 100,
        *, offset: int = 0, stable_order: bool = False,
    ) -> list[dict]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if entity_type:
            filters["entity_type"] = entity_type
        if not stable_order:
            return await self.find_many(filters=filters, limit=limit)

        # BaseRepository.find_many only allows timestamp sorts. An entity page
        # needs a unique key so equal timestamps cannot skip or repeat rows.
        pool = await self._ensure_pool()
        if pool is None:
            rows = [row for row in self._store.values() if _matches_filters(row, filters)]
            rows.sort(key=lambda row: str(row.get("entity_id", "")))
            return rows[offset: offset + limit]

        await self._ensure_table()
        if entity_type:
            rows = await pool.fetch(
                "SELECT data FROM entities WHERE tenant_id = $1 "
                "AND data->>'entity_type' = $2 "
                "ORDER BY id ASC LIMIT $3 OFFSET $4",
                tenant_id, entity_type, limit, offset,
            )
        else:
            rows = await pool.fetch(
                "SELECT data FROM entities WHERE tenant_id = $1 "
                "ORDER BY id ASC LIMIT $2 OFFSET $3",
                tenant_id, limit, offset,
            )
        return [json.loads(row["data"]) for row in rows]

    async def count_by_tenant(self, tenant_id: str) -> int:
        """Count the complete tenant sampling frame."""
        return await self.count(filters={"tenant_id": tenant_id})

    async def sample_by_tenant(
        self,
        tenant_id: str,
        *,
        limit: int,
        seed_version: str,
    ) -> list[dict]:
        """Deterministically sample across the full tenant population.

        PostgreSQL orders the entire tenant frame by a stable md5 rank before
        applying LIMIT. The in-memory backend mirrors that contract with
        sha256; neither path takes the first N rows.
        """
        limit = max(0, int(limit))
        if limit == 0:
            return []

        pool = await self._ensure_pool()
        if pool is None:
            rows = [
                row for row in self._store.values()
                if row.get("tenant_id") == tenant_id
            ]
            rows.sort(
                key=lambda row: (
                    hashlib.sha256(
                        f"{seed_version}:{row.get('entity_id') or row.get('id')}".encode("utf-8")
                    ).hexdigest(),
                    str(row.get("entity_id") or row.get("id") or ""),
                )
            )
            return rows[:limit]

        await self._ensure_table()
        rows = await pool.fetch(
            """
            SELECT data
            FROM entities
            WHERE tenant_id = $1
            ORDER BY md5($2 || ':' || COALESCE(data->>'entity_id', id)), id
            LIMIT $3
            """,
            tenant_id,
            seed_version,
            limit,
        )
        return [json.loads(row["data"]) for row in rows]


class IdentityClusterRepository(BaseRepository):
    """Multiple identifiers (wallet, email, device, social, etc.) per entity."""

    def __init__(self) -> None:
        super().__init__("identity_clusters")

    async def link(
        self,
        cluster_id: str,
        entity_id: str,
        tenant_id: str,
        identifier_type: str,
        identifier_value: str,
        confidence: float = 1.0,
        provenance: Optional[dict] = None,
    ) -> dict:
        return await self.insert(cluster_id, {
            "cluster_id": cluster_id,
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "identifier_type": identifier_type,
            "identifier_value": identifier_value,
            "confidence": confidence,
            "linked_at": utc_now().isoformat(),
            "unlinked_at": None,
            "provenance": provenance or {},
        })

    async def unlink(self, cluster_id: str) -> Optional[dict]:
        record = await self.find_by_id(cluster_id)
        if record is None:
            return None
        record["unlinked_at"] = utc_now().isoformat()
        return await self.update(cluster_id, record)

    async def list_for_entity(self, entity_id: str, tenant_id: str) -> list[dict]:
        if not tenant_id:
            raise ValueError("list_for_entity requires a tenant_id")
        results = await self.find_many(
            filters={"entity_id": entity_id, "tenant_id": tenant_id}, limit=ALL_ROWS,
        )
        return [r for r in results if not r.get("unlinked_at")]


class AgentConfigRepository(BaseRepository):
    """Configuration for user/org-owned LLM agents (distinct from system workers)."""

    def __init__(self) -> None:
        super().__init__("agent_configs")

    async def register(
        self,
        agent_id: str,
        owner_entity_id: str,
        tenant_id: str,
        model: str,
        tools: Optional[list] = None,
        constraints: Optional[dict] = None,
        risk_tolerance: str = "medium",
        resource_uris: Optional[list[str]] = None,
        asserted_by_entity_id: Optional[str] = None,
    ) -> dict:
        return await self.insert(agent_id, {
            "asserted_by_entity_id": asserted_by_entity_id,
            "agent_id": agent_id,
            "owner_entity_id": owner_entity_id,
            "tenant_id": tenant_id,
            "model": model,
            "tools": tools or [],
            "resource_uris": resource_uris or [],
            "constraints": constraints or {},
            "risk_tolerance": risk_tolerance,
            "policy_version": 1,
        })

    async def list_for_owner(
        self, owner_entity_id: str, *, limit: int = 200, tenant_id: Optional[str] = None
    ) -> list[dict]:
        filters = {"owner_entity_id": owner_entity_id}
        if tenant_id is not None:
            filters["tenant_id"] = tenant_id
        return await self.find_many(
            filters=filters, limit=min(max(1, limit), 201),
        )


class AgentExecutionRepository(BaseRepository):
    """Per-execution log with reasoning, confidence, policy log."""

    def __init__(self) -> None:
        super().__init__("agent_executions")

    @staticmethod
    def _document(
        execution_id: str,
        agent_id: str,
        tenant_id: str,
        delegation_id: Optional[str],
        triggered_by_event_id: Optional[str],
        status: str,
        reasoning: str = "",
        confidence: float = 0.0,
        policy_log: Optional[dict] = None,
        input_snapshot: Optional[dict] = None,
        output: Optional[dict] = None,
        error: Optional[dict] = None,
        started_at: Optional[str] = None,
        ended_at: Optional[str] = None,
        initiating_principal_user_id: Optional[str] = None,
        workflow_run_id: Optional[str] = None,
        workflow_run_invocation_ids: Optional[list[str]] = None,
        workflow_definition_link: Optional[dict] = None,
        approval_id: Optional[str] = None,
        approval_decision_id: Optional[str] = None,
        action_association: Optional[dict] = None,
    ) -> dict:
        now = utc_now().isoformat()
        record = {
            "execution_id": execution_id,
            "agent_id": agent_id,
            "tenant_id": tenant_id,
            "initiating_principal_user_id": initiating_principal_user_id,
            "workflow_run_id": workflow_run_id,
            "workflow_run_invocation_ids": list(workflow_run_invocation_ids or []),
            "workflow_definition_link": dict(workflow_definition_link) if workflow_definition_link else None,
            "approval_id": approval_id,
            "approval_decision_id": approval_decision_id,
            "action_association_kind": action_association.get("kind") if action_association else None,
            "action_association_record_id": action_association.get("record_id") if action_association else None,
            "action_association": dict(action_association) if action_association else None,
            "delegation_id": delegation_id,
            "triggered_by_event_id": triggered_by_event_id,
            "status": status,
            "reasoning": reasoning,
            "confidence": confidence,
            "policy_log": policy_log or {},
            "input_snapshot": input_snapshot or {},
            "output": output,
            "error": error,
            "started_at": started_at or now,
            "ended_at": ended_at,
        }
        return record

    async def record(
        self,
        execution_id: str,
        agent_id: str,
        tenant_id: str,
        delegation_id: Optional[str],
        triggered_by_event_id: Optional[str],
        status: str,
        reasoning: str = "",
        confidence: float = 0.0,
        policy_log: Optional[dict] = None,
        input_snapshot: Optional[dict] = None,
        output: Optional[dict] = None,
        error: Optional[dict] = None,
        started_at: Optional[str] = None,
        ended_at: Optional[str] = None,
        initiating_principal_user_id: Optional[str] = None,
        workflow_run_id: Optional[str] = None,
        workflow_run_invocation_ids: Optional[list[str]] = None,
        workflow_definition_link: Optional[dict] = None,
        approval_id: Optional[str] = None,
        approval_decision_id: Optional[str] = None,
        action_association: Optional[dict] = None,
        create_only: bool = False,
    ) -> dict:
        record = self._document(
            execution_id=execution_id, agent_id=agent_id, tenant_id=tenant_id,
            delegation_id=delegation_id, triggered_by_event_id=triggered_by_event_id,
            status=status, reasoning=reasoning, confidence=confidence,
            policy_log=policy_log, input_snapshot=input_snapshot, output=output,
            error=error, started_at=started_at, ended_at=ended_at,
            initiating_principal_user_id=initiating_principal_user_id,
            workflow_run_id=workflow_run_id,
            workflow_run_invocation_ids=workflow_run_invocation_ids,
            workflow_definition_link=workflow_definition_link,
            approval_id=approval_id, approval_decision_id=approval_decision_id,
            action_association=action_association,
        )
        if create_only:
            return await self._insert_once(execution_id, record)
        return await self.insert(execution_id, record)

    async def record_if_unchanged(self, existing: Optional[dict], **fields: Any) -> Optional[dict]:
        """Write the execution only if it is still the row ``existing`` was read as.

        ``existing`` is the row the caller read (``None`` when there was none).
        Returns the stored record, or ``None`` when another writer created or
        changed the row since that read; the caller then re-reads and
        recomputes. Each write bumps ``revision``; a row written before
        revisions existed is matched on its ``updated_at``. Lifecycle and
        invocation-link writers use this so a stale snapshot can never
        overwrite a newer status, end time or failure evidence.
        """
        record = self._document(**fields)
        execution_id = fields["execution_id"]
        revision = existing.get("revision") if isinstance(existing, dict) else None
        has_revision = isinstance(revision, int) and not isinstance(revision, bool)
        record["revision"] = (revision if has_revision else 0) + 1
        if not isinstance(existing, dict):
            try:
                return await self._insert_once(execution_id, record)
            except ConflictError:
                return None
        expected = {"revision": revision} if has_revision else {"updated_at": existing.get("updated_at")}
        if None in expected.values():
            return None
        record["created_at"] = existing.get("created_at") or record.get("created_at")
        if not await self.replace_if_matches(execution_id, record, fields["tenant_id"], expected):
            return None
        return record

    async def _insert_once(self, record_id: str, data: dict) -> dict:
        """Atomically claim an approved execution ID without overwriting it."""
        now = utc_now().isoformat()
        data["id"] = record_id
        data["created_at"] = now
        data["updated_at"] = now
        tenant_id = _row_tenant(data)

        pool = await self._ensure_pool()
        if pool is None:
            if record_id in self._store:
                raise ConflictError()
            self._store[record_id] = data
            logger.info(f"INSERT {self.table_name} id={record_id} (in-memory)")
            return data

        await self._ensure_table()
        if not self._jsonb_mode:
            raise RuntimeError("agent_executions must use the JSONB repository schema")
        status = await pool.execute(
            f"""INSERT INTO {self.table_name} (id, data, tenant_id, created_at, updated_at)
                VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                ON CONFLICT (id) DO NOTHING""",
            record_id,
            json.dumps(data, default=str),
            tenant_id,
        )
        if _no_rows(status):
            raise ConflictError()
        logger.info(f"INSERT {self.table_name} id={record_id}")
        return data

    async def list_for_agent(self, agent_id: str, tenant_id: str, limit: int = 50) -> list[dict]:
        return await self.find_many(filters={"agent_id": agent_id, "tenant_id": tenant_id}, limit=limit)

    async def record_task_decomposition(
        self,
        execution_id: str,
        tenant_id: str,
        agent_id: str,
        root_task_id: str,
        subtask_ids: list[str],
        metadata: Optional[dict] = None,
    ) -> dict:
        now = utc_now().isoformat()
        record_id = f"{execution_id}:decomposition"
        return await self.insert(record_id, {
            "record_id": record_id,
            "execution_id": execution_id,
            "agent_id": agent_id,
            "tenant_id": tenant_id,
            "root_task_id": root_task_id,
            "subtask_ids": subtask_ids or [],
            "event_type": "task_decomposed",
            "metadata": metadata or {},
            "occurred_at": now,
        })

    async def list_task_tree(self, root_task_id: str, tenant_id: str) -> list[dict]:
        """Return all execution records for a task tree, scoped to tenant."""
        all_records = await self.find_many(
            filters={"tenant_id": tenant_id}, limit=ALL_ROWS,
        )
        return [
            r for r in all_records
            if r.get("root_task_id") == root_task_id
            or r.get("execution_id") == root_task_id
        ]

    async def list_failed(self, tenant_id: str, limit: int = 50) -> list[dict]:
        results = await self.find_many(
            filters={"tenant_id": tenant_id, "status": "failed"}, limit=limit,
        )
        return results


def delegation_in_force(grant: dict, now: datetime) -> bool:
    """Whether a grant is active at ``now``. Times are compared as moments, and a
    time that cannot be read never makes a grant active."""
    starts, ends = (coerce_utc_lenient(grant.get(k)) for k in ("starts_at", "ends_at"))
    started = not grant.get("starts_at") or (starts is not None and starts <= now)
    open_ended = not grant.get("ends_at") or (ends is not None and ends > now)
    return not grant.get("revoked_at") and started and open_ended


class DelegationRepository(BaseRepository):
    """Scoped, time-bound, revocable entity-to-entity delegations.

    `active_for(grantee_entity_id)` is one indexed read and is not cached: a kept
    list outlives the end of a grant and a revocation made elsewhere. The
    DelegationProjector worker mirrors active rows to the graph as DELEGATES edges.
    """

    def __init__(self) -> None:
        super().__init__("delegations")

    @advances_watermark("agent_access")
    async def grant(
        self,
        delegation_id: str,
        tenant_id: str,
        grantor_entity_id: str,
        grantee_entity_id: str,
        scope: dict,
        starts_at: Optional[str] = None,
        ends_at: Optional[str] = None,
        metadata: Optional[dict] = None,
        asserted_by_entity_id: Optional[str] = None,
        on_behalf_of_entity_id: Optional[str] = None,
        purpose: Optional[str] = None,
    ) -> dict:
        return await self.insert(delegation_id, {
            "on_behalf_of_entity_id": on_behalf_of_entity_id,
            "purpose": purpose,
            "asserted_by_entity_id": asserted_by_entity_id,
            "delegation_id": delegation_id,
            "tenant_id": tenant_id,
            "grantor_entity_id": grantor_entity_id,
            "grantee_entity_id": grantee_entity_id,
            "scope": scope,
            "starts_at": starts_at or utc_now().isoformat(),
            "ends_at": ends_at,
            "revoked_at": None,
            "revoked_by_entity_id": None,
            "metadata": metadata or {},
        })

    @advances_watermark("agent_access")
    async def revoke(
        self, delegation_id: str, revoked_by_entity_id: str,
    ) -> Optional[dict]:
        record = await self.find_by_id(delegation_id)
        if record is None or record.get("revoked_at"):
            return record
        record["revoked_at"] = utc_now().isoformat()
        record["revoked_by_entity_id"] = revoked_by_entity_id
        return await self.update(delegation_id, record)

    async def history_for(self, grantee_entity_id: str, tenant_id: str) -> list[dict]:
        """Every delegation recorded for an entity in a tenant, including expired
        and revoked ones, for judging historical actions against the grant that
        applied at the time. The caller evaluates each grant's window."""
        filters = {"grantee_entity_id": grantee_entity_id, "tenant_id": tenant_id}
        grants: dict[str, dict] = {}
        offset, page = 0, 200
        while True:
            batch = await self.find_many(filters=filters, limit=page, offset=offset)
            # Newest first: a grant recorded meanwhile repeats a row, and never hides one.
            for grant in batch:
                grants.setdefault(grant["delegation_id"], grant)
            if len(batch) < page:
                return list(grants.values())
            offset += page

    async def active_for(self, grantee_entity_id: str, tenant_id: str) -> list[dict]:
        """Return every currently-active delegation for an entity scoped to tenant.

        The caller iterates and applies scope checks; this repo does no policy interpretation.
        """
        now = utc_now()
        return [g for g in await self.history_for(grantee_entity_id, tenant_id) if delegation_in_force(g, now)]


class WalletRepository(BaseRepository):
    """Wallets owned by an entity (an entity may own many)."""

    def __init__(self) -> None:
        super().__init__("entity_wallets")

    async def link_wallet(
        self,
        wallet_id: str,
        owner_entity_id: str,
        tenant_id: str,
        chain: str,
        address: str,
    ) -> dict:
        return await self.insert(wallet_id, {
            "wallet_id": wallet_id,
            "owner_entity_id": owner_entity_id,
            "tenant_id": tenant_id,
            "chain": chain,
            "address": address,
            "linked_at": utc_now().isoformat(),
        })


class AssetRepository(BaseRepository):
    """Asset catalog: tokens, NFTs, fiat units, credits."""

    def __init__(self) -> None:
        super().__init__("assets")


class TransferRepository(BaseRepository):
    """Asset movements between entities, attributed to actor + agent + event."""

    def __init__(self) -> None:
        super().__init__("transfers")

    async def by_ids(self, tenant_id: str, transfer_ids: Iterable[str]) -> list[dict]:
        """The named transfers of one tenant, in one read."""
        wanted = list(dict.fromkeys(transfer_ids))
        if not tenant_id or not wanted:
            return []
        pool = await self._ensure_pool()
        if pool is None:
            return [row for ref in wanted if (row := self._store.get(ref)) and row.get("tenant_id") == tenant_id]
        await self._ensure_table()
        rows = await pool.fetch(f"SELECT data FROM {self.table_name} WHERE id = ANY($1::text[]) AND tenant_id = $2", wanted, tenant_id)
        return [json.loads(row["data"]) for row in rows]

    async def record_transfer(
        self,
        transfer_id: str,
        tenant_id: str,
        from_entity_id: str,
        to_entity_id: str,
        asset_id: str,
        amount: str,
        attributed_agent_id: Optional[str] = None,
        attributed_event_id: Optional[str] = None,
        delegation_id: Optional[str] = None,
        tx_hash: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        return await self.insert(transfer_id, {
            "transfer_id": transfer_id,
            "tenant_id": tenant_id,
            "from_entity_id": from_entity_id,
            "to_entity_id": to_entity_id,
            "asset_id": asset_id,
            "amount": str(amount),
            "occurred_at": utc_now().isoformat(),
            "attributed_agent_id": attributed_agent_id,
            "attributed_event_id": attributed_event_id,
            "delegation_id": delegation_id,
            "tx_hash": tx_hash,
            "metadata": metadata or {},
        })

    @allows_all_rows
    async def list_for_entity(
        self, entity_id: str, limit: int = 100,
    ) -> list[dict]:
        # Two queries because find_many takes equality filters only;
        # union is fine for our scale.
        as_from = await self.find_many(
            filters={"from_entity_id": entity_id}, limit=limit,
        )
        as_to = await self.find_many(
            filters={"to_entity_id": entity_id}, limit=limit,
        )
        seen: set[str] = set()
        merged: list[dict] = []
        for r in (*as_from, *as_to):
            tid = r.get("transfer_id") or r.get("id")
            if tid and tid not in seen:
                seen.add(tid)
                merged.append(r)
        merged.sort(key=lambda r: instant_sort_key(r.get("occurred_at")), reverse=True)
        return merged[:limit]


class BehaviorProfileRepository(BaseRepository):
    """Derived behavior snapshots: automation_ratio, decision_latency, etc.

    Recomputed by the BehaviorScorer / RiskScorer / IntentInferrer workers.
    Profile 360 endpoints read the latest snapshot per entity. One row per
    (tenant, entity), keyed ``{tenant_id}:{entity_id}``.
    """

    def __init__(self) -> None:
        super().__init__("behavior_profiles")

    async def find_for_entity(self, tenant_id: str, entity_id: str) -> Optional[dict]:
        row = await self.find_by_id(tenant_record_id(tenant_id, entity_id))
        return row if row is not None and row.get("tenant_id") == tenant_id else None

    async def upsert_snapshot(
        self,
        entity_id: str,
        tenant_id: str,
        window_start: str,
        window_end: str,
        automation_ratio: float = 0.0,
        decision_latency_ms: int = 0,
        top_patterns: Optional[list] = None,
        anomaly_flags: Optional[list] = None,
        risk_score: float = 0.0,
        predicted_next: Optional[dict] = None,
        fraud_risk_tier: Optional[str] = None,
        fraud_decision_count: int = 0,
        fraud_summary: Optional[dict] = None,
    ) -> dict:
        snapshot = {
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "window_start": window_start,
            "window_end": window_end,
            "automation_ratio": automation_ratio,
            "decision_latency_ms": decision_latency_ms,
            "top_patterns": top_patterns or [],
            "anomaly_flags": anomaly_flags or [],
            "risk_score": risk_score,
            "predicted_next": predicted_next or {},
            "fraud_risk_tier": fraud_risk_tier,
            "fraud_decision_count": fraud_decision_count,
            "fraud_summary": fraud_summary or {},
            "computed_at": utc_now().isoformat(),
        }
        record_id = tenant_record_id(tenant_id, entity_id)
        if await self.find_by_id(record_id):
            return await self.update(record_id, snapshot)
        return await self.insert(record_id, snapshot)


class JourneyChainRepository(BaseRepository):
    """Cross-journey memory: link multiple journeys for one entity over time.

    One chain per (tenant, entity), keyed ``{tenant_id}:{entity_id}``.
    """

    def __init__(self) -> None:
        super().__init__("journey_chains")

    async def find_for_entity(self, tenant_id: str, entity_id: str) -> Optional[dict]:
        row = await self.find_by_id(tenant_record_id(tenant_id, entity_id))
        return row if row is not None and row.get("tenant_id") == tenant_id else None

    async def upsert_chain(
        self,
        chain_id: str,
        entity_id: str,
        tenant_id: str,
        first_journey_id: str,
        last_journey_id: str,
        journey_count: int,
        spans_started_at: str,
        spans_last_seen_at: str,
        historical_context: Optional[dict] = None,
    ) -> dict:
        record = {
            "chain_id": chain_id,
            "entity_id": entity_id,
            "tenant_id": tenant_id,
            "first_journey_id": first_journey_id,
            "last_journey_id": last_journey_id,
            "journey_count": journey_count,
            "spans_started_at": spans_started_at,
            "spans_last_seen_at": spans_last_seen_at,
            "historical_context": historical_context or {},
        }
        record_id = tenant_record_id(tenant_id, entity_id)
        if await self.find_by_id(record_id):
            return await self.update(record_id, record)
        return await self.insert(record_id, record)


# ═══════════════════════════════════════════════════════════════════════════
# ECONOMIC GRAPH LAYER — Agent economies and Profile360 telemetry (additive)
# ═══════════════════════════════════════════════════════════════════════════


class PaymentIntentRepository(BaseRepository):
    """Pre-execution economic decisions made by autonomous agents.

    PaymentIntent rows intentionally model more than successful payments: quote
    requests, retries, budget evaluation, abandonment, and compute/API purchase
    attempts all live here so the graph can trace intent -> quote -> evaluation
    -> authorization -> settlement -> execution -> outcome.
    """

    def __init__(self) -> None:
        super().__init__("payment_intents")

    async def record_intent(
        self,
        intent_id: str,
        tenant_id: str,
        agent_id: str,
        amount: str,
        currency: str,
        provider: str,
        protocol: str = "",
        endpoint: str = "",
        capability_requested: str = "",
        settlement_status: str = "pending",
        retry_count: int = 0,
        resource_id: Optional[str] = None,
        facilitator_id: Optional[str] = None,
        quote_id: Optional[str] = None,
        authorization_id: Optional[str] = None,
        execution_id: Optional[str] = None,
        abandoned_reason: Optional[str] = None,
        metadata: Optional[dict] = None,
        occurred_at: Optional[str] = None,
    ) -> dict:
        return await self.insert_tenant_scoped(intent_id, {
            "intent_id": intent_id,
            "tenant_id": tenant_id,
            "agent_id": agent_id,
            "amount": str(amount),
            "currency": currency,
            "provider": provider,
            "protocol": protocol,
            "endpoint": endpoint,
            "capability_requested": capability_requested,
            "settlement_status": settlement_status,
            "retry_count": retry_count,
            "resource_id": resource_id,
            "facilitator_id": facilitator_id,
            "quote_id": quote_id,
            "authorization_id": authorization_id,
            "execution_id": execution_id,
            "abandoned_reason": abandoned_reason,
            "occurred_at": occurred_at or utc_now().isoformat(),
            "metadata": metadata or {},
        }, tenant_id)

    async def list_for_agent(self, agent_id: str, tenant_id: str, limit: int = 100) -> list[dict]:
        rows = await self.find_many(filters={"agent_id": agent_id, "tenant_id": tenant_id}, limit=limit)
        rows.sort(key=lambda r: instant_sort_key(r.get("occurred_at")), reverse=True)
        return rows[:limit]

    async def find_for_tenant(self, intent_id: str, tenant_id: str) -> Optional[dict]:
        """Find a payment intent by ID scoped to a tenant."""
        record = await self.find_by_id(intent_id)
        if record is None:
            return None
        if record.get("tenant_id") != tenant_id:
            return None
        return record

    async def update_status(
        self,
        intent_id: str,
        tenant_id: str,
        status: str,
        metadata: Optional[dict] = None,
        authorization_id: Optional[str] = None,
        execution_id: Optional[str] = None,
    ) -> dict:
        """Update the settlement_status of a payment intent (tenant-scoped)."""
        record = await self.find_for_tenant(intent_id, tenant_id)
        if record is None:
            raise KeyError(f"PaymentIntent {intent_id!r} not found for tenant {tenant_id!r}")
        record["settlement_status"] = status
        if authorization_id is not None:
            record["authorization_id"] = authorization_id
        if execution_id is not None:
            record["execution_id"] = execution_id
        if metadata:
            record.setdefault("metadata", {}).update(metadata)
        return await self.update(intent_id, record)


class SettlementEventRepository(BaseRepository):
    """Settlement attempts and terminal outcomes for PaymentIntent records."""

    _STATUS_ORDER = {
        "pending": 10,
        "submitted": 20,
        "failed": 30,
        "timeout": 30,
        "settled": 40,
        "reversed": 50,
    }

    def __init__(self) -> None:
        super().__init__("settlement_events")

    async def record_event(
        self,
        settlement_event_id: str,
        tenant_id: str,
        intent_id: str,
        agent_id: str,
        status: str,
        amount: str,
        currency: str,
        provider: str = "",
        protocol: str = "",
        facilitator_id: Optional[str] = None,
        retry_count: int = 0,
        failure_reason: Optional[str] = None,
        tx_hash: Optional[str] = None,
        metadata: Optional[dict] = None,
        occurred_at: Optional[str] = None,
    ) -> dict:
        existing = await self.find_by_id(settlement_event_id)
        if existing is not None and existing.get("tenant_id") == tenant_id:
            existing_order = self._STATUS_ORDER.get(str(existing.get("status") or "").lower(), -1)
            incoming_order = self._STATUS_ORDER.get(str(status or "").lower(), -1)
            if existing_order > incoming_order:
                return existing
        return await self.insert_tenant_scoped(settlement_event_id, {
            "settlement_event_id": settlement_event_id,
            "tenant_id": tenant_id,
            "intent_id": intent_id,
            "agent_id": agent_id,
            "status": status,
            "amount": str(amount),
            "currency": currency,
            "provider": provider,
            "protocol": protocol,
            "facilitator_id": facilitator_id,
            "retry_count": retry_count,
            "failure_reason": failure_reason,
            "tx_hash": tx_hash,
            "occurred_at": occurred_at or utc_now().isoformat(),
            "metadata": metadata or {},
        }, tenant_id)

    async def list_for_intent(self, intent_id: str, tenant_id: str, limit: int = 100) -> list[dict]:
        rows = await self.find_many(filters={"intent_id": intent_id, "tenant_id": tenant_id}, limit=limit)
        rows.sort(key=lambda r: instant_sort_key(r.get("occurred_at")), reverse=True)
        return rows[:limit]

    async def list_for_agent(self, agent_id: str, tenant_id: str, limit: int = 100) -> list[dict]:
        rows = await self.find_many(filters={"agent_id": agent_id, "tenant_id": tenant_id}, limit=limit)
        rows.sort(key=lambda r: instant_sort_key(r.get("occurred_at")), reverse=True)
        return rows[:limit]

    async def mark_receipt_verified(
        self,
        settlement_event_id: str,
        tenant_id: str,
        receipt_id: str,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Mark a settlement event as receipt-verified (tenant-scoped)."""
        record = await self.find_by_id(settlement_event_id)
        if record is None or record.get("tenant_id") != tenant_id:
            raise KeyError(
                f"SettlementEvent {settlement_event_id!r} not found for tenant {tenant_id!r}"
            )
        record["receipt_id"] = receipt_id
        record["receipt_verified_at"] = utc_now().isoformat()
        if metadata:
            record.setdefault("metadata", {}).update(metadata)
        return await self.update(settlement_event_id, record)


class EconomicResourceRepository(BaseRepository):
    """Purchasable capabilities: inference, GPU compute, APIs, data, memory."""

    VALID_RESOURCE_TYPES = (
        "inference", "gpu_compute", "api_access", "dataset", "memory_retrieval",
        "execution_right", "orchestration_service", "agent_service",
    )

    def __init__(self) -> None:
        super().__init__("economic_resources")

    async def upsert_resource(
        self,
        resource_id: str,
        tenant_id: str,
        resource_type: str,
        provider: str,
        capability: str,
        protocol: str = "",
        endpoint: str = "",
        pricing: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        record = {
            "resource_id": resource_id,
            "tenant_id": tenant_id,
            "resource_type": resource_type,
            "provider": provider,
            "capability": capability,
            "protocol": protocol,
            "endpoint": endpoint,
            "pricing": pricing or {},
            "metadata": metadata or {},
            "updated_at": utc_now().isoformat(),
        }
        existing = await self.find_by_id(resource_id)
        if existing:
            return await self.update(resource_id, record)
        return await self.insert(resource_id, record)


class FacilitatorRepository(BaseRepository):
    """Payment facilitators, x402 facilitators, trust brokers, authorization rails."""

    def __init__(self) -> None:
        super().__init__("facilitators")

    async def upsert_facilitator(
        self,
        facilitator_id: str,
        tenant_id: str,
        name: str,
        facilitator_type: str,
        protocols: Optional[list] = None,
        trust_score: float = 0.0,
        metadata: Optional[dict] = None,
    ) -> dict:
        record = {
            "facilitator_id": facilitator_id,
            "tenant_id": tenant_id,
            "name": name,
            "facilitator_type": facilitator_type,
            "protocols": protocols or [],
            "trust_score": trust_score,
            "metadata": metadata or {},
            "updated_at": utc_now().isoformat(),
        }
        existing = await self.find_by_id(facilitator_id)
        if existing:
            return await self.update(facilitator_id, record)
        return await self.insert(facilitator_id, record)


class AgentEconomicIdentityRepository(BaseRepository):
    """Derived long-running economic identity for an autonomous agent."""

    def __init__(self) -> None:
        super().__init__("agent_economic_identities")

    @staticmethod
    def _agent_identity_key(tenant_id: str, agent_id: str) -> str:
        """Return a tenant-scoped record key for an agent economic identity."""
        return f"{tenant_id}:{agent_id}:economic_identity"

    async def upsert_identity(
        self,
        agent_id: str,
        tenant_id: str,
        recurring_spend: Optional[dict] = None,
        provider_preferences: Optional[list] = None,
        capability_preferences: Optional[list] = None,
        execution_dependencies: Optional[list] = None,
        trust_relationships: Optional[list] = None,
        protocol_affinity: Optional[list] = None,
        pricing_tolerance: Optional[dict] = None,
        specialization_patterns: Optional[list] = None,
        failure_rates: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        record_id = self._agent_identity_key(tenant_id, agent_id)
        record = {
            "record_id": record_id,
            "agent_id": agent_id,
            "tenant_id": tenant_id,
            "recurring_spend": recurring_spend or {},
            "provider_preferences": provider_preferences or [],
            "capability_preferences": capability_preferences or [],
            "execution_dependencies": execution_dependencies or [],
            "trust_relationships": trust_relationships or [],
            "protocol_affinity": protocol_affinity or [],
            "pricing_tolerance": pricing_tolerance or {},
            "specialization_patterns": specialization_patterns or [],
            "failure_rates": failure_rates or {},
            "metadata": metadata or {},
            "computed_at": utc_now().isoformat(),
        }
        existing = await self.find_by_id(record_id)
        if existing:
            return await self.update(record_id, record)
        return await self.insert(record_id, record)

    async def find_for_agent(self, agent_id: str, tenant_id: str) -> Optional[dict]:
        """Look up economic identity by tenant-scoped key; falls back to legacy agent_id key."""
        scoped_key = self._agent_identity_key(tenant_id, agent_id)
        record = await self.find_by_id(scoped_key)
        if record is not None:
            return record
        # Migration safety: fall back to legacy key (agent_id only)
        legacy = await self.find_by_id(agent_id)
        if legacy is not None and legacy.get("tenant_id") == tenant_id:
            return legacy
        return None


# ═══════════════════════════════════════════════════════════════════════════
# OPERATIONAL INTELLIGENCE REPOSITORIES
# ═══════════════════════════════════════════════════════════════════════════


class InvestigationRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("investigations")

    async def create(self, case: dict) -> dict:
        return await self.insert(case["id"], case)

    async def list_by_tenant(
        self,
        tenant_id: str,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if status:
            filters["status"] = status
        return await self.find_many(filters=filters, limit=limit)


class GovernanceRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("governance_decisions")

    async def create(self, decision: dict) -> dict:
        return await self.insert(decision["id"], decision)

    @allows_all_rows
    async def list_by_tenant(
        self,
        tenant_id: str,
        principal_id: Optional[str] = None,
        allowed: Optional[bool] = None,
        limit: int = 50,
    ) -> list[dict]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if principal_id:
            filters["principal_id"] = principal_id
        results = await self.find_many(filters=filters, limit=limit * 2)
        if allowed is not None:
            results = [r for r in results if r.get("allowed") == allowed]
        return results[:limit]


class EventReplayRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("event_replay_jobs")

    async def create(self, job: dict) -> dict:
        return await self.insert(job["id"], job)

    async def list_by_tenant(self, tenant_id: str, limit: int = 50) -> list[dict]:
        return await self.find_many(filters={"tenant_id": tenant_id}, limit=limit)

    async def list_queued(self, limit: int = 50) -> list[dict]:
        return await self.find_many(filters={"status": "queued"}, limit=limit)


class EventEnvelopeRepository(BaseRepository):
    """Durable store for ingested EventPipelineEnvelopes available for replay.

    Envelope ids are client-chosen, so a row is keyed ``{tenantId}:{id}`` and
    keeps the envelope's own id in ``envelope_id``.
    """

    def __init__(self) -> None:
        super().__init__("event_envelopes")

    async def create(self, envelope: dict) -> dict:
        tenant_id = envelope.get("tenantId") or envelope.get("tenant_id") or ""
        return await self.insert(
            tenant_record_id(tenant_id, envelope["id"]),
            {**envelope, "tenant_id": tenant_id, "envelope_id": envelope["id"]},
        )

    async def list_replayable(
        self,
        tenant_id: str,
        source_tag: str = "",
        event_types: Optional[list[str]] = None,
        from_time: str = "",
        to_time: Optional[str] = None,
        limit: int = 1000,
    ) -> list[dict]:
        results = await self.find_many(
            filters={"tenantId": tenant_id, "replayable": True}, limit=limit
        )
        if source_tag:
            results = [r for r in results if source_tag in (r.get("tags") or [])]
        if event_types:
            results = [r for r in results if r.get("type") in event_types]
        if from_time:
            results = [r for r in results if r.get("occurredAt", "") >= from_time]
        if to_time:
            results = [r for r in results if r.get("occurredAt", "") <= to_time]
        return results


# ═══════════════════════════════════════════════════════════════════════════
# PROVIDERS REPOSITORY (BYOK vault — encrypted credentials)
# ═══════════════════════════════════════════════════════════════════════════

class ProvidersRepository(BaseRepository):
    """Encrypted provider credentials (BYOK vault).

    Stores references to external service credentials (Slack tokens, Discord
    webhook URLs, Telegram bot tokens, etc.). Raw credential values are never
    returned directly; callers retrieve by `credentials_ref` key.
    """

    def __init__(self) -> None:
        super().__init__("providers")

    async def upsert(self, provider_id: str, data: dict) -> dict:
        existing = await self.find_by_id(provider_id)
        if existing:
            return await self.update(provider_id, data)
        return await self.insert(provider_id, data)

    async def list_for_tenant(self, tenant_id: str, limit: int = 100) -> list[dict]:
        return await self.find_many(filters={"tenant_id": tenant_id}, limit=limit)

    async def find_for_tenant(self, tenant_id: str, provider_id: str) -> Optional[dict]:
        """Return the credential record only when it belongs to ``tenant_id``.

        Records without a tenant_id are never returned.
        """
        if not tenant_id or not provider_id:
            return None
        record = await self.find_by_id(provider_id)
        if not record or record.get("tenant_id") != tenant_id:
            return None
        return record


# ═══════════════════════════════════════════════════════════════════════════
# NOTIFICATION INTELLIGENCE REPOSITORIES
# ═══════════════════════════════════════════════════════════════════════════


class NotificationIntelligenceRepository(BaseRepository):
    """Persists IntelligenceNotificationEvent records.

    Table: notification_intelligence_events
    Indexed by tenant_id + lifecycle_state for operator panel queries,
    and by deduplication_key for dedupe checks.
    """

    _jsonb_mode = False
    _default_sort = "detected_at"

    def __init__(self) -> None:
        super().__init__("notification_intelligence_events")

    async def create(self, record: dict) -> dict:
        return await self.insert(record["id"], record)

    async def list_for_tenant(
        self,
        tenant_id: str,
        lifecycle_state: Optional[str] = None,
        severity: Optional[str] = None,
        source_topic: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if lifecycle_state:
            filters["lifecycle_state"] = lifecycle_state
        if severity:
            filters["severity"] = severity
        if source_topic:
            filters["source_topic"] = source_topic
        return await self.find_many(filters=filters, limit=limit, offset=offset)

    async def find_by_dedup_key(self, dedup_key: str) -> Optional[dict]:
        results = await self.find_many(
            filters={"deduplication_key": dedup_key}, limit=1
        )
        return results[0] if results else None


class OperatorActionRepository(BaseRepository):
    """Persists operator actions (approve/suppress/escalate/annotate).

    Table: operator_actions
    """

    _jsonb_mode = False

    def __init__(self) -> None:
        super().__init__("operator_actions")

    async def create(self, record: dict) -> dict:
        return await self.insert(record["id"], record)

    async def list_for_notification(
        self, notification_id: str, limit: int = 100
    ) -> list[dict]:
        return await self.find_many(
            filters={"notification_id": notification_id}, limit=limit
        )

    async def list_for_tenant(
        self, tenant_id: str, limit: int = 50
    ) -> list[dict]:
        return await self.find_many(filters={"tenant_id": tenant_id}, limit=limit)


class TenantNotificationConfigRepository(BaseRepository):
    """Tenant-level notification configuration.

    Table: tenant_notification_configs
    Keyed by tenant_id (one config per tenant).
    """

    _jsonb_mode = False

    def __init__(self) -> None:
        super().__init__("tenant_notification_configs")

    async def upsert(self, tenant_id: str, data: dict) -> dict:
        existing = await self.find_by_id(tenant_id)
        data["tenant_id"] = tenant_id
        if existing:
            return await self.update(tenant_id, data)
        return await self.insert(tenant_id, data)


class UserNotificationChannelRepository(BaseRepository):
    """End-user notification channel registrations.

    Table: user_notification_channels
    Stores channel configs for Slack, Discord, Telegram, and generic webhooks.
    `credentials_ref` holds only the vault key ID — never the raw credential.
    """

    _jsonb_mode = False

    def __init__(self) -> None:
        super().__init__("user_notification_channels")

    async def create(self, record: dict) -> dict:
        return await self.insert(record["id"], record)

    async def list_for_tenant(
        self,
        tenant_id: str,
        user_id: Optional[str] = None,
        active_only: bool = True,
        limit: int = 100,
    ) -> list[dict]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if user_id:
            filters["user_id"] = user_id
        if active_only:
            filters["active"] = True
        return await self.find_many(filters=filters, limit=limit)


class SlackOAuthStateRepository(BaseRepository):
    """Short-lived Slack OAuth state nonces for CSRF prevention.

    Table: slack_oauth_states
    Each state nonce has a 10-minute TTL. Rows are written on OAuth initiation
    and deleted (or expired) after the callback completes.
    """

    _jsonb_mode = False

    def __init__(self) -> None:
        super().__init__("slack_oauth_states")

    async def create(self, record: dict) -> dict:
        return await self.insert(record["state"], record)

    async def consume(self, state: str) -> Optional[dict]:
        """Retrieve and delete a state nonce (single-use)."""
        record = await self.find_by_id(state)
        if record is None:
            return None
        await self.delete(state)
        return record

    async def purge_expired(self) -> int:
        """Remove expired state records. Returns count deleted."""
        now_iso = utc_now().isoformat()
        all_states = await self.find_many(limit=ALL_ROWS)
        expired_ids = [
            r["state"] for r in all_states
            if r.get("expires_at", "") < now_iso
        ]
        for state_id in expired_ids:
            await self.delete(state_id)
        return len(expired_ids)


# ═══════════════════════════════════════════════════════════════════════════
# RECOMMENDATIONS + SIGNALS REPOSITORIES
# ═══════════════════════════════════════════════════════════════════════════


class RecommendationRepository(BaseRepository):
    """Retarget recommendation records with status lifecycle tracking.

    Table: retarget_recommendations
    Keyed by recommendation_id (UUID). Tenant-scoped.
    """

    def __init__(self) -> None:
        super().__init__("retarget_recommendations")

    async def get(self, recommendation_id: str, tenant_id: str) -> Optional[dict]:
        rec = await self.find_by_id(recommendation_id)
        if rec and rec.get("tenant_id") == tenant_id:
            return rec
        return None

    async def create(self, recommendation: dict) -> dict:
        return await self.insert(recommendation["recommendation_id"], recommendation)

    async def update_status(
        self,
        recommendation_id: str,
        tenant_id: str,
        status: str,
        **fields: Any,
    ) -> Optional[dict]:
        rec = await self.get(recommendation_id, tenant_id)
        if rec is None:
            return None
        updated = {**rec, "status": status, **fields}
        return await self.update(recommendation_id, updated)

    async def list_for_entity(
        self,
        entity_id: str,
        tenant_id: str,
        status: Optional[str] = None,
        limit: int = 20,
    ) -> list[dict]:
        filters: dict[str, Any] = {"entity_id": entity_id, "tenant_id": tenant_id}
        if status:
            filters["status"] = status
        return await self.find_many(filters=filters, limit=limit, sort_by="created_at", sort_order="desc")


class SignalRepository(BaseRepository):
    """Behavioral signal instances per entity.

    Table: behavioral_signals
    Keyed by signal_id (composite: TEMPLATE_ID:entity_id:hex). Tenant-scoped.
    """

    def __init__(self) -> None:
        super().__init__("behavioral_signals")

    async def upsert_signal(self, signal: dict) -> dict:
        # Restated signal ids are deterministic per entity, so the row id carries
        # the tenant; ``signal_id`` keeps the id callers see.
        return await self.insert(tenant_record_id(signal["tenant_id"], signal["signal_id"]), signal)

    async def get_signal(self, tenant_id: str, signal_id: str) -> Optional[dict]:
        row = await self.find_by_id(tenant_record_id(tenant_id, signal_id))
        return row if row is not None and row.get("tenant_id") == tenant_id else None

    async def list_for_entity(
        self,
        entity_id: str,
        tenant_id: str,
        sentiment: Optional[str] = None,
        severity: Optional[str] = None,
        include_stale: bool = False,
        limit: int = 50,
    ) -> list[dict]:
        filters: dict[str, Any] = {"entity_id": entity_id, "tenant_id": tenant_id}
        if sentiment:
            filters["sentiment"] = sentiment
        if severity:
            filters["severity"] = severity
        rows = await self.find_many(filters=filters, limit=limit, sort_by="created_at", sort_order="desc")
        if not include_stale:
            rows = [r for r in rows if not r.get("is_stale", False)]
        return rows

    async def delete_for_entity(self, entity_id: str, tenant_id: str) -> int:
        rows = await self.list_for_entity(entity_id, tenant_id, include_stale=True, limit=ALL_ROWS)
        for r in rows:
            await self.delete(r["id"])
        return len(rows)


# ═══════════════════════════════════════════════════════════════════════════
# DUNE FEEDER REPOSITORIES
# ═══════════════════════════════════════════════════════════════════════════


class DuneBronzeRepository(BaseRepository):
    """Bronze-tier Dune Analytics rows with per-row provenance.

    Table: dune_bronze_records
    Records land here after passing freshness + quality gates.
    Rows are never directly mutated by operator actions — Silver promotion
    creates a copy; rollback deletes by source_tag + tenant_scope.
    """

    # Platform-wide Dune feed state, not tenant-owned rows.
    _tenant_guard = False

    def __init__(self) -> None:
        super().__init__("dune_bronze_records")

    @allows_all_rows
    async def find_by_source_tag(
        self, source_tag: str, tenant_scope: Optional[str] = None, limit: int = ALL_ROWS
    ) -> list[dict]:
        filters: dict[str, Any] = {"source_tag": source_tag}
        if tenant_scope is not None:
            filters["tenant_scope"] = tenant_scope
        return await self.find_many(filters=filters, limit=limit, sort_by="row_index", sort_order="asc")

    async def delete_by_source_tag(self, source_tag: str, tenant_scope: Optional[str] = None) -> int:
        # Page through in batches so we never miss rows beyond the 10,000-row cap.
        deleted = 0
        while True:
            rows = await self.find_by_source_tag(source_tag, tenant_scope=tenant_scope, limit=ALL_ROWS)
            if not rows:
                break
            for r in rows:
                await self.delete(r["record_id"])
            deleted += len(rows)
            if len(rows) < 500:
                break
        return deleted


class DuneSilverRepository(BaseRepository):
    """Silver-tier Dune Analytics rows (operator-promoted from Bronze).

    Table: dune_silver_records
    Only rows with quality_score >= 0.8 and promotion_status='bronze'
    are eligible. Silver rows are still isolated from the canonical graph.
    """

    # Platform-wide Dune feed state, not tenant-owned rows.
    _tenant_guard = False

    def __init__(self) -> None:
        super().__init__("dune_silver_records")

    @allows_all_rows
    async def find_by_source_tag(
        self, source_tag: str, tenant_scope: Optional[str] = None, limit: int = ALL_ROWS
    ) -> list[dict]:
        filters: dict[str, Any] = {"source_tag": source_tag}
        if tenant_scope is not None:
            filters["tenant_scope"] = tenant_scope
        return await self.find_many(filters=filters, limit=limit)

    async def delete_by_source_tag(self, source_tag: str, tenant_scope: Optional[str] = None) -> int:
        deleted = 0
        while True:
            rows = await self.find_by_source_tag(source_tag, tenant_scope=tenant_scope, limit=ALL_ROWS)
            if not rows:
                break
            for r in rows:
                await self.delete(r["record_id"])
            deleted += len(rows)
            if len(rows) < 500:
                break
        return deleted


class DuneGoldRepository(BaseRepository):
    """Gold-tier Dune Analytics aggregates (materialized from Silver).

    Table: dune_gold_records
    Gold records are domain-level aggregates keyed by
    (source_tag, domain, query_id, tenant_scope). Still isolated from graph.
    """

    # Platform-wide Dune feed state, not tenant-owned rows.
    _tenant_guard = False

    def __init__(self) -> None:
        super().__init__("dune_gold_records")

    @allows_all_rows
    async def find_filtered(
        self,
        source_tag: Optional[str] = None,
        tenant_scope: Optional[str] = None,
        limit: int = ALL_ROWS,
    ) -> list[dict]:
        filters: dict[str, Any] = {}
        if source_tag is not None:
            filters["source_tag"] = source_tag
        if tenant_scope is not None:
            filters["tenant_scope"] = tenant_scope
        return await self.find_many(filters=filters, limit=limit, sort_by="materialized_at", sort_order="desc")

    async def delete_by_source_tag(self, source_tag: str, tenant_scope: Optional[str] = None) -> int:
        deleted = 0
        while True:
            rows = await self.find_filtered(source_tag=source_tag, tenant_scope=tenant_scope, limit=ALL_ROWS)
            if not rows:
                break
            for r in rows:
                await self.delete(r["gold_id"])
            deleted += len(rows)
            if len(rows) < 500:
                break
        return deleted


class DuneFeederStatsRepository(BaseRepository):
    """Per-tenant stats records for the Dune feeder service.

    Persists cumulative submitted/rejected counts and last-ingest metadata so
    that health metrics survive service restarts.  Each tenant_scope gets its
    own row (key = "feeder_stats_{scope}") so tenant admins only see their own
    rejection rate and last-ingest metadata, not another tenant's activity.
    """

    # Platform-wide Dune feed state, not tenant-owned rows.
    _tenant_guard = False

    def __init__(self) -> None:
        super().__init__("dune_feeder_stats")

    @staticmethod
    def _key(tenant_scope: Optional[str]) -> str:
        return f"feeder_stats_{tenant_scope or 'global'}"

    async def load(self, tenant_scope: Optional[str] = None) -> dict:
        record = await self.find_by_id(self._key(tenant_scope))
        return record or {}

    async def increment(
        self,
        submitted: int,
        rejected: int,
        last_ingest_at: str,
        last_ingest_source_tag: str,
        tenant_scope: Optional[str] = None,
    ) -> None:
        key = self._key(tenant_scope)
        pool = await self._ensure_pool()
        if pool is None:
            # In-memory store: Python's async is cooperative, no true concurrency.
            existing = await self.load(tenant_scope)
            await self.insert(key, {
                "total_submitted": existing.get("total_submitted", 0) + submitted,
                "total_rejected": existing.get("total_rejected", 0) + rejected,
                "last_ingest_at": last_ingest_at,
                "last_ingest_source_tag": last_ingest_source_tag,
            })
            return

        # Atomic PostgreSQL increment: a single statement avoids the
        # read-modify-write race under concurrent ingest requests.
        await self._ensure_table()
        await pool.execute(
            f"""
            INSERT INTO {self.table_name} (id, data, tenant_id, created_at, updated_at)
            VALUES ($1, jsonb_build_object(
                'total_submitted', $2::bigint,
                'total_rejected',  $3::bigint,
                'last_ingest_at', $4::text,
                'last_ingest_source_tag', $5::text
            ), $6, NOW(), NOW())
            ON CONFLICT (id) DO UPDATE SET
                data = jsonb_set(jsonb_set(jsonb_set(jsonb_set(
                    {self.table_name}.data,
                    '{{total_submitted}}',
                    to_jsonb(COALESCE(({self.table_name}.data->>'total_submitted')::bigint, 0) + $2)
                ), '{{total_rejected}}',
                    to_jsonb(COALESCE(({self.table_name}.data->>'total_rejected')::bigint, 0) + $3)
                ), '{{last_ingest_at}}', to_jsonb($4::text)
                ), '{{last_ingest_source_tag}}', to_jsonb($5::text)),
                updated_at = NOW()
            """,
            key,
            submitted,
            rejected,
            last_ingest_at,
            last_ingest_source_tag,
            tenant_scope or "",
        )

    async def load_aggregate(self) -> dict:
        """Aggregate stats across all tenant scopes (for platform-level health).

        When the platform caller supplies no tenant_scope we must sum across every
        per-tenant stats row — feeder_stats_global is empty after tenant-scoped
        ingests, so reading only that row would always yield zeroes.
        """
        all_rows = await self.find_many(limit=ALL_ROWS)
        stat_rows = [r for r in all_rows if str(r.get("id", "")).startswith("feeder_stats_")]
        total_submitted = sum(r.get("total_submitted", 0) for r in stat_rows)
        total_rejected = sum(r.get("total_rejected", 0) for r in stat_rows)
        dated = sorted(
            [r for r in stat_rows if r.get("last_ingest_at")],
            key=lambda r: r.get("last_ingest_at", ""),
            reverse=True,
        )
        return {
            "total_submitted": total_submitted,
            "total_rejected": total_rejected,
            "last_ingest_at": dated[0].get("last_ingest_at") if dated else None,
            "last_ingest_source_tag": dated[0].get("last_ingest_source_tag") if dated else None,
        }


# ═══════════════════════════════════════════════════════════════════════════
# FRAUD NETWORK INTELLIGENCE REPOSITORIES
# ═══════════════════════════════════════════════════════════════════════════

class FraudNetworkRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("fraud_networks")

    async def create(self, network: dict) -> dict:
        return await self.insert(network["id"], network)

    async def get(self, network_id: str) -> dict | None:
        return await self.find_by_id(network_id)

    async def list_by_tenant(self, tenant_id: str, status: str | None = None, limit: int = 50) -> list[dict]:
        filters: dict = {"tenant_id": tenant_id}
        if status:
            filters["status"] = status
        return await self.find_many(filters=filters, limit=limit)

    async def update_status(self, network_id: str, status: str, **extra: Any) -> dict:
        fields = {"status": status, **extra}
        return await self.update(network_id, fields)


class FraudNetworkMemberRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("fraud_network_members")

    async def create(self, member: dict) -> dict:
        return await self.insert(member["id"], member)

    async def list_by_network(self, network_id: str) -> list[dict]:
        return await self.find_many(filters={"network_id": network_id}, limit=ALL_ROWS)

    async def list_by_entity(self, entity_id: str, tenant_id: str) -> list[dict]:
        return await self.find_many(filters={"entity_id": entity_id, "tenant_id": tenant_id}, limit=ALL_ROWS)


class FraudNetworkEdgeRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("fraud_network_edges")

    async def create(self, edge: dict) -> dict:
        return await self.insert(edge["id"], edge)

    async def list_by_network(self, network_id: str) -> list[dict]:
        return await self.find_many(filters={"network_id": network_id}, limit=ALL_ROWS)


class FlowTraceRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("flow_traces")

    async def create(self, trace: dict) -> dict:
        return await self.insert(trace["id"], trace)

    async def get(self, trace_id: str) -> dict | None:
        return await self.find_by_id(trace_id)

    async def list_by_tenant(self, tenant_id: str, limit: int = 50) -> list[dict]:
        return await self.find_many(filters={"tenant_id": tenant_id}, limit=limit)


class FlowTracePathRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("flow_trace_paths")

    async def create(self, path: dict) -> dict:
        return await self.insert(path["id"], path)

    async def list_by_trace(self, trace_id: str) -> list[dict]:
        return await self.find_many(filters={"trace_id": trace_id}, limit=ALL_ROWS)

    async def list_by_transfers(self, tenant_id: str, transfer_ids: Iterable[str], limit: int = 200) -> list[dict]:
        """Paths of one tenant, newest first, that hold any of these transfers."""
        wanted = list(dict.fromkeys(transfer_ids))
        if not tenant_id or not wanted:
            return []
        pool = await self._ensure_pool()
        if pool is None:
            rows = [row for row in self._store.values() if row.get("tenant_id") == tenant_id and set(row.get("path_edges") or ()) & set(wanted)]
            return sorted(rows, key=lambda row: (str(row.get("created_at") or ""), str(row.get("id"))), reverse=True)[:limit]
        await self._ensure_table()
        rows = await pool.fetch(
            f"SELECT data FROM {self.table_name} WHERE tenant_id = $1 AND data->'path_edges' ?| $2::text[] "
            "ORDER BY created_at DESC, id DESC LIMIT $3", tenant_id, wanted, limit)
        return [json.loads(row["data"]) for row in rows]


class RiskOverlaySnapshotRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("risk_overlay_snapshots")

    async def create(self, snapshot: dict) -> dict:
        return await self.insert(snapshot["id"], snapshot)

    async def get(self, overlay_id: str) -> dict | None:
        return await self.find_by_id(overlay_id)

    async def list_by_tenant(self, tenant_id: str, limit: int = 20) -> list[dict]:
        return await self.find_many(filters={"tenant_id": tenant_id}, limit=limit)


# ═══════════════════════════════════════════════════════════════════════════
# PATH INTELLIGENCE REPOSITORIES (Phase 20)
# ═══════════════════════════════════════════════════════════════════════════

class TraversalSnapshotRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("traversal_snapshots")

    async def create(self, snapshot: dict) -> dict:
        return await self.insert(snapshot["snapshot_id"], snapshot)

    async def get(self, snapshot_id: str, tenant_id: str) -> Optional[dict]:
        row = await self.find_by_id(snapshot_id)
        if row and row.get("tenant_id") == tenant_id:
            return row
        return None  # fail-closed: tenant mismatch returns None

    async def find_by_path_id(self, path_id: str, tenant_id: str) -> Optional[dict]:
        rows = await self.find_many(filters={"tenant_id": tenant_id}, limit=ALL_ROWS)
        for row in rows:
            if path_id in (row.get("path_ids") or []):
                return row
        return None


class DeepTraversalJobRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("deep_traversal_jobs")

    async def create(self, job: dict) -> dict:
        return await self.insert(job["job_id"], job)

    async def get(self, job_id: str, tenant_id: str) -> Optional[dict]:
        row = await self.find_by_id(job_id)
        if row and row.get("tenant_id") == tenant_id:
            return row
        return None  # fail-closed: tenant mismatch

    async def update_status(self, job_id: str, status: str, **kwargs: Any) -> dict:
        fields: dict[str, Any] = {"status": status, **kwargs}
        return await self.update(job_id, fields)


# ═══════════════════════════════════════════════════════════════════════════
# FRAUD DECISION REPOSITORY
# ═══════════════════════════════════════════════════════════════════════════

class FraudDecisionRepository(BaseRepository):
    """Durable, versioned, tenant-isolated fraud decision store.

    Decisions are immutable once created; supersession creates a new row and
    links the old row via superseded_by_decision_id.
    """

    def __init__(self) -> None:
        super().__init__("fraud_decisions")

    async def create(self, decision: dict) -> dict:
        return await self.insert(decision["decision_id"], decision)

    async def get(self, decision_id: str, tenant_id: str) -> Optional[dict]:
        row = await self.find_by_id(decision_id)
        if row and row.get("tenant_id") == tenant_id:
            return row
        return None

    async def get_current_for_subject(
        self,
        tenant_id: str,
        subject_type: str,
        subject_id: str,
    ) -> Optional[dict]:
        """Return the most recent active decision for a subject."""
        rows = await self.find_many(
            filters={"tenant_id": tenant_id, "subject_type": subject_type, "subject_id": subject_id, "status": "active"},
            limit=ALL_ROWS,
        )
        if not rows:
            return None
        rows.sort(key=lambda r: r.get("evaluated_at", ""), reverse=True)
        return rows[0]

    async def get_current_for_entity(self, tenant_id: str, entity_id: str) -> Optional[dict]:
        rows = await self.find_many(
            filters={"tenant_id": tenant_id, "entity_id": entity_id, "status": "active"},
            limit=ALL_ROWS,
        )
        if not rows:
            return None
        rows.sort(key=lambda r: r.get("evaluated_at", ""), reverse=True)
        return rows[0]

    async def get_current_for_activity(self, tenant_id: str, activity_id: str) -> Optional[dict]:
        rows = await self.find_many(
            filters={"tenant_id": tenant_id, "activity_id": activity_id, "status": "active"},
            limit=10,
        )
        if not rows:
            return None
        rows.sort(key=lambda r: r.get("evaluated_at", ""), reverse=True)
        return rows[0]

    async def list_for_journey(
        self,
        tenant_id: str,
        journey_id: str,
        limit: int = 50,
    ) -> list[dict]:
        rows = await self.find_many(
            filters={"tenant_id": tenant_id, "journey_id": journey_id},
            limit=limit,
        )
        rows.sort(key=lambda r: r.get("evaluated_at", ""), reverse=True)
        return rows

    async def list_for_entity(self, tenant_id: str, entity_id: str, limit: int = 50) -> list[dict]:
        rows = await self.find_many(
            filters={"tenant_id": tenant_id, "entity_id": entity_id},
            limit=limit,
        )
        rows.sort(key=lambda r: r.get("evaluated_at", ""), reverse=True)
        return rows

    async def list_for_tenant(
        self,
        tenant_id: str,
        risk_tier: Optional[str] = None,
        decision: Optional[str] = None,
        review_state: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict]:
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if risk_tier:
            filters["risk_tier"] = risk_tier
        if decision:
            filters["decision"] = decision
        if review_state:
            filters["review_state"] = review_state
        rows = await self.find_many(filters=filters, limit=limit)
        rows.sort(key=lambda r: r.get("evaluated_at", ""), reverse=True)
        return rows

    async def supersede(
        self,
        old_decision_id: str,
        new_decision_id: str,
        tenant_id: str,
    ) -> None:
        """Mark old decision as superseded and link to new decision."""
        old = await self.get(old_decision_id, tenant_id)
        if old:
            await self.update(old_decision_id, {
                "status": "superseded",
                "superseded_by_decision_id": new_decision_id,
                "updated_at": utc_now().isoformat(),
            })

    async def update_review(
        self,
        decision_id: str,
        tenant_id: str,
        review_state: str,
        reviewed_by: str,
        suppression_reason: Optional[str] = None,
    ) -> Optional[dict]:
        row = await self.get(decision_id, tenant_id)
        if not row:
            return None
        updates: dict[str, Any] = {
            "review_state": review_state,
            "reviewed_by": reviewed_by,
            "reviewed_at": utc_now().isoformat(),
            "updated_at": utc_now().isoformat(),
        }
        if suppression_reason:
            updates["suppression_reason"] = suppression_reason
        if review_state == "suppressed":
            updates["status"] = "voided"
            updates["decision"] = "suppress"
        return await self.update(decision_id, updates)


class SessionRepository(BaseRepository):
    """Sessions with device fingerprints and IP addresses for fraud detection."""

    def __init__(self) -> None:
        super().__init__("sessions")

    @allows_all_rows
    async def list_for_entities(
        self,
        entity_ids: list[str],
        tenant_id: str,
        limit: int = ALL_ROWS,
    ) -> list[dict]:
        """Fetch sessions for a set of entities (for shared-device/IP detection)."""
        results: list[dict] = []
        seen: set[str] = set()
        for eid in entity_ids:
            rows = await self.find_many(
                filters={"entity_id": eid, "tenant_id": tenant_id},
                limit=limit,
            )
            for r in rows:
                sid = r.get("session_id") or r.get("id")
                if sid and sid not in seen:
                    seen.add(sid)
                    results.append(r)
        return results

    async def list_by_tenant(self, tenant_id: str, limit: int = 200) -> list[dict]:
        return await self.find_many(filters={"tenant_id": tenant_id}, limit=limit)


class OrderRepository(BaseRepository):
    """Commerce orders for commerce-abuse detection."""

    def __init__(self) -> None:
        super().__init__("commerce_orders")

    @allows_all_rows
    async def list_for_entities(
        self,
        entity_ids: list[str],
        tenant_id: str,
        limit: int = ALL_ROWS,
    ) -> list[dict]:
        results: list[dict] = []
        seen: set[str] = set()
        for eid in entity_ids:
            rows = await self.find_many(
                filters={"entity_id": eid, "tenant_id": tenant_id},
                limit=limit,
            )
            for r in rows:
                oid = r.get("order_id") or r.get("id")
                if oid and oid not in seen:
                    seen.add(oid)
                    results.append(r)
        return results


class RefundRepository(BaseRepository):
    """Commerce refunds for commerce-abuse detection."""

    def __init__(self) -> None:
        super().__init__("commerce_refunds")

    @allows_all_rows
    async def list_for_entities(
        self,
        entity_ids: list[str],
        tenant_id: str,
        limit: int = ALL_ROWS,
    ) -> list[dict]:
        results: list[dict] = []
        seen: set[str] = set()
        for eid in entity_ids:
            rows = await self.find_many(
                filters={"entity_id": eid, "tenant_id": tenant_id},
                limit=limit,
            )
            for r in rows:
                rid = r.get("refund_id") or r.get("id")
                if rid and rid not in seen:
                    seen.add(rid)
                    results.append(r)
        return results


class RewardEventRepository(BaseRepository):
    """Reward and referral events for reward-farming detection."""

    def __init__(self) -> None:
        super().__init__("reward_events")

    @allows_all_rows
    async def list_for_entities(
        self,
        entity_ids: list[str],
        tenant_id: str,
        limit: int = ALL_ROWS,
    ) -> list[dict]:
        results: list[dict] = []
        seen: set[str] = set()
        for eid in entity_ids:
            rows = await self.find_many(
                filters={"entity_id": eid, "tenant_id": tenant_id},
                limit=limit,
            )
            for r in rows:
                reid = r.get("reward_event_id") or r.get("id")
                if reid and reid not in seen:
                    seen.add(reid)
                    results.append(r)
        return results


# ═══════════════════════════════════════════════════════════════════════════
# ELASTIC DATA PLANE — STORAGE DESCRIPTOR INDEX (FT-7-STORAGE-DESCRIPTORS)
# ═══════════════════════════════════════════════════════════════════════════

class StorageDescriptorRepository(BaseRepository):
    """Descriptor index for objects externalized to the object store.

    Each row is one shared.storage.descriptor.StorageDescriptor persisted as
    JSONB: the queryable metadata (resource_type, locator, checksum, size,
    lineage, ...) for a payload whose bytes live in S3 (or the in-memory
    object store locally). The storage reconciler diffs this table against
    the object store to detect missing/orphan/drifted objects.
    """

    def __init__(self) -> None:
        super().__init__("storage_descriptors")

    async def record(self, descriptor: Any) -> dict:
        """Persist a StorageDescriptor (or its dict form) keyed by descriptor_id."""
        data = descriptor.to_dict() if hasattr(descriptor, "to_dict") else dict(descriptor)
        descriptor_id = data.get("descriptor_id") or data.get("id")
        if not descriptor_id:
            raise ValueError("storage descriptor requires a descriptor_id")
        return await self.insert(descriptor_id, data)

    @allows_all_rows
    async def list_for_type(
        self, resource_type: str, tenant_id: Optional[str] = None, limit: int = ALL_ROWS,
    ) -> list[dict]:
        filters: dict[str, Any] = {"resource_type": resource_type}
        if tenant_id is not None:
            filters["tenant_id"] = tenant_id
        return await self.find_many(filters=filters, limit=limit)

    async def find_by_locator(self, locator: str) -> Optional[dict]:
        rows = await self.find_many(filters={"locator": locator}, limit=1)
        return rows[0] if rows else None


class StorageLegalHoldRepository(BaseRepository):
    """Legal holds over storage-plane data (FT-8 object-backed Bronze).

    Each row is one hold: tenant_id (required), resource_type ("" = every
    type), subject_ref ("" = every subject), reason, placed_by, and a
    status of "active" | "released". Active holds BLOCK the storage
    lifecycle's deletion paths (retention sweeps and DSR erasure — see
    shared/storage/lifecycle.py) until released. Holds are legal-class
    records themselves: released holds are retained, never hard-deleted.
    """

    def __init__(self) -> None:
        super().__init__("storage_legal_holds")

    @allows_all_rows
    async def active_for_tenant(self, tenant_id: str, limit: int = ALL_ROWS) -> list[dict]:
        return await self.find_many(
            filters={"tenant_id": tenant_id, "status": "active"}, limit=limit
        )


# ═══════════════════════════════════════════════════════════════════════════
# VENUE ACCOUNT LINKS — tenant subject ↔ read-only venue account
# ═══════════════════════════════════════════════════════════════════════════


class BehaviorRotationRepository(BaseRepository):
    """Where the daily agent behavior job continues after a restart.

    One platform-owned row with the last agent the job finished and the turn
    that agent had, which later registrations can change. It is moved
    only by the job that read the position it replaces, so of two jobs one
    keeps going and the other sees ``False``.
    """

    ROW_ID = "agent_behavior_daily"

    def __init__(self) -> None:
        super().__init__("agent_behavior_rotation")

    @staticmethod
    def _fields(position: tuple[str, str, int]) -> dict[str, Any]:
        return {"after_tenant_id": position[0], "after_agent_id": position[1], "after_turn": position[2]}

    async def position(self) -> Optional[tuple[str, str, int]]:
        """``(tenant_id, agent_id, turn)`` of the last finished agent."""
        row = await self.find_by_id(self.ROW_ID)
        return (row["after_tenant_id"], row["after_agent_id"], row["after_turn"]) if row else None

    async def advance(self, expected: Optional[tuple[str, str, int]], new: tuple[str, str, int]) -> bool:
        record = {"tenant_id": "platform", **self._fields(new)}
        if expected is None:
            return await self.insert_if_absent(self.ROW_ID, record, "platform")
        return await self.replace_if_matches(self.ROW_ID, record, "platform", self._fields(expected))


class IncrementalityExperimentRepository(BaseRepository):
    """Tests with a control group: their design and the counts they gave. Names no person."""

    def __init__(self) -> None:
        super().__init__("incrementality_experiments")


class PropagationRunRepository(BaseRepository):
    """Saved propagation runs of one tenant (derived intelligence).

    A row keeps the query, the computed run, the grants of the fills it used
    and the linked population it was computed over, so a later read can say
    whether the run is stale. ``subject_refs`` lists every subject the run
    names; DSR erasure hard-deletes the runs that name the subject.
    """

    def __init__(self) -> None:
        super().__init__("propagation_runs")

    async def list_for_tenant(self, tenant_id: str, *, limit: int = 100) -> list[dict]:
        if not tenant_id:
            raise ValueError("tenant_id is required")
        rows = await self.find_many(filters={"tenant_id": tenant_id}, limit=limit)
        return [r for r in rows if r.get("tenant_id") == tenant_id]

    async def get_for_tenant(self, tenant_id: str, run_id: str) -> Optional[dict]:
        record = await self.find_by_id(run_id)
        if record is None or record.get("tenant_id") != tenant_id:
            return None
        return record

    async def delete_naming_subject(self, tenant_id: str, subject_id: str) -> int:
        """DSR erasure: hard-delete every saved run that names the subject."""
        rows = await self.list_for_tenant(tenant_id, limit=ALL_ROWS)
        doomed = [r["id"] for r in rows if subject_id in (r.get("subject_refs") or []) and r.get("id")]
        if not doomed:
            return 0
        return await self.delete_for_tenant_where(tenant_id, "id", doomed)


class VenueAccountLinkRepository(BaseRepository):
    """Tenant-held links between a subject and a read-only venue account.

    One row per ``(tenant_id, subject_id, venue, account_ref)``. Rows hold no
    secret: wallet links reference server-verified ownership evidence, key and
    OAuth links reference a credential by id only. Revocation is a state
    change (``status=revoked``) so later runs exclude the account; DSR erasure
    hard-deletes the subject's rows through ``delete_by_principal``.
    """

    def __init__(self) -> None:
        super().__init__("venue_account_links")

    @allows_all_rows
    async def list_for_tenant(
        self,
        tenant_id: str,
        *,
        venue: Optional[str] = None,
        subject_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = ALL_ROWS,
    ) -> list[dict]:
        if not tenant_id:
            raise ValueError("tenant_id is required")
        filters: dict[str, Any] = {"tenant_id": tenant_id}
        if venue:
            filters["venue"] = venue
        if subject_id:
            filters["subject_id"] = subject_id
        if status:
            filters["status"] = status
        rows = await self.find_many(filters=filters, limit=limit)
        return [r for r in rows if r.get("tenant_id") == tenant_id]

    async def get_for_tenant(self, tenant_id: str, link_id: str) -> Optional[dict]:
        record = await self.find_by_id(link_id)
        if record is None or record.get("tenant_id") != tenant_id:
            return None
        return record

    async def delete_by_principal(self, tenant_id: str, subject_id: str) -> int:
        """DSR erasure: hard-delete every link of one tenant subject."""
        return await self.delete_for_tenant_where(tenant_id, "subject_id", [subject_id])
