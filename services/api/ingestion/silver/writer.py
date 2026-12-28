"""Silver fact writer — persists ProjectionResults on the durable write path.

The dispatcher produces rows; this writer stores them:

- ``silver_comms_facts``               → CommsFactsRepository
- ``silver_campaign_touchpoint_facts`` → TouchpointRepository
- ``canonical_conversions``            → ConversionRepository (FX
  normalization + deterministic authority ranking; never first-write-wins)
- the six ``silver_social_*_facts`` tables (M3 Social Silver plane, the
  ``social_*_observed`` projectors) → their named repositories in
  ``services/api/ingestion/silver/repositories/social_facts.py``
- other silver tables                  → generic idempotent insert
  (column set AND column types introspected once per table and cached;
  unknown row keys are dropped rather than failing the write; ON CONFLICT DO
  NOTHING keeps replays safe).

Type coercion at the generic-insert boundary: projectors build rows from the
Bronze event dict, so timestamps arrive as ISO-8601 strings, JSON-shaped
values as Python lists/dicts and money as strings/floats. asyncpg binds
parameters by the *column* type and rejects those shapes outright ("expected
a datetime.date or datetime.datetime instance, got 'str'", "expected str, got
list"). ``_coerce_value`` therefore converts each value to the representation
its introspected Postgres type requires — aware ``datetime`` for
``timestamptz``, JSON text for ``json``/``jsonb``, ``Decimal`` for
``numeric`` (via ``str()``, never binary float), ``int``/``bool`` for
integer/boolean columns — and raises a ``ValueError`` naming the column for a
value that cannot be represented, so a bad row fails loudly instead of being
persisted with a fabricated value.

Local/test (no pool): rows land in per-table in-memory stores with the same
first-write-wins semantics.
"""

from __future__ import annotations

from itertools import groupby

import json
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from shared.logger.logger import get_logger, metrics
from repositories.repos import get_pool
from ingestion.silver.projectors.base import ProjectionResult
from shared.temporal.instant import coerce_utc_lenient

logger = get_logger("aether.silver.writer")

_local_tables: dict[str, dict[str, dict[str, Any]]] = {}
# table -> ((column_name, data_type), ...) in ordinal order.
_column_cache: dict[str, tuple[tuple[str, str], ...]] = {}

_JSON_TYPES = frozenset({"json", "jsonb"})
_TIMESTAMPTZ_TYPES = frozenset({"timestamp with time zone"})
_INTEGER_TYPES = frozenset({"smallint", "integer", "bigint"})
_NUMERIC_TYPES = frozenset({"numeric", "decimal"})
_FLOAT_TYPES = frozenset({"real", "double precision"})
_TEXT_TYPES = frozenset({"text", "character varying", "character"})
_TRUE_STRINGS = frozenset({"true", "t", "1", "yes", "y", "on"})
_FALSE_STRINGS = frozenset({"false", "f", "0", "no", "n", "off"})

# Social Silver (M3) tables routed to named repositories — the six tables the
# social_*_observed projectors write (see services/api/ingestion/silver/repositories/social_facts.py).
_SOCIAL_FACT_TABLES = frozenset({
    "silver_social_identity_facts",
    "silver_social_connection_facts",
    "silver_social_interaction_facts",
    "silver_social_content_facts",
    "silver_social_community_facts",
    "silver_social_metric_facts",
})


def reset_local_tables() -> None:
    """Test helper — clears generic in-memory silver stores."""
    _local_tables.clear()


#: Silver tables that are the owning record of a watermarked authority. The
#: writer advances that authority for each tenant after a successful write.
#: Observed agent runs are the execution record since ADR-012.
_WATERMARK_BY_TABLE = {"silver_agent_execution_facts": "execution_facts"}


