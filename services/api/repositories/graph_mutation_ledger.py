"""
Aether Repositories — Append-Only Graph Mutation Ledger (WP2.5)

Direct-SQL repository for the ``graph_mutation_ledger``,
``graph_fact_versions`` and ``graph_checkpoints`` tables created by alembic
migration 20260729_graph_mutation_ledger. The ledger needs semantics the
JSONB BaseRepository cannot express: a tenant-scoped partial UNIQUE
idempotency index, a BIGSERIAL total order for replay, and a transactional
close-and-append over the bitemporal version table — hence real columns and
hand-written SQL (the ``bronze_bulk`` transactional style).

Append-only contract
--------------------
Ledger rows are inserted exactly once and never updated or deleted through
this API. Bitemporal supersession happens on ``graph_fact_versions``: a new
version closes the prior open version (``valid_to`` + ``superseded_at``)
inside the same transaction that appends the ledger row.

DDL parity
----------
The alembic ``versions`` directory is not an importable package and
``alembic`` itself is not a runtime backend dependency, so the DDL constants
below are duplicated VERBATIM from their migrations:
``alembic/versions/20260729_graph_mutation_ledger.py`` creates the tables, and
``alembic/versions/20260914_graph_mutation_rights_ref.py`` adds the
``rights_decision_ref`` column (a later, additive migration — the historical
migration is never edited in place).
``tests/unit/graph_gateway/test_ledger_ddl_parity.py`` AST-extracts the
migrations' constants and asserts exact string equality — when changing table
shape, edit (or add) the migration first, then mirror it here. A fresh database
therefore ends up with the same shape whether it was migrated or auto-created:
``GRAPH_MUTATION_LEDGER_DDL`` + ``GRAPH_MUTATION_LEDGER_RIGHTS_REF_DDL``.

Backend selection mirrors repositories/repos.py:
- ``get_pool()`` returns None (AETHER_ENV=local without DATABASE_URL) →
  shared in-memory dicts with all-or-nothing apply semantics identical to
  the SQL transaction.
- Otherwise asyncpg over the shared pool.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import get_pool
from shared.common.all_rows import ALL_ROWS, allows_all_rows
from shared.common.common import BadRequestError, utc_now
from shared.temporal.instant import TemporalError, parse_instant_strict
from shared.graph.mutation_models import MutationRecord
from shared.logger.logger import get_logger
from shared.freshness.source_watermarks import advances_watermark

logger = get_logger("aether.repository.graph_mutation_ledger")

# ─────────────────────────────────────────────────────────────────────────────
# DDL — duplicated verbatim from alembic migration
# 20260729_graph_mutation_ledger.py (see module docstring; parity-tested).
# ─────────────────────────────────────────────────────────────────────────────

GRAPH_MUTATION_LEDGER_DDL = """
CREATE TABLE IF NOT EXISTS graph_mutation_ledger (
    mutation_id TEXT PRIMARY KEY,
    ledger_offset BIGSERIAL,
    tenant_id TEXT NOT NULL,
    aggregate_type TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    actor_kind TEXT,
    actor_id TEXT,
    subject_kind TEXT,
    subject_id TEXT,
    valid_from TIMESTAMPTZ,
    valid_to TIMESTAMPTZ,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    superseded_at TIMESTAMPTZ,
    correlation_id TEXT,
    causation_id TEXT,
    source_event_id TEXT,
    idempotency_key TEXT,
    reason_code TEXT,
    causality_class TEXT,
    confidence NUMERIC(5, 4),
    evidence_refs JSONB,
    model_refs JSONB,
    policy_refs JSONB,
    consent_refs JSONB,
    before_version_id TEXT,
    after_version_id TEXT,
    change_set_id TEXT,
    schema_version TEXT
)
"""

# Additive column, duplicated verbatim from alembic migration
# 20260914_graph_mutation_rights_ref.py (parity-tested). The ledger's base DDL
# above stays byte-identical to its own historical migration, so a migrated
# database and an auto-created one converge on this same composed shape.
GRAPH_MUTATION_LEDGER_RIGHTS_REF_DDL = """
ALTER TABLE graph_mutation_ledger
    ADD COLUMN IF NOT EXISTS rights_decision_ref TEXT
