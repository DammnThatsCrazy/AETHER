---
title: Measurement Integrity Plane Source of Truth
slug: source-of-truth/measurement_integrity
section: reference
visibility: I
audience: [dev-senior]
status: stable
since_version: 0.1.0
source_files: [services/api/shared/measurement/value_states.py, services/api/shared/measurement/context.py, services/api/shared/measurement/contracts.py, services/api/shared/measurement/validators.py, services/api/shared/measurement/uncertainty.py, services/api/shared/measurement/registry.py, services/api/shared/measurement/compute.py, services/api/repositories/measurement_results_repo.py, services/api/journeys/measurement/routes/integrity.py, services/api/journeys/campaign/routes.py]
last_synced_commit: ae973059
---

# Measurement Integrity Plane

The Measurement Integrity Plane makes one guarantee enforceable: **no metric is
reported as a real number unless the data supports it.** A calculator returns
`(value | None, ValueState)` — never `0` on missing/insufficient inputs — and
every persisted result carries the state, its lineage, its sufficiency, and its
uncertainty. Corrections happen only through an auditable restatement.

## Value states

`shared/measurement/value_states.py` — every result is exactly one of:

| State | Meaning | `value` |
|---|---|---|
| `observed` | computed from sufficient real data | required (finite) |
| `estimated` | modeled / imputed | required (finite) |
| `insufficient_data` | below the metric's minimum sample | `None` |
| `not_applicable` | the metric does not apply to this context | `None` |
| `missing_inputs` | a required input was absent | `None` |
| `degraded` | computed with quality caveats | `None` |

`requires_value(state)` is True only for `observed` / `estimated`; the
`MeasurementResult` model enforces the invariant (a value present iff the state
allows one; `NaN`/`inf` and negative counts are rejected by `validate_value`).

## MeasurementContext

`context.py` — a frozen `MeasurementContext` (tenant, window, timezone,
attribution model, registry version) with a **deterministic** `context_hash()`.
The hash keys a result to exactly the conditions it was computed under, so the
same context always resolves to the same active result and a changed context is
a different result, never a silent overwrite.

## Registry & uncertainty

- `registry.py` — the in-code metric registry (`MetricDefinition`: name, version,
  unit, bounds, `min_sample`, `allows_probability`). `REGISTRY_VERSION` pins the
  contract a result is validated against. Surfaced at `GET /v1/measurement/definitions`.
- The registry (27 metrics) now includes the economic-360 set absorbed for
  `economic360`: `campaign_spend`, `campaign_roas`, `campaign_cac`,
  `campaign_ltv`, plus `gross_value`, `net_value`, `costs`, `margin`, `ltv`,
  `refunds`, `exposure`. Every economic360 `metricRef` resolves against
  `packages/shared/contracts/metric-registry.json` (parity-tested against the
  hand-authored `registry.py`); USD-safe value semantics live in `value.value`,
  never cross-currency sums.
- `uncertainty.py` — `wilson_interval` (proportions) and a seeded, deterministic
  `bootstrap_ci` (means). `probability`-named metrics are gated on the registry's
  `allows_probability`; an index is never silently relabeled a probability.
- `sufficiency.py` — `evaluate_sufficiency(sample_size, min_required)` maps a
  sample below the floor to `insufficient_data` rather than a fabricated value.

## Immutable persistence

`repositories/measurement_results_repo.py` + migration `20260716_measurement_integrity`:

- `measurement_results` — real columns + JSONB lineage/sufficiency/uncertainty;
  a partial unique index on `(tenant_id, metric_name, metric_version,
  context_hash) WHERE superseded_by IS NULL` guarantees one active result per
  context. `insert_result` **rejects** an active duplicate (integrity-first).
- **Supersession is the only mutation.** `supersede(...)` stamps the prior row's
  `superseded_by`, inserts the new active row, and writes a
  `measurement_restatements` record — atomically under Postgres. Prior rows are
  never deleted or edited, so every number's history is recoverable.
- `restatement_chain(...)` returns the ordered version chain for a metric+context.

The repo DDL string is identical to the migration (parity-tested), and the
migration keeps a single alembic head.

## Read surfaces

`services/api/journeys/measurement/routes/integrity.py` (mounted under `/v1/measurement`):

| Route | Returns |
|---|---|
| `GET /v1/measurement/definitions` | registry version + metric definitions |
| `GET /v1/measurement/results` | tenant-scoped results (active by default; `include_superseded` for history) |
| `GET /v1/measurement/results/{id}/explain` | value + value_state, lineage, sufficiency, uncertainty, definition, and the restatement chain |

All reads are tenant-scoped (`read` permission); cross-tenant lookups return
`None` / 404.

## Engine bridge (Campaign360 → plane)

`compute.py` is the honest-computation bridge the engine calculators use:
`rate_result(numerator, denominator, metric_name=…)` returns
`(value | None, ValueState, Uncertainty | None, sufficiency)` — a value below the
metric's sample floor is `insufficient_data` with `value=None` (never a bare 0),
no sample at all is `missing_inputs`, and a sufficient bounded proportion is
`observed` with a Wilson interval. `record_rate(repo, context, …)` persists the
result into the plane, idempotently (an active result for the same context is
returned unchanged, not re-inserted).

The Campaign360 gold materializer
(`services/api/journeys/measurement/engine/gold_materializer.py`) uses this to record the
tenant-day `conversion_rate` into the plane on every materialization. The gold
ClickHouse row keeps its typed float column for analytical compatibility; the
plane is the **integrity source of truth** — a `0.0` in gold is legacy
denormalization, while the plane reports `insufficient_data` when there are too
few clicks to trust a rate.

## Non-goals / limitations

- The metric registry is generated from `packages/shared/contracts/metric-registry.json`
  (`measurement-contract.ts` + `generated_registry.py` + a docs table, parity-tested
  against the hand-authored `registry.py`). Threading `MeasurementContext` through
  the remaining Campaign360 calculators (attribution credits, journey economics)
  beyond the tenant-day conversion rate is the next increment.
- Campaign overview and attribution reads extend the context with campaign ID
  and distinguish the requested run from sorted contributing run IDs. The
  legacy tenant-day fingerprint is unchanged. PostgreSQL overview reads share
  one read-only repeatable-read snapshot across spend, exposures and credits.
  The scope hash does not identify a database revision or prove provider coverage.
- `bootstrap_ci` is seeded for determinism; it is not a substitute for a
  calibrated model where one is required.
## Campaign360 communication rates

Campaign360 open, click, reply, and machine-event rates are registered metrics,
not ad hoc divisions. The communication-funnel route computes them through
`rate_result` and returns the value state, sample sufficiency, Wilson interval,
and lineage alongside each result. The tenant UI withholds the number when the
state is `missing_inputs` or `insufficient_data`; compatibility scalar fields
remain nullable for older clients. A zero is shown only when it is an observed
zero backed by the registry's minimum sample.

## Projection scope and correction identity

A projection invocation binds tenant, subject kind and ID, UTC window bounds,
timezone, knowledge time and valid time. The engine carries this scope into
its digest and checks scoped results before frame composition. The internal
stamp does not survive a wire round trip. Providers remain responsible for
reading the requested scope. The campaign model and attribution runs refine
the report scope separately.

Registered results must match their metric version, unit and numeric bounds.
A supplied sample must meet the minimum for a numeric result. Confidence
intervals must contain the value. Corrections preserve unit and context.
See the [restatement runbook](../../operations/runbooks/MEASUREMENT_RESTATEMENT.md)
for ordering late publications.
