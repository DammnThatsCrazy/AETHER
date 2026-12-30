---
title: "ADR-005: Typed Financial Repositories over JSONB"
slug: decisions/adr-005-typed-financial-repositories
section: reference
visibility: I
audience: [architect, dev-senior]
status: stable
since_version: "0.1.0"
source_files:
  - services/api/repositories/typed_repo.py
canonical_owner: platform@aether
source_hashes:
  "services/api/repositories/typed_repo.py": "sha256:e0b3a54bd3bd453f2184065f5c449db7ffbb37a4598d7626fc49e7e15a0821aa"
---

# ADR-005: Typed Financial Repositories over JSONB

**Status**: Accepted (8.12.0)

## Context

The platform's `BaseRepository` stores rows as JSONB documents. The
derivatives PR1 DDL (and the new stablecoin/interop DDL) enforce
NUMERIC(38,18) amounts, `CHECK (execution_by_aether = FALSE)`, and
`UNIQUE(tenant_id, idempotency_key)` at the column level. Routing
financial rows through JSONB would forfeit those database-level
guarantees and coerce Decimals through JSON floats.

## Decision

Introduce `TypedTableRepository` (`repositories/typed_repo.py`):
explicit column specs per table, Decimal-preserving reads/writes,
asyncpg inserts with `ON CONFLICT (tenant_id, idempotency_key) DO
NOTHING` in staging/prod, shared in-memory list stores locally, and
`as_decimal()` that rejects binary floats. All three economic domains
use it; non-financial platform data stays on `BaseRepository`. Inserts and updates bind ISO-8601 strings
for `*_at` timestamp columns as aware datetimes. PostgreSQL rejects invalid
timestamp strings. Repositories declare `text_instant_columns` for ISO-8601
values stored as text, including price observation and snapshot timestamps.

## Consequences

- Schema changes now require touching both the Alembic revision and the
  repo column spec (deliberate friction for financial tables).
- Idempotency is structural, so replays and retries are safe by default.
- The in-memory local mode makes the entire domain testable without
  Postgres (used by the gated suite).
- Rows are never rewritten in place; the one deletion path is the DSR
  primitive `delete_for_tenant_where(tenant_id, column, values)`, a single
  tenant-scoped statement used by the `consent.erasure` job for tables whose
  storage policy is `hard_delete` (e.g. `derivatives_pnl_snapshots` under
  `financial_value_snapshots`). It refuses an empty tenant or an unknown
  column, and a retry deletes nothing.
