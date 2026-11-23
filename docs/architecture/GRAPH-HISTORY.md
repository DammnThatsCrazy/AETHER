---
title: Graph History (L3)
slug: architecture/graph-history
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: "0.1.0"
source_files:
  - services/api/graph/temporal360/history_replay.py
  - services/api/graph/temporal360/parity.py
  - services/api/repositories/graph_mutation_ledger.py
canonical_owner: backend@aether
estimated_read_minutes: 7
toc_depth: 2
---

# Graph History (L3)

L3 owns historical truth for the governed graph. Every governed write goes
through `GraphMutationGateway`, which appends one row to the mutation ledger
(`graph_mutation_ledger`) and one version to `graph_fact_versions`.
`GraphHistoryReplay` reconstructs past states from those two tables. Temporal
360 and every other 360 read history from it; none keeps its own history.

## Two axes

| Axis | Columns | Meaning |
|---|---|---|
| Valid time | `valid_from`, `valid_to` | When the fact held in the world, according to its source |
| Knowledge time | `recorded_at`, `superseded_at` | When Aether learned the fact, and when a later row replaced it |

The ledger is append-only, so knowledge time only moves forward.

- **KNOWN_THEN(τ)** replays every row with `recorded_at <= τ`, in ledger
  order. It answers "what did Aether know at τ?". A row recorded after τ never
  changes the answer, even when its `valid_from` is earlier.
- **KNOWN_NOW** replays the full ledger.

Replay works on knowledge time. Valid time is stored on every version. A
reconstruction exposes it per event (`SubjectEvent.valid_from`), but valid time
never filters a reconstruction.

## Change semantics

| Change | How it is written | What history shows |
|---|---|---|
| Supersession | A new node version closes the open version (`valid_to` = new `valid_from`, `superseded_at` = new `recorded_at`) | KNOWN_THEN before the change shows the old version; `corrections_between` lists the vertex as changed |
| Correction | A later row that replaces a wrong value. It is never an in-place edit | The same as supersession. The earlier answer stays reproducible, and the correction surfaces as a change |
| Retraction | `edge_tombstoned` / `edge_expired` (soft revoke), or `node_tombstoned` | The edge stays in the canonical list, flagged `revoked`; live topology drops it |
| Late arrival / backfill | `recorded_at` = when Aether wrote it; `valid_from` = the source time | It is visible only to KNOWN_THEN at or after its `recorded_at`. "Reconstructed now" includes it; "known then" does not |
| Erasure | `node_tombstoned` / `edge_tombstoned` with `reason_code = dsr_erasure` | **Structure only** (below) |

## Erasure: structure only

A data-subject erasure tombstones the subject's own vertices and revokes their
edges, each with reason `dsr_erasure`. The earlier rows stay in the ledger,
which is the preserved audit trail. Every reconstruction, KNOWN_THEN and
KNOWN_NOW alike, then serves those aggregates as structure only:

- An erased vertex or edge keeps its id, type, endpoints, times and structural
  properties (`STRUCTURAL_PROPERTIES`). Its personal payload is removed and the
  vertex or edge is marked `redacted: structure_only`.
- A subject timeline keeps every event and the names of the properties that
  changed. Since-erased values read `[erased]`.
- `KnownState.redaction` / `SubjectHistory.redaction` count what was hidden.
- The erasure index (`list_erasure_records`) is always complete. It pages to
  the end with no row ceiling, so the reconstruction limit never limits privacy.
- The subject tombstone and erasure edge revocations are ledgered in every
  gateway mode, and the tombstone row is verified (the plane retries otherwise).

### Digests

- `integrity_digest` is the sha256 over the raw ledger state. An erasure never
  changes it, so parity and replay verification stay stable.
- `state.digest` / `SubjectHistory.digest` cover the served view. They equal
  the integrity digest unless something was hidden.

## Completeness

A reconstruction reads up to 100,000 ledger rows (`_KNOWN_NOW_LIMIT`). Before
C2, KNOWN_THEN read only the ledger's default page of 1,000 rows and dropped
everything after it without saying so. `KnownState.truncated` now reports when
the ceiling is reached.

## Parity and readiness

`verify_history_parity(tenant)` (internal job `graph.history_parity`) replays
the tenant's ledger and compares it with the live projected graph
(`current_graph_digest`). It also checks that replaying twice, and replaying
through `GraphHistoryReplay`, gives one digest. Each run records a
`graph_checkpoints` row with scope `history_parity`. Anything written around the
gateway, or before shadow mode, breaks parity. That is why parity is measured on
a tenant whose whole history was written in shadow.

`scripts/production_status.py` reports `historical_reconstruction_ready` only
when all four conditions hold:

1. No direct graph writers.
2. The production gateway mode is `enforce`.
3. Parity is verified.
4. The digest is verified.

Conditions 3 and 4 come from `config/release/evidence/graph_history_parity.json`,
which a staging run writes. Staging runs in `shadow`; production stays `off`.

## Replay cost

Measured by `scripts/benchmark_graph_replay.py` (pure replay, no database):

| Mutations | Seconds | Rows/s | Peak memory |
|---:|---:|---:|---:|
| 1,000 | 0.02 | ~54k | 0.5 MiB |
| 10,000 | 0.15 | ~67k | 4.8 MiB |
| 100,000 | 1.9 | ~52k | 46 MiB |
| 1,000,000 | 23.7 | ~42k | 461 MiB |

Replay used to scan every edge on each revocation, which made it O(n²): 100k
mutations took 6.9s. It now uses an edge-key index. Interactive reads are
practical up to roughly 100k mutations per tenant. Tenants beyond that need
checkpoint materialization: replay from a stored checkpoint state, not from row
zero.
