---
title: CI/CD Pipeline — Stages, Gates & SDK Release
slug: operations/cicd
section: operations
visibility: I
audience: [ops, dev-senior, architect]
status: stable
since_version: "0.1.0"
source_files:
  - infra/cicd/aether-cicd/README.md
  - infra/cicd/aether-cicd/main.py
  - infra/cicd/aether-cicd/stages/
  - infra/cicd/aether-cicd/quality_gates/
  - .github/workflows/
  - config/delivery_workflow_authority.yaml
  - scripts/release/verify_effective_staging_apply_policy.py
  - scripts/release/reconcile_staging_plan_role.py
  - scripts/release/check_staging_lane_contract.py
  - scripts/release/check_staging_runtime_iam.py
  - config/staging_apply_iam_policy.yaml
  - infra/aws/terraform/modules/secrets/main.tf
  - infra/aws/terraform/modules/ecr/main.tf
  - infra/aws/terraform/modules/aurora/main.tf
  - infra/aws/terraform/modules/kms_credentials/main.tf
canonical_owner: platform@aether
estimated_read_minutes: 15
toc_depth: 3
reviewed_source_commits:
  - commit: "c71ebc5cb"
    reason: "Reviewed Access Kit container workflow cadence: pull requests build on ready_for_review, with explicit dispatch and development/main push lanes for targeted or post-landing builds; no staging wake or deployment is added."
  - {'commit': 'ddb2934b', 'reason': 'Reviewed ddb2934b: staging can own the Access Kit MCP under the wake/sleep lifecycle (customer_services.access-mcp, fixed count times staging_state, no autoscaling target, exact inventory, image check, plan policy, apply IAM roles, staging publish target); the Access Kit MCP staging statements here are updated.'}
  - {'commit': '03b42818', 'reason': 'Reviewed 03b42818: opt-in MCP host self-registration (enable_access_mcp_dcr, Auth0 DCR and CIMD with a read-only third-party default grant, MCP audience denies client credentials, domain-level DB connection only while on), its promotion input and pilot plan-policy allowance. Documents that describe the Access Kit MCP options are updated; the others need no change.'}
  - {'commit': '547276e8', 'reason': 'Reviewed f28b09f3..547276e8 (Codex review follow-ups on #882): expiring, releasable objective-repair lease; Profile360 value freshness bound to computed economic results and AI execution facts (conversions no longer advance it); full staging Access Kit MCP state carried through lifecycle wake/sleep plans with a stricter Terraform agreement guard; W3 leak check across slot states and admin key for reconciliation. Docs describing these behaviors are updated; the rest need no change.'}
  - {'commit': 'ce7513cd', 'reason': 'Reviewed ce7513cd: the staging wake-plan job installs PyYAML before the Access Kit MCP helper, and Profile360 economic freshness advances at the computed-results processing boundary (including unchanged re-materializations). No behavior described here changes; this document needs no other change.'}
  - {'commit': '1b75e2b8', 'reason': 'Merge of development (publish-sdk and repo-health workflow changes, reviewed upstream) with this PR''s pilot and remote staging plan changes; no further doc change.'}
  - {'commit': '2cc82835', 'reason': 'The legacy staging Aurora cluster now pins its live 16.13 release and ignores engine_version, matching the managed cluster rule these docs already describe.'}
  - {'commit': '36e2cf2b', 'reason': 'Access Kit scorecard text now records the passing hosted ci / verdict; staging planners read MCP inputs at the release commit; the W3 runbook seeds its tenants explicitly. Docs that name these were updated in the same change; others describe them generally and are unchanged.'}
  - {'commit': 'fb96b4e5', 'reason': 'Merge of development (owned domains and npm scope, reviewed upstream) with the Access Kit follow-ups; no further doc change.'}
  - {'commit': 'c540fc63', 'reason': 'Business-hours release lookup now filters on run conclusion instead of GitHub''s lagging status=success index; STAGING-WAKE-SLEEP documents it, CICD describes the workflow generally and is unchanged.'}
  - {'commit': '1c3ba0f1', 'reason': 'Merge of development (reviewed upstream) with the Access Kit follow-ups; no further doc change.'}
source_hashes:
  ".github/workflows/": "sha256:aaa31bbead61e0337f697f719b98276cd5c1e0d22588bdfabb34cf7ffd7c1510"
  "config/delivery_workflow_authority.yaml": "sha256:2412ea1ace2008760b340ce12d9922d2256d1ffa6daff9dbd96d04fb7c6acad8"
  "config/staging_apply_iam_policy.yaml": "sha256:14947d3137601d8680d855c035fa90bac3d461c57480d4355c68002f639f21bf"
  "infra/aws/terraform/modules/aurora/main.tf": "sha256:7f64eac565a8b41efd7fa7cdb76cfe09fc5e19e08cba5b6d7aa1a177d9bd81ba"
  "infra/aws/terraform/modules/ecr/main.tf": "sha256:f880cb8a6a4dfec313b115d89e6714906dcfcf3dc1cd4496945d7e86814d6407"
  "infra/aws/terraform/modules/kms_credentials/main.tf": "sha256:c1f29a39c56575b2a62de519767aa984cb80827644c4fd6ab79d021c53172bc6"
  "infra/aws/terraform/modules/secrets/main.tf": "sha256:524d557d142d08f8c258054c872000baa7548d8562a0bca0f18a2a055fb67834"
  "infra/cicd/aether-cicd/README.md": "sha256:666df63ebe85777e1b112c4ccbd6f10c8fce32211564464f07d162d18535a5e0"
  "infra/cicd/aether-cicd/main.py": "sha256:45ea58ecdc9250e8bedffcd9d9a369b1025c5dc7a1da23d38e0f6c1670494c0f"
  "infra/cicd/aether-cicd/quality_gates/": "sha256:c5f18dd825882b733505e259192deb3fd3293fe308c471a6a0a27ff5c3c4dce9"
  "infra/cicd/aether-cicd/stages/": "sha256:9b2cd637a45a28806e6aa2ed920dee2974212e0cbe7dce68dc0c79d105c3a238"
  "scripts/release/check_staging_lane_contract.py": "sha256:1ed6f5168b7cec0885df48405e49eaee82dfad286049b21172ec9fd6bc4e2cf3"
  "scripts/release/check_staging_runtime_iam.py": "sha256:85aa09eb552d0d57d87a169c250d97bb2d9790b865530bcf3ab5b61760e97d60"
  "scripts/release/reconcile_staging_plan_role.py": "sha256:57bba3c35673af5cac235028f22cb716829afab7a8c2d34b3f7281ba5d2fd8ae"
  "scripts/release/verify_effective_staging_apply_policy.py": "sha256:e06d55ce02df622bdf9dc4ae986361d1fcf2292eae9f7133be2219dd7853046a"
---

# CI/CD Pipeline — Stages, Gates & SDK Release

Internal reference for Aether's delivery pipeline.

## Current verification authority

For an ordinary pull request, `.github/workflows/ci.yml` owns one blocking
status: `ci / verdict`, started when the PR is finalized with the
`ready_for_review` event and rerun on every new head SHA. Draft pushes are an
accumulation phase and run nothing. The workflow classifies the changed paths
with `scripts/ci_select.py`, runs the always-on control gates, selects the
affected test suites, checks and build workspaces, and publishes one verdict. The old full `make ci-check` PR job has been retired after the
representative selection observation window recorded zero unexplained misses;
it remains available for local, trusted-main, nightly, and release evidence but
does not determine mergeability. Hosted p50/p95 timing is measured separately
by `ci-runtime-report.yml`, which times `classify` through `ci / verdict` on
completed non-draft `ci.yml` pull-request runs (cancelled and draft runs are
ignored); its report remains `INSUFFICIENT_SAMPLES` until at
least 20 completed adaptive PR authority runs are available, so local timing
must not be presented as hosted timing evidence.

