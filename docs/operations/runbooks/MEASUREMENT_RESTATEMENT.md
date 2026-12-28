---
title: Runbook — Measurement Restatement
slug: runbooks/measurement-restatement
section: operations
visibility: I
audience: [ops, dev-senior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 5
toc_depth: 2
source_files: [services/api/repositories/measurement_results_repo.py, services/api/shared/measurement/restatement.py, services/api/shared/measurement/compute.py, services/api/journeys/measurement/routes/integrity.py, services/api/journeys/traffic/repair.py]
source_hashes:
  "services/api/journeys/measurement/routes/integrity.py": "sha256:a0b5704ca62eb3b7fd7bf9e066559c228ecbdc772c16967627713ab690cb6a47"
  "services/api/journeys/traffic/repair.py": "sha256:309a31315d07945083aa693341cff37b4fe5cefbc71592925c38ad818acfab68"
  "services/api/repositories/measurement_results_repo.py": "sha256:7eec7ba8ce24178fab18c6f602886c0501cb71356580a67cb7d140e7448b556e"
  "services/api/shared/measurement/compute.py": "sha256:002383ed31f59c16d379edebc94ff0d2e1bc635b61e94bdd1e865bf5879394f6"
  "services/api/shared/measurement/restatement.py": "sha256:415139c2537dbaefec02763cf4f03816dce589e55ada001a21162e30a50451c9"
---

# Runbook — Measurement Restatement

Correct a published measurement result **without ever editing or deleting the
original**. A measurement result is immutable; the only sanctioned change is a
*restatement* — the prior row is stamped `superseded_by`, a fresh active row
takes its place, and an audit record links them. Every number's full history
stays recoverable.

## When a restatement is warranted

- Late-arriving data changes a computed value (e.g. conversions that landed after
  the window closed).
- An input correction (a fixed spend feed, a corrected consent state).
- A metric-definition or attribution-model change that alters how a value is
  computed for a context.

Do **not** restate to "clean up" a value you dislike — restatements are audited
and every prior value remains visible via the explain surface.

## Before you restate

1. **Identify the active result.** `GET /v1/measurement/results?metric_name=…`
   (tenant-scoped, active by default) → find the result id.
2. **Read its derivation.** `GET /v1/measurement/results/{id}/explain` → value +
   `value_state`, lineage, sufficiency, uncertainty, and the current restatement
   chain. Confirm the value is genuinely wrong (not merely `insufficient_data`,
   which is the honest state for a below-floor sample — that is not a defect).
   A rate whose inputs fall outside `[0, 1]` (more conversions than eligible
   events) is `degraded` with no value. Fractional attributed counts are kept
   as computed, not truncated, and get no Wilson interval (it needs integral
   counts). Check the source counts before restating. A sufficient sample
   with zero successes or all successes is a valid observation. Its Wilson
   interval includes the exact endpoint of 0 or 1 respectively.

## Perform the restatement

Restatements go through the repository's `supersede(...)`
(`repositories/measurement_results_repo.py`), which is atomic under Postgres:

1. Build the new `MeasurementResult` for the **same** `(tenant, metric_name,
   metric_version, context_hash)` — same context, corrected value + `value_state`
   (never a bare `0` on missing data; use `insufficient_data`/`missing_inputs`
   with `value=None` when that is the truth).
2. `supersede(tenant_id, prior_result_id, new_record, reason=…)` stamps the prior
   row's `superseded_by`, inserts the new active row, and writes a
   `measurement_restatements` record (`build_restatement`) with the human reason.
   A partial unique index guarantees exactly one active result per context, so a
   concurrent double-restate fails closed rather than forking history.
3. A `MEASUREMENT_RESTATED` event is emitted for downstream recompute/audit.

## Verify

- `GET /v1/measurement/results/{id}/explain` on the **new** result → its
  `restatement_chain` shows ≥2 entries (prior → new) and `superseded` is true on
  the old one. The prior value is still readable with `include_superseded=true`.
- Confirm the new `value_state` is honest: `observed`/`estimated` only when the
  data supports a number; otherwise a value-less state.

## Source-classification repair

The Kyber source-classification repair job is an approved restatement producer.
After it appends corrected touchpoint classifications, it forces new journey
versions and attribution runs, expands the materialization window to include
every affected canonical conversion date, and passes a classifier-versioned
reason into Gold materialization. Existing results remain in the restatement
chain; the repaired values become the active publication.

Do not run Gold materialization alone for a source correction. That would
publish values derived from stale journeys or attribution credits. Use the
Kyber repair endpoint so classification, journey rebuild, attribution
recompute, and restatement occur in that order.

## Do NOT

- Edit or delete a `measurement_results` row directly — it breaks the audit chain
  and the active-result uniqueness invariant. Always go through `supersede`.
- Restate to force a value the data does not support. `insufficient_data` and
  `missing_inputs` are correct outcomes, not bugs — surfacing them honestly is the
  point of the Measurement Integrity Plane.

## Escalation

If `supersede` raises `ConflictError` ("already superseded") you lost a race —
re-read the now-active result and restate from it. If the chain looks
inconsistent (two active rows for one context, which the index should prevent),
capture the `measurement_results` + `measurement_restatements` rows for the
context and escalate to `platform@aether`; do not hand-edit rows.

## Replaying ordered publications

Keep tenant, metric, version, unit and context hash fixed. Supply a new
result ID and a reason. For versioned publications, record the zoned source
revision instant in `lineage.source_revision_at`. It identifies the complete
publication and may be later than the underlying event. Once present, every
replacement must advance it strictly. The repository compares instants under
the prior row lock. A replay, older revision or missing revision leaves the
active version unchanged. Verify the active ID and restatement chain after
a retry because the best-effort rate writer can return the existing row.
