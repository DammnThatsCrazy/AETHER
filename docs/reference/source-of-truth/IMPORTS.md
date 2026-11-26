---
title: Tenant Import Engine Source of Truth
slug: source-of-truth/imports
section: reference
visibility: I
audience: [dev-senior]
status: stable
since_version: 0.1.0
source_files: [services/api/ingestion/imports/contracts.py, services/api/ingestion/imports/analyzer.py, services/api/ingestion/imports/mapping.py, services/api/ingestion/imports/validation.py, services/api/ingestion/imports/service.py, services/api/ingestion/imports/routes.py, services/api/ingestion/imports/storage.py, services/api/ingestion/imports/commit.py, services/api/ingestion/imports/suggest.py, services/api/repositories/import_files.py, services/api/repositories/imports_repo.py]
last_synced_commit: pending
---

# Tenant Import Engine

A tenant uploads a file, Aether analyzes its schema, the tenant maps source
columns onto Aether's canonical primitives, a dry-run validates the mapping,
and — only after that, and only after an explicit approval when the data is
governance-sensitive — the import is eligible to commit. This document covers
the **ingest → analyze → map → validate → approve** half; the Bronze / Silver /
graph commit, replay, and rollback half lands in a separate change.

The guarantee: **nothing is reported analyzed, validated, or approved without
durable, tenant-scoped evidence.** Uploaded bytes carry a sha256; a schema
profile is stored per file; a validation result (with capped row errors) is
stored per run; a governance-sensitive mapping cannot be approved without a
passing validation.

## Contract (TS ⇄ Python twins)

`packages/shared/imports.ts` and `services/api/ingestion/imports/contracts.py` are
hand-authored twins, parity-tested by
`tests/contracts/test_imports_parity.py` (statuses, primitives, transforms,
column types, and the barrel export).

- **Lifecycle** (`ImportStatus`): `created → files_pending → uploaded →
  analyzing → analyzed → mapping → mapped → validating → validated →
  review_required → approved → committing → committed`, with terminal states
  `committed`, `partially_committed`, `failed`, `cancelled`, `rolled_back`.
- **Primitives** (10): `entity`, `identifier`, `action`, `relationship`,
  `resource`, `evidence`, `metric`, `governance_fact`, `location`, and `unmapped_record`.
A `location` record (`entity_ref`, `country`, `region`, `city`, `observed_at`)
becomes a declared-address location fact on the imported entity at commit. It
is written only when the tenant enabled `declared_address` and the subject
consented to `location`, and only country / region / city are kept. The commit
counts `locations_recorded` and `locations_skipped`
([LOCATION-FACTS.md](../../architecture/LOCATION-FACTS.md)).
  A row that maps to no primitive is preserved as an `unmapped_record` — never
  silently dropped. Each primitive has a fixed set of target fields
  (`IMPORT_PRIMITIVE_FIELDS`); a mapping targeting an unknown field is rejected.
- **Transforms**: deterministic per-cell transforms (`trim`, `lowercase`,
  `to_timestamp`, `to_number`, `to_boolean`, `hash_sha256`, `json_parse`, …).

## Analyze

`analyzer.py` — stdlib only (`csv`, `json`), no new dependencies:

- `detect_format` accepts `csv` / `json` / `jsonl` and **refuses** xlsx,
  parquet, and zip/gzip archives (`unsupported_format`) by extension *and*
  content sniff — the archive/zip-bomb surface is eliminated by not supporting
  archives at all.
- `analyze_bytes` profiles each column: an inferred type (from
  `IMPORT_COLUMN_TYPES` — email / wallet_address / datetime / integer / …),
  nullability, distinct/null counts, sampled values, and a **sensitivity**
  (`pii` / `identifier` / `secret` / `governance` / `none`). Sensitivity drives
  governance gating downstream.
- `header_signature` is a stable hash of the (sorted, lowercased) header set —
  the key used to match reusable templates.

## Map & templates