"""

GRAPH_FACT_VERSIONS_DDL = """
CREATE TABLE IF NOT EXISTS graph_fact_versions (
    version_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    aggregate_type TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    valid_from TIMESTAMPTZ,
    valid_to TIMESTAMPTZ,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    superseded_at TIMESTAMPTZ,
    created_by_mutation_id TEXT
)
"""

GRAPH_CHECKPOINTS_DDL = """
CREATE TABLE IF NOT EXISTS graph_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'tenant',
    mutation_offset BIGINT,
    digest TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

GRAPH_LEDGER_INDEXES = [
    # Replayed mutations dedupe on the tenant-scoped idempotency key.
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_graph_mutation_ledger_tenant_idem "
    "ON graph_mutation_ledger (tenant_id, idempotency_key) "
    "WHERE idempotency_key IS NOT NULL",
    # Aggregate history reads (audit, bitemporal reconstruction).
    "CREATE INDEX IF NOT EXISTS ix_graph_mutation_ledger_tenant_aggregate "
    "ON graph_mutation_ledger (tenant_id, aggregate_id, recorded_at)",
    # Tenant-wide ledger scans (replay, export).
    "CREATE INDEX IF NOT EXISTS ix_graph_mutation_ledger_tenant_recorded "
    "ON graph_mutation_ledger (tenant_id, recorded_at)",
    # Current (open) version lookup per aggregate for close-and-append.
    "CREATE INDEX IF NOT EXISTS ix_graph_fact_versions_open "
    "ON graph_fact_versions (tenant_id, aggregate_type, aggregate_id) "
    "WHERE superseded_at IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_graph_fact_versions_tenant_aggregate "
    "ON graph_fact_versions (tenant_id, aggregate_id, recorded_at)",
    "CREATE INDEX IF NOT EXISTS ix_graph_checkpoints_tenant_created "
    "ON graph_checkpoints (tenant_id, created_at DESC)",
]

# ─────────────────────────────────────────────────────────────────────────────
# In-memory backing stores (local mode). Shared across repository instances so
# the gateway, workers and tests observe one consistent view — mirroring
# repositories/repos.py::_IN_MEMORY_STORES.
# ─────────────────────────────────────────────────────────────────────────────

_MEM_LEDGER: dict[str, dict] = {}          # mutation_id → ledger row
_MEM_VERSIONS: dict[str, dict] = {}        # version_id → version row
_MEM_CHECKPOINTS: dict[str, dict] = {}     # checkpoint_id → checkpoint row
_MEM_IDEM: dict[tuple[str, str], str] = {}  # (tenant_id, idempotency_key) → mutation_id
_MEM_STATE: dict[str, int] = {"offset": 0}


def reset_graph_ledger_memory() -> None:
    """Test helper: clear every in-memory ledger store."""
    _MEM_LEDGER.clear()
    _MEM_VERSIONS.clear()
    _MEM_CHECKPOINTS.clear()
    _MEM_IDEM.clear()
    _MEM_STATE["offset"] = 0


# ─────────────────────────────────────────────────────────────────────────────
# Value normalization — rows come back as plain dicts with ISO-8601 timestamp
# strings and parsed JSON refs on BOTH backends.
# ─────────────────────────────────────────────────────────────────────────────

_TS_FIELDS = ("valid_from", "valid_to", "recorded_at", "superseded_at")
_REF_FIELDS = ("evidence_refs", "model_refs", "policy_refs", "consent_refs")


