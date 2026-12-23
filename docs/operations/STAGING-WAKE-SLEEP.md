---
title: Staging Wake / Sleep
slug: operations/staging-wake-sleep
section: operations
visibility: I
audience: [ops, dev-senior, architect]
status: stable
since_version: "0.1.0"
source_files:
  - .github/workflows/staging-lifecycle.yml
  - .github/workflows/deploy.yml
  - .github/workflows/staging-ttl-guard.yml
  - .github/workflows/staging-business-hours.yml
  - .github/workflows/terraform-promote.yml
  - .github/workflows/pilot-staging.yml
  - .github/workflows/reconcile-staging-plan-role.yml
  - .github/workflows/staging-smoke.yml
  - .github/workflows/amplify-status-production.yml
  - services/api/alembic/versions/20260702_delivery_infrastructure.py
  - config/runtime_deployment.yaml
  - config/deployment_profiles.yaml
  - config/staging_lifecycle_iam_policy.yaml
  - infra/aws/terraform/profiles.tf
  - infra/aws/terraform/variables.tf
  - infra/aws/terraform/profiles/staging.tfvars
  - infra/aws/terraform/modules/ecs/main.tf
  - scripts/release/check_staging_lane_contract.py
  - scripts/release/check_staging_credential_contract.py
  - scripts/release/check_staging_runtime_iam.py
  - scripts/release/check_staging_lifecycle_policy.py
  - scripts/release/bootstrap_staging_admin_key.py
  - scripts/release/ensure_staging_autoscaling_target_tags.py
  - scripts/release/check_amplify_app_contract.py
  - scripts/release/check_staging_secret_payload_contract.py
  - scripts/release/check_staging_secret_preflight_policy.py
  - scripts/release/check_staging_task_definition_contract.py
  - scripts/release/check_staging_awake_lease.py
  - scripts/release/reconcile_staging_plan_role.py
  - config/staging_secret_preflight_iam_policy.yaml
  - config/staging_secret_preflight_trust_policy.json
  - config/staging_plan_iam_policy.yaml
  - config/staging_plan_reconcile_iam_policy.json
  - config/staging_plan_reconcile_trust_policy.json
  - config/terraform_plan_state_access_policy.yaml
canonical_owner: platform@aether
estimated_read_minutes: 18
toc_depth: 3
source_hashes:
  ".github/workflows/amplify-status-production.yml": "sha256:1fa79d8e93a745af75fa9630f15ca6d4570a85ed2a7c6fc98b46eda4599d32d5"
  ".github/workflows/deploy.yml": "sha256:bd90b1bfeab25d369be1c1b2ab7ba76d02584f11cbc8032415171a59129b9dc8"
  ".github/workflows/pilot-staging.yml": "sha256:9d142bc506f2915065b583db1c3b3e8cf53ee2ebc45a728c951a31c47199bf94"
  ".github/workflows/reconcile-staging-plan-role.yml": "sha256:9609a7198eaaa6b24624b6905e2463daac9de9f484f6cefd123c3bbdd293dc07"
  ".github/workflows/staging-business-hours.yml": "sha256:a6d84dae336c8595867c3041ef72b29f503403a79e2ffd911cb85ac183b93418"
  ".github/workflows/staging-lifecycle.yml": "sha256:5899600623036adf563215b4e16a48e429738627722347506edef539c9206398"
  ".github/workflows/staging-smoke.yml": "sha256:1e006372c5d8a67257731c5eb56ca09728b97554269373614e71420782b6dce4"
  ".github/workflows/staging-ttl-guard.yml": "sha256:0a14b1e1fd8924aaf021b10fa8d072f18f2503473654b997c11e6ec927e780ab"
  ".github/workflows/terraform-promote.yml": "sha256:2168d3759a1f3e1feb731eeca2ebf0ee84c12f22aff03d4d665a30be7323b678"
  "config/deployment_profiles.yaml": "sha256:6d4535fd98bebf72519f2e03c5d2dfca190bfe7da63e76140073db051e3b6a66"
  "config/runtime_deployment.yaml": "sha256:a06f7a35966acf7aa9447d19b0d3ca7d39ef45db3ab28922ba8f4c074ab7fa8b"
  "config/staging_lifecycle_iam_policy.yaml": "sha256:b6c9ae760b6e408c63a2b4fcf277499fa4764650f32854cee9b52943a9b3e4b1"
  "config/staging_plan_iam_policy.yaml": "sha256:4339039d8d5a8e7d7b44f5679f27491129c54171cd9298a869ac91aa9402df71"
  "config/staging_plan_reconcile_iam_policy.json": "sha256:8cd18e4c0f1f2f1f0583c3705f6352e990a399cab3f08315f393ed9106cea12d"
  "config/staging_plan_reconcile_trust_policy.json": "sha256:4d413822419f32fb1cd82b99f8cabbda1b66a72c02f819d65b0213d15b14001a"
  "config/staging_secret_preflight_iam_policy.yaml": "sha256:06ad4ef9c7777eff1190d01b02536542b902692051532f640635e128d5c1403d"
  "config/staging_secret_preflight_trust_policy.json": "sha256:38c81fbb5674275998114973bd151fccb23e510d999560e14f6c3dbf591e2fc5"
  "config/terraform_plan_state_access_policy.yaml": "sha256:3ef6bc24c567f84eb9a44c8a180d0f6f14e6c4a9fabb76138cb3543e4cf150e0"
  "infra/aws/terraform/modules/ecs/main.tf": "sha256:4fe45766d02b96e3ea2b5887f35f1d1d790265f33b0647b38e6904e435cbd4e4"
  "infra/aws/terraform/profiles.tf": "sha256:3dca37890ae8fe1f354b0fc33d137224373c8ba6ceca80b6bb96c321a675d371"
  "infra/aws/terraform/profiles/staging.tfvars": "sha256:6f905b6e5aec03125db74aa3288cf81fb99b4d23f817685744105d6cb82e6b9f"
  "infra/aws/terraform/variables.tf": "sha256:2998c1fa0e770f4f79c5a3b1ef5c5578f8d850c98978a1e23b632e49eff3e3ac"
  "scripts/release/bootstrap_staging_admin_key.py": "sha256:096541627176be35c7699c30495602740fa0e44df25233c2d369258d1491f2e6"
  "scripts/release/check_amplify_app_contract.py": "sha256:b8ce2e914ba4878098b41c3bdfcf1ec5f0163876578610af5a5362004bc7bdfa"
  "scripts/release/check_staging_awake_lease.py": "sha256:7e13acfed4fef002cbf39b26e9e0c4e10ef4e9a4b1cf6445e44dbf0f90b6b704"
  "scripts/release/check_staging_credential_contract.py": "sha256:01c7eed02e4873e19be2477fe2a131c0bc0641aa7bcf9ab647187bb9575b6f23"
  "scripts/release/check_staging_lane_contract.py": "sha256:1ed6f5168b7cec0885df48405e49eaee82dfad286049b21172ec9fd6bc4e2cf3"
  "scripts/release/check_staging_lifecycle_policy.py": "sha256:001a5330f78fb4c334c3ddf56448c464355bee4b16c1640a1cbd5041be499fb5"
  "scripts/release/check_staging_runtime_iam.py": "sha256:85aa09eb552d0d57d87a169c250d97bb2d9790b865530bcf3ab5b61760e97d60"
  "scripts/release/check_staging_secret_payload_contract.py": "sha256:4108624b378be9fe306c7a24608fd6f747a7598cd175b120a524a31cd67f6e4c"
  "scripts/release/check_staging_secret_preflight_policy.py": "sha256:c1d8e7f3e28de4e0dd2fcf259cdbd3da95f2186ecee32c0dffcfca1443cd5f04"
  "scripts/release/check_staging_task_definition_contract.py": "sha256:bacb7137644328be95c7ddc027d197449413e9beb7bd7ff4451761a9f61985c6"
  "scripts/release/ensure_staging_autoscaling_target_tags.py": "sha256:2f0733c66a6df555537336d88edf30dab740b1d8c30bbaf8140bab9463cb6b00"
  "scripts/release/reconcile_staging_plan_role.py": "sha256:57bba3c35673af5cac235028f22cb716829afab7a8c2d34b3f7281ba5d2fd8ae"
  "services/api/alembic/versions/20260702_delivery_infrastructure.py": "sha256:df8a6bf971bd9db9a907414a8b7e8f0695b6a7c01aa55719e40f869509510916"
