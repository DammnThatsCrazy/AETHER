---
title: Data Licensing and Entitlements
slug: productization/economic-interoperability-intelligence/data-licensing-and-entitlements
section: operations
visibility: I
audience: [architect, ops, buyer]
status: stable
since_version: 0.1.0
source_files: [services/api/shared/plans/service_catalog.py, services/api/billing/billing/revops.py]
canonical_owner: platform@aether
source_hashes:
  "services/api/billing/billing/revops.py": "sha256:10e3581931426a9c69481717f79278829413fc9a1aeeb362c553646b6a6947ed"
  "services/api/shared/plans/service_catalog.py": "sha256:9c219b76d41c52f8691d2ed11f888c91f051768a58933174e0852d1741519a15"
---

# Data Licensing and Entitlements

## Plans

Three `ServiceDefinition` rows in `shared/plans/service_catalog.py` cover
`/v1/stablecoins/*`, `/v1/derivatives/runtime/*`, `/v1/interoperability/*` with
plan access mirroring the existing premium-vertical pattern.

## Metering

Nine canonical meters (validated by `scripts/validate_meter_names.py`
against `MeteringEventType`):
`stablecoin_observation_ingested`, `stablecoin_flow_materialized`,
`derivatives_event_ingested`, `derivatives_reconciliation_run`,
`derivatives_stream_gap_detected`, `interop_observation_ingested`,
`interop_message_correlated`, `interop_reconciliation_run`,
`payment_rail_observation_ingested`.
Emission is best-effort at intake/materialization/run sites and never
blocks the request path — the payment-rail and stablecoin observation
meters are default-off, accept-then-meter, and fail-open (a metering-store
failure is swallowed and never rejects or drops the observation).

Propagation lens runs record `propagation_run_computed` (one usage event per
computed run, subject summary or recompute, keyed on the run id). It is a
separate dimension from the nine economic meters above, and a run requires the
tenant's `derivatives.enabled` entitlement.

AI visibility probe runs (WO-16, ADR-013) record `ai_visibility_probe_answer`
(one per live engine answer), `ai_visibility_serp_lookup` (one per Google AI
Overviews SERP lookup), `ai_visibility_source_lookup` (one per paid call when a
tenant pulls an Aether-funded source, SerpAPI or DataForSEO) and
`ai_visibility_harness_run`. They are a separate
dimension from the economic meters, a run requires the tenant's
`ai_visibility.enabled` entitlement, and per-run and monthly answer and spend
caps refuse a run before any engine is called. Fixture answers are never
metered.

Work evidence (WO-17, ADR-014) records `work_evidence_case`: one usage event per
evaluated case revision, keyed on the case and revision, so re-evaluating the
same revision is never billed twice. It is a separate dimension from the
economic meters, evaluation requires the tenant's `work_evidence.enabled`
entitlement, and a monthly case allowance refuses evaluation before anything is
stored. Keeping an agent economics result records `agent_economics_snapshot` once
per kept result, under the same entitlement. Reading, exporting and trying a
scenario are not metered.

Access Kit interaction accounting is a separate, visibility-only dimension
(`access_interaction`). It is explicitly non-billable until a pricing contract
is approved and does not change these nine economic meters or invoice charges.

## Licensing constraints

- Provider-derived data (venue snapshots, RPC logs) is observed under
  the tenant's own credentials; Aether does not resell raw provider
  feeds.
- No economic observation feeds model training
  (consent registry + gold `model_training_eligible = 0`).
- Exports go through the existing export/audit machinery and the
  `*:export` permissions.