def _to_dt(value: Any) -> Optional[datetime]:
    """Coerce an exact instant (ISO string / datetime / None) to aware UTC.

    History ordering compares these instants, so a naive value is rejected
    rather than silently read in some assumed zone (``parse_instant_strict``).
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise BadRequestError("exact instant must carry a timezone offset")
        return value.astimezone(timezone.utc)
    try:
        return parse_instant_strict(str(value))
    except TemporalError as exc:
        raise BadRequestError(f"invalid exact instant: {value}") from exc


def _iso(value: Any) -> Optional[str]:
    dt = _to_dt(value)
    return dt.isoformat() if dt is not None else None


def _json_load(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return value
    return value


def _normalize_row(row: dict) -> dict:
    out = dict(row)
    for f in _TS_FIELDS:
        if f in out:
            out[f] = _iso(out[f])
    for f in _REF_FIELDS:
        if f in out:
            out[f] = _json_load(out[f])
    if "payload" in out:
        out["payload"] = _json_load(out["payload"])
    if out.get("confidence") is not None:
        out["confidence"] = float(out["confidence"])
    if out.get("ledger_offset") is not None:
        out["ledger_offset"] = int(out["ledger_offset"])
    return out


def _record_row(record: MutationRecord) -> dict:
    """Column dict for a MutationRecord (bitemporal names preserved verbatim)."""
    row = record.model_dump()
    return row


# ─────────────────────────────────────────────────────────────────────────────
# Outcome
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class LedgerAppendOutcome:
    """Result of one append: inserted or deduplicated on the idempotency key."""

    inserted: bool
    mutation_id: str
    ledger_offset: Optional[int] = None
    before_version_id: Optional[str] = None
    after_version_id: Optional[str] = None


class _DuplicateMutation(Exception):
    """Internal: idempotency-key conflict detected inside the transaction."""


# ─────────────────────────────────────────────────────────────────────────────
# Repository
# ─────────────────────────────────────────────────────────────────────────────

_LEDGER_INSERT_SQL = """
INSERT INTO graph_mutation_ledger (
    mutation_id, tenant_id, aggregate_type, aggregate_id, operation,
    actor_kind, actor_id, subject_kind, subject_id,
    valid_from, valid_to, recorded_at, superseded_at,
    correlation_id, causation_id, source_event_id, idempotency_key,
    reason_code, causality_class, confidence,
    evidence_refs, model_refs, policy_refs, consent_refs, rights_decision_ref,
    before_version_id, after_version_id, change_set_id, schema_version
) VALUES (
    $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14,
    $15, $16, $17, $18, $19, $20, $21, $22, $23, $24, $25, $26, $27, $28, $29
)
ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL
DO NOTHING
RETURNING ledger_offset
"""

_VERSION_INSERT_SQL = """
INSERT INTO graph_fact_versions (
    version_id, tenant_id, aggregate_type, aggregate_id, payload,
    valid_from, valid_to, recorded_at, superseded_at, created_by_mutation_id
) VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, $8, NULL, $9)
"""

_OPEN_VERSION_SQL = """
SELECT version_id, valid_from, valid_to, recorded_at, payload
FROM graph_fact_versions
WHERE tenant_id = $1 AND aggregate_type = $2 AND aggregate_id = $3
  AND superseded_at IS NULL