---

# Staging Wake / Sleep

Aether's staging environment is a **release rehearsal**, not a permanently
running pre-production copy. It wakes on demand, proves a release, and returns
to zero. This page is the operating procedure for that cycle and for what to do
when it goes wrong.

The cost model that makes this worth doing: staging's budget is USD 25 target /
USD 50 hard ceiling, computed against
`maximum_scheduled_awake_hours_per_month: 40` rather than 730. Hourly-accruing
resources are prorated by awake hours; per-month charges (KMS keys, Secrets
Manager secrets, alarms) accrue in full regardless of sleep, because AWS does
not prorate them either.

## The mechanism

The customer-facing Access Kit MCP Fargate service can run in staging under
the same lifecycle as the other services. It is declared outside the worker
matrix, under `profiles.staging.customer_services.access-mcp` in
`config/runtime_deployment.yaml`, with one switch (`enabled`) and a fixed
`desired_count` (1). Each lifecycle owner covers it:

- **Multiplier.** `profiles.tf` multiplies its count by `staging_state`
  (1 awake, 0 asleep).
- **No autoscaling target.** The service has none, so no request or queue
  metric can scale it back out while staging sleeps. The plan policy
  (`staging.access_mcp_lifecycle`) fails a staging plan that adds one.
- **Exact inventory.** The wake and sleep plan assertions, the sleep drain and
  the sleep verification add `AETHER-staging-access-mcp` to their exact service
  inventory only when `enabled` is true, through
  `scripts/release/staging_customer_services.py`.
- **Sleep cleanup.** It runs in the staging cluster, so the drain scales it to
  zero and stops its tasks like any other service. Its staging name matches the
  lifecycle role's `AETHER-staging-*` service grant.
- **Image check.** The rehearsal requires the MCP service to run a
  digest-pinned `aether-access-mcp` image rather than the backend image.
- **Agreement.** Terraform's `enable_access_mcp` must equal `enabled`; an
  output precondition fails the plan otherwise.

Enabling it is ordered, because the staging account owns its own
`aether-access-mcp` repository. Every step is a reviewed change to
`profiles.staging.customer_services.access-mcp`. Every staging planner reads
that entry: the lifecycle wake and sleep plans and the `pilot-staging.yml` plan
pass it as workflow inputs (`staging_customer_services.py --promote-inputs`, reading
the file at the release commit Terraform plans, via `--runtime-file`),
and the `infrastructure.yml` remote CI plan passes it as Terraform variables
(`--terraform-vars`). The applied MCP state therefore survives every wake, sleep
and pilot plan. A direct `terraform-promote.yml` staging dispatch must pass the
same values (print them with `--promote-inputs`), or the agreement precondition
fails the plan:

1. Set `repository: true` and plan and apply staging (which passes
   `enable_access_mcp_repository=true`). *Declared in the runtime matrix; the
   repository exists once the next reviewed staging apply runs.*
2. Publish an image with **Publish Access Kit MCP image** (`target: staging`,
   from `main` or `staging`), using the staging environment's
   `AWS_ACCESS_MCP_PUBLISH_ROLE_ARN`.
3. Set `image_digest` to the published digest and `enabled: true`; for
   delegated sign-in also `oauth: true`, and for host self-registration
   `dcr: true`. Plan and apply.
4. Before that apply, update the live `AetherStagingDeploy` policy to the
   reviewed `config/staging_apply_iam_policy.yaml`. It adds management and
   `iam:PassRole` for `AETHER-staging-access-mcp-execution` and
   `AETHER-staging-access-mcp-task`. The role is managed outside Terraform, and
   the effective-policy check blocks the apply until it matches.

The helper rejects inconsistent states (enabled without a repository and
digest, OAuth without the service, DCR without OAuth, a mutable tag), and a
Terraform output precondition fails any staging plan whose MCP inputs differ
from the entry.

`staging_state` is a **root Terraform variable**, not a tfvars constant, with
a validated domain of `awake | asleep` and a default of `awake`. It resolves
against `config/runtime_deployment.yaml` →
`profiles.staging.staging_state.states.<state>.desired_count_multiplier`
(`awake: 1`, `asleep: 0`).

`profiles.tf` applies that multiplier to task count and both autoscaling bounds
for both lanes:

- `desired_count`
- the autoscaling **floor** (`min_capacity`)
- the autoscaling **ceiling** (`max_capacity`)

The awake values define the reviewed capacity envelope. In the asleep state,
both autoscaling bounds become zero so queue or request metrics cannot scale a
service back out. The reviewed wake plan restores the declared awake bounds. In
the full lane, Terraform also scales the capacity provider's guaranteed
`base_count`. The **pilot** lane instead pins `base_count = 0` for both awake
and asleep states: staging uses a single FARGATE provider at weight 100, so
`desired_count` alone controls task capacity. This stable strategy is important
because the AWS Terraform provider marks changes to
`aws_ecs_service.capacity_provider_strategy` as replacement-only. Pilot plan
policy fails before apply if an ECS service or scaling target would be
replaced, scaling-target tags would be removed, an Aether Auth0 resource would
be deleted, or a deferred Auth0 surface would be mutated. The Aether Auth0 path
covers the web client and the `aether_cli` client, credentials, grant and DB
connection, which a pilot plan may create or update.

The floor and pilot's stable strategy are not decoration. The `api` service's
`desired_count` is `ignore_changes`d in `modules/ecs` so an apply cannot fight
Application Auto Scaling mid-scale-out; on an already-applied workspace the
scaling target is the only lever that still reaches a running service. So
`asleep` has to set desired count and both autoscaling bounds to zero. Pilot's
capacity-provider base stays zero in both states; waking restores the reviewed
`max_capacity` ceiling. For the full lane, a guaranteed on-demand floor of 1
contradicts a desired count of 0; `scripts/release/check_delivery_topology.py`
rejects `base_count > desired_count`.

The consequence that matters operationally: **an asleep environment owns exactly
the same services, the same roles and the same queues as an awake one.** Waking
is flipping one input, not planning a differently-shaped topology. Staging runs
the same consolidated 2-service shape as `production` — `api` plus
`lean-worker` hosting all eight worker roles — so the packing itself is
rehearsed before production sees it, sized one step down at 1 vCPU / 4 GiB for
the worker.

The shared Auth0 database connection has one `auth0_connection_clients`
Terraform owner because that resource controls the entire enabled-client set.
The pilot state migration moves the Aether resource address and forgets the
old Kyber duplicate with `destroy = false`; it preserves the existing remote
Kyber association without running or provisioning Kyber's deferred operator
workflows.

