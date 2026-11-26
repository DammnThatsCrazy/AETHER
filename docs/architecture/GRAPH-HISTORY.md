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
  - services/api/graph/temporal360/enforcement.py
  - services/api/graph/temporal360/history_checkpoints.py
  - services/api/graph/temporal360/history_health.py
  - services/api/graph/temporal360/kyber_routes.py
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

Replay works on knowledge time. Valid time is stored on every version and
exposed per event (`SubjectEvent.valid_from`).

**Valid-time selection.** `GraphHistoryReplay.valid_as_of(tenant, valid_at,
known_at=None)` answers "what held in the world at *v*, as Aether knew it at
τ?" (τ omitted means now). Knowledge time selects the rows (the prefix closed
at τ). Valid time then selects and orders them:

- A row is in effect from its `valid_from`, falling back to `recorded_at` when
  the source gave no world time.
- Rows that take effect after *v* are excluded and counted in
  `future_valid_rows`, even when Aether already knew about them.
- An asserting row (`node_created`, `node_versioned`, `node_restored`,
  `edge_created`, `edge_versioned`) whose own `valid_to` is at or before *v*
  had stopped holding and is skipped.
- Rows apply in valid-time order, with ledger order breaking ties. A
  late-arriving backfill therefore lands where it held in the world.

`subject_history(..., valid_at=)` applies the same selection to one subject.
Projection and frame requests carry an optional `validAt` (zoned ISO-8601),
which Temporal 360 passes to both of its reads, so a comparison holds the world
instant fixed and varies only what Aether knew. Erasure redaction applies
unchanged.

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
2. Enforce is active: the production gateway mode is `enforce`, or it is
   `shadow` with auto-enforcement on and parity verified.
3. Parity is verified.
4. The digest is verified.

Conditions 3 and 4 come from `config/release/evidence/graph_history_parity.json`,
which a staging run writes. Staging runs in `shadow`; production stays `off`
until staging records that evidence.

**Automatic enforcement.** While the global mode is `shadow`, a passing
`graph.history_parity` run promotes that tenant: parity verified, digest
verified, and the ledger read without truncation
(`graph/temporal360/enforcement.py`, table `graph_gateway_promotions`). The
gateway then writes that tenant through `enforce`. Promotions are read through a
60-second in-process cache. If the lookup fails, the write keeps its shadow
behaviour. A later failed run does not demote a promoted tenant. It is recorded
as `last_parity_failed` for operators, because a mismatch after promotion means
something wrote around the gateway. `AETHER_MUTATION_GATEWAY_AUTO_ENFORCE`
(default on) turns auto-enforcement off.

## Operator view (Kyber)

Every `graph.history_parity` run, passing or failing, also writes the tenant's
latest result to `graph_history_parity_status` (one row per tenant:
ledger rows, last offset, both digests, parity / digest verified, truncated,
`passed`, `runs`, `consecutive_failures`, `promoted`). A run passes only when
parity and digest both verify and the ledger was read without truncation. So a
tenant that fails before it was ever promoted is still visible, with why.

`graph/temporal360/history_health.py` combines that row with the gateway
promotion and the checkpoint descriptors:

- **Tenant health:** the gateway (global mode, the tenant's effective mode,
  whether auto-enforce is on), the last parity run, the promotion, the
  checkpoints newest first, and `ready`. `ready` is true only when the
  effective mode is `enforce` and the last run passed. `blocking` names what
  stands in the way: `gateway_<mode>`, `no_parity_run`, `last_parity_failed` or
  `parity_truncated`. A checkpoint read failure is reported as
  `checkpoint_read_error`, not hidden.
- **Fleet:** every tenant with a run or a promotion. Tenants that failed after
  promotion come first, then the other failing ones. Totals count tenants,
  promoted, failing and failed after promotion.

Kyber serves these at `/v1/kyber/graph-history` (operator only: fleet, tenant
health, and `POST .../parity` to queue a run) on the Graph History page. Nothing
here reads graph payloads; it reports digests, counts and states.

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

**Checkpoints.** `graph/temporal360/history_checkpoints.py` stores the raw
replay state after a ledger prefix (offset, `recorded_through`, row count,
digest) through the storage manager (resource `graph_history_checkpoints`,
zstd; descriptor rows in the `graph_history_checkpoints` table, eight kept per
tenant):

- **Writing.** The internal job `graph.history_checkpoint` writes one when
  50,000 rows (configurable) have accumulated since the last.
- **Reading.** A whole-tenant KNOWN_THEN read at τ resumes from the newest
  checkpoint with `recorded_through <= τ`, then replays only the rows after its
  offset that were recorded by τ. So a row written out of order still counts,
  and the result is digest-identical to a full replay (tested).
- **Validation.** On load the state digest is recomputed; a mismatch discards
  the checkpoint and replay runs in full. With externalization off, saving is a
  no-op.
- **Erasure.** A checkpoint holds raw payloads, like the rows it summarizes,
  and serving still applies structure-only redaction. Every tenant erasure
  deletes all of that tenant's checkpoints (graph edges plane,
  `graph_history_checkpoints_deleted`), so no stored snapshot outlives an
  erasure.