`connector-compatibility.yml` runs weekly and on demand. It reads each public
financial source once, without provider credentials (the run's own `github.token`
raises GitHub's limit for security advisories), and fails when a source changed its
format. A source that is blocked, throttled or down is only reported.

`repo-health.yml` keeps documentation and PR-size signals advisory on finalized pull requests
and runs a bounded contract/impact/durable-integration authority after merges to
`staging` and `main`. Its broad Python/backend/TypeScript/E2E/preflight coverage runs nightly or
on explicit dispatch as regression assurance. The nightly run tests `main`;
`development-regression.yml` starts the same run on `development` at its first push each UTC day. The hardening
release workflow is invoked manually, from a release event, or by a release-candidate
caller; `make release-gate` is not an ordinary pull-request check. Release validation
therefore evaluates an immutable candidate in the release lifecycle rather than PR
source in the normal critical path.

The suite registry (`config/test_suites.yaml`) carries ownership, component/contract
relationships, lane, isolation, and runtime-budget metadata. Local runtime evidence
can be summarized with `scripts/validate_ci_runtime_budgets.py`; that validator reads
JSON/JSONL files only and makes no hosted telemetry claim.

The `backend-agent` PR suite runs the lineage engine, Risk360 fan-out
and order receipt tests together. When adding a lineage test file to
this suite, include it in both `paths` and the pytest `runner`. Run
`python scripts/validate_test_file_ownership.py` to check that an ordinary
PR suite actually executes each new test file.

The classifier now uses the minimal `ci-control` dependency boundary through
`make bootstrap-ci-control`; it does not install the application runtime merely
to resolve changed paths. It emits the typed
`packages/contracts/delivery/verification-execution-plan.schema.json` plan consumed by
the workflow's `universal-fast`, dependency-aware suite matrix, build,
candidate-verification, and `publish-evidence` jobs. Every selected non-universal
check is represented by a registry-owned suite with one dependency profile and
runtime class; an unmapped check blocks plan creation rather than falling back
to an oversized control worker. Root and backend aggregate suites are retained
for regression/release lanes, while ordinary PR impact maps to component suites
and pooled/isolated workers. Node setup, Python extras, and backend image builds
are selected from that same plan; they are not repeated by individual jobs.
Each suite worker writes and uploads a worker-unique evidence filename so the
aggregator can account for every selected suite without artifact-path collisions;
missing selected evidence remains blocking rather than being treated as a partial
pass.
Each selected Node worker installs the lockfile and builds `packages/shared`
before its workspace suite so generated contract twins are available without
requiring a broad application build.
Every bounded suite and universal-fast command runs in its own process group;
when a hard budget expires, the shared control-plane runner terminates that
group before emitting timeout evidence. This prevents descendant pytest
workers from surviving a timed-out wrapper and contaminating a later check.

The canonical CI performance policy targets classifier p95 <= 30 seconds,
universal-fast p95 <= 60 seconds, ordinary PR p50 <= 300 seconds and p95 <=
600 seconds, isolated frontend p95 <= 360 seconds, isolated backend p95 <= 420
seconds, moderate cross-component p95 <= 600 seconds, and architecture/control
plane p95 <= 900 seconds. The workflow records classifier, dependency setup,
critical-path, build, candidate, and disposition timing. A breach is surfaced
as `CI_PERFORMANCE_DEGRADED` without initially blocking merge; p50/p95 claims
remain disallowed until at least 20 representative samples exist. Unresolved
paths, unknown profiles/suites, inconsistent build selection, and missing
blocking evidence remain fail-closed, and the existing verification disposition
is still the single ordinary-PR mergeability authority.

Repo Health scopes its concurrency group by event type as well as branch. A
push run therefore cannot cancel the pull request run that supplies the
required PR checks; each result remains attributable to its exact event and
head SHA.

The state-reconciliation workflow validates the checked-in state-access
contract, then uses the protected Terraform apply role because imports and
untaints write the shared state backend. It also runs IAM simulation against
that assumed role before touching state. It normalizes and deduplicates
comma-separated repository inputs,
pre-validates every requested ECR untaint target before any import or state
mutation, and checks both the canonical staging address and the other shared
profiles for duplicate ownership. It also verifies that each canonical staging
address contains the requested repository identity before clearing a taint, so
a stale, already-untainted, or manually moved state entry cannot be repaired
under the wrong name. Duplicate-owner matching is whitespace-tolerant because
`terraform state show` is a human-oriented format. State-reconciliation
membership checks capture the complete `terraform state list` output before
matching addresses; they do not pipe Terraform into `grep -q`, because
`pipefail` can otherwise send `EPIPE` to the Terraform output wrapper and
falsely report an existing address as absent.

When the operator supplies `staging_secret_names`, reconciliation first checks
the exact Secrets Manager names, staging CMK, and `AWSCURRENT` metadata, then
imports only the reviewed Terraform addresses. It never calls
`get-secret-value`; secret materialization remains a separate secure bootstrap.
The active and previous identity-verification keys are provisioned by that
bootstrap. `identity_verification_secrets_enabled` gates both API and worker
task mounts and is bound into the reviewed Terraform plan. Before a plan or
apply mounts them, the promotion workflow verifies both Secrets Manager
`AWSCURRENT` versions using metadata only. For first-time setup, apply with the
input false, populate both values, then generate a fresh plan with it true.
CI validates the secret references and never reads the key values.
The optional feature keys listed in `profiles/staging.tfvars`
`feature_secrets_enabled` work the same way: reconciliation discovers and
imports them, and the plan and apply preflights read the list through
`check_staging_lane_contract.py --print-feature-secrets` and refuse a listed
key that is not in state or has no `AWSCURRENT` version.
The full-lane release requires the Kyber Google workforce contract and passes
only the public client identifier into the Kyber bundle; its client secret is
backend-only and is mounted from Secrets Manager at task start. The pilot lane
records Kyber workforce identity as explicitly deferred: Google/GCP credentials
are not read, and the lifecycle does not publish or probe Kyber. Full-lane
build and promotion gates still fail closed when workforce credentials are
required but absent.
The staging promotion also probes the account plan and fails closed before any
mutation when a Free plan cannot support the reviewed Aurora topology. Its IAM
manifest therefore includes the ECR scan, account-plan read, S3 bucket-level
read, and ELB listener-attribute actions that those preflight checks and
Terraform plan actually call.

The remote plan requires `TF_AMPLIFY_GITHUB_ACCESS_TOKEN` for the five
GitHub-backed Amplify applications. AWS Amplify requires a repository access
token for public and private repositories alike. The workflow rejects an
absent value, the historical placeholder `-`, and values containing whitespace
before it assumes AWS credentials; a real token is consumed only as a sensitive
plan input. The apply job receives the reviewed binary plan and never
re-plans. For `deployment_lane=pilot`, policy validation runs both when the
reviewed plan is produced and immediately before apply. It rejects ECS service
or scaling-target replacement, Application Auto Scaling ownership-tag drift,
destructive Aether Auth0 changes, and Auth0 changes outside the Aether pilot
path (which includes the Google and Apple social connections and their Aether
client associations once their credentials are provisioned); its shared database-connection step appends only Aether and leaves the
existing client set outside Terraform's pilot write scope. The guard permits
only non-destructive state-only release of legacy full-set addresses. Staging
wake and sleep use the same guard.
`TF_ALERT_EMAIL` is the actionable staging notification endpoint and is set to
`team@olympuslabsml.com`.

Reviewed Terraform promotion pins immutable digests and injects the staging
apply-role ARN only for staging. Inline-ML profiles leave the ML digest empty;
remote-ML profiles must provide one before apply or wake.
The raw secret payload check is deliberately a separate, short-lived
read-only preflight. It assumes `AetherStagingSecretPreflight`, which can read
only the `aether/*` secret prefix and decrypt only the staging Secrets Manager
CMK through its reviewed alias/tag conditions; the plan, deploy, and lifecycle
roles do not receive `secretsmanager:GetSecretValue`. After apply, a
metadata-only ECS task-definition gate proves that the backend and worker
revisions delivery will deploy, each family's latest ACTIVE revision
(`--revision family-latest`), carry the selected pilot/full lane contract.
The pilot smoke gate, which runs after delivery, checks the running revisions
and switches to the existing read-only
`AetherStagingPlan` role for that ECS metadata check rather than widening the
secret-value role. The immutable delivery path performs the same lane check
on the revision it is about to clone, closing the gap between a correct
source plan and an old registered task definition.
Delivery clones the family's latest ACTIVE revision rather than the
service's pointer, because a wake apply re-registers the backend family and
deregisters the revision the service still runs (the backend service ignores
Terraform task-definition drift), so every pre-delivery gate checks that same
revision; and it passes only
`register-task-definition` input fields so read-only describe fields such as
`deregisteredAt` cannot fail the rollout.
Before an apply, the promotion workflow parses the reviewed plan for ECR
repositories in every shared-account profile (staging, demo, and preview) and
fails closed when a same-name repository exists outside the reviewed state; it
never deletes or silently imports shared repositories. The
confirmation-gated `Reconcile staging Terraform state` workflow provides the
only recovery path: it accepts the exact reviewed ECR repository names (and/or
the staging target-group ARN), validates that each exists, imports only those
addresses, and requires a fresh reviewed plan before any apply. It cannot
delete, replace, or adopt an unlisted resource. ECR reconciliation also requires
the exact reviewed staging KMS key and verifies that every repository is KMS
encrypted with that key before import. Before assigning ownership, it reads the
staging, demo, and preview state keys and refuses an import if any shared
repository or target group is already owned by another profile.
staging IAM contract is explicit about repository metadata, event targets,
parameter tags, staging Lambda tags, KMS grant/key-tag operations, S3
bucket-level read actions (`GetAccelerateConfiguration`,
`GetBucketRequestPayment`, `GetBucketNotification`,
`GetBucketOwnershipControls`, `ListBucket`), and ELB listener attributes
(`DescribeListenerAttributes`), while CMK policies constrain service use to
the staging account and regional service endpoints.
Role-name assertions are staging-only: every other profile is checked against
its encrypted role ARN without being forced to use a staging role name. The
staging effective-policy check also evaluates each reviewed action against its
resource patterns and conditions, rejects any overlapping explicit Deny, and
rejects attached Allow or NotAction statements that overlap a manifest's
declared forbidden action set. Exact reviewed operations remain allowable when
they are explicitly required by that manifest; a wildcard or broader attached
grant is not. An action name appearing in an unrelated statement is not
sufficient. If a
policy uses a condition operator the checker cannot model, that Deny is
treated as applicable and the preflight fails closed rather than allowing an
unverified apply to proceed, but only after the Deny overlaps a reviewed
resource. Attached Allows must also preserve every mandatory manifest
condition; a broader unconditional Allow is not accepted as equivalent.

The full staging rehearsal also treats its credentials and cleanup as release
gates: the tenant key is reserved for data-plane probes, while the encrypted
admin key is used only for diagnostics and run-scoped tenant administration.
Cleanup must revoke durable keys, verify auth-cache eviction, revoke contained
ingest identifiers, erase all tenant-scoped rehearsal projections, and return a
complete receipt before the workflow can report success. A failure at any of
those boundaries stops before tenant deletion and leaves enough evidence for a
safe retry; billing and immutable security-audit records remain retained by
policy.
The staging ECR collision check runs before any account-level service-linked
role bootstrap, so a rejected repository cannot leave an IAM mutation behind.
The checker also intersects identity policies with any permissions boundary,
normalizes IAM action names case-insensitively, and carries the paired alias
request context into both KMS `CreateAlias` resource checks.

Before compute wakes, lane-specific credential and secret preflights run.
Plan/apply/validate do not require a post-bootstrap pilot API key. The full lane
requires a pre-existing encrypted `STAGING_ADMIN_API_KEY` in the durable
`ak_` plus 24-alphanumeric-character form; its `/v1/me` admin scope is verified
against the live staging database before rehearsal tenant mutations. The AWS
`FIRST_ADMIN_BOOTSTRAP_TOKEN` is a separate one-time credential and is never a
valid GitHub API key. The pilot lane deliberately does not require a durable
admin key before planning or applying: after migrations and `/v1/ready` succeed,
the helper reuses a valid existing key or, only when the durable marker is
unclaimed, stores a generated key in GitHub before calling the one-time route.
It then verifies admin scope. If a partial attempt already claimed the marker,
only the same saved candidate can resume the idempotent request; a different or
unverifiable candidate and other non-authentication errors fail closed without
overwriting the key.
For a rehearsal, a second pre-wake gate validates both the delivery and
rehearsal credential contracts, assumes `AetherStagingDeploy` from the staging
GitHub environment, checks live ECR image-pull authorization and the registered
lane-specific ECS secret mounts, verifies the exact staging DynamoDB cache
table and every live task role's required cache permissions, and proves the
pilot GitHub-secret persistence path with a disposable secret. The reviewed
wake plan is not dispatched unless these checks succeed. After Terraform apply,
the promotion workflow repeats the cache-role check against the applied
Terraform outputs. The deploy workflow also revalidates the bounded awake lease
immediately before each static S3 write so a lease expiring during readiness
or upload cannot authorize publication.
The credential contract is action-specific: full rehearsal requires the
durable admin key; pilot rehearsal obtains it after readiness; standalone smoke
and live redeploy require `SMOKE_API_KEY`; rehearsal data-plane probes use
isolated run-scoped tenant keys, not that durable smoke key. The lifecycle
dispatches canonical delivery with `rehearsal_run_id` set to its own run. Delivery
verifies through the Actions API that the run is an in-progress
`staging-lifecycle.yml` run on the same commit and only then defers its
fixed-key golden-path smoke to the rehearsal; a failed check fails delivery.
Every other staging, push, and production delivery still runs it. On staging,
where the fixed key is never provisioned, `scripts/release/staging_delivery_smoke.py`
uses the verified `STAGING_ADMIN_API_KEY` to create a run-scoped enterprise
tenant and key, runs the same smoke with that key, and always removes the tenant;
an incomplete cleanup fails delivery. Production deliveries keep `SMOKE_API_KEY`. The certificate-
covered API hostname and raw ALB name are captured from reviewed Terraform
apply output. Terraform writes the staging `api` record once the delegated
staging zone is in use (see [Domain & DNS Readiness](DOMAIN-DNS-READINESS.md)),
but resolvers may still hold the old answer, so promotion publishes
those values without failing an otherwise completed apply on propagation; the
lifecycle checks hostname-to-ALB resolution before runtime readiness and
rehearsal. Run-scoped tenant and isolation keys are generated after the admin
handoff, masked, never uploaded, and revoked by always-run cleanup. The pilot
Terraform overlay arms the staging-only first-admin route with its mounted AWS
token and approved operator email; a durable database marker makes it
single-use. This resolves the circular dependency between first apply and the
admin key while preserving fail-closed behavior. Both the
lifecycle and TTL cleanup paths also fail closed: an absent SSM lease is treated
as already asleep, while an access, throttling, or other deletion error fails
the run so unknown cleanup state cannot be reported as success. The TTL guard
applies the same distinction when reading the lease. A missing lease is the
only benign empty state; read errors are fatal. On the first approved ECS
revision, rollback evidence is recorded as `not_applicable` because there is no
prior revision; subsequent rehearsals must execute and verify rollback and
roll-forward.

## CI V2 shadow verdict

`.github/workflows/ci.yml` (check `ci / verdict`; GitHub exposes the job name
as the required status context, so the `verdict` job is named exactly that) is
the declared pull-request authority in `config/verification_policy.yaml`, replacing the
`verification / disposition` DAG. The legacy `repo-consistency.yml`,
`aether-test.yml`, `kyber-e2e.yml` and `identity-continuity-gates.yml` workflows
were deleted in the CI V2 cutover; the repository ruleset must require
`ci / verdict` and no longer require `verification / disposition`.

Draft pull requests run nothing: `verdict` passes with a note, and the first run
starts at `ready_for_review` and then on every new head SHA. It also runs on
merge-queue SHAs and on pushes to `development`, `staging` and `main`. A
`development` push with the exact tree a pull request already passed reuses that
result instead of running it again (`scripts/ci_verified_tree.py`). It selects
suites with `scripts/ci_select.py` and `config/ci/ownership.yaml`, shards suite
workers by the registry's expected runtime, and runs path-selected non-suite
`checks`: aether-web typecheck, kyber-web Playwright e2e, the identity-continuity
static gates plus the tests no suite runs (which need a Python extra), the pnpm
proof-package builds, the functionality-proof gating jobs, Slither, the Access Kit
container smoke (pnpm, Python or Docker), the always-on control gates that replace
`universal-fast`, and the selected Node and backend image builds. The `checks` job runs on `ubuntu-24.04`, not `ubuntu-latest`: the latest image became Ubuntu 26.04, which Playwright cannot install chromium on, so the browser checks failed in setup. Move it back once the Playwright version in use supports the newer image. `verdict`
uploads one tiny diagnostic artifact, `ci-verdict-evidence`, only for a passing
non-draft run, and for a pull request a second copy named after the verified tree. A manual `workflow_dispatch` replay chooses its own diff base, so it
publishes under the name `ci / verdict (manual replay)` and uploads no evidence;
it can never satisfy the required context. Diagnostic artifact
uploads in workflows that never download artifacts are `continue-on-error` with
seven-day retention so a storage quota failure cannot fail a run whose tests
passed. `release-gate.yml` is the on-demand `make release-gate`. See
`docs/engineering/ci-v2/architecture.md`.

## Scope — two different things

`infra/cicd/aether-cicd/` is a **Python demo runner**, not the pipeline. `main.py`
prints a CI → CD → SDK-release model from constants in
`config/pipeline_config.py`; it does not drive GitHub Actions. The CI V2
shadow workflow `.github/workflows/ci.yml` is real and is described under
[CI V2 shadow verdict](#ci-v2-shadow-verdict); it is separate from that demo
runner. The branch strategy, six-account
table and eight-stage CI/CD model below come from that reference model and are
labelled as such.

**The workflows in `.github/workflows/` are what actually runs.** Anything that
promotes, deploys or applies is described in
[Delivery workflows](#delivery-workflows--what-actually-runs), and that section
is authoritative wherever the two disagree.

## Reference model — branch strategy

Work moves through three persistent branches. They are never deleted (protect
them and turn off automatic head-branch deletion), and each is a gate with its
own environment:

| Gate | Branch | Web app | Backend |
|------|--------|---------|---------|
| Development | `development` | Aether Development (`AETHER-development-web`) | `development-web.yml` uploads the built web app to the Amplify `development` branch; shares the staging backend, data and wake/sleep |
| Staging | `staging` | Aether Staging (`AETHER-staging-web`) | `deploy.yml` / `staging-lifecycle.yml` deliver from `staging` |
| Production | `main` | Aether Production (`AETHER-production-web`) | promoted explicitly (`deploy.yml` dispatch with an approved immutable build) |

Feature branches open PRs into `development` (squash). The branch was renamed from `Development` to lowercase `development` (see
`docs/engineering/ci-v2/migration-runbook.md`). `development` is promoted
to `staging`, and `staging` to `main`, with merge commits, so after a promotion
`development` is an ancestor of `staging` and `staging` is an ancestor of `main`. Every merge to `main`
deploys the production web app (`amplify-status-production.yml`); production
backend delivery stays a deliberate, approved promotion. Push-time verification
(`ci`, infrastructure plan and production-equivalent CI) runs on all three branches so
each gate has its own evidence; the functionality proof runs on `staging` and `main`, because on
`development` the `functionality-proof` and `kyber-web-e2e` checks in `ci` run the same commands; `repo-health`, whose integration authority gates
delivery, runs on `staging` and `main`.

`development-web.yml` builds the persistent Aether web app on the GitHub runner
for changes to the development branch's web app, shared SDK, root package
manifests, or that workflow, then
uploads the artifact to the `development` branch of `AETHER-development-web`.
It reuses the staging app's public API and Auth0 build settings while setting
Development-specific redirect and logout URIs. The job skips when
`FRONTEND_PREVIEW_ROLE_ARN` is not configured; when armed, the IAM role is
scoped by `config/staging_frontend_preview_iam_policy.yaml`. The development
app shares staging API, data and wake/sleep, so it is a persistent frontend
environment rather than an isolated backend deployment.

Staging authority gates (`deploy.yml`, `staging-lifecycle.yml`,
`pilot-staging.yml`, `staging-business-hours.yml`) require the source to be a
merged `staging` SHA, and `deploy.yml` also refuses to run for a target from the
wrong ref (staging from `staging`, production from `main`), including on manual
dispatch. The staging preflight checks the production app against `main`'s own
head, because production lags the staging commit. The plan-role reconciliation
workflow keeps its stricter merged-`main` requirement. The staging plan and
secret-preflight IAM roles must trust the `refs/heads/staging` OIDC subject
(`config/staging_plan_trust_policy.json`,
`config/staging_secret_preflight_trust_policy.json`). The reconciliation
workflow only manages the plan role's inline permissions and does not change
role trust, so the live trust policies are updated by a separate, reviewed IAM
change (`iam:UpdateAssumeRolePolicy`) before the first staging-ref run; the
staging Amplify branch exists only after the Terraform apply. Production
delivery additionally requires the staged commit to be contained in the `main`
revision it is dispatched from.

## Reference model — AWS accounts

The reference model describes six isolated AWS accounts with placeholder IDs:

| Account | ID | Purpose |
|---------|-----|---------|
| dev | `111111111111` | Developer sandbox; auto-deployed from `develop` |
| staging | `222222222222` | Pre-prod integration; auto-deployed from `staging` |
| production | `333333333333` | Customer traffic; canary-gated deploys from `main` |
| data | `444444444444` | Data plane (ClickHouse, S3, MSK, SageMaker) |
| security | `555555555555` | Security tooling and audit log aggregation |
| demo | `666666666666` | Demo environment; deployed from `demo` branch |

**No such account structure is provisioned.** The live Terraform root targets a
single account and region per workspace, and the three production-class
deployment profiles collide on resource names and therefore *do* require
separate accounts — which have not been provisioned. See
[AWS Deployment](AWS-DEPLOYMENT.md).

## Reference model — CI stages

The eight sequential stages below are the reference model's. Stages 1–3 name
commands the real workflows do run; stages 4–8 and their thresholds are not
enforced by any workflow in `.github/workflows/`.

### 1. Lint / static checks

- `python -m ruff check .` for Python correctness-oriented linting. It also runs in `ci / verdict` on every change, as the `python_lint` control gate.
- `npm run lint` for TypeScript workspace static checks. The workspace lint scripts intentionally run TypeScript compiler validation so CI does not depend on an unpinned ESLint parser/config package.
- Gate: **0 errors**.

### 2. Type check

- `npm run typecheck` across the TypeScript SDK/operator workspaces.
- Python runtime syntax is validated with `compileall` for the backend, agent layer, and security package.
- Gate: **0 type/syntax errors**.

### 3. Unit tests

- Vitest via `npm test` for TypeScript SDKs and frontends.
- `python scripts/run_pytest_files.py tests` for core Python tests, one process per file as the suite registry declares; ML coverage uses the registered `services/ml` suite when `services/ml/**` changes.
- Gate: **all tests pass**.

### 4. Integration tests

- Spins up ephemeral Docker Compose stack (Postgres, Redis, Kafka, ClickHouse)
- Runs service-to-service integration suites
- Gate: **all tests green**

### 5. Security scan

- Trivy container vulnerability scan on every built image
- `scripts/security/check_npm_audit.py` on Node production packages: an
  uncovered critical advisory, or a high one not on the `known_high` ratchet in
  `config/dependency_audit_exceptions.yaml`, fails (see
  [Dependency Audit](DEPENDENCY-AUDIT.md)). It also runs on every pull request
  that changes a `package.json` or lockfile, in the `ci` check
  `dependency-supply-chain`, which uploads a CycloneDX SBOM of the lockfiles
- `pip-audit` on Python packages (advisory)
- Semgrep SAST on application code
- Gate: **0 critical vulnerabilities**

### 6. Build

- Docker images built and pushed to ECR (tagged with the commit SHA)
- The shared `@olympuslabs/aether-shared` workspace is compiled before the Aether and Kyber
  frontend builds so their local contract imports resolve deterministically
- TypeScript packages compiled; `packages/sdk/web/dist/` populated
- SDK artefacts staged for release (see SDK Release below)
- Gate: **all builds succeed, images < 500 MB compressed**

The customer-facing Access Kit MCP image follows its own opt-in release path:
after Terraform provisions the dedicated immutable ECR repository in the
target account's persistent state (`production`, or `staging` for staging
certification), a clean reviewed commit is built as
`linux/amd64` and pushed by
`infra/aws/terraform/scripts/publish_access_mcp_image.sh`. The publisher checks
the repository's encryption, tag immutability, and scan-on-push settings,
waits for a completed scan with zero HIGH/CRITICAL findings, and returns the
immutable image digest. The plan and apply jobs recheck that digest and scan
state before proceeding. A separate hosted workflow runs on the PR
`ready_for_review` event, builds the clean `linux/amd64` image, and smoke-checks
health, readiness, and the headless CLI without AWS credentials. It does not
publish an image, apply Terraform, or start an ECS task. The reviewed Terraform
promotion then pins that digest in the customer Fargate task. This image is
separate from the backend release image and the privileged `tfmcp` image;
merging a PR into `development` does not wake or deploy staging. The workflow
also exposes plan-only switches for delegated MCP OAuth and the existing
continuation API. OAuth plans add a KMS-backed service assertion secret for
API/MCP tasks; continuation plans inject an API feature flag. Neither switch
changes an apply dispatch after its saved binary plan is reviewed. The workflow
also supports an explicit `workflow_dispatch` for a targeted rerun after a
material fix, and runs on pushes to `development` or `main` after landing.

The separate `Publish Access Kit CLI and MCP` workflow runs a package check and
preserves the exact npm tarball before publication. Public npm publishing is a
manual main-branch action and fails closed unless `npm-production` has at least
one required reviewer and the `ACCESS_KIT_PUBLIC_RELEASE_APPROVED` repository
variable is `true` (set only after the staging proof passes). The image publisher applies the same required-reviewer
check to the `production` environment before it can request AWS OIDC
credentials. Neither environment is currently configured in the repository;
the respective release paths remain blocked until release owners configure
reviewers and their environment-scoped credentials.

### 7. E2E tests

- Playwright test suite against a freshly deployed ephemeral environment
- Covers critical user journeys: sign-up, wallet connect, event ingestion, dashboard
- Gate: **all E2E tests green**

### 8. Performance tests

- k6 load test against the ingestion endpoint (1 000 RPS for 60 s)
- Gate: **P99 latency < 200 ms, error rate < 0.1%**

## Reference model — CD stages

The canary and progressive-rollout model below is **not implemented by any
workflow in this repository**. No workflow shifts weighted traffic, and no
workflow applies Terraform as part of a deploy. The real promotion path is
[Delivery workflows](#delivery-workflows--what-actually-runs).

### 1. Staging deploy

ECS service update rolled out to the `staging` account using the commit-SHA image.

### 2. Staging smoke tests

Automated smoke suite hits staging endpoints. Gate: all checks green.

### 3. Canary deploy (5%)

5% of production traffic shifted to the new task revision in the `production`
account. Alarm monitoring begins.

### 4. Canary validation (15 min)

Automated hold: CloudWatch alarms for error rate, latency, and memory are
evaluated every 60 seconds for 15 minutes. Any alarm breach triggers automatic
rollback.

### 5. Progressive rollout

Traffic shifted in stages: 5% → 25% → 50% → 100%. Each step holds for 5 minutes
with the same alarm guard. Automatic rollback on breach at any step.

### 6. Post-deploy

- Cache warm-up tasks run against production
- PagerDuty alert suppression window closed
- Deployment record written to the audit log
- Slack notification sent to `#deploys`

## Delivery workflows — what actually runs

Staging runtime mutation is explicitly authorized: `apply-wake` and
`full-rehearsal` require `confirm_runtime_wake=true`, and the apply job must
carry the exact reviewed Lambda archives alongside the immutable plan. Inline
ML profiles may omit an ML digest; remote-ML profiles may not. A full
rehearsal also requires a live awake lease with sufficient remaining time;
lease validity is rechecked immediately before mutating migration work so an
expired lease cannot start another staging mutation.

Two things get promoted, on two separate paths that must never be conflated: the
**application** (an immutable release bound in `release.json`) and the
**infrastructure** (a reviewed Terraform plan).

For a staging full-rehearsal, release validation precedes the reviewed wake
plan: the lifecycle requires a successful immutable build for the exact current
`main` SHA, verifies the manifest checksum, staging profile/lane, all packaged
SPA/migration/configuration digests, and pilot deferral evidence, then checks
the delivery/rehearsal credentials and live delivery-role/task-definition
contracts. The later canonical deploy repeats artifact verification before
any migration, ECS rollout, or static-origin write; rehearsal consumes that
delivery run's evidence instead of mutating those surfaces a second time.

The public web layer follows the infrastructure topology but has its own
Amplify build path, connected to the checked-in monorepo build
configuration. Staging has one app, `AETHER-staging-web` (key `aether-marketing`, building
`apps/public-site` with the product under `/app`), which holds the `aether`,
`www`, `docs`, `status` and `app` hosts. Production also has one app, `AETHER-production-web`, which holds the same five
hosts under `olympuslabsml.com` (Squarespace DNS) and is deployed by
`amplify-status-production.yml`. It has one branch, `main`, which builds the
unified site for every host; the site picks Olympus Labs or Aether from the
hostname at runtime. The build prerenders the Aether site's pages with their search and
link-preview metadata, `sitemap.xml` and `robots.txt`. Until the production backend exists that app
builds the site pilot-only (`VITE_PILOT_ONLY=true`): its rules send `/app` and
the sign-in paths to a pilot request, and its contact form posts to the
always-on lead intake (`VITE_LEAD_URL`; see AWS-DEPLOYMENT.md, "Production lead
intake").
The protected tenant and Kyber artifacts remain part of the immutable release.
The canonical `deploy.yml` workflow publishes lane-selected SPA artifacts to
their private S3 origins. The tenant SPA is built with its Auth0 redirect and
logout URIs under `TF_AETHER_APP_URL` (the app URL Terraform registers with
Auth0), and the build fails if that secret is missing rather than shipping a
bundle that cannot start. The staging rehearsal verifies those origins against
the exact release bytes without publishing them a second time. This keeps
Kyber internal and prevents a public marketing build from being mistaken for
an operator deployment.

Automatic `main` pushes now build and deploy the `pilot` staging lane, so the
routine merge path does not pull deferred Kyber workforce or Google credentials
back into the pilot critical path. A manual `deploy.yml` dispatch still defaults
to `full`; choose `pilot` explicitly for a pilot staging dispatch, or use the
`pilot-staging.yml` orchestration workflow for its credential, secret, Amplify,
and release preflights.

| Workflow | Trigger | What it does | Applies Terraform |
|---|---|---|---|
| `deploy.yml` | push to `staging`; `workflow_dispatch` for staging or production | Builds the release once and deploys to staging on push or explicit staging dispatch; a staging dispatch may select `delivery_mode=build-only` to publish the verified immutable artifact without touching ECS, which breaks the asleep-staging/release circular dependency. The pilot full-rehearsal wrapper uses that build-only path when no approved release inputs were supplied. After wake, `staging-lifecycle.yml` dispatches this workflow with the exact source run ID and manifest checksum; this workflow accepts only a successful immutable build for the exact current staging SHA, acquires that artifact without rebuilding, runs its packaged migration, rolls every lane-selected ECS service, publishes the matching SPA artifacts, and uploads deployment evidence. The rehearsal consumes that evidence and verifies the live image, migration readiness, and static-origin bytes without repeating delivery mutations. Because the durable pilot admin key is created only after the new task is live, build-only skips `STAGING_ADMIN_API_KEY` validation; live staging delivery and the full rehearsal still validate the key before mutation. Staging dispatch reuses the successful merged-staging integration authority for the exact SHA (the `Main integration authority` check, which also runs for `staging` pushes) (queried by check name, so the extra check runs that staging dispatches add to that SHA cannot push it off the first API page) and safely reuses an already-published immutable backend tag, including a concurrent-publish race with bounded ECR visibility retries. Production promotion is manual and takes the staged run ID plus the approved `release.json` checksum; build-only is rejected for production. Before staging mutation, the deploy job verifies the currently registered task definitions already match the requested full/pilot lane and identity-key mount shape (`identity_verification_secrets_enabled`, default `true`, forwarded by the rehearsal), then registers one immutable task-definition revision per declared service. The staging path validates `config/staging_application_delivery_iam_policy.yaml` before assuming the deploy role and uses the reviewed `TF_DOMAIN_NAME` fallback when no `ALB_DNS_NAME` repository variable exists. **Not armed without `AWS_DEPLOY_ROLE_ARN` in the selected target environment:** the armed guard and deployment job bind to the same target environment, and when the role is absent the build/deploy jobs skip while `delivery-not-armed` reports that nothing was built or deployed — that is NOT a claim that a release exists. The moment the role is wired, delivery runs exactly as before. | no |
| `frontend-preview.yml` | `pull_request` (`ready_for_review` only); `workflow_dispatch` with a PR number; push to `main`; hourly schedule | Per-PR previews of the Aether app. When a same-repository pull request is marked ready for review, or when a team member dispatches it with a pull request number, it builds `apps/aether-web` with the staging app's public `VITE_*` settings, deploys it to branch `pr-<N>` of the unconnected preview Amplify app, and links `https://pr-<N>.<preview domain>` on the pull request. Fork pull requests are never deployed (no OIDC token, and the head repository must be this one). Each push to `main` and an hourly sweep delete the previews of closed or merged pull requests. It assumes `vars.FRONTEND_PREVIEW_ROLE_ARN`, scoped by `config/staging_frontend_preview_iam_policy.yaml` to the preview app's `pr-*` branches; until that variable is set, every job skips with a notice. It finds the preview and staging apps by their Terraform names; the build settings come from the staging web app (`AETHER-staging-web`) or, before its first rollout, the product app it replaces. See [Preview Environments](PREVIEW-ENVIRONMENTS.md). | no |
| `development-web.yml` | push to `development` that touches the app or its shared packages; `workflow_dispatch` | Builds the Aether app on the runner and deploys it to branch `development` of the `AETHER-development-web` Amplify app (the repository-less app that also holds the PR previews). It runs only from `development`, reads the staging web app's public `VITE_*` build settings, points the sign-in redirect at the development URL, and uses the preview role (`vars.FRONTEND_PREVIEW_ROLE_ARN`), which is scoped to that app's `pr-*` and `development` branches. No Amplify build runs and no GitHub token is needed. Skips with a notice until the role variable is set. Like the previews it calls the staging API, so staging must be awake for more than the shell to work. | no |
| `development-regression.yml` | push to `development` | Starts `repo-health.yml` on `development` once per UTC day, at the first push. GitHub runs schedules only from `main`, so the nightly run never covers `development`. A health signal, not a merge gate. | no |
| `amplify-status-production.yml` | push to `main`; `workflow_dispatch` | Waits for the exact main integration authority, confirms (read-only, via the compare API) that the commit is still on `main`, binds the production web app (`AETHER-production-web`, the former `aether-status` app) to the repository with the unified-site build (product under `/app`), production settings and routing rules, and deploys the exact main SHA to its single `PRODUCTION` branch, `main`, which builds the unified site for every host. It verifies that `www`, `aether`, `docs`, `status` and `app` each map once to `main`. Its catch-all rule is a `404-200` rewrite to `/index.html`, so prerendered page files (`/platform` → `platform.html`) are served as files. The workflow performs a read-only state assessment before binding: a clean, unbound historical app (no branches and no domain mappings) gets a one-time repository bootstrap and stops before release, while any remaining legacy branch or live mapping fails closed for reviewed administrative cleanup. The administrator then restores the canonical `status -> main` domain mapping and dispatches the workflow again. Repository-backed runs never delete branches or call `UpdateDomainAssociation`; they verify the AVAILABLE association maps each host exactly once to its branch, deploy the exact commit to both branches, and verify the live CNAME target. It binds `main` with auto-build off, so a push is published only by this gated release, which starts only while `main` is still the gated commit (a `RELEASE` job builds the branch's head, so an older dispatched SHA fails rather than shipping a newer, ungated head); its contract checker runs from the workflow's own revision, never by an Amplify build that runs before the integration authority passes. Because a job can still be active for the pushed SHA (started from the console, or by an earlier auto-build), the workflow reuses that exact-commit job only if it started after the bind step applied the build settings (a job reads its environment variables when it starts, so an earlier auto-build would ship the previous settings). It waits out every other active branch job and starts a release only when needed. Squarespace remains authoritative. | no |
| `infrastructure.yml` | PR finalization (`ready_for_review`) / push to `development`, `staging` or `main` / dispatch on `infra/aws/**` | Provider-mocked configuration plan for all six selectable profiles (four cloud + demo/preview ephemeral); OIDC remote plan per cloud profile when the shared credential set exists (the ML image digest is additionally required only by production-scale and enterprise-isolated); ephemeral-class is deliberately excluded from remote-plan; plan-policy and cost-model validation of the resulting plan JSON. | **no — never** |
| `terraform-promote.yml` | `workflow_dispatch` only | Produces a reviewed, checksum-bound binary plan, and applies exactly that plan. After a staging apply it rebuilds, at the reviewed commit, any Amplify app whose build spec or build variables the plan changed. Backend digests are always required; ML digests are required only for production-scale and enterprise-isolated, and are optional for staging, production, demo, and preview when remote ML is disabled. | **yes — the only path** |
| `reconcile-staging-plan-role.yml` | `workflow_dispatch` only | Confirmation-gated, exact-main reconciliation for the externally managed `AetherStagingPlan` inline read-only policy. It uses the dedicated `AWS_STAGING_PLAN_RECONCILE_ROLE_ARN` bootstrap role only for the exact policy update, then switches to `AetherStagingPlan` for effective coverage including Terraform state access. It does not read secret values or apply Terraform. | no |
| `staging-lifecycle.yml` | `workflow_dispatch` | Wake / validate / sleep / full rehearsal. Dispatches `terraform-promote.yml` for every infrastructure mutation and independently re-verifies the reviewed plan first. Each handoff uses the exact run URL returned by GitHub and fails closed if no run ID is returned; it never guesses from a concurrent-run watermark. After a successful wake, a full rehearsal dispatches canonical `deploy.yml` with the exact immutable source run and manifest checksum, waits for that exact delivery run, and consumes its deployment evidence. The delivery authority—not Terraform—runs migrations, updates ECS services, and publishes the lane-selected private SPA origins. Rehearsal verifies the live image, delivery evidence, migration/readiness result, and static-origin bytes without repeating delivery mutations; it revalidates the awake lease before admin/tenant smoke mutations, provisions a disposable provider connection, runs ten live identity-continuity API scenarios plus fixture-backed and authenticated live UI evidence, and emits redacted scenario transcripts and a proof pack. With `identity_provider_proof=deferred` (explicit; the default is `required`) it skips only the provider connection, the live scenarios and the proof pack, and records `identity-provider-proof-deferred.json` stating the run is not identity-continuity proof. Cleanup removes the run-scoped provider credential and tenants; tenant erasure also deletes their scenario evidence rows after the workflow captures artifacts. Dispatching jobs retain `actions: write` and check out the workspace before invoking `gh`; read-only jobs cannot perform the handoff. `plan-wake` is plan-only and requires only the Terraform plan credentials; lifecycle credentials are required for inspection, wake, or sleep actions. | no (delegates) |
| `staging-state-reconcile.yml` | `workflow_dispatch` with explicit staging import confirmation | Reconciliation for an existing staging target group and/or the four reviewed Terraform ECR repositories. Requires an approved immutable backend digest, `IMPORT-STAGING`, exact target/repository validation, the reviewed staging ECR KMS key for KMS-encrypted repositories, all required root-module URL/certificate/alert inputs, and the Auth0 provider environment used by ordinary remote plans; those credentials remain runner environment variables and never enter Terraform state or plan variables. If a repository exists at one unambiguous legacy staging address, the workflow validates all import prerequisites and every candidate status before adopting it with a state-only move to the canonical module address; it records the complete adoption set before moving anything, rejects tainted or otherwise non-managed legacy instances, treats an already-canonical healthy entry as a verified retry no-op, and fails closed on ambiguous duplicate ownership or demo/preview ownership. It also has a separate, confirmation-gated `untaint_ecr_repository_names` path for repositories already at the canonical staging address whose reviewed before/after attributes are identical but were left tainted by an interrupted replacement; that path verifies the live repository against the Terraform-managed KMS key in staging state, uses Terraform's top-level `untaint` command, and always requires a fresh reviewed plan. An explicitly confirmed `migrate_legacy_secret_kms=true` with `MIGRATE-STAGING-SECRETS` re-encrypts an allowed legacy AWS-managed-key secret under the reviewed staging CMK by metadata-only API calls; it never reads or changes plaintext. Aurora and DynamoDB monitoring are enabled with static profile decisions, so an unrelated state import never derives Terraform resource cardinality from unresolved resource IDs. Temporary local state snapshots are removed in one exit cleanup path. A fresh reviewed plan is required after any state change. The pre-existing `aether-backend` repository is intentionally immutable AES-256 because ECR encryption cannot be changed after creation; the other staging repositories remain KMS-encrypted. It never deletes or applies infrastructure. | no (state reconciliation only) |
| `staging-ttl-guard.yml` | hourly schedule; dispatch | Enforces the staging awake lease. Runs no Terraform at all; it can scale ECS to zero and clamp both ECS autoscaling bounds (`MinCapacity` and `MaxCapacity`) to zero for staging targets, which can only reduce running compute. **Not armed without `AWS_STAGING_LIFECYCLE_ROLE_ARN`:** when the role is absent the guard has no credential to read the lease or enforce the TTL, reports it is a NO-OP and exits green — staging may still be running and will NOT be guarded; that is NOT a claim that staging is asleep. The moment the role is wired it enforces exactly as before, fail-closed in both directions. | no |
| `staging-business-hours.yml` | weekday schedule (08:15 and 17:00 New York time); dispatch | Keeps staging awake during New York business hours for demos. Runs no Terraform and holds no AWS credentials: it dispatches `staging-lifecycle.yml` `plan-wake`, then `apply-wake` with that run's reviewed `plan_run_id`/`plan_checksum`, in the morning, and `apply-sleep` with that newest release's backend digest and commit in the evening, so every lifecycle and `terraform-promote.yml` check still applies. One cron per New York UTC offset; only the matching one acts. Manual `transition=wake`/`sleep` covers out-of-hours demos. While the repository variable `STAGING_WAKE_HOLD` is `true`, the scheduled wake is skipped (sleep and manual wake are never held). | no (delegates) |

| `production-status.yml` | 12-hourly schedule; dispatch | `scripts/production_status.py --strict` + readiness scorecard artifact. | no |
| `production-equivalent-ci.yml` | PR finalization (`ready_for_review`) / push / schedule / dispatch | Push, nightly and dispatched runs start the full real stack at once. A finalized PR first runs a cheap Impact Graph classifier. On finalized PRs it provisions the Postgres + Redis real stack only for persistence-impacting backend/infrastructure changes, production-equivalent tests, or unresolved paths. Its real-stack steps include the ingestion smoke and concurrency tests, the measurement/attribution repository tests, and the provider rights revocation fence tests. Pushes to `development`, `staging` and `main`, nightly runs, and explicit dispatch retain full real-stack coverage. The lane remains non-blocking and is not a required merge check. | no |
| `ci.yml` | `pull_request` on non-draft PRs (`opened`, `synchronize`, `reopened`, `ready_for_review`); merge queue; push to `development`, `staging` or `main`; `workflow_dispatch` (manual replay) | The single blocking pull-request authority. `classify` selects suites and checks with `scripts/ci_select.py` (on a force-push whose `before` commit is gone, it diffs against the root commit, so the selection is the full one rather than an empty diff); `suites` runs sharded registry workers; `checks` runs path-selected non-suite commands (always-on control gates, diff-selected builds, typechecks, browser e2e, identity, functionality-proof, Slither, Access Kit container); `verdict` publishes the required status `ci / verdict`. Draft PRs run nothing, and a manual replay publishes as `ci / verdict (manual replay)`. | no |
| `release-gate.yml` | `workflow_dispatch` only | `make release-gate` plus the staging preflight dry run. Release-only; never evaluated on a normal PR or push. | no |

`terraform-promote.yml` records the `identity_verification_secrets_enabled`
input in its reviewed plan. It checks both identity-key secrets have
`AWSCURRENT` versions before planning or applying a task revision that mounts
them. `staging-lifecycle.yml` carries the same value through wake and sleep
plan/apply handoffs. Initial setup uses a first apply with the input false,
securely populates both keys, then creates a fresh plan with it true.

Staging delivery and lifecycle workflows carry the same explicit
`deployment_lane` token (`full` or `pilot`) through the immutable release,
reviewed Terraform plan/apply, wake/sleep lifecycle and smoke gate. The staging
lifecycle defaults to `pilot`; the multi-profile `terraform-promote.yml`
workflow keeps a `full` default so production/demo/preview dispatches remain
valid, and a direct staging promotion must explicitly select `pilot`. The
canonical profile remains `staging` for both lanes. `full` retains all existing
rehearsal and Kyber/workforce gates; `pilot` keeps the complete AWS-hosted
Aether customer path and fail-closed Stripe/runtime checks while deferring only
Kyber operator/workforce identity and GCP/Google hosting or credentials. A pilot
path cannot proceed until the required Stripe ECS/bootstrap wiring and real
test price secrets are present.

The staging state-reconciliation workflow also exposes a separate
`IMPORT-LEGACY-STAGING-AURORA` confirmation for the pre-existing `aether-staging`
cluster. It validates the exact live cluster identity and imports Terraform
state only; it does not change the database. A fresh ordinary reviewed plan is
required afterward, and the plan policy permits only the approved 0–2 ACU,
300-second auto-pause update (or a no-op) with no unrelated cluster changes.
The imported cluster's existing global/local write-forwarding and final-snapshot
settings are explicitly preserved so provider defaults cannot widen that
update. A provider-reported `0` auto-pause value is accepted only in the
before-state; the desired state must still specify 300 seconds.

The reviewed-promotion credential boundary is intentional: a `plan` action
requires only the plan role and read-only planning inputs. The apply role is
required separately by the protected `apply` job immediately before mutation,
so a plan-only staging rehearsal can validate infrastructure without granting
or requiring mutation credentials.

### Infrastructure planning is not applying

`infrastructure.yml` **never applies Terraform.** The `apply-production`
job that auto-applied on every push to `main` has been **deleted**. What is left
on the `main` branch path is `require-production-credentials`, which gates
**promotability**: a commit is only dispatchable for promotion if its
main-branch run proved the complete remote-plan credential set exists and all
four profiles produced a credentialed, policy- and cost-validated remote plan.
Without that job a commit could land on `main` with every remote plan silently
skipped and still be dispatched for promotion.

**Not armed without the remote-plan credential set.** Pushes and PR
finalization keep the credentialed remote-plan lane held; they do not claim that
a live plan exists. An explicit remote-plan dispatch must provide the exact
immutable backend digest and commit SHA and must have the complete credential
set. Missing or malformed inputs fail closed before any AWS or Terraform work,
while the provider-mocked configuration plan remains available for repository
evidence.

The two evidence layers it publishes are not interchangeable:

1. each finalized infrastructure-impact PR runs a provider-mocked configuration plan against the real root
   module, provider schemas and checked-in `profiles/*.tfvars`, publishing an
   immutable `terraform-configuration-plan-*` artifact — no remote state, no
   live provider API;
2. with the complete secret set, a separate OIDC job runs an
   environment-authoritative plan against an isolated remote-state key,
   publishing `terraform-remote-plan-*` plus the plan-policy report, the
   canonical resource inventory and the cost-model report.

Reviewers must distinguish the two and read the second before promotion.
Neither proves that an environment has been applied.

### Reviewed Terraform promotion

`terraform-promote.yml` is `workflow_dispatch`-only, so no push, tag, schedule
or path trigger can reach an apply. Apply consumes the exact binary plan the
plan job produced and **never re-plans**. It refuses unless all of the following
hold: the plan digest matches the dispatched checksum and its recorded
`sha256sum` manifest; the reviewed profile matches the dispatched profile; the
state key is `profiles/<profile>/terraform.tfstate`; the recorded state bucket
and lock table match the apply backend; the checked-out `HEAD` is
the plan's **own recorded commit** rather than the dispatch ref; the installed
Terraform version equals the recorded one; `sha256(.terraform.lock.hcl)` equals
the digest captured before `init`; and the plan is inside its **24-hour**
validity window. The policy and cost validators are re-run at the reviewed
commit, because the reports in the artifact are evidence, not proof.

Approval is intended to be per profile: the apply job binds to
`staging-terraform` or `production-lean-terraform`, so staging cannot borrow production's reviewers.
The live repository currently defines only `staging` and `staging-terraform`,
with no protection rules; the non-staging environments and their credentials
must be provisioned before those profiles can be promoted. An empty environment
created by a workflow reference is not approval and is not a credentialed
promotion path.

`staging_state` (`awake` | `asleep`) is a **plan-time** input, recorded next to
the plan so a reviewer sees which shape was approved; an apply cannot reshape
the stored plan.

The pilot wrapper treats `plan-sleep` and `apply-sleep` as cleanup actions. It
keeps the contract job and canonical authority dispatch, but skips credential,
secret-payload and Amplify readiness checks that require application values or
current app artifacts. A direct apply never trusts its requested
`staging_state` input as a preflight bypass: only the explicit
`secret_preflight_required=false` sleep flag can bypass that gate, and the
reviewed plan artifact must independently record `staging_state=asleep`.

The staging apply handoff has explicit preflight contracts. The staging
workflow validates its reviewed IAM manifest and ensures the ECS service-linked
role is visible before capacity-provider changes. Other profiles remain
blocked from this bootstrap until they have their own reviewed IAM contract.
The maintenance target-group ARN is optional on the apply dispatch: when it is
omitted, `terraform-promote.yml` adopts the exact ARN recorded in the verified
plan artifact; a caller-supplied ARN must match that artifact or the apply is
rejected. This keeps lifecycle dispatches from losing a plan input while
the maintenance-target validation runs only when the reviewed plan actually
replaces the staging backend target group; ordinary existing backend ARNs are
not treated as maintenance targets, preserving the reviewed-plan boundary.
The staging collision guard is likewise action-aware: it checks for an
unmanaged `aether-staging-backend` only when the reviewed plan creates that
target group; update plans keep the existing managed target without a false
collision failure.
The apply path also checks Auth0 management credentials and
required scopes when Auth0 resources are in the plan, and rejects an
unmanaged deterministic staging target group instead of creating a same-name
replacement. If reconciliation is needed, use the import-only
`staging-state-reconcile.yml` workflow and produce a new reviewed plan. These
checks are intentionally fail-closed and run before Terraform mutation; they
do not grant broad IAM permissions or wake staging on their own. Service-linked
role creation is idempotent only for AWS's explicit already-present responses;
permission and throttling errors remain failures. Auth0 tokens with malformed
or non-string scope claims are likewise rejected rather than treated as a
successful preflight.

The Terraform workflows pass `TF_AUTH0_DOMAIN` both as the non-secret
`TF_VAR_auth0_domain` root input used by the Amplify runtime configuration and
as `AUTH0_DOMAIN` for the Auth0 provider. The management client ID and secret
remain runner environment variables; they are never placed in Terraform
variables, plan artifacts or state.

The immutable delivery workflow keeps repository variables as optional
overrides for the packaged Aether and Kyber SPAs. When those variables are not
configured, it derives the Auth0 domain and API/WebSocket origins from the
reviewed Terraform secret inputs (`TF_AUTH0_DOMAIN` and `TF_DOMAIN_NAME`) and
uses the canonical API audience. This prevents a release build from silently
embedding empty identity or endpoint configuration while preserving an
explicit override path for a later environment-specific release train.

For staging, the same delivery job simulates the live `AetherStagingDeploy`
permissions for ECR authorization and the exact immutable backend image
pull/publish operations before Docker authentication or image build begins.
This catches drift in the externally attached IAM policy at the role boundary,
including the `ecr:GetDownloadUrlForLayer` permission required by the
published-image runtime validation, before a release job consumes runner time.

### Deployment gates

```bash
make deployment-profile-gate      # every profile gate that needs no AWS credentials
make resolved-feature-flags        # explicit staging and production flag manifests
make deployment-readiness-score   # three-column readiness scorecard
make collect-deployment-evidence  # materialise release-evidence/ + checksum
```

`deployment-profile-gate` chains `validate-profile-config`,
`validate-cost-policy`, `validate-cost-policy-terraform`,
`validate-delivery-topology`, `validate-terraform-profile-policy`,
`validate-cost-model`, `test-plan-policy`, `test-runtime-topology`,
`test-workflow-controls`, `test-cost-model`, `test-staging-lifecycle` and
`deployment-readiness-score`, in that order — the two plan targets write the
artifacts the scorecard later reads. `make test-terraform-profiles` runs
`terraform validate` plus the provider-mocked per-profile plan tests and needs a
local Terraform binary.

`make test-workflow-controls`
(`tests/unit/test_release_workflow_controls.py`) is the structural guard on all
of the above: no automatic apply, no false-green, reviewed-plan integrity.
The reviewed-plan sanitizer also removes sensitive root-variable values when a
provider embeds or URL-encodes them inside a larger resource string, and
redacts intrinsically credential-bearing provider fields such as
`access_token` even when a provider transforms the value without preserving
Terraform's sensitivity mask. It retains only the values consumed by the plan
policy gate.

### Frontend visual-system guardrail

`make frontend-branding` (also exposed as `npm run
validate:frontend-branding`) runs the lightweight static guard for the
deliberately migrated identity seams: the Aether shell mark and navigation,
Kyber navigation/top bar, and central provider-mark renderers. It rejects the
retired raw navigation glyph paths, feature-local provider SVG or asset maps,
and non-token motion/elevation additions in those surfaces. The guard is
intentionally narrow: it protects completed migrations without turning
unrelated legacy routes into a false CI block. Any temporary exception is an
exact path-and-rule entry with a human-readable reason and is reported by the
validator; the current migration has none. The canonical contracts and
component usage are documented in [`docs/product/brand-system/`](../product/brand-system/README.md).

## Quality gates reference

| Gate | Threshold | Stage |
|------|-----------|-------|
| Line coverage | ≥ 90% | Unit tests |
| Lint errors | 0 | Lint |
| Type errors | 0 | Type check |
| Critical CVEs | 0 | Security scan |
| E2E pass rate | 100% | E2E tests |
| P99 latency | < 200 ms | Performance |
| Error rate | < 0.1% | Performance / Canary |
| Image size | < 500 MB | Build |

These thresholds live in `infra/cicd/aether-cicd/quality_gates/`, which is part of the
reference model — they are not enforced by any workflow in
`.github/workflows/`. The normal pull-request gate that actually blocks a merge
is the `ci / verdict` status published by
`ci.yml`; the required-check catalog in
`config/required_release_checks.yaml` governs path-scoped SDK checks and
release-only evidence, and is validated by `make validate-required-release-checks`.

## SDK release

SDK publication is a manual `workflow_dispatch` run of
`.github/workflows/publish-sdk.yml`, which takes an explicit version string,
bumps every package manifest, and then fans out per registry. A real publish must
be dispatched from `development` (dry runs may start anywhere): the `tag` job
commits the bump on the dispatched commit and pushes it to `development` together
with the `sdk/v*` tag as one atomic, fast-forward-only push, so a release never
writes to `main` directly and fails cleanly if `development` moved meanwhile. The
bump reaches `main` through the normal promotion.

To run `make integration-durable` on a branch before promotion, dispatch
`repo-health.yml` on that ref; its `integration-on-demand` job runs the suite
(`main-integration` itself only runs on pushes to `main` and `staging`).

The bump covers more than manifests: `scripts/bump-sdk-version.sh` rewrites the
SDK runtime constants (web, React Native, Android, iOS), the loader's own
`LOADER_VERSION` in `packages/sdk/web/src/loader/bootstrap.ts`, and the backend
mirror `CANONICAL_SDK_VERSION` in
`services/api/ingestion/sdk_distribution/versions.py`. The loader and backend
copies exist because each is bundled or deployed separately from the package
manifests, and the release then runs `scripts/validate_sdk_release_alignment.py`,
which pins all of them against the canonical version. That check runs under
`set -euo pipefail`, so a bump that missed any surface fails the release rather
than publishing a mislabelled install.

| Platform | Registry | Job | Version authority |
| --- | --- | --- | --- |
| Web (`packages/sdk/web`) | npm (`@olympuslabs/aether-web`) | `publish-npm` | `packages/sdk/web/package.json` |
| Server (`packages/sdk/server`) | npm (`@olympuslabs/aether-server`) | `publish-npm` | `packages/sdk/server/package.json` |
| React Native (`packages/sdk/react-native`) | npm (`@olympuslabs/aether-react-native`); its podspec and Gradle module ship inside the npm package | `publish-npm` | `packages/sdk/react-native/package.json` |
| iOS (`packages/sdk/ios`) | Swift Package Manager via the `DammnThatsCrazy/aether-ios` mirror (bare version tags), and CocoaPods (`AetherSDK`, sourced from the mirror) | `publish-ios-mirror`, then `publish-cocoapods` | `AetherSDK.podspec` |
| Android (`packages/sdk/android`) | Maven Central (`com.olympuslabsml:aether-android`, signed) | `publish-android` | `gradle.properties` |
| Web CDN (`packages/sdk/web`) | `cdn.aether.network` | `publish-cdn` | `packages/sdk/web/package.json` |

`publish-cdn` runs after `publish-npm`, because npm is the registry of record and
the CDN is a delivery mirror of the same build. It derives the CDN layout and the
version manifests from `packages/sdk/web/package.json` — never a hand-written
version — via `scripts/release/generate-sdk-cdn-manifest.mjs`, then validates the
staged tree with `scripts/release/verify-cdn-layout.mjs` before uploading
anything. The upload is fail-closed on the `AWS_CDN_ROLE_ARN` and
`AETHER_SDK_CLOUDFRONT_DISTRIBUTION_ID` secrets.

Cache policy is split by mutability: `v1.js` (max-age 300) and
`sdk/manifests/web/latest.json` (max-age 60) are mutable and are the only two
paths invalidated on release; version-pinned bundles and loaders under
`sdk/<version>/` and `sdk/v<major>/` are immutable and long-cached, so pinned
installs keep resolving after a newer release.

Two hash formats are published deliberately and must not be unified:
`downloads.*Hash` is a bare hex SHA-256, which is what `aether-loader.ts`
computes and compares byte-for-byte before evaluating a fetched bundle, while
`integrity.sri` is `sha384-<base64>` Subresource Integrity for callers pinning
the immutable versioned bundle. The stable `/v1.js` snippet deliberately
advertises no `integrity` attribute: its bytes change on every loader release, so
a pinned hash would break every installed snippet.

`.github/workflows/sdk-release-validation.yml` runs the distribution wiring gates
(`scripts/validate_sdk_distribution_artifacts.py`, `npm run verify:artifacts
--workspace=packages/sdk/web`, and the loader artifact presence check) on SDK-scoped
pull requests.

## Hotfix procedure

1. Branch off `main`: `git checkout -b hotfix/description main`.
2. Apply the fix and increment the patch version.
3. Open a PR targeting `main`. The adaptive `verification / disposition` gate
   runs universal-fast checks plus the affected suites/builds; the broad full
   gate remains a local/trusted-main/nightly/release command, not a PR job.
4. On merge, the bounded main-integration workflow runs; the CD pipeline
   executes the full canary rollout when its deployment conditions are met.
5. Immediately after merge to `main`, backport the same fix to `development` with
   its own PR (cherry-pick). Do not merge `main` down into `staging` or
   `development`: the next normal promotion (`development` -> `staging` -> `main`)
   carries the fix and restores the promotion ancestry.

## Repo consistency gate

In addition to the eight deploy-oriented stages above, the **ci** workflow
(`.github/workflows/ci.yml`) publishes the blocking `ci / verdict` status for
non-draft PRs (from `ready_for_review`) and on pushes to `development`,
`staging` and `main`. Through its always-on control gates, the `docs` suite and
selected suites and checks it enforces:

- version alignment (`pyproject.toml` is canonical)
- generated docs freshness (`docs/_generated/` diff check)
- docs sync freshness (`REPO-INDEX.md`, `AUTOMATION.md`)
- docs frontmatter validity
- source-linked docs drift (`--strict` mode)
- contract / event / consent alignment
- SDK release alignment
- Impact Graph selection, affected build artifacts, and Python/Node checks
  justified by the changed paths
- npm lockfile integrity + TypeScript build/test for selected workspaces
- Python tests for selected suites

For source-linked doc refreshes, review each stale page first, then pass the
reviewed repo-relative paths through `DOCS_CHANGED="docs/a.md docs/b.md"` to
`make docs-generate-changed`. The updater rejects untracked and unlinked paths.

The legacy full `make ci-check` PR job was retired after the representative
hosted observation window. It remains the canonical local and release-candidate
validation command, but it is not a second PR merge authority or a PR job. This gate is
separate from `repo-health.yml` and uses the single orchestrator script
(`scripts/repo_doctor.py`) so the same command works locally
(`make repo-doctor`) and in release validation (`make ci-check`).

## Production status routine

A scheduled **Production Status** workflow
(`.github/workflows/production-status.yml`) runs
`scripts/production_status.py --strict` every 12 hours and on manual
dispatch. It re-verifies the live consistency gates (version alignment,
docs drift, contract alignment, SDK alignment), checks that required
guardrail artifacts exist, and publishes the readiness scorecard +
blocker list as a JSON build artifact. It requires no secrets and no
external services. The same routine runs locally via
`make production-status` (advisory) and `make release-gate`
(repo consistency in CI mode + strict production status).

## Smart contract static analysis

`.github/workflows/smart-contract-analysis.yml` runs Slither static analysis on
pushes to `main`, manual dispatch, and PR finalization (`ready_for_review`)
when `packages/contracts/smart-contracts/` is touched. Draft pushes do not start it.
Requires Slither to be installed (CI installs it via pip). Results are uploaded
as an artifact. The pre-audit checklist at
`scripts/smart_contract_audit_prep.py` runs 9 checks (oracle role, reward
enforcement, nonce protection, etc.) and must pass 9/9 before external audit.

## Adding a real gate

1. Add the check as a script under `scripts/` (or `scripts/release/` if it is
   release evidence) and give it a `make` target.
2. Wire the target into the appropriate aggregate: `make ci-check` for repo
   consistency, `make deployment-profile-gate` for deployment-profile
   enforcement, `make release-gate` / `make founding-tenant-release-gate` for
   release readiness.
3. Invoke it from the workflow that must block on it, and add it to
   `config/required_release_checks.yaml` if it is a required check.
4. Document it here and in the relevant operations page.

Adding a stage class under `infra/cicd/aether-cicd/stages/` changes the reference
model's printed output and gates nothing.
