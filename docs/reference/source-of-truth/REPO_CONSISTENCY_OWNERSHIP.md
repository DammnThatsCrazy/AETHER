---
title: Repo Consistency Ownership
slug: source-of-truth/repo-consistency-ownership
section: reference
visibility: I
audience: [dev-senior, ops, architect]
status: stable
since_version: 0.1.0
source_files: [docs/reference/source-of-truth/repo_consistency_ownership.json, scripts/validate_consistency_ownership.py, scripts/repo_doctor.py]
canonical_owner: platform@aether
estimated_read_minutes: 5
toc_depth: 3
---

# Repo Consistency Ownership

AETHER treats docs, generated docs, contracts, SDK exports, TypeScript declarations, and version metadata as release-contract surfaces. Source changes must move with their derived surfaces in the same PR.

The machine-readable owner map is `docs/reference/source-of-truth/repo_consistency_ownership.json`. `scripts/validate_consistency_ownership.py` reads that map and is run by `scripts/repo_doctor.py`.

## Verification authority cutover

Normal pull requests have one blocking authority: `.github/workflows/ci.yml`
publishes the stable `ci / verdict` status once the PR is non-draft (it starts at
`ready_for_review` and reruns on every new head SHA). Draft pushes are an
accumulation phase and run nothing. It runs the always-on control gates, the
suites and checks selected by `scripts/ci_select.py`, and the selected builds.
The older `verification / disposition` workflow (`repo-consistency.yml`) was
deleted in the CI V2 cutover; `scripts/verification_disposition.py` remains the
local equivalent. The legacy `make ci-check` PR execution was
retired after the representative observation window; the command remains available
for local, trusted-main, nightly, and release evidence but is not part of the PR
disposition or branch-protection decision.

`.github/workflows/repo-health.yml` is not a second PR authority. Its PR docs and size
signals are advisory; a bounded contract/impact/durable-integration job runs after
merges to `main`, while broad repository regression runs nightly or on explicit
dispatch. `make release-gate` is release-candidate validation and is not triggered by
ordinary pull requests. Unknown executable paths fail closed into the integration lane
until they are registered.

## Required source-to-derived ownership

| Source change | Required derived/check surfaces |
| --- | --- |
| `pyproject.toml` version | all package versions, docs version metadata, generated docs |
| backend route added/changed | generated API docs, route index, contract validation, frontend/client types if applicable |
| event schema changed | contract docs, SDK types, validation fixtures, generated docs |
| contract governance docs changed | this md, `packages/contracts/VERSION_POLICY.md`, `packages/contracts/README.md` |
| event field-trust/authority + semantic-level/trust-boundary metadata or its generator/gate changed | regenerated TS/Python field-trust + semantic-boundary twins, `python scripts/generate_contracts.py --check`, field-trust + semantic-boundary parity gate, boundary tests |
| consent/tenant/auth behavior changed | source-linked docs, contract validation, tests |
| SDK public method changed | package exports, `src/index.ts`, declaration output, SDK release alignment |
| package public type changed | barrel exports, TypeScript build, declaration files |
| Profile 360 route/model changed | docs, frontend types, tests, Kyber-adjacent surfaces if applicable |
| Kyber operator route/model changed | docs, frontend types, tests, operator docs |
| generated docs source changed | `docs/_generated/`, `docs/REPO-INDEX.md`, `docs/AUTOMATION.md` |
| docs source-linked content changed | frontmatter validation, drift validation, reviewed sync stamp |
| durable jobs platform changed | `JOBS_PLATFORM.md` review/restamp, generated docs, jobs tests |
| tenant import engine changed | imports contract twin, `IMPORT_FAILURES.md`, generated docs, import tests |
| data exchange plane changed | data-exchange contract twin (`packages/shared/data-exchange.ts`), `DATA_EXCHANGE_PHASES.md` plan, this ownership doc, generated docs, data exchange parity/tests |
| measurement integrity plane changed | metric registry contract (TS/Py/doc mirrors), `MEASUREMENT_RESTATEMENT.md`, measurement tests |
| computation substrate changed | `config/computation_inventory.yaml`, `COMPUTATION_SUBSTRATE.md`, regenerated registry twin, substrate tests |
| intelligence projection architecture changed | generated projection artifacts (TS/Py/doc mirrors), SOT docs, `REPO-INDEX.md`/`AUTOMATION.md`, `packages/shared/index.ts`, projection tests |
| relationship spine registry changed | generated relationship predicate/motif twins (TS/Py/doc mirrors), barrel exports, parity tests |
| observation envelope (Envelope B) model/registry/twin/adoption changed | Envelope-B field registry ↔ pydantic runtime model ↔ passive TS twin lock-step (parity test), observation-envelope unit tests, SOT + alignment docs |
| universal ingress adapter registry / gateway (WS-B1) changed | `services/api/ingestion/ingestion/adapters/**` registry ↔ `services/api/ingestion/ingestion/gateway.py` ↔ Envelope-B vocabulary/registry ↔ Contract Spine canonical types/families consistent; ingress-adapter-registry + gateway unit tests, SOT + alignment docs |
| ingestion replay + consumption normalization-spine convergence (WS-B4/B5) changed | replay runner + Kyber replay operator routes + `services/api/ingestion/ingestion/spine.py` ↔ `IngestReplayConfig`/`NormalizationSpineConfig` flag blocks and env examples ↔ the consumers that read through the spine (`workers.py` Bronze-writer replay-skip/original-time logic, semantic_intelligence + resolution consumers); `tests/unit/observation` (ingest-replay / replay-adapter / normalization-spine / replay-route-mount), SOT + alignment docs |
| native iOS/Android event-type + consent-purpose regions changed (generator emitter, parity gate, or the region files) | regenerated `Aether.swift` / `Aether.kt` marker regions, `generate_contracts.py --check`, mobile-event key, primary-purpose and multi-purpose parity gate, `test_mobile_event_parity.py` + `test_native_event_codegen.py`, SOT docs |
| workflow/check command changed | Makefile, finalization-triggered workflows, docs, repo_doctor/cadence tests |
| deprecated legacy ingestion/data-lake tree mutated (do-not-extend) | program acknowledgment docs (`docs/productization/sdk-universal-ingestion-alignment/**`), this md, canonical-ingestion-trees gate (`scripts/validate_canonical_ingestion_trees.py`) |
| Aether/Kyber production data source changed | `scripts/validate_frontend_data_truth.py` source guardrail and explicit production-bundle scan |
| deployment profile / Terraform topology changed | per-profile plan tests, plan-policy and cost-model gates, plan fixtures, delivery-topology validator, profile docs |

