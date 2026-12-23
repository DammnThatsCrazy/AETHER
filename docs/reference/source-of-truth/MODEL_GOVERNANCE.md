---
title: Model Governance
slug: source-of-truth/model_governance
section: reference
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
source_files: [services/api/intelligence/model_governance/consent_purposes.py, services/api/intelligence/model_governance/contracts.py, services/api/intelligence/model_governance/policy.py, services/api/intelligence/model_governance/training_gate.py, services/api/intelligence/model_governance/inference_gate.py, services/api/intelligence/model_governance/repositories.py, services/api/intelligence/ml_serving/routes.py]
last_synced_commit: fabddb8
---

# Model Governance — Source of Truth

Consent-scoped admission of data into model **training** and consent-scoped,
audited model **inference**. Model training and serving are sensitive actions:
they are gated by the same canonical consent `PolicyDecision` engine
(`services/api/governance/policy`) as every other sensitive path, so their decisions land in the
same tamper-evident audit ledger and `/v1/audit` export.

Purpose semantics are never hardcoded — they are read from the canonical consent
registry (`packages/shared/contracts/consent-registry.json`) at runtime by
`services/api/intelligence/model_governance/consent_purposes.py`.

## Training-data admission (§3.5 / §3.10)

`TrainingDataGate` partitions candidate training records into **admitted** and
**quarantined** sets. A record is quarantined (fail-closed) when:

| Condition | Reason code |
|---|---|
| No declared source purpose (provenance-less) | `no_source_purpose` |
| Purpose whose `allowModelTraining` is false and has no opt-in path (`web3`, `credit`, `location`) | `purpose_forbids_training:<purpose>` |
| Purpose that needs a *separate* model-training opt-in the caller lacks (`financial_activity`, `economic_observability`, `cross_chain_observability`) | `separate_opt_in_required:<purpose>` |
| Purpose outside the model's declared `allowed_training_purposes` scope | `purpose_not_allowed_for_model:<purpose>` |
| Identity-derived label (`label_source == "identity_resolution"`) with no admissible source purpose (§3.10) | `identity_label_unconsented` |

Purposes carrying `modelTrainingPermission: separate_opt_in_required` are trainable
**only** when the caller passes the matching opt-in (`granted_training_opt_ins`),
regardless of the purpose's default `allowModelTraining` flag. Every decision
(admitted and quarantined) is persisted as durable provenance evidence
(`model_training_decisions`, tenant-scoped).

## Inference policy gate (§3.9)

`InferencePolicyGate.evaluate(...)` is invoked by the ML serving `predict` route
(`services/api/intelligence/ml_serving/routes.py`) immediately after canonical model resolution.
It **always** records a `serve_inference` consent `PolicyDecision` (the engine
persists these unconditionally), and returns an `InferenceGateResult`.

Enforcement precedence (`policy.inference_enforcement`):

1. the model registry's `fail_closed_required` flag: such a model always
   enforces, and no caller argument, flag or entitlement lowers it;
2. explicit caller `enforce=` override;
3. `ML_INFERENCE_POLICY_ENFORCE=true` process env (operator switch; it can only
   raise enforcement).

Default for other models is **evidence-only**, so enabling the gate never breaks
live inference before subject-consent plumbing is complete end-to-end. In that
mode a missing consent is still recorded as a denied decision, and the result's
`allowed` is false. A tenant fence blocks in every mode. The whole order is in
`policy_precedence` in `config/governance_domains.yaml` and is tested by
`tests/unit/test_policy_precedence.py`. When enforced and the
subject is missing a required purpose, the route returns `403` and increments
`ml_inference_consent_denied`. The `policy_decision_id` is echoed on the
prediction response for traceability.

When the route persists an explicit Profile360 future-state prediction, the
writer requires the authenticated inference actor to match the actor on that
exact tenant-scoped policy decision. This binds the output to its recorded
inference request; it does not verify model calibration or observed outcomes.

For Profile360 outcome adjudication, the Silver ingestion worker selects the
server-owned adjudication policy version. The truth recorder resolves the exact
tenant prediction and verifies its persisted inference-policy evidence before
recording an outcome claim. Event properties cannot supply an allowed policy
state, and an outcome observation remains a derived claim rather than proof of
prediction correctness. PostgreSQL readers decode both `metrics` and
`sample_refs` when those JSONB values arrive as encoded strings; evaluation
sample references remain persisted provenance for the recorded evaluation.

Required serving purposes are resolved from the ML registry governance metadata
(`ModelEntry.required_inference_purposes` — the serving scope, distinct from the
training scope `ModelEntry.allowed_training_purposes`) via
`services/api/intelligence/model_governance/policy.py`. There is no static fallback: a model that
is unknown to the registry, or that declares no inference purposes, is denied
serving outright (`inference_denied:no_declared_inference_purposes`), with a
single auditable evidence decision recorded. Purpose declarations are validated
against the canonical consent registry by
`scripts/validate_model_consent_purposes.py`.

## Gates

- `scripts/validate_model_governance.py` — backend enforcement surface: the
  gates exist, reuse the consent engine, and are wired into the predict route.
- `scripts/validate_ml_registry.py` — the ML registry's per-model governance
  metadata (sensitivity tier, promotion requirements, model/dataset cards).

Both run in `make ci-check` via `scripts/repo_doctor.py`.