class SilverFactWriter:
    """Persists projector output rows idempotently."""

    def __init__(self) -> None:
        # The canonical stored ``silver_comms_facts`` rows from the last
        # ``persist``: on a replay this is the row already stored (its own
        # ``fact_id``), never the projector input; failed writes are absent.
        self.persisted_comms_facts: list[dict[str, Any]] = []
        # Tables whose write failed in the last ``persist``: the caller must not
        # report the event as projected.
        self.failed_tables: list[str] = []

    async def persist(self, results: list[ProjectionResult]) -> int:
        written = 0
        self.failed_tables = []
        for result in results:
            if result.skipped or not result.rows:
                continue
            try:
                written += await self._persist_result(result)
            except Exception as exc:
                self.failed_tables.append(result.table)
                metrics.increment(
                    "silver_write_failures_total", labels={"table": result.table}
                )
                logger.error(
                    "silver_write_failed table=%s error=%s", result.table, exc,
                )
        return written

    async def _persist_result(self, result: ProjectionResult) -> int:
        written = await self._persist_rows(result)
        authority = _WATERMARK_BY_TABLE.get(result.table)
        if authority and written:
            from shared.freshness.source_watermarks import advance_source_watermark

            for tenant_id in sorted(
                {row.get("tenant_id") for row in result.rows if isinstance(row.get("tenant_id"), str)}
            ):
                await advance_source_watermark(tenant_id, authority, source=result.table)
        return written

    async def _persist_rows(self, result: ProjectionResult) -> int:
        if result.table == "silver_comms_facts":
            from journeys.comms.repository import CommsFactsRepository
            repo = CommsFactsRepository()
            for row in result.rows:
                stored = await repo.upsert(row)
                self.persisted_comms_facts.append(dict(stored))
            return len(result.rows)

        if result.table == "silver_campaign_touchpoint_facts":
            from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository
            repo = TouchpointRepository()
            for row in result.rows:
                await repo.upsert(row)
            return len(result.rows)

        if result.table == "canonical_conversions":
            # Never the generic first-write-wins insert: a conversion needs FX
            # normalization (a real recorded rate, or explicitly unconverted)
            # and the repository's deterministic authority ranking, so the
            # canonical row does not depend on which source record landed first.
            from journeys.measurement.repositories.conversion_repo import (
                ConversionRepository,
            )
            from journeys.measurement.attribution_jobs import queue_conversion_attribution

            repo = ConversionRepository()
            for row in result.rows:
                stored = await repo.upsert(dict(row))
                await queue_conversion_attribution(stored)
            return len(result.rows)

        if result.table in _SOCIAL_FACT_TABLES:
            from ingestion.silver.repositories.social_facts import (
                SOCIAL_FACT_REPOSITORY_BY_TABLE,
            )
            repo = SOCIAL_FACT_REPOSITORY_BY_TABLE[result.table]()
            for row in result.rows:
                await repo.upsert(row)
            return len(result.rows)

        written = await self._persist_generic(result.table, result.rows)
        if result.table == "silver_identity_evidence_facts" and written:
            # Shared-device risk context re-infers each device that gained a
            # sighting; fail-soft, so it never fails ingestion.
            from intelligence.risk360.shared_device_context import infer_for_rows

            await infer_for_rows(result.rows)
        return written

    async def _persist_generic(self, table: str, rows: list[dict[str, Any]]) -> int:
        pool = await get_pool()
        if pool is None:
            store = _local_tables.setdefault(table, {})
            for row in rows:
                key = f"{row.get('tenant_id')}:{row.get('idempotency_key') or row.get('source_event_id')}"
                store.setdefault(key, row)
            return len(rows)

        columns = await self._table_columns(pool, table)
        if not columns:
            logger.warning("silver_write_unknown_table table=%s", table)
            return 0
        try:
            return await self._insert(pool, table, columns, rows)
        except Exception:
            # A migration may have changed a column's type since this process
            # read it. Read it again, and only try again if it did change.
            _column_cache.pop(table, None)
            current = await self._table_columns(pool, table)
            if current == columns:
                raise
            return await self._insert(pool, table, current, rows)

    async def _insert(
        self, pool: Any, table: str, columns: tuple[tuple[str, str], ...], rows: list[dict[str, Any]],
    ) -> int:
        written = 0
        async with pool.acquire() as conn:
            # Batch only consecutive rows with the same columns. Reordering
            # shapes would change the winner of an idempotency conflict.
            def shape(row: dict[str, Any]) -> tuple[tuple[str, str], ...]:
                return tuple((c, t) for c, t in columns if c in row)

            for typed, group in groupby(rows, key=shape):
                if not typed:
                    continue
                cols = [c for c, _ in typed]
                placeholders = ", ".join(f"${i+1}" for i in range(len(cols)))
                sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders}) "
                       "ON CONFLICT DO NOTHING")
                values = [[_coerce_value(table, c, t, row[c]) for c, t in typed] for row in group]
                if len(values) == 1:
                    await conn.execute(sql, *values[0])
                else:
                    await conn.executemany(sql, values)
                written += len(values)
        return written

    async def _table_columns(
        self, pool: Any, table: str
    ) -> tuple[tuple[str, str], ...]:
        if table in _column_cache:
            return _column_cache[table]
        async with pool.acquire() as conn:
            records = await conn.fetch(
                """
                SELECT column_name, data_type FROM information_schema.columns
                WHERE table_name = $1 AND table_schema = current_schema()
                ORDER BY ordinal_position
                """,
                table,
            )
        _column_cache[table] = tuple(
            (r["column_name"], r["data_type"]) for r in records
        )
        return _column_cache[table]