Before a rehearsal can create a wake plan, it binds the immutable release to
the exact current `staging` SHA and verifies the build run, manifest checksum,
staging profile/lane, every packaged SPA/migration/configuration digest, and
the explicit lane identity evidence. It then validates delivery and rehearsal
credentials, assumes the exact `AetherStagingDeploy` role through the staging
GitHub environment, checks live ECR image-pull grants, and verifies the current
ECS task-definition/secret-mount contract. Before wake planning it also verifies
that both live services select the staging DynamoDB cache table, that the table
is active, and that every live task role is allowed all required cache
operations on that table. The task-definition contract checks the active
identity-verification key and previous-key companion mount when
`identity_verification_secrets_enabled` is true. This input is carried through
the reviewed wake and sleep plan/apply handoffs, and the plan artifact binds
its value so apply cannot change the secret-mount shape. The promotion workflow
checks both Secrets Manager `AWSCURRENT` versions before it plans or applies a
task revision with those mounts. For first-time setup, apply with the input
false, populate both secrets, then create a fresh reviewed plan with it true. The
same input reaches the pre-wake task-definition contract check and is forwarded
to canonical delivery (`deploy.yml` `identity_verification_secrets_enabled`), so
a first-time `false` rehearsal is checked against the shape it actually wakes.
Pilot also proves that the configured GitHub
credential can safely write and then remove a disposable repository secret—the
same persistence path used only if the post-readiness admin bootstrap is needed.
The preflight's `iam:SimulatePrincipalPolicy` call runs with the deploy-role
session and is covered by the delivery/apply contract, not the separate
`AetherStagingLifecycle` policy manifest.
Any failure blocks wake planning. After Terraform apply, the promotion workflow
repeats the cache-role check against Terraform outputs. After the reviewed wake,
the lifecycle dispatches canonical delivery with that same release run and
checksum; delivery independently verifies the artifact before running its
single migration task, rolling ECS, or publishing static origins. The delivery
job revalidates the awake lease immediately before each static-origin write,
not only before ECS mutations.

## Commands

Everything runs through `.github/workflows/staging-lifecycle.yml`
(`workflow_dispatch` only — there is no schedule on it). The `action` input
takes exactly six values.

| `action` | Jobs run | Use |
|---|---|---|
| `plan-wake` | `wake-plan` | Produce a reviewed awake plan and stop. |
| `validate` | `wake-validate` | Re-verify an existing reviewed plan (needs `plan_run_id`). |
| `apply-wake` | `wake-validate`, `wake-apply` | Wake using an already-reviewed plan (needs `plan_run_id` + `plan_checksum`). |
| `plan-sleep` | `sleep` (plan + verify only) | Produce and verify an asleep plan without applying. |
| `apply-sleep` | `sleep` (plan + verify + apply) | Return staging to zero. |
| `full-rehearsal` | all of the above plus `rehearse` | The complete cycle. |

The ML digest is profile-dependent. Staging, demo, preview, and
`production` run inline ML (`remote_ml: false`) and must leave this input
empty. Only profiles with a dedicated remote ML service require the immutable
serving-image digest.

```bash
# Wake for a manual investigation (remote-ML profiles only; omit the ML input
# for staging and other inline-ML profiles)
gh workflow run staging-lifecycle.yml \
  -f action=plan-wake \
  -f ml_image_digest=sha256:<64hex> \
  -f backend_image_digest=sha256:<64hex> \
  -f max_awake_hours=4

# plan-wake prints both values in its log and run summary
# ("Reviewed wake plan": plan_run_id and plan_checksum).
gh workflow run staging-lifecycle.yml \
  -f action=apply-wake \
  -f plan_run_id=<run id from plan-wake> \
  -f plan_checksum=<reviewed.tfplan sha256>

# Return to zero — ALWAYS run this, even after a failed wake
gh workflow run staging-lifecycle.yml \
  -f action=apply-sleep \
  -f ml_image_digest=sha256:<64hex>

# The whole rehearsal in one dispatch
gh workflow run staging-lifecycle.yml \
  -f action=full-rehearsal \
  -f ml_image_digest=sha256:<64hex> \
  -f release_run_id=<successful "Immutable delivery" build-only or deployed run id> \
  -f release_manifest_checksum=<approved release.json sha256> \
  -f max_awake_hours=4 \
  -f promote_timeout_minutes=180
```

### Inputs

| Input | Default | Constraint |
|---|---|---|
| `action` | `validate` | one of the six above |
| `ml_image_digest` | — | required for wake or sleep **plans** only when the selected profile has `remote_ml: true`; optional for inline-ML profiles such as staging |
| `backend_image_digest` | — | ignored when `release_run_id` is supplied |
| `release_run_id` | — | required for `full-rehearsal`; must be a successful `.github/workflows/deploy.yml` build-only or deployed run with a successful immutable-build job |
| `release_manifest_checksum` | — | required for `full-rehearsal` |
| `plan_run_id` | — | required for a standalone `validate` / `apply-wake` |
| `plan_checksum` | — | required for a standalone `apply-wake` |
| `max_awake_hours` | `4` | integer 1–8 (`MAX_AWAKE_HOURS_CAP`) |
| `identity_provider_proof` | `required` | `required` or `deferred`. `deferred` skips only the provider-connection steps (connection bootstrap, live identity-continuity scenarios, the evidence capture that binds their run summary, proof-pack collection), writes `identity-provider-proof-deferred.json` with `counts_as_identity_continuity_proof: false`, and needs no `IDENTITY_STAGING_PROVIDER_*` secrets. Such a run is not identity-continuity proof. The pilot wrapper passes it through. |
| `promote_timeout_minutes` | `180` | digits; bounds the wait for a dispatched promotion **including its environment approval** |

`select-profile` validates every one of these before any job that costs money
runs, and additionally re-derives the profile from canonical configuration:
`profiles/staging.tfvars` must exist, `config/deployment_profiles.yaml` →
`profiles.staging` must declare `class: staging`, `wake_sleep: true` and a
`budget.hard_monthly_spend`, and `config/runtime_deployment.yaml` must declare
both `awake` and `asleep` states.

### Environment and identity

| Constant | Value |
|---|---|
| ECS cluster | `AETHER-staging` |
| Region | `us-east-1` |
| Awake-lease SSM parameter | `/aether/staging/lifecycle/awake-until` |
| Terraform state key | `profiles/staging/terraform.tfstate` |
| AWS role | `secrets.AWS_STAGING_LIFECYCLE_ROLE_ARN` |
| Secret payload preflight role | `secrets.AWS_STAGING_SECRET_PREFLIGHT_ROLE_ARN` |
| ECS metadata read role | `secrets.AWS_TERRAFORM_PLAN_ROLE_ARN` (`AetherStagingPlan`) |
| Promotion workflow | `.github/workflows/terraform-promote.yml` |

The canonical profile and state key do not change between staging lanes. Every
staging lifecycle, delivery, promotion and smoke dispatch carries the explicit
`deployment_lane` token (`full` or `pilot`). The staging lifecycle defaults to
`pilot` and passes that value into each promotion; the multi-profile
`terraform-promote.yml` dispatch defaults to `full` so non-staging profiles
remain valid, and a direct staging promotion must explicitly select `pilot`.
`full` keeps the existing rehearsal including Kyber/workforce checks. `pilot`
is the complete lean AWS customer
staging path: it still provisions and verifies the Aether backend and public
surfaces, durable state, Stripe billing/webhooks/entitlements, tenant isolation,
observability, migrations, lifecycle controls and smoke coverage; only Kyber
operator/workforce identity and GCP/Google hosting/credentials are deferred.