`mapping.py` validates a full mapping structurally (unknown primitive/field,
duplicate targets, empty mapping) and computes template drift. A tenant can
save a mapping as a **template** keyed by header signature; a new file with a
matching signature surfaces the template (`GET /{id}/templates/suggest`) with
per-template drift (missing / new columns) so it can be applied or adapted.

A rule maps either a `source_column` or a fixed `constant` (never both, never
an empty constant): constants carry the values a file never holds, such as
`entity.entity_type = person` or `identifier.identifier_type = email`. Unmapped
column detection and governance review ignore constants; validation and commit
write the constant on every row.

### Suggested mapping and one-step accept

`suggest.py` turns the analyzer's column profile into a mapping the tenant can
accept as-is (`GET /{id}/mapping/suggested`):

1. a saved tenant template whose header signature matches wins
   (`source: saved`);
2. otherwise the best-fitting **starter template** — `starter:contacts`,
   `starter:orders`, `starter:products`, `starter:events` — matched by column
   name (exact beats suffix) and confirmed by inferred type
   (`source: starter`); `?template=starter:<id>` picks one explicitly;
3. columns no template claims stay unmapped and are listed; nothing is guessed
   into a field it might not belong to (`source: none` when no starter fits).

Each column carries a confidence (`high`: exact name with a confirming type;
`medium`: a suffix or untyped match; `low`: unmapped) so the onboarding panel
can show what is certain. `POST /{id}/accept` sets the mapping, saves it as a
tenant template for these headers once (deduplicated by header signature),
validates it, and — only for a caller with `admin` — approves and enqueues the
commit (`status: committing`). A caller with `write` alone stops at
`awaiting_approval`; an invalid mapping returns `invalid` with the validation.
The governance gate is unchanged: the accept route approves only where
`POST /{id}/approve` would.

### File-imports source

A file a tenant uploads is the tenant's own data. When `POST /v1/imports` names
no `source_id`, the import uses the tenant's file-imports source
(`tenant_file_imports:<tenant>`), governed by an `organization_system` grant
(contract basis, tenant-owned raw data) created once under the same per-source
claim the provider-account grants use. A tenant that revoked that grant is not
re-granted: its commits are denied by the Rights Authority.

## Validate & governance gate

`validation.py::validate_mapping` dry-runs the mapping against the uploaded rows
(no mutation): it applies each transform, checks required target fields are
present, and records **capped** per-row errors (`missing_column`,
`transform_failed`, `required_field_empty`, or a single structural
`invalid_mapping`). The result — `rows_total / rows_valid / rows_invalid`, the
capped error list, and `errors_truncated` — is persisted.

Governance: when a mapping targets a governance-sensitive primitive
(`identifier`, `governance_fact`) or a source column profiled as
`pii` / `identifier` / `secret` / `governance`, the session moves to
`review_required` instead of `validated`. Approval (`POST /{id}/approve`)
requires the `admin` permission **and** a passing validation — a
governance-sensitive import cannot slip to `approved` without both.

## Commit / replay / rollback

`services/api/ingestion/imports/commit.py` — the mutation half. An **approved** import is
staged, with lineage, into two durable places:

- **Bronze** (`BronzeRepository("tenant_import")`): every source row is ingested
  immutably, tagged with the commit id (the Bronze `source_tag`). The source
  file bytes are never mutated.
- **The graph**: `entity` / `resource` / `identifier` primitives become upserted
  vertices (idempotent); `relationship` and identifier→entity become edges, each
  carrying `import_commit_id` as a lineage property. Every edge created is
  recorded on the commit row, and edge creation is existence-checked so a
  re-stage adds no duplicates.

| Route | Purpose |
|---|---|
| `POST /v1/imports/{id}/graph-preview` | non-mutating: the vertices/edges a commit would produce |
| `POST /v1/imports/{id}/commit` | enqueue the durable `import.commit` job (must be approved) |
| `POST /v1/imports/{id}/replay` | re-stage under a fresh commit (revokes the prior live commit first) |
| `POST /v1/imports/{id}/rollback` | revoke the commit's edges + delete its Bronze rows (admin) |
| `GET /v1/imports/{id}/commits` | the import's commit history |