ORDER BY recorded_at DESC
LIMIT 1
FOR UPDATE
"""

_CLOSE_VERSION_SQL = """
UPDATE graph_fact_versions
SET valid_to = COALESCE(valid_to, $2), superseded_at = $3
WHERE version_id = $1
"""


def _touches(row: dict, vertex_id: str) -> bool:
    """A ledger row mutates ``vertex_id`` or an edge with it at either endpoint."""
    if row.get("aggregate_type") == "node":
        return row.get("aggregate_id") == vertex_id
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    return vertex_id in (payload.get("from_vertex_id"), payload.get("to_vertex_id"))


class GraphMutationLedgerRepository:
    """Append-only ledger + bitemporal versions + replay checkpoints."""

    def __init__(self) -> None:
        self._schema_ensured = False

    async def _ensure_schema(self, pool: Any) -> None:
        if self._schema_ensured or pool is None:
            self._schema_ensured = True
            return
        for ddl in (
            GRAPH_MUTATION_LEDGER_DDL,
            # Additive column: the base CREATE above stays byte-identical to its
            # historical migration, so a migrated database and an auto-created
            # one converge on the same composed shape.
            GRAPH_MUTATION_LEDGER_RIGHTS_REF_DDL,
            GRAPH_FACT_VERSIONS_DDL,
            GRAPH_CHECKPOINTS_DDL,
        ):
            await pool.execute(ddl)
        for index_ddl in GRAPH_LEDGER_INDEXES:
            await pool.execute(index_ddl)
        self._schema_ensured = True

    # ── Append (transactional close-and-append) ──────────────────────────────

    @advances_watermark("relationship_facts")
    async def append(
        self,
        record: MutationRecord,
        fact_payload: Optional[dict] = None,
    ) -> LedgerAppendOutcome:
        """Append one mutation; optionally version its aggregate payload.

        In one transaction (all-or-nothing on both backends):

        1. If ``fact_payload`` is provided, the aggregate's current open
           version (``superseded_at IS NULL``) is closed — ``valid_to`` is set
           to the new record's ``valid_from`` (falling back to ``recorded_at``)
           and ``superseded_at`` to the new record's ``recorded_at`` — and a
           new version row is appended.
        2. The ledger row is inserted; a tenant-scoped ``idempotency_key``
           conflict rolls the whole transaction back and reports
           ``inserted=False`` (exactly one ledger row per idempotency key).
        """
        pool = await get_pool()
        if pool is None:
            return self._memory_append(record, fact_payload)
        await self._ensure_schema(pool)
        return await self._pg_append(pool, record, fact_payload)

    def _memory_append(
        self, record: MutationRecord, fact_payload: Optional[dict]
    ) -> LedgerAppendOutcome:
        idem = (record.tenant_id, record.idempotency_key or "")
        if record.idempotency_key and idem in _MEM_IDEM:
            return LedgerAppendOutcome(inserted=False, mutation_id=_MEM_IDEM[idem])

        recorded_at = record.recorded_at or utc_now()
        before_version_id: Optional[str] = None
        after_version_id: Optional[str] = None

        # Stage everything; apply only after all staging succeeded (the
        # in-memory twin of the SQL transaction).
        staged_close: Optional[tuple[str, dict]] = None
        staged_version: Optional[tuple[str, dict]] = None
        if fact_payload is not None:
            prior = self._memory_open_version(
                record.tenant_id, record.aggregate_type, record.aggregate_id
            )
            if prior is not None:
                before_version_id = prior["version_id"]
                closed = dict(prior)
                closed["valid_to"] = closed.get("valid_to") or _iso(
                    record.valid_from or recorded_at
                )
                closed["superseded_at"] = _iso(recorded_at)
                staged_close = (prior["version_id"], closed)
            after_version_id = str(uuid.uuid4())
            staged_version = (
                after_version_id,
                {
                    "version_id": after_version_id,
                    "tenant_id": record.tenant_id,
                    "aggregate_type": record.aggregate_type,
                    "aggregate_id": record.aggregate_id,
                    "payload": dict(fact_payload),
                    "valid_from": _iso(record.valid_from or recorded_at),
                    "valid_to": _iso(record.valid_to),
                    "recorded_at": _iso(recorded_at),
                    "superseded_at": None,
                    "created_by_mutation_id": record.mutation_id,
                },
            )

        row = _record_row(record)
        row["before_version_id"] = before_version_id
        row["after_version_id"] = after_version_id
        for f in _TS_FIELDS:
            row[f] = _iso(row.get(f))
        row["recorded_at"] = row["recorded_at"] or _iso(recorded_at)
        _MEM_STATE["offset"] += 1
        row["ledger_offset"] = _MEM_STATE["offset"]

        if staged_close is not None:
            _MEM_VERSIONS[staged_close[0]] = staged_close[1]
        if staged_version is not None:
            _MEM_VERSIONS[staged_version[0]] = staged_version[1]
        _MEM_LEDGER[record.mutation_id] = row
        if record.idempotency_key:
            _MEM_IDEM[idem] = record.mutation_id
        return LedgerAppendOutcome(
            inserted=True,
            mutation_id=record.mutation_id,
            ledger_offset=row["ledger_offset"],
            before_version_id=before_version_id,
            after_version_id=after_version_id,
        )

    def _memory_open_version(
        self, tenant_id: str, aggregate_type: str, aggregate_id: str
    ) -> Optional[dict]:
        candidates = [
            v
            for v in _MEM_VERSIONS.values()
            if v["tenant_id"] == tenant_id
            and v["aggregate_type"] == aggregate_type
            and v["aggregate_id"] == aggregate_id
            and v.get("superseded_at") is None
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda v: (v.get("recorded_at") or "", v["version_id"]))

    async def _pg_append(
        self, pool: Any, record: MutationRecord, fact_payload: Optional[dict]
    ) -> LedgerAppendOutcome:
        recorded_at = _to_dt(record.recorded_at) or utc_now()
        try:
            async with pool.acquire() as conn:
                async with conn.transaction():
                    before_version_id: Optional[str] = None
                    after_version_id: Optional[str] = None
                    if fact_payload is not None:
                        prior = await conn.fetchrow(
                            _OPEN_VERSION_SQL,
                            record.tenant_id,
                            record.aggregate_type,
                            record.aggregate_id,
                        )
                        if prior is not None:
                            before_version_id = prior["version_id"]
                            await conn.execute(
                                _CLOSE_VERSION_SQL,
                                before_version_id,
                                _to_dt(record.valid_from) or recorded_at,
                                recorded_at,
                            )
                        after_version_id = str(uuid.uuid4())
                        await conn.execute(
                            _VERSION_INSERT_SQL,
                            after_version_id,
                            record.tenant_id,
                            record.aggregate_type,
                            record.aggregate_id,
                            json.dumps(fact_payload, default=str),
                            _to_dt(record.valid_from) or recorded_at,
                            _to_dt(record.valid_to),
                            recorded_at,
                            record.mutation_id,
                        )
                    inserted = await conn.fetchrow(
                        _LEDGER_INSERT_SQL,
                        record.mutation_id,
                        record.tenant_id,
                        record.aggregate_type,
                        record.aggregate_id,
                        record.operation,
                        record.actor_kind,
                        record.actor_id,
                        record.subject_kind,
                        record.subject_id,
                        _to_dt(record.valid_from),
                        _to_dt(record.valid_to),
                        recorded_at,
                        _to_dt(record.superseded_at),
                        record.correlation_id,
                        record.causation_id,
                        record.source_event_id,
                        record.idempotency_key,
                        record.reason_code,
                        record.causality_class,
                        record.confidence,
                        json.dumps(record.evidence_refs) if record.evidence_refs is not None else None,
                        json.dumps(record.model_refs) if record.model_refs is not None else None,
                        json.dumps(record.policy_refs) if record.policy_refs is not None else None,
                        json.dumps(record.consent_refs) if record.consent_refs is not None else None,
                        record.rights_decision_ref,
                        before_version_id,
                        after_version_id,
                        record.change_set_id,
                        record.schema_version,
                    )
                    if inserted is None:
                        # Idempotency-key conflict: roll back the version
                        # close/append too — exactly one ledger row per key.
                        raise _DuplicateMutation()
                    return LedgerAppendOutcome(
                        inserted=True,
                        mutation_id=record.mutation_id,
                        ledger_offset=int(inserted["ledger_offset"]),
                        before_version_id=before_version_id,
                        after_version_id=after_version_id,
                    )
        except _DuplicateMutation:
            existing = await pool.fetchrow(
                "SELECT mutation_id FROM graph_mutation_ledger "
                "WHERE tenant_id = $1 AND idempotency_key = $2",
                record.tenant_id,
                record.idempotency_key,
            )
            return LedgerAppendOutcome(
                inserted=False,
                mutation_id=existing["mutation_id"] if existing else record.mutation_id,
            )

    # ── Reads ────────────────────────────────────────────────────────────────

    async def get_record_by_mutation_id(
        self, tenant_id: str, mutation_id: str
    ) -> Optional[dict]:
        """Return one tenant-scoped ledger row by its immutable mutation id."""
        pool = await get_pool()
        if pool is None:
            row = _MEM_LEDGER.get(mutation_id)
            if row is None or row.get("tenant_id") != tenant_id:
                return None
            normalized = dict(
                row,
                payload=(
                    _MEM_VERSIONS.get(row.get("after_version_id") or "") or {}
                ).get("payload"),
            )
            return _normalize_row(normalized)

        await self._ensure_schema(pool)
        row = await pool.fetchrow(
            """
            SELECT l.*, v.payload AS payload
            FROM graph_mutation_ledger l
            LEFT JOIN graph_fact_versions v ON v.version_id = l.after_version_id
            WHERE l.tenant_id = $1 AND l.mutation_id = $2
            """,
            tenant_id,
            mutation_id,
        )
        return _normalize_row(dict(row)) if row is not None else None

    @allows_all_rows
    async def list_records(
        self,
        tenant_id: str,
        aggregate_id: Optional[str] = None,
        limit: int = ALL_ROWS,
        *,
        since_offset: Optional[int] = None,
        touching_vertex: Optional[str] = None,
    ) -> list[dict]:
        """Ledger rows in ledger order, each joined with its after-version
        ``payload`` (the replay input shape for ``replay_ledger``).

        ``touching_vertex`` selects every mutation of that vertex *and* of any
        edge (or edge revocation) with it at either endpoint. An edge aggregate
        id is ``edge_type:from:to`` and vertex ids contain ``:``, so endpoints
        are matched on the version payload's ``from_vertex_id`` /
        ``to_vertex_id``, never parsed from the id.

        ``since_offset`` returns only rows *after* that ledger offset. Without
        it a resuming consumer must re-read everything it has already seen and
        discard it client-side, which means the window needed to reach one fresh
        row grows without bound as the ledger does — a consumer past its window
        stops making progress permanently. That is a stall, not a slowdown, and
        it is invisible from the outside because the consumer keeps succeeding.
        """
        pool = await get_pool()
        if pool is None:
            rows = [
                dict(r, payload=(_MEM_VERSIONS.get(r.get("after_version_id") or "") or {}).get("payload"))
                for r in _MEM_LEDGER.values()
                if r["tenant_id"] == tenant_id
                and (aggregate_id is None or r["aggregate_id"] == aggregate_id)
                and (since_offset is None or (r.get("ledger_offset") or 0) > since_offset)
            ]
            if touching_vertex is not None:
                rows = [r for r in rows if _touches(r, touching_vertex)]
            rows.sort(key=lambda r: r["ledger_offset"])
            return [_normalize_row(r) for r in rows[:limit]]
        await self._ensure_schema(pool)
        conditions = "l.tenant_id = $1"
        args: list[Any] = [tenant_id]
        if aggregate_id is not None:
            conditions += f" AND l.aggregate_id = ${len(args) + 1}"
            args.append(aggregate_id)
        if touching_vertex is not None:
            n = len(args) + 1
            conditions += (
                f" AND ((l.aggregate_type = 'node' AND l.aggregate_id = ${n})"
                f" OR (l.aggregate_type = 'edge' AND (v.payload->>'from_vertex_id' = ${n}"
                f" OR v.payload->>'to_vertex_id' = ${n})))"
            )
            args.append(touching_vertex)
        if since_offset is not None:
            conditions += f" AND l.ledger_offset > ${len(args) + 1}"
            args.append(int(since_offset))
        rows = await pool.fetch(
            f"""
            SELECT l.*, v.payload AS payload
            FROM graph_mutation_ledger l
            LEFT JOIN graph_fact_versions v ON v.version_id = l.after_version_id
            WHERE {conditions}
            ORDER BY l.ledger_offset
            LIMIT {int(limit)}
            """,
            *args,
        )
        return [_normalize_row(dict(r)) for r in rows]

    async def aggregates_by_source_event(self, tenant_id: str, event_ids: list[str]) -> dict[str, set[str]]:
        """Which graph nodes and edges rest on each of these source events."""
        found: dict[str, set[str]] = {}
        if not event_ids:
            return found
        pool = await get_pool()
        if pool is None:
            wanted = set(event_ids)
            rows: Any = [row for row in _MEM_LEDGER.values()
                         if row["tenant_id"] == tenant_id and row.get("source_event_id") in wanted]
        else:
            await self._ensure_schema(pool)
            rows = await pool.fetch(
                "SELECT DISTINCT source_event_id, aggregate_id FROM graph_mutation_ledger "
                "WHERE tenant_id = $1 AND source_event_id = ANY($2::text[])", tenant_id, list(event_ids))
        for row in rows:
            found.setdefault(row["source_event_id"], set()).add(row["aggregate_id"])
        return found

    @allows_all_rows
    async def list_records_known_as_of(
        self,
        tenant_id: str,
        as_of: str,
        aggregate_id: Optional[str] = None,
        limit: int = ALL_ROWS,
        after_offset: Optional[int] = None,
    ) -> list[dict]:
        """The ledger prefix "closed at" the knowledge instant ``as_of``.

        ``after_offset`` resumes past a history checkpoint: only rows with a
        greater ledger offset are returned (still ``recorded_at <= as_of``).

        Rows whose mutation was recorded at or before ``as_of`` (system time —
        when Aether knew), in ledger order, joined with the after-version
        ``payload``. This is the replay input behind ``graph_history_replay``
        (temporal360 T2.1): :func:`replay_state` over the returned prefix
        reconstructs the graph state Aether actually had at ``as_of`` — a
        ``KNOWN_THEN`` answer. Read-only; never mutates the ledger.

        ``as_of`` must be an ISO-8601 instant; an unparseable ``as_of`` yields
        an empty prefix (callers validate the boundary before reading).
        """
        cutoff = _to_dt(as_of)
        if cutoff is None:
            return []
        pool = await get_pool()
        if pool is None:
            rows = []
            for r in _MEM_LEDGER.values():
                if r["tenant_id"] != tenant_id:
                    continue
                if aggregate_id is not None and r["aggregate_id"] != aggregate_id:
                    continue
                recorded = _to_dt(r.get("recorded_at"))
                if recorded is None or recorded > cutoff:
                    continue
                if after_offset is not None and int(r.get("ledger_offset") or 0) <= after_offset:
                    continue
                rows.append(
                    dict(
                        r,
                        payload=(
                            _MEM_VERSIONS.get(r.get("after_version_id") or "") or {}
                        ).get("payload"),
                    )
                )
            rows.sort(key=lambda r: r["ledger_offset"])
            return [_normalize_row(r) for r in rows[:limit]]
        await self._ensure_schema(pool)
        conditions = "l.tenant_id = $1"
        args: list[Any] = [tenant_id]
        if aggregate_id is not None:
            conditions += f" AND l.aggregate_id = ${len(args) + 1}"
            args.append(aggregate_id)
        conditions += f" AND l.recorded_at <= ${len(args) + 1}::timestamptz"
        args.append(cutoff)
        if after_offset is not None:
            conditions += f" AND l.ledger_offset > ${len(args) + 1}"
            args.append(int(after_offset))
        rows = await pool.fetch(
            f"""
            SELECT l.*, v.payload AS payload
            FROM graph_mutation_ledger l
            LEFT JOIN graph_fact_versions v ON v.version_id = l.after_version_id
            WHERE {conditions}
            ORDER BY l.ledger_offset
            LIMIT {int(limit)}
            """,
            *args,
        )
        return [_normalize_row(dict(r)) for r in rows]

    async def list_erasure_records(
        self,
        tenant_id: str,
        reason_code: str = "dsr_erasure",
        page_size: int = 10_000,
    ) -> list[dict]:
        """Every ledger row a data-subject erasure wrote for this tenant.

        Erasure appends ``node_tombstoned`` / ``edge_tombstoned`` rows with
        ``reason_code = dsr_erasure``; the rows themselves are preserved (the
        ledger is the lawful audit trail). ``graph_history_replay`` reads them
        to serve history as structure only: under the current erasure, a past
        snapshot still shows that the fact existed, never its personal payload.

        This is a privacy index, so it is always complete: rows are read in
        ``ledger_offset`` pages until none remain (no row ceiling). Read-only;
        joined with the after-version ``payload`` like :meth:`list_records`.
        """
        pool = await get_pool()
        if pool is None:
            rows = [
                dict(
                    r,
                    payload=(
                        _MEM_VERSIONS.get(r.get("after_version_id") or "") or {}
                    ).get("payload"),
                )
                for r in _MEM_LEDGER.values()
                if r["tenant_id"] == tenant_id and r.get("reason_code") == reason_code
            ]
            rows.sort(key=lambda r: r["ledger_offset"])
            return [_normalize_row(r) for r in rows]
        await self._ensure_schema(pool)
        page_size = max(1, int(page_size))
        out: list[dict] = []
        after = -1
        while True:
            rows = await pool.fetch(
                f"""
                SELECT l.*, v.payload AS payload
                FROM graph_mutation_ledger l
                LEFT JOIN graph_fact_versions v ON v.version_id = l.after_version_id
                WHERE l.tenant_id = $1 AND l.reason_code = $2 AND l.ledger_offset > $3
                ORDER BY l.ledger_offset
                LIMIT {page_size}
                """,
                tenant_id,
                reason_code,
                after,
            )
            out.extend(_normalize_row(dict(r)) for r in rows)
            if len(rows) < page_size:
                return out
            after = int(rows[-1]["ledger_offset"])

    @allows_all_rows
    async def list_fact_versions(
        self,
        tenant_id: str,
        aggregate_id: Optional[str] = None,
        limit: int = ALL_ROWS,
    ) -> list[dict]:
        pool = await get_pool()
        if pool is None:
            rows = [
                dict(v)
                for v in _MEM_VERSIONS.values()
                if v["tenant_id"] == tenant_id
                and (aggregate_id is None or v["aggregate_id"] == aggregate_id)
            ]
            rows.sort(key=lambda v: (v.get("recorded_at") or "", v["version_id"]))
            return [_normalize_row(r) for r in rows[:limit]]
        await self._ensure_schema(pool)
        conditions = "tenant_id = $1"
        args: list[Any] = [tenant_id]
        if aggregate_id is not None:
            conditions += " AND aggregate_id = $2"
            args.append(aggregate_id)
        rows = await pool.fetch(
            f"""
            SELECT * FROM graph_fact_versions
            WHERE {conditions}
            ORDER BY recorded_at, version_id
            LIMIT {int(limit)}
            """,
            *args,
        )
        return [_normalize_row(dict(r)) for r in rows]

    async def record_checkpoint(
        self,
        tenant_id: str,
        scope: str,
        digest: str,
        mutation_offset: Optional[int] = None,
    ) -> dict:
        checkpoint_id = str(uuid.uuid4())
        row = {
            "checkpoint_id": checkpoint_id,
            "tenant_id": tenant_id,
            "scope": scope or "tenant",
            "mutation_offset": mutation_offset,
            "digest": digest,
            "created_at": utc_now().isoformat(),
        }
        pool = await get_pool()
        if pool is None:
            _MEM_CHECKPOINTS[checkpoint_id] = row
            return dict(row)
        await self._ensure_schema(pool)
        await pool.execute(
            """
            INSERT INTO graph_checkpoints
                (checkpoint_id, tenant_id, scope, mutation_offset, digest)
            VALUES ($1, $2, $3, $4, $5)
            """,
            checkpoint_id,
            tenant_id,
            row["scope"],
            mutation_offset,
            digest,
        )
        return dict(row)


__all__ = [
    "GRAPH_MUTATION_LEDGER_DDL",
    "GRAPH_MUTATION_LEDGER_RIGHTS_REF_DDL",
    "GRAPH_FACT_VERSIONS_DDL",
    "GRAPH_CHECKPOINTS_DDL",
    "GRAPH_LEDGER_INDEXES",
    "GraphMutationLedgerRepository",
    "LedgerAppendOutcome",
    "reset_graph_ledger_memory",
]