Pilot admission is fail-closed. The repository contract validator checks the
bootstrap/ECS Stripe wiring before planning, and the promotion preflight also
requires populated current versions for the four self-service Stripe price
secrets (`aether/stripe-price-alpha`, `-beta`, `-gamma`, and `-delta`).
The staging profile sets `stripe_annual_prices_enabled = true`, so pilot tasks
also mount the yearly `aether/stripe-price-{beta,gamma,delta}-annual` secrets;
the same preflights then require those three to hold a current version, and
the pilot plan requires them at their canonical Terraform addresses (bootstrap
them, then run `staging-state-reconcile`, which discovers and imports them).
Both lanes also mount the optional feature keys the staging profile lists in
`feature_secrets_enabled` (`aether/work-evidence-signing-key`,
`serpapi-api-key`, `dataforseo-login`, `dataforseo-password`, `dune-api-key`);
the same preflights require each listed key to hold a current version and to
sit at its canonical Terraform address before a plan.
Epsilon, Omicron, and Omega remain contract-tier operator mappings and are not
part of the self-service pilot critical path. The secure bootstrap rejects
malformed or placeholder values before writing them; the workflow preflight
reads metadata only and never prints or invents a price ID.
If one of the four self-service price secrets predates the staging CMK, the pilot
reconcile path can re-encrypt it with an explicit
`migrate_legacy_secret_kms=true` and `MIGRATE-STAGING-SECRETS` confirmation;
the migration uses metadata-only Secrets Manager calls and does not read the
secret value.

The staging Amplify preflight is also race-safe for a merged `staging` push. The
staging web app can auto-start its reviewed-commit build before
the pilot wrapper reaches its provenance gate, so the gate waits for an active
job only when its commit is exactly the reviewed SHA. It polls for up to 15
minutes, then requires a terminal `SUCCEED` status and the exact commit; an
active job for another commit, a failed build, or a timeout remains a hard
failure. This keeps the process bounded without accepting stale or unverified
artifacts.

The pilot wrapper treats `plan-sleep` and `apply-sleep` as cleanup actions:
after the contract job, it skips credential, secret-payload and Amplify
readiness checks that require application values or current app artifacts, then
still dispatches the canonical lifecycle authority. A direct apply cannot use
the requested `staging_state` input to bypass a preflight; only the explicit
sleep-only `secret_preflight_required=false` flag is accepted, and the apply
must prove that the reviewed plan artifact itself records `staging_state=asleep`.

## Wake

`staging-lifecycle.yml` never runs Terraform itself. It dispatches
`terraform-promote.yml` and waits, so waking staging goes through the **same**
reviewed-plan machinery as a production apply.

1. **Resolve the backend digest.** If `release_run_id` is supplied, the run is
   verified to be a successful `deploy.yml` run, `release.json` is validated by
   `scripts/release/release_manifest.py` against its commit SHA and the
   approved checksum, and the digest is read from
   `artifacts.backend_image.digest`. A separately supplied
   `backend_image_digest` must match it exactly.
2. **Dispatch the reviewed plan** with `action=plan`, `profile=staging`,
   `deployment_lane=full|pilot`, `staging_state=awake` and both digests. Run
   the workflow-dispatch command and capture the exact run URL returned by
   GitHub. If GitHub does not return a run ID, the handoff fails closed rather
   than guessing from concurrent-run history. Completion is awaited up to
   `promote_timeout_minutes`.
3. **Verify the plan artifact.** All 16 `reviewed.*` files must be present and
   non-empty; `reviewed.profile == staging`;
   `reviewed.state-key == profiles/staging/terraform.tfstate`;
   `reviewed.state-bucket` and `reviewed.state-lock-table` must be present and
   syntactically valid;
   `sha256sum --check` on `reviewed.tfplan.sha256`; `reviewed.commit` a
   40-character SHA.
4. **`wake-validate` re-verifies independently**, at the reviewed commit, from a
   fresh download — the checksum must match the approved one, the Terraform
   version must be concrete, and the 24-hour expiry window must be intact and
   unexpired. It then runs
   `check_terraform_plan_policy.py --profile staging` and
   `check_cost_model.py --profile staging` against the resulting inventory.
5. **Assert the awake shape.** The planned ECS desired counts are compared by
   exact dictionary equality against the counts computed from
   `runtime_deployment.yaml × awake multiplier`, using deploy.yml's naming rule
   (`api` → `AETHER-staging-backend`, every other key →
   `AETHER-staging-<key>`). An extra planned service, a missing one or a wrong
   count all fail. Awake is 1 API task and 1 `lean-worker` task.
6. **`wake-apply` dispatches `action=apply`** with the plan run ID and checksum
   taken from `wake-validate`'s outputs — never straight from the dispatch
   inputs.
7. **Wait for readiness**: `aws ecs describe-clusters`, then
   `aws ecs wait services-stable` across every service in the cluster. Zero
   services after a wake is an error.
8. **Arm the awake lease before apply, then refresh it after readiness.**

### Aurora resume

`profiles/staging.tfvars` sets `aurora_min_acu = 0` / `aurora_max_acu = 2`.
Aurora Serverless v2 with a zero floor **auto-pauses when idle**, so a woken
staging environment starts with a paused database.

Staging also retains a separate pre-existing Aurora cluster named
`aether-staging`; it is not the Terraform-created `aether-staging-aurora`
cluster. The one-time `staging-state-reconcile.yml` path accepts only that
exact identifier plus the explicit `IMPORT-LEGACY-STAGING-AURORA` confirmation.
It validates the live cluster and writer identity, imports metadata only, and
does not alter data, credentials, encryption, networking, backups, tags, or AWS
settings. The next ordinary reviewed staging plan must set this legacy
cluster's capacity to min 0 / max 2 with a 300-second idle pause. Its plan gate
rejects creation, deletion, replacement, duplicate ownership, or any unrelated
attribute drift. The reviewed Terraform promotion—not the state import—is what
applies that scale change, then verifies the exact auto-pause configuration on
both the legacy cluster and the canonical Terraform-managed staging cluster.
The scale checks are metadata-only and do not connect to the databases.
Auto-pause removes idle compute charges, but storage
and other non-compute charges continue; open database connections also prevent
automatic pausing.