- The commit runs on the **durable jobs platform** (`import.commit` /
  `import.replay` handlers) — retryable, leased, audited — and records real
  counts; a partial failure yields `partially_committed`, never a silent success.
- **Rollback** soft-revokes the commit's graph edges (`GraphClient.revoke_edge`)
  and deletes its Bronze rows (`rollback_by_source_tag`) using the authenticated
  tenant and the commit's source tag. Same-tag rows owned by another tenant are
  excluded. A rollback with more than 10,000 matching Bronze rows fails closed
  before graph or Bronze mutation. This is still a hard delete, not a durable
  revocation or erasure receipt. Upserted vertices
  persist — the graph client exposes no vertex delete and a vertex may be shared;
  revoking the edges disconnects the import's contribution. The source file is
  untouched, so a rolled-back import is fully re-committable via **replay**.

## Persistence

- `repositories/import_files.py` (migration `20260718_import_engine`) — the
  uploaded bytes in a direct-SQL `import_files` BYTEA table (32 MB hard cap,
  sha256, size, MIME), string-identical DDL to the migration (parity-tested),
  with an in-memory local fallback. `services/api/ingestion/imports/storage.py` wraps it
  behind an `ImportStorageAdapter` Protocol — the S3 seam.
- `repositories/imports_repo.py` — the session lifecycle plus schema, mapping
  (versioned), template, validation, and capped row-error records over
  BaseRepository-shaped JSONB tables. Every read is tenant-scoped: a lookup that
  resolves to another tenant's row raises `NotFoundError` rather than leaking it.

## Read/write surfaces

`services/api/ingestion/imports/routes.py`, mounted under `/v1/imports`:

| Route | Purpose |
|---|---|
| `POST /v1/imports` | create an import session |
| `GET /v1/imports` | list the tenant's imports |
| `GET /v1/imports/{id}` | session + files + schema/mapping/validation |
| `POST /v1/imports/{id}/files?filename=` | stream-upload a file (size-capped mid-stream) |
| `POST /v1/imports/{id}/analyze` | analyze uploaded files' schemas |
| `PUT /v1/imports/{id}/mapping` | set/validate a mapping (new version) |
| `POST /v1/imports/{id}/validate` | dry-run validate the latest mapping |
| `POST /v1/imports/{id}/approve` | approve for commit (admin; needs passing validation) |
| `POST /v1/imports/{id}/cancel` | cancel (terminal) |
| `GET /v1/imports/{id}/mapping/suggested?template=` | saved template or best starter mapping, per-column confidence |
| `POST /v1/imports/{id}/accept` | map + save template + validate; approve and commit for an admin |
| `GET /v1/imports/{id}/templates/suggest` | matching templates + drift |
| `POST /v1/imports/{id}/apply-template` | apply a template as the mapping |
| `GET/POST /v1/imports/templates`, `DELETE /v1/imports/templates/{id}` | template CRUD |

## Non-goals / limitations

- **Silver projection is deferred.** A commit stages Bronze (the immutable
  source) and the graph (the product surface) directly. A dedicated Silver
  `import_projector` (the analytical Bronze→Silver fan-out) is the next
  increment; the import's data is fully queryable in the graph today.
- **Vertices are not deleted on rollback** — the graph client exposes no vertex
  delete and a vertex may be shared across sources. Rollback revokes the import's
  edges (disconnecting its contribution) and deletes its Bronze rows.
- **No object store.** Files live in Postgres BYTEA (no shared object store
  exists); the `ImportStorageAdapter` Protocol is the seam an S3 implementation
  slots into without touching the service.
- **Validation is inline** (files are size-capped, so a full in-memory pass is
  honest and cheap); the commit runs on the durable jobs platform.
- **Archives / spreadsheets are rejected**, not parsed (`unsupported_format`) —
  no XLSX/Parquet/zip dependencies, and the zip-bomb class is eliminated.
- **A tenant-facing UI** (upload wizard, mapping editor, commit/rollback console)
  and Kyber cross-tenant import ops are a follow-on frontend PR.