## Deployment profile ownership

A change under `infra/aws/terraform/**`, or to
`config/deployment_profiles.yaml`, `config/runtime_deployment.yaml`,
`config/terraform_resource_contracts.yaml` or `config/aws_price_book.yaml`, is a
change to the **shape of the plan that would be applied**. The profile selector
drives real Terraform module cardinality, so editing any of these can silently
add a forbidden resource, change ECS service cardinality, or move the fixed
monthly cost past its ceiling.

The `deployment_profiles` category therefore requires these commands to move
with the source:

| Command | What it protects |
| --- | --- |
| `make test-terraform-profiles` | `terraform validate` plus the provider-mocked per-profile plan tests, asserting the planned module graph rather than the locals that produced it |
| `make validate-terraform-profile-policy` | a real `terraform show -json` checked against `config/terraform_resource_contracts.yaml` — forbidden resources at zero, required resources present, cardinality and network mode matching the profile |
| `make validate-cost-model` | the numeric budget: fixed baseline against the profile's target and hard ceiling, priced from the pinned `config/aws_price_book.yaml`, fail-closed on any unpriceable fixed resource |
| `make validate-delivery-topology` | every worker role owned by exactly one service in every profile, immutable image digests, no mutable `latest`, no default-to-production |
| `make test-runtime-topology` | execution-group packing — the consolidated lean/staging task and the dedicated scale/enterprise services |

Regenerate a stale plan fixture under `tests/fixtures/terraform_plans/` rather
than relaxing an assertion; those fixtures are the only evidence these gates
have in the absence of AWS credentials.

## Single-owner generated docs rule

`docs/REPO-INDEX.md` and `docs/AUTOMATION.md` are owned only by `scripts/sync_docs.py`. They must not be stamped by source-linked drift tooling, and contributors must not hand-edit them. `docs/_generated/` is owned by `scripts/docs_extract/run_all.py` and the extractors under `scripts/docs_extract/`.

## Required local preflight

During implementation, keep the PR in draft and use only focused local checks
for feedback. After integrating the blueprint, reviewing and remediating gaps,
and updating required docs and derived surfaces, finalize the PR once. Then:

1. If docs, generator inputs, or contract inputs changed, run `make docs-generate`.
2. Review source-linked docs and run `make docs-generate-changed DOCS_CHANGED="docs/a.md docs/b.md"` only for the reviewed pages. The allowlist rejects untracked or unlinked paths.
3. Run `make verification-disposition BASE=<ref> EXECUTE=1` once as the normal PR authority.
4. Commit all generated docs and sync outputs.
5. Do not hand-edit generated docs.
6. Do not bypass TypeScript/package export failures.
7. If backend routes, schemas, contracts, SDK public types, Profile 360, or Kyber surfaces changed, update the required ownership-map surfaces.
8. Run `make ci-check` for broad local, trusted-main, nightly, or release evidence; it is not a second blocking normal-PR authority.
9. PR is not complete until the verification disposition passes.

The full repo-doctor path runs `python scripts/validate_frontend_data_truth.py`
before frontend builds, then runs the validator with `--build-bundles` to build
Aether and Kyber using explicit production configuration and inspect emitted
artifacts. The test-only allowlist is limited to dedicated test directories and
`*.test.*`, `*.spec.*`, and `*.stories.*` files; production `src/mocks` and
`src/fixtures` directories are always violations.