This is intentional and is the single largest reason staging's budget is USD 25
rather than production's USD 150: paused Aurora instances incur no compute
capacity charge while idle. Storage and other non-compute charges still accrue.
The operational consequence is a **cold start on the first database
connection after a wake**. Nothing in the workflow explicitly resumes the
cluster; the first query does it. Expect the first `/v1/ready` probe and the
migration task to absorb that latency, and do not treat a slow first response
as a regression. `production` deliberately does not share this behaviour —
see the rejected lever in [Cost Optimization](COST-OPTIMIZATION.md#rejected-lever-1--drop-the-aurora-floor-to-0-acu).

### The awake lease

The lease is one SSM Parameter Store `String` at
`/aether/staging/lifecycle/awake-until` holding an **absolute UTC deadline**
(`%Y-%m-%dT%H:%M:%SZ`). `wake-apply` writes `now + max_awake_hours` before it
dispatches the reviewed apply, so a failed or abandoned apply is still bounded.
After the services become ready, the workflow refreshes the deadline from the
same original `awake_since`; the refresh never resets the total-awake clock.

| Actor | Effect on the lease |
|---|---|
| `staging-lifecycle.yml` → `wake-apply` | arms `now + max_awake_hours` before apply, then refreshes it after readiness (1–8 h, default 4) |
| `staging-ttl-guard.yml` mode `extend` | **overwrites** with `now + extend_hours` (1–4 h); does not add to the existing deadline |
| `staging-lifecycle.yml` → `sleep` | deletes it (`always()`) |
| `staging-ttl-guard.yml` enforcement | deletes it after scaling to zero |

### Business hours

`staging-business-hours.yml` keeps staging up for demos on weekdays and asleep
otherwise, in New York time:

| When (Mon–Fri) | What it starts |
|---|---|
| 08:15 | `plan-wake` for the newest release built from `staging`, then `apply-wake` with that run's reviewed `plan_run_id`/`plan_checksum` and `max_awake_hours=8`. Staging is ready at about 08:45. |
| 17:00 | `apply-sleep` with the same newest release's backend digest and commit (`backend_image_digest`, `intended_release_sha`), so the reconcile can bind Terraform to an image tagged with the reviewed commit. If no release can be found or read (listing, download, checksum or release JSON errors), the sleep still runs and stops staging; only the Terraform state reconcile fails, loudly. |

"Newest release" is the newest successful push-to-`staging` delivery run that
still carries its `release-<sha>` artifact. The workflow lists runs unfiltered
and selects successful ones itself, because GitHub's `?status=success` run
index can lag a finished run by over half an hour and would otherwise pick an
older release whose commit no longer matches the staging Amplify build.

It holds no AWS credentials and runs no Terraform. It dispatches the same
lifecycle actions an operator would, so every check above still applies:
`apply-wake` re-validates the plan it was handed, and `terraform-promote.yml`
stays `workflow_dispatch`-only and applies only the stored plan. Each
transition has two UTC crons, one per New York offset (EDT and EST). The run
acts only on the cron that matches the current offset, so daylight-saving
changes need no edits. The 8-hour lease outlasts the 17:00 sleep, and the TTL
guard still scales staging to zero if a sleep is missed.

For a demo outside these hours, dispatch the workflow with
`transition=wake`, and later `transition=sleep`.

**Identity-key mounts on the schedule.** Scheduled wakes and sleeps pass
`identity_verification_secrets_enabled` from the repository variable
`STAGING_IDENTITY_VERIFICATION_SECRETS_ENABLED`, which defaults to `false`. The
two identity-verification key secrets stay empty until first-time setup
populates them, and a plan with mounts fails the key-version check, so the
schedule could otherwise neither wake nor sleep cleanly. Set the variable to
`true` once both keys have versions.

**Holding the scheduled wake.** While the repository variable
`STAGING_WAKE_HOLD` is `true`, the 08:15 timer skips its wake and reports a
notice, so a new release on `staging` is not deployed to staging by the schedule.
The 17:00 sleep is never held, and a manual dispatch with `transition=wake` is
never held. Unset the variable or set it to anything other than `true` to
resume the weekday wake. Separately, `deploy.yml` only mutates ECS on a push to
`staging` when `STAGING_RUNTIME_ENABLED` is `true`; a push otherwise builds the
release without rolling it out.

## The TTL guard

`.github/workflows/staging-ttl-guard.yml` runs **hourly at minute 17 UTC** and
is the backstop for a rehearsal that never returned to sleep.

**Not armed without the lifecycle role.** When `AWS_STAGING_LIFECYCLE_ROLE_ARN`
is not configured, the guard has no credential to read the lease or enforce the
TTL, reports it is a NO-OP and exits green — staging may still be running and
will **not** be guarded; that is **not** a claim that staging is asleep. The
moment the role is wired it enforces exactly as below, fail-closed in both
directions.

When armed, the guard first validates and assumes
`AWS_TERRAFORM_PLAN_ROLE_ARN` (`AetherStagingPlan`) to inspect the effective
`AetherStagingLifecycle` IAM policy. Only after that inspection succeeds does it
assume `AWS_STAGING_LIFECYCLE_ROLE_ARN` for SSM/ECS lease enforcement. The
lifecycle role therefore never needs IAM policy-read permissions merely to run
the TTL guard.

Its design constraints are deliberate and worth understanding before relying on
it:

- It **never runs Terraform** and **never dispatches a reviewed apply**.
  `terraform-promote.yml` is `workflow_dispatch`-only precisely so no timer can
  reach an apply.
- Its only enforcement is ECS scale-to-zero plus clamping staging Application
  Auto Scaling bounds to `0..0` — operations that can only *reduce* compute.
- **A missing, empty, unparseable or `None` lease is treated as expired.** So is
  a lease more than `MAX_TOTAL_AWAKE_HOURS` (12 h) in the future.
- On a scheduled run the mode is forced to `enforce`; it cannot degrade to
  `report-only`.

Modes:

```bash
# Look, don't touch
gh workflow run staging-ttl-guard.yml -f mode=report-only

# Buy more time — refused if staging is already asleep, reason mandatory
gh workflow run staging-ttl-guard.yml \
  -f mode=extend -f extend_hours=2 \
  -f extend_reason="investigating intermittent graph-writer lag in rehearsal 412"

# What the hourly schedule does
gh workflow run staging-ttl-guard.yml -f mode=enforce
```

When enforcement fires it, in order: refuses to act unless the cluster is
literally `AETHER-staging`; checks the exact scalable-target set and ownership
tags; sets every service's `--desired-count 0`; registers every matching
scalable target at `--min-capacity 0 --max-capacity 0`; deletes the lease; then
re-reads the cluster to compute residual tasks. Task counts come from the projected
`taskArns[]` list, never the length of the raw `list-tasks` response object,
which is always 1 and once made every run report a phantom residual task.
Conflicting or missing target tags never
produce a false green: the guard still attempts ECS scale-to-zero and task
stopping, while failed autoscaling-bound enforcement remains visible. Missing
tags are repaired only by the reviewed Terraform apply path, which verifies
them after applying.

**A successful enforcement makes the run red on purpose.** The guard emits an
error telling the operator to run `staging-lifecycle.yml` with
`action: apply-sleep` to reconcile Terraform state, because the guard changed
live desired counts and autoscaling bounds *outside* Terraform. A green TTL
guard run means nothing needed doing; a red one is either "I cleaned up after
you, now reconcile" or "I could not clean up, intervene manually".

## Full rehearsal

`action=full-rehearsal` runs wake → rehearse → sleep. The `rehearse` job is the
only job in the workflow behind a GitHub environment (`staging`); the apply
approvals live in `terraform-promote.yml`.

The production web app (`AETHER-production-web`, the former public status app,
which now serves every production host) is established separately from the
staging runtime wake. It is pilot-only until the production backend exists: no
sign-in, sign-up or status links, and leads go to the always-on lead intake. The
staging preflight's production-status check requires that pilot-only setting
and the intake URL. On a merged `main` push, `amplify-status-production.yml` waits
for the exact main integration authority and performs a read-only state
assessment. A clean, unbound legacy app (no manual branches and no live
domain mappings) is bound to the repository and its production `main` branch
in a one-time bootstrap that stops before release. A reviewed administrative
step then restores `status -> main`; the next dispatch deploys the exact merge
SHA and verifies the public `status.olympuslabsml.com` association and its live
CNAME target. If legacy branches or mappings remain, CI fails closed instead
of attempting a domain mutation. Repository-backed runs never delete branches
or call `UpdateDomainAssociation`; they verify the AVAILABLE association and
its mappings (every host to `main`) before release. The app has one branch,
`main`, which builds the unified site for every host. The staging preflight's
production-status check covers the branch's settings and job. Squarespace
remains authoritative.
A repository-backed status app is updated in place on later runs; it is never
treated as a staging ECS or Terraform mutation. The workflow binds `main`
with auto-build off, so only its gated release publishes a push. Since a job can
still be active (started from the console, or by an earlier auto-build), the
workflow reuses an active exact-SHA
job that started after it applied the build settings, waits for every other
active job (including an earlier auto-build with the previous settings) to
clear, and starts a release only when no matching job exists.

Steps, in order, with what each proves:

1. **Exact-artifact delivery.** Before any wake plan is dispatched, the
   lifecycle has verified that the immutable source run is a successful build
   for the exact current `staging` SHA, and that its manifest profile/lane,
   checksum, packaged artifacts, and lane evidence match the selected run.
   After the reviewed wake applies and services are ready, it dispatches
   canonical `deploy.yml` with the same immutable source run ID and approved
   manifest checksum. Delivery independently repeats the source and artifact
   verification, acquires the release without rebuilding, and requires its
   backend digest to equal the digest pinned by the reviewed wake plan.
2. **Canonical migrations, ECS rollout, and static publication.** `deploy.yml`
   applies the packaged migration using the exact release image, registers and
   rolls every lane-selected ECS service, waits for readiness and its golden
   path check, and publishes the selected SPA archives to their private S3
   origins. Its deployment evidence is tied to the exact delivery run. Pilot
   publishes Aether only; full also publishes Kyber. The rehearsal does not
   repeat these mutations: it verifies the recorded migration/service rollout,
   checks **every** live ECS service uses the approved image, and compares the
   S3 origin bytes with the approved archives. The public Amplify apps
   (Olympus, Aether, docs, app, and status) are a separate delivery surface;
   their exact-head builds and staging-domain checks belong to the Amplify
   delivery/smoke workflows, not this private S3-origin verification.
3. **Migration evidence.** The canonical delivery must record exactly one
   successful migration task using the approved image. Migration success alone
   does not prove runtime readiness. A prior task used an older image and
   failed when `delivery_jobs` already existed; the current migration adopts
   a pre-existing table only after validating its required columns and creates
   missing indexes idempotently. Canonical delivery now rolls the exact
   manifest-bound staging image before this migration runs, so the rehearsal
   cannot migrate with the stale task-definition image that caused that
   failure.
4. **Backend readiness.** The rehearsal checks `/v1/ready` to prove the
   database revision matches the packaged head; `/v1/health` and `/v1/ready`
   must both return 200. A prior rehearsal completed migrations but `/v1/ready`
   returned 503 because the ECS task role lacked table-scoped
   `dynamodb:DescribeTable` for the configured staging cache. That permission
   is now present in the Terraform task-role policy and has been verified in
   the live policy; the all-action, exact-table simulation also runs before
   wake and after Terraform apply. This history is not evidence of a successful
   rehearsal.
5. **First-admin handoff (pilot only).** Only after migration and readiness
   succeed does the lifecycle validate/reuse a working `STAGING_ADMIN_API_KEY`
   or, when absent/stale and the durable database marker is unclaimed, create
   one through the staging-only first-admin route. The helper stores a new key
   as a GitHub repository secret before making the one-time request, then
   verifies `/v1/me` reports admin scope. If an earlier attempt left a claimed
   marker, the status endpoint compares the saved candidate against the marker
   hash without returning either value: only the exact same candidate can
   resume the idempotent request. A different/unverifiable candidate, uncertain
   status, non-authentication error, or authenticated non-admin key fails
   closed; never replace it with a different key. The full lane does not enable
   this route and still requires a pre-existing durable `ak_...` admin key.
6. **Lane-specific identity and static-origin checks.** Pilot checks Aether only
   and explicitly defers Kyber workforce identity and its Google/GCP
   prerequisites. The full lane additionally runs the Kyber workforce
   identity contract and live identity probe, including the API callback
   `https://<api-domain>/v1/kyber/auth/callback`; the Kyber SPA origin remains
   the separate WebAuthn origin. Each selected lane's S3 static origin must
   contain `index.html`. The public Amplify apps have their own
   delivery/smoke gate; this lifecycle step does not claim to publish or verify
   those Amplify domains. Staging does not attach the production custom domain
   or a production status API URL. When `enable_frontend_previews` is on, the
   staging apply also keeps the per-PR preview app and the API's preview CORS
   suffix
   ([Preview Environments](PREVIEW-ENVIRONMENTS.md)); previews call the staging
   API, so they work only while staging is awake.

   Before apply, promotion separately verifies that every ECS-mounted
   application secret has an `AWSCURRENT` version and, when canonical Aurora
   exists, its AWS-managed `MasterUserSecret` reports `active`. Terraform
   creates encrypted secret stubs but never invents values. The metadata check
   does not print secret material. Pilot requires the core application secrets,
   first-admin bootstrap token, and four real recurring Stripe test-price
   secrets, plus the three yearly price secrets while the staging profile
   enables `stripe_annual_prices_enabled`; Kyber Google credentials are
   deferred. Full requires the base
   application secrets and Kyber pair, not the pilot-only Stripe price
   secrets. Both lanes also require every optional feature key that
   `feature_secrets_enabled` lists. Value-safe checks validate `sk_test_`, `whsec_`, and `price_`
   formats, verify the Stripe test catalog, and use the dedicated
   `AetherStagingSecretPreflight` role. The lifecycle role's only application
   secret exception is `aether/first-admin-bootstrap-token-*`, with KMS decrypt
   constrained to the staging CMK and Secrets Manager encryption context. The
   pilot metadata smoke check uses the read-only `AetherStagingPlan` role; it
   does not broaden the secret-preflight role. After apply,
   `check_staging_task_definition_contract.py` verifies the registered API and
   `lean-worker` task definitions match the selected lane, including pilot
   Stripe mounts and absence of deferred Kyber mounts; a stale revision fails.
   Checks that run before delivery (the post-apply gate, the lifecycle
   preflight and delivery's own pre-mutation check) pass `--revision
   family-latest`: they validate each family's latest ACTIVE revision, which is
   the one delivery clones. The API service ignores Terraform task-definition
   drift, so between apply and delivery it still runs the revision delivery is
   about to replace. Post-delivery checks keep the default, the running
   revision.
7. **Tenant isolation.** The run uses the verified durable staging admin
   key to create two fresh run-scoped tenants and one API key for each: an
   `enterprise` primary tenant (graph Connectivity and ML Prediction are
   gamma-gated) and a `pro` isolation peer with `read` and `write` only. The
   peer is `pro` because it resolves an identity of its own for the
   cross-tenant entity check, and `/v1/identity/*` requires beta or above.
   Identity resolution itself is on because staging tasks set every flag in
   `runtime.flags.task_environment` of `config/release/feature_flags/staging.yaml`.
   The raw keys are masked and held only in the runner environment; they are
   never committed or uploaded. Their `tenant_id` values must differ. The
   primary tenant writes a consent record for a unique subject and reads it
   back; the peer's read of that subject must be refused or return no record,
   and any visible record is a breach that fails the run. (The route is keyed
   by data subject and answers `200 {"consent": null}` for unknown subjects, so
   a bare 200 is not itself a breach.) An unauthenticated `/v1/me` must fail
   closed.

   The rehearsal then provisions a run-scoped publishable web key and provider
   connection and runs ten live, tenant-authenticated identity-continuity
   scenarios: import-first/SDK-later, shared-device non-merge, bad-merge split,
   agent/person separation, shared-email review, cross-tenant blocking,
   deleted/suppressed identity blocking, multi-SDK same-user, connector
   reimport idempotency, and projection restatement. It also runs fixture-backed
   and authenticated live Playwright identity UI evidence. The capture process
   redacts API transcripts before recording them and packages the scenario and
   UI results as a retained proof artifact.
8. **Capability checks.** `scripts/staging_capability_matrix.py --json`,
   `scripts/smoke_test.py` (the tenant key covers data-plane checks; the
   encrypted durable `STAGING_ADMIN_API_KEY` (`ak_` plus 24 alphanumeric
   characters) is supplied only after the post-wake `/v1/me` admin validation,
   then to the two admin diagnostics probes), then explicit probes for
   auth, consent/privacy
   (records, retention manifest, DSR), ingestion (a canonical `page` event for
   a consented subject, which must be reported `accepted`, not merely HTTP
   200), **queue-worker drain**
   (polls analytics for the ingested event for up to 300 s; failure to drain is
   reported as the `lean-worker` execution group not draining — this is the
   check that proves consolidation actually works), graph, analytics, and
   inline ML (`/v1/ml/models` plus the unique in-process `/models` probe,
   since staging runs `remote_ml: false`).
9. **Synthetic-seed exclusion and empty state.**
   `scripts/validate_frontend_data_truth.py`, plus a probe that an unknown
   subject returns no records, plus a scan of the response for the markers
   `demo`, `synthetic`, `sample-tenant`, `lorem`.
10. **Baseline load.** `scripts/load_smoke.py --users 10 --duration 60
   --api-key "$REHEARSAL_TENANT_API_KEY"`, so the load path exercises the same
   authenticated tenant contract as the capability probes.
11. **Failure and retry.** A malformed ingest payload must be a 4xx — a 5xx is a
   server error and a 2xx means it was accepted. The retry probe records a
   consent receipt for its subject, its first write must be accepted, and the
   identical retry must be reported as a duplicate, never a 5xx.
12. **Rollback rehearsal.** Refuses to run outside the `AETHER-staging` cluster.
   Rolls `AETHER-staging-backend` back to the previous task-definition revision,
   waits for stability, asserts the rollback took effect and `/v1/health` is
   200, then restores the current revision and waits again. On the first
   approved revision there is no earlier task definition, so the step records
   `not_applicable` instead of fabricating a rollback; every later revision must
   execute and verify both rollback and roll-forward.
13. **Evidence collection.** ECS service state, log groups, CloudWatch metrics,
    `release.json`, and a cost-model run are collected with required AWS
    permissions. Missing or unreadable evidence is a rehearsal failure; no
    command is allowed to turn an evidence error into a false green.
14. **Tenant cleanup.** Every run-scoped tenant recorded by the bootstrap or
    registration marker is removed with `DELETE /v1/admin/tenants/{id}`, falling
    back to `POST .../deactivate`, using the first-admin bootstrap key, whose
    tenant is a platform operator in staging. Both admin paths revoke durable API keys,
    invalidate and verify the Redis auth-cache entries, and revoke contained
    public ingest identifiers before deleting or deactivating the tenant. A
    successful DELETE must return a `cleanup_complete` receipt after erasing
    every rehearsal surface (consent/DSR and propagation indexes, feed and SDK
    Bronze/Silver/Gold records, analytics, profiles, graph projection, and
    identity scenario execution evidence); billing and security-audit evidence
    retained by policy is detached rather than silently claimed erased. The
    workflow uploads redacted scenario transcripts before deleting the
    tenant-bound evidence rows. Marker IDs are validated and cleanup refuses
    to guess when a marker is malformed or absent. Cleanup attempts every
    recorded tenant even if one delete and its deactivation fallback fail, then
    fails the step with the complete list of failures; neither operation may
    silently succeed with an unknown state.

## Sleep

The `sleep` job runs `if: always()`. That is the point of it: staging returns to
zero even when the wake failed, the migration failed, smoke failed, load failed,
the rollback rehearsal failed, or evidence collection failed. It reports the
upstream failure but never repairs or masks it — the `outcome` job re-raises it
at the end.

1. **Record what is being cleaned up after.** Any of `wake-plan`,
   `wake-validate`, `wake-apply` or `rehearse` in `failure`/`cancelled`/
   `timed_out` sets `validation_result=failure` for the summary.
2. **Skip only when provably at zero.** The reviewed sleep plan is skipped only
   if the cluster exposes no ECS services at all, or
   `length(services[?desiredCount>`0`])` is zero. Note this consults
   `desiredCount` only.
3. **Generate the reviewed sleep plan** — dispatch `terraform-promote.yml` with
   `action=plan`, `staging_state=asleep`, same 300 s discovery window with the
   same hard failure on ambiguity.
4. **Verify the plan and assert the asleep shape.** Same 16-artifact,
   checksum, profile, state-key, state-backend and 24-hour-expiry verification
   as wake. Then:
   the expected map must be **all zero** (a non-zero expected count means the
   `asleep` multiplier itself has drifted); the planned counts must equal it
   exactly; and **every** Application Auto Scaling target in the plan must have
   both `min_capacity` and `max_capacity` at 0. A non-zero bound fails the
   guard. Any EventBridge rule or Scheduler schedule the plan leaves enabled
   also fails it. The nightly ML drift rule follows the staging state
   multiplier, so it is `DISABLED` while staging sleeps.
5. **Apply the reviewed sleep plan** when `action=apply-sleep` or
   `full-rehearsal`. A non-success conclusion here is a **warning**, not a
   failure, precisely so the last-resort stop below still runs.

### Fail-safe cleanup

If staging was not already at zero and the reviewed sleep apply did not
succeed, the last-resort cost stop runs. It scales services down, clamps the
matching autoscaling bounds to zero through the reviewed lifecycle permissions, and
stops every remaining running or pending ECS task in the staging cluster:

```bash
test "$STAGING_CLUSTER" = "AETHER-staging" || exit 1   # refuses outside staging
for service in "${services[@]}"; do
  aws ecs update-service --cluster AETHER-staging --service "$service" --desired-count 0
  echo "::warning::scaled ${service} to 0 outside Terraform; state must be reconciled"
done
for task_arn in "${task_arns[@]}"; do
  aws ecs stop-task --cluster AETHER-staging --task "$task_arn" \
    --reason 'staging reviewed sleep apply failed'
done
for target in "${targets[@]}"; do   # exact service/AETHER-staging/ targets only
  aws application-autoscaling register-scalable-target --service-namespace ecs \
    --scalable-dimension ecs:service:DesiredCount --resource-id "$target" \
    --min-capacity 0 --max-capacity 0
done
```

Both bounds are set to zero. The pilot wake plan restores the declared awake
ceiling and floor; an unreadable autoscaling namespace fails the step rather
than leaving a non-zero bound that could revive or scale out staging.

It reduces only and never provisions. Any force-stop or bounds change is called
out as outside-Terraform state that requires a later reviewed reconciliation;
the residual check below still fails if either bound, a service, or a task
remains.

The stop also fires on a plain `plan-sleep` run whenever staging was not
already at zero, because there is no apply conclusion to succeed.

### Residual inspection

Run `if: always()`, after the stop. It inspects exactly two resource classes in
the `AETHER-staging` cluster:

- **ECS services** — `desiredCount`, `runningCount`, `pendingCount` for every
  service, written to `.artifacts/sleep/desired-counts.json`. Any service with
  any of the three non-zero fails the job.
- **Application Auto Scaling scalable targets** in the `ecs` namespace whose
  `ResourceId` contains `AETHER-staging`, written to
  `.artifacts/sleep/autoscaling.json`. Any non-zero `MinCapacity` or
  `MaxCapacity` fails the job.

It then prices the residue: task sizes come from
`config/runtime_deployment.yaml`, rates from `config/aws_price_book.yaml`
(`vcpu_hour` 0.04048, `gb_hour` 0.004445), tasks per service are
`max(desired, running + pending)`, and the result is reported as
`residual_cost_usd_per_hour`.

**Known scope limit.** Residue detection covers ECS services, running/pending
ECS tasks, and ECS autoscaling bounds. EC2 instances, RDS, NAT Gateways and
Elastic IPs are not inspected by the sleep job; staging's `nat_mode` is `none`
and Aurora auto-pauses at 0 ACU. A task that cannot be enumerated or described
is an unknown-state failure, not an asleep result.

## Evidence

Each job uploads from its own runner, so the artifacts do not merge into one
bundle.

| Artifact | Contents | Retention |
|---|---|---|
| `staging-wake-plan-validation-<run_id>` | `.artifacts/wake-plan-policy.txt`, `.artifacts/wake-plan-cost.txt`, `.artifacts/profile-resource-inventory.json` | 14 days |
| `staging-rehearsal-<run_id>` | everything under `.artifacts/rehearsal/` — including identity scenario transcripts, redacted identity capture, UI evidence, and proof-pack files, alongside bootstrap, registration, static-origin, migration, readiness, capability, smoke, data-truth, load, rollback, ECS, CloudWatch, release, and cost evidence | 30 days |
| `staging-lifecycle-evidence-<run_id>` | `.artifacts/sleep-plan-policy.txt`, `.artifacts/sleep/desired-counts.json`, `.artifacts/sleep/autoscaling.json`, `.artifacts/evidence.sha256`, `.artifacts/evidence.sha256.sha256` | 30 days |
| `identity-continuity-scenarios-<run_id>` | Ten redacted live identity API scenario transcripts, uploaded before tenant cleanup | 30 days |
| `identity-continuity-proof-pack-<run_id>` | Collected and validated identity capture pack with scenario and UI evidence | 90 days |
| `identity-continuity-ui-failure-<run_id>` | Fixture-backed Playwright artifacts when that UI run fails | 30 days |
| `staging-ttl-guard-<run_id>` | `services.json`, `services-after.json`, `actions.log` | 30 days |

`.artifacts/evidence.sha256` is a deterministic `sha256sum` manifest of every
file under `.artifacts/` on the sleep runner, sorted, with a checksum of the
manifest itself alongside it. **It covers the sleep job's own files only, not
the rehearsal artifacts.**

These are GitHub Actions artifacts. They are **not** the release-evidence
bundle. `config/deployment_readiness.yaml` expects credentialed lifecycle
evidence at `release-evidence/lifecycle/staging-wake.json`,
`release-evidence/lifecycle/rehearsal-history.json` and
`release-evidence/lifecycle/sleep-residual.json`; promoting a rehearsal's
artifacts into that layout is a manual release-evidence step. The latest
credentialed full rehearsal completed the migration task, but `/v1/ready`
returned 503 because the ECS task role lacked the staging cache table's
`dynamodb:DescribeTable` permission. That permission is now in the reviewed
Terraform policy and live role policy. Later pilot plan attempts failed before
apply because the old main-branch credential gate required a pre-existing
admin key that the pilot flow only creates after readiness. Lane-aware
credential gating and the post-readiness first-admin handoff are implemented
in the pending change; no successful full rehearsal is recorded yet.

## Incident handling

### The lifecycle run is red

Read `outcome` first. It lists which phases failed and never masks one; a
skipped job is not counted as a failure. Then read the `sleep` job's step
summary table — validation result, cleanup result, reviewed sleep apply,
services force-scaled to zero, residual tasks, estimated residual cost, manual
intervention required.

`cleanup_result` has three values:

| Value | Meaning | Action |
|---|---|---|
| `success` | Reviewed sleep applied and nothing residual | None |
| `degraded` | Staging is at zero but got there outside Terraform | Run `apply-sleep` to reconcile state |
| `failure` | A service or an autoscaling floor is still non-zero | Manual intervention — staging is still billing |

### Staging is still awake and money is running

1. Dispatch `staging-lifecycle.yml -f action=apply-sleep` (add
   `-f ml_image_digest=...` only when the selected profile has `remote_ml: true`).
   This is the correct path: it goes through a reviewed plan and leaves
   Terraform state consistent.
2. If that cannot run (promotion credentials broken, approval unavailable),
   dispatch `staging-ttl-guard.yml -f mode=enforce`. It will scale services to
   zero and zero the autoscaling floors immediately, and it will go red telling
   you to reconcile.
3. After any out-of-band scale-to-zero, **run `apply-sleep`**. Terraform still
   believes the desired counts are 1. The next apply for any reason will
   restore them.

### The TTL guard is red every hour

Either staging is genuinely stuck awake (see above), or the lease is confusing
it. The guard treats a missing lease as expired, so a manual `aws ecs
update-service` that woke staging without writing a lease will be enforced
against on the next hour. Wake through the workflow, not by hand.

### The rehearsal drained nothing

`the lean-worker execution group did not drain the ingested event` after 300 s
means the consolidated worker task is not processing. Check that
`AETHER-staging-lean-worker` has a running task, then check its log group for
the eight roles' startup lines. This is the consolidation-specific failure mode
and is exactly what staging exists to find before production does.

The check polls `POST /v1/analytics/events/query` by `session_id`, which reads
the `events` table the `stream-worker` role's `analytics_event_recorder`
writes (the `stream-ingestion-projection` consumer on
`AETHER-staging-events-stream-worker`). If the task is running and processing
other work, look for `analytics_event_recorder failed` in its log and for
messages on the stream-worker dead-letter queue.

### A reviewed plan expired mid-run

Reviewed plans are valid for 24 hours and apply refuses an expired one. If
`promote_timeout_minutes` was spent waiting on an environment approval, the plan
may age out. Re-run `plan-wake` and approve promptly; do not extend the expiry.

### Ambiguous dispatched run

`ambiguous reviewed-plan runs (...); refusing to guess` means two candidate
`terraform-promote.yml` runs appeared in the 300 s discovery window. Do not
re-run blindly — find out who else dispatched a promotion, let it finish, then
retry. The `staging-lifecycle` concurrency group is `staging-lifecycle`, which
does not serialise manual dispatches of `terraform-promote.yml`.

## Promotion input: `staging_state`

`terraform-promote.yml` declares `staging_state` as an explicit `awake` /
`asleep` choice and passes it to Terraform as `-var staging_state=...`.
The lifecycle workflow records the same value in the reviewed plan and the
apply job verifies that recorded value before consuming the binary plan.
This keeps the wake/sleep shape reviewable and prevents a plan for one shape
from being applied as the other.

This wiring is a source-level control, not runtime evidence. A complete
rehearsal still requires a hosted plan, reviewed apply, and successful
post-apply shape checks tied to the exact commit and plan checksum.

## What has not been proven

Nothing on this page has been executed against real infrastructure. Every
staging readiness control in `config/deployment_readiness.yaml` is unproven:
the staging scorecard reads **75/100 code-complete, 0/100 externally-verified**
against a gate of 95, and `deployment_ready: false`.

Specifically externally blocked:

- A credentialed wake apply (`COND-STAGING-WAKE-APPLIED`).
- Two **consecutive** complete rehearsals with no failed or partial run between
  them (`COND-STAGING-TWO-REHEARSALS`). One green run is an anecdote.
- Migration forward-and-rollback against a real database
  (`COND-MIGRATION-REHEARSED`).
- Smoke against a deployed environment (`COND-SMOKE-PASSED`) — also not
  code-complete: `STG-SMOKE` has no `smoke-result` artifact path.
- Security, privacy and tenant-isolation probes against a deployed environment
  (`COND-SECURITY-VALIDATED`).
- Load validation (`COND-LOAD-VALIDATED`) — also not code-complete
  (`STG-LOAD`).
- An executed rollback with a recovery timestamp (`COND-ROLLBACK-VALIDATED`).
- A measured sleep residual under the declared ceiling
  (`COND-SLEEP-RESIDUAL`).

## See also

- [Cost Optimization](COST-OPTIMIZATION.md) — the awake-hours budget model
- [AWS Lean Production](AWS-LEAN-PRODUCTION.md) — the topology staging rehearses
- [Deployment Profiles](../architecture/DEPLOYMENT-PROFILES.md) — the two-profile matrix
- [Deployment Runbook](DEPLOYMENT-RUNBOOK.md) — application promotion