def _parse_timestamp(value: Any) -> datetime:
    """ISO-8601 string / ``datetime`` → timezone-aware UTC ``datetime``.

    Delegates to the temporal kernel's lenient event-time rule
    (:func:`shared.temporal.instant.coerce_utc_lenient`) — the same
    accept/reject rule ``BaseEvent.validate_timestamp`` applies at ingestion
    (naive values are assumed UTC) — so Silver accepts exactly what Bronze
    accepted. Unparseable input raises instead of fabricating ``now()``.
    """
    if isinstance(value, bool) or not isinstance(value, (str, datetime)):
        raise ValueError(f"{type(value).__name__} is not an ISO-8601 timestamp")
    parsed = coerce_utc_lenient(value)
    if parsed is None:
        raise ValueError(f"{value!r} is not an ISO-8601 timestamp")
    return parsed


def _coerce_value(table: str, column: str, data_type: str, value: Any) -> Any:
    """Convert ``value`` to the Python type asyncpg binds for ``data_type``.

    Raises ``ValueError`` (naming the table/column) when the value cannot be
    represented in the column type; ``None`` always passes through as NULL.
    """
    if value is None:
        return None
    try:
        if data_type in _JSON_TYPES:
            return json.dumps(value, default=str)
        if data_type in _TIMESTAMPTZ_TYPES:
            return _parse_timestamp(value)
        if data_type == "date":
            if isinstance(value, date):
                return value.date() if isinstance(value, datetime) else value
            return date.fromisoformat(str(value).strip()[:10])
        if data_type in _NUMERIC_TYPES:
            if isinstance(value, bool):
                raise ValueError("boolean is not numeric")
            if isinstance(value, Decimal):
                return value
            # str() — never Decimal(float) — so 0.1 stays 0.1, not a binary
            # float artefact (docs/reference/source-of-truth/FINANCIAL_VALUE_SEMANTICS.md).
            return Decimal(str(value).strip())
        if data_type in _FLOAT_TYPES:
            if isinstance(value, bool):
                raise ValueError("boolean is not numeric")
            return float(value)
        if data_type in _INTEGER_TYPES:
            if isinstance(value, bool):
                return int(value)
            if isinstance(value, int):
                return value
            number = Decimal(str(value).strip())
            if number != number.to_integral_value():
                raise ValueError(f"{value!r} is not an integer")
            return int(number)
        if data_type == "boolean":
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float, Decimal)):
                return bool(value)
            lowered = str(value).strip().lower()
            if lowered in _TRUE_STRINGS:
                return True
            if lowered in _FALSE_STRINGS:
                return False
            raise ValueError(f"{value!r} is not a boolean")
        if data_type in _TEXT_TYPES:
            if isinstance(value, str):
                return value
            if isinstance(value, (dict, list, tuple)):
                return json.dumps(value, default=str)
            if isinstance(value, (datetime, date)):
                return value.isoformat()
            return str(value)
        if data_type == "uuid":
            # Validate here so a non-UUID id fails with a coercion error that
            # names the column, not an opaque driver DataError.
            return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value).strip())
    except (ValueError, TypeError, InvalidOperation, OverflowError) as exc:
        raise ValueError(
            f"cannot coerce {table}.{column} ({data_type}) from "
            f"{type(value).__name__} {value!r}: {exc}"
        ) from exc
    # ARRAY / other types: asyncpg binds the Python value directly.
    return value
