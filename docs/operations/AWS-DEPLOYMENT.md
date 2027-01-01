---
title: AWS Deployment — Infrastructure Reference
slug: operations/aws-deployment
section: operations
visibility: I
audience: [ops, security, architect]
status: stable
since_version: "0.1.0"
source_files:
  - infra/aws/README.md
  - infra/aws/main.py
  - infra/aws/terraform/
  - infra/aws/config/
  - infra/aws/lead-intake/template.yaml
  - scripts/release/verify_terraform_state_role.py
  - .github/workflows/terraform-promote.yml
  - .github/workflows/amplify-status-production.yml
  - .github/workflows/staging-state-reconcile.yml
  - .github/workflows/staging-lifecycle.yml
  - .github/workflows/deploy.yml
  - .github/workflows/reconcile-staging-plan-role.yml
  - .github/workflows/staging-ttl-guard.yml
  - scripts/release/verify_effective_staging_apply_policy.py
  - scripts/release/reconcile_staging_plan_role.py
  - scripts/release/check_staging_lane_contract.py
  - scripts/release/check_staging_credential_contract.py
  - scripts/release/bootstrap_staging_admin_key.py
  - scripts/release/check_amplify_app_contract.py
  - scripts/release/release_changed_amplify_apps.py
  - scripts/release/check_staging_secret_payload_contract.py
  - scripts/release/check_staging_secret_preflight_policy.py
  - scripts/release/check_staging_task_definition_contract.py
  - scripts/release/check_staging_runtime_iam.py
  - config/staging_secret_preflight_iam_policy.yaml
  - config/staging_secret_preflight_trust_policy.json
  - config/staging_plan_iam_policy.yaml
  - config/staging_plan_trust_policy.json
  - config/staging_lifecycle_trust_policy.json
  - config/staging_plan_reconcile_iam_policy.json
  - config/staging_plan_reconcile_trust_policy.json
  - config/staging_apply_iam_policy.yaml
  - config/staging_application_delivery_iam_policy.yaml
  - config/terraform_state_access_policy.yaml
  - config/terraform_plan_state_access_policy.yaml
  - config/staging_lifecycle_iam_policy.yaml
  - scripts/release/check_staging_application_delivery_policy.py
  - scripts/release/check_staging_awake_lease.py
  - scripts/release/check_terraform_state_access_policy.py
  - scripts/release/check_staging_lifecycle_policy.py
  - services/api/Dockerfile
reviewed_source_commits:
  - commit: "609a3ad37"
    reason: "Reviewed the new Auth0 Native Aether CLI client and connection grants. The Auth0 deployment inventory now records the public Device Authorization client and its human-session deployment gate; the independent operator tfmcp service is unchanged."
  - {'commit': 'ddb2934b', 'reason': 'Reviewed ddb2934b: staging can own the Access Kit MCP under the wake/sleep lifecycle (customer_services.access-mcp, fixed count times staging_state, no autoscaling target, exact inventory, image check, plan policy, apply IAM roles, staging publish target); the Access Kit MCP staging statements here are updated.'}
  - {'commit': '03b42818', 'reason': 'Reviewed 03b42818: opt-in MCP host self-registration (enable_access_mcp_dcr, Auth0 DCR and CIMD with a read-only third-party default grant, MCP audience denies client credentials, domain-level DB connection only while on), its promotion input and pilot plan-policy allowance. Documents that describe the Access Kit MCP options are updated; the others need no change.'}
  - {'commit': '55078498', 'reason': 'Reviewed 55078498: Terraform plan tests now encode staging as the second Access Kit MCP owner (repository allowed, service gated by repository and the lifecycle-matrix precondition). Test-only change; the staging MCP description here already matches.'}
  - {'commit': '547276e8', 'reason': 'Reviewed f28b09f3..547276e8 (Codex review follow-ups on #882): expiring, releasable objective-repair lease; Profile360 value freshness bound to computed economic results and AI execution facts (conversions no longer advance it); full staging Access Kit MCP state carried through lifecycle wake/sleep plans with a stricter Terraform agreement guard; W3 leak check across slot states and admin key for reconciliation. Docs describing these behaviors are updated; the rest need no change.'}
  - {'commit': 'ce7513cd', 'reason': 'Reviewed ce7513cd: the staging wake-plan job installs PyYAML before the Access Kit MCP helper, and Profile360 economic freshness advances at the computed-results processing boundary (including unchanged re-materializations). No behavior described here changes; this document needs no other change.'}
  - {'commit': '61cd0dd6', 'reason': 'Reviewed 61cd0dd6: staging customer_services.access-mcp.repository is now true (the staging aether-access-mcp ECR repository is provisioned on the next reviewed apply; the service stays disabled), and staging plan tests pass the declared flag. Only the staging enablement status changes; cost impact is one ECR repository.'}
  - {'commit': '5797361b', 'reason': 'Two staging plan test runs now pass the declared MCP repository flag; no documented behavior changes.'}
  - {'commit': '2cc82835', 'reason': 'The legacy staging Aurora cluster now pins its live 16.13 release and ignores engine_version, matching the managed cluster rule these docs already describe.'}
  - {'commit': '101c57aa', 'reason': 'Default API and CDN hosts moved from the unowned aether.network to api.olympuslabsml.com and cdn.olympuslabsml.com, and the Access Kit package to @olympuslabs/aether-access-kit; any old host in this doc was updated in the same change, behavior otherwise unchanged.'}
  - {'commit': '90159e69', 'reason': 'Remaining aether.network mailboxes, hosts and schema IDs moved to olympuslabsml.com; the doc text was updated in the same change where it named them.'}
  - {'commit': '2676ca17', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': '418c78d4', 'reason': 'Merge of development (reviewed upstream) with this branch''s owned-domain change; no further doc change.'}
  - {'commit': '36e2cf2b', 'reason': 'Access Kit scorecard text now records the passing hosted ci / verdict; staging planners read MCP inputs at the release commit; the W3 runbook seeds its tenants explicitly. Docs that name these were updated in the same change; others describe them generally and are unchanged.'}
canonical_owner: platform@aether
estimated_read_minutes: 18
toc_depth: 3
source_hashes:
  ".github/workflows/amplify-status-production.yml": "sha256:1fa79d8e93a745af75fa9630f15ca6d4570a85ed2a7c6fc98b46eda4599d32d5"
  ".github/workflows/deploy.yml": "sha256:bd90b1bfeab25d369be1c1b2ab7ba76d02584f11cbc8032415171a59129b9dc8"
  ".github/workflows/reconcile-staging-plan-role.yml": "sha256:9609a7198eaaa6b24624b6905e2463daac9de9f484f6cefd123c3bbdd293dc07"
  ".github/workflows/staging-lifecycle.yml": "sha256:5899600623036adf563215b4e16a48e429738627722347506edef539c9206398"
  ".github/workflows/staging-state-reconcile.yml": "sha256:1b7b711f2408bfc8b3716475e030bc73ae31cd3acc33fe0a493ceacb21a44925"
  ".github/workflows/staging-ttl-guard.yml": "sha256:0a14b1e1fd8924aaf021b10fa8d072f18f2503473654b997c11e6ec927e780ab"
  ".github/workflows/terraform-promote.yml": "sha256:2168d3759a1f3e1feb731eeca2ebf0ee84c12f22aff03d4d665a30be7323b678"
  "config/staging_application_delivery_iam_policy.yaml": "sha256:2f00eee1b1345b6c57fd722a883f53904d9fa031e0ab1421e4ad7bdea884b97d"
  "config/staging_apply_iam_policy.yaml": "sha256:14947d3137601d8680d855c035fa90bac3d461c57480d4355c68002f639f21bf"
  "config/staging_lifecycle_iam_policy.yaml": "sha256:b6c9ae760b6e408c63a2b4fcf277499fa4764650f32854cee9b52943a9b3e4b1"
  "config/staging_lifecycle_trust_policy.json": "sha256:9623d3b8d39575a1bf00b5cc0ba2e14159e5fc821dfbfa84e26a108ba91fd5d6"
  "config/staging_plan_iam_policy.yaml": "sha256:4339039d8d5a8e7d7b44f5679f27491129c54171cd9298a869ac91aa9402df71"
  "config/staging_plan_reconcile_iam_policy.json": "sha256:8cd18e4c0f1f2f1f0583c3705f6352e990a399cab3f08315f393ed9106cea12d"
  "config/staging_plan_reconcile_trust_policy.json": "sha256:4d413822419f32fb1cd82b99f8cabbda1b66a72c02f819d65b0213d15b14001a"
  "config/staging_plan_trust_policy.json": "sha256:38c81fbb5674275998114973bd151fccb23e510d999560e14f6c3dbf591e2fc5"
  "config/staging_secret_preflight_iam_policy.yaml": "sha256:06ad4ef9c7777eff1190d01b02536542b902692051532f640635e128d5c1403d"
  "config/staging_secret_preflight_trust_policy.json": "sha256:38c81fbb5674275998114973bd151fccb23e510d999560e14f6c3dbf591e2fc5"
  "config/terraform_plan_state_access_policy.yaml": "sha256:3ef6bc24c567f84eb9a44c8a180d0f6f14e6c4a9fabb76138cb3543e4cf150e0"
  "config/terraform_state_access_policy.yaml": "sha256:474ebd2cd035d8c27e09e6fd20da2b752ba5171225d8c832ab1c1fcb72a724d6"
  "infra/aws/README.md": "sha256:0da523ab56c398fcc42c98f4fdad5065fbd4737a5badd539fd68f738af39f3f8"
  "infra/aws/config/": "sha256:984a0d6c283c0394725f89ed882eb900e2d323345443e7e37036962184e4b5fe"
  "infra/aws/lead-intake/template.yaml": "sha256:f076101dd476c103f32b717444598ea2cbea181b292c61230ca9b02de4feb9a1"
  "infra/aws/main.py": "sha256:d1e1e4c25455ecd6638eb507b18f907193b736b8dfc4ae7f4b4f40fd1c362af1"
  "infra/aws/terraform/": "sha256:e1dff01fdb51bda804c5ed123f66a050f7385f7d7021a8edb8a0f4df6a5b5979"
  "scripts/release/bootstrap_staging_admin_key.py": "sha256:096541627176be35c7699c30495602740fa0e44df25233c2d369258d1491f2e6"
  "scripts/release/check_amplify_app_contract.py": "sha256:b8ce2e914ba4878098b41c3bdfcf1ec5f0163876578610af5a5362004bc7bdfa"
  "scripts/release/check_staging_application_delivery_policy.py": "sha256:6a6cecddd6696ccefe1601335d6cf8eb670f4b3a01109d4f7507fb1367b685e3"
  "scripts/release/check_staging_awake_lease.py": "sha256:7e13acfed4fef002cbf39b26e9e0c4e10ef4e9a4b1cf6445e44dbf0f90b6b704"
  "scripts/release/check_staging_credential_contract.py": "sha256:01c7eed02e4873e19be2477fe2a131c0bc0641aa7bcf9ab647187bb9575b6f23"
  "scripts/release/check_staging_lane_contract.py": "sha256:1ed6f5168b7cec0885df48405e49eaee82dfad286049b21172ec9fd6bc4e2cf3"
  "scripts/release/check_staging_lifecycle_policy.py": "sha256:001a5330f78fb4c334c3ddf56448c464355bee4b16c1640a1cbd5041be499fb5"
  "scripts/release/check_staging_runtime_iam.py": "sha256:85aa09eb552d0d57d87a169c250d97bb2d9790b865530bcf3ab5b61760e97d60"
  "scripts/release/check_staging_secret_payload_contract.py": "sha256:4108624b378be9fe306c7a24608fd6f747a7598cd175b120a524a31cd67f6e4c"
  "scripts/release/check_staging_secret_preflight_policy.py": "sha256:c1d8e7f3e28de4e0dd2fcf259cdbd3da95f2186ecee32c0dffcfca1443cd5f04"
  "scripts/release/check_staging_task_definition_contract.py": "sha256:bacb7137644328be95c7ddc027d197449413e9beb7bd7ff4451761a9f61985c6"
  "scripts/release/check_terraform_state_access_policy.py": "sha256:1d2f02fa7bf000a1db46fbab1071f71606ab8f3d290277f8e1d21ead8bed9aa5"
  "scripts/release/reconcile_staging_plan_role.py": "sha256:57bba3c35673af5cac235028f22cb716829afab7a8c2d34b3f7281ba5d2fd8ae"
  "scripts/release/release_changed_amplify_apps.py": "sha256:e74d2aa68e37867d3b25e3305345d7053b7a0e9f1231e1420d1f830042c12ca7"
  "scripts/release/verify_effective_staging_apply_policy.py": "sha256:e06d55ce02df622bdf9dc4ae986361d1fcf2292eae9f7133be2219dd7853046a"
  "scripts/release/verify_terraform_state_role.py": "sha256:05ac020c4551cdc2c5ae07b00c5e2ef8d88ae33db7fcb0fa5439f9be238222f0"
  "services/api/Dockerfile": "sha256:bd35c43328059ac322d993322aecdb601346382be2eba25619166cb0f6f04851"
---

# AWS Deployment — Infrastructure Reference

Internal reference for Aether's AWS infrastructure as the Terraform in this
repository actually defines it.

Staging applies use a dedicated least-privilege role covering state locking,
staging-only tagging, KMS administration, and the explicit apply-role ARN;
cleanup remains bounded by the staging lifecycle guard. The apply contract also
checks ECR ownership before mutation: an existing repository that is not in
the reviewed Terraform state is a hard stop, so shared repositories are never
silently adopted or replaced, and that collision check runs before the
account-level ECS service-linked role bootstrap. Secrets, ECR, and Aurora CMKs carry the staging
environment tag; the Secrets Manager and regional CloudWatch Logs service
principals are constrained by caller account and encryption
context rather than broad key access (Secrets Manager additionally uses
ViaService; CloudWatch Logs omits both `kms:ViaService` and
`kms:CallerAccount` because it calls KMS as its own regional principal while
creating encrypted log groups). The pre-apply verifier compares the
attached policy statements with the reviewed staging manifest, including
resource coverage, conditions, explicit Deny statements, and declared
forbidden-action overlaps, before any Terraform mutation.

The staging ECR repositories have one deliberate pre-existing exception:
`aether-backend` is an immutable AES-256 repository created by the release
pipeline before Terraform state ownership. Its encryption cannot be changed
after creation, so staging Terraform declares that exact shape and the
import-only reconciliation workflow adopts it without replacement. The other
three staging ECR repositories remain mutable and use the staging KMS key.
Before clearing a taint, reconciliation also verifies that the canonical
Terraform address stores the same repository name requested by the operator;
an address that points at a different repository, or is no longer tainted, is
refused before state is mutated. Duplicate-owner inspection tolerates
human-formatted Terraform state output spacing. The reconciliation workflow
snapshots the complete Terraform address list before performing membership
checks. This avoids `EPIPE` races caused by piping Terraform through an
early-exiting `grep -q` under `pipefail`, which could otherwise make an
already-managed staging resource look absent and trigger a false import or
taint-repair failure.

The same staging role has narrowly scoped `ecr:DescribeImages` access on the
`aether-*` repositories. The immutable delivery workflow uses it to distinguish
an absent backend tag from a tag that another delivery has just published; the
permission is required for both the preflight lookup and bounded recovery after
an ECR immutable-tag publish race.

The reviewed Terraform promotion writes a secret-free `reviewed.api-host`
evidence file after an apply. This is the configured `domain_name` hostname
covered by the ACM certificate, not the raw `*.elb.amazonaws.com` ALB name.
Because the DNS edge is managed outside this Terraform root, promotion publishes
both values without making a completed apply fail while the operator-managed
hostname propagates to a new ALB. The staging lifecycle consumes both evidence
files and performs a fail-closed DNS check immediately before readiness, the
awake lease, and HTTPS rehearsal requests: the configured hostname must resolve
to the exact operator-managed CNAME target recorded by the deployment contract.
An address-intersection or raw-ALB-IP match is not sufficient and is intentionally
rejected. The raw ALB name is retained separately as diagnostic evidence, and
neither value is a manually maintained GitHub variable that can be required
before the first load balancer exists. The same lifecycle creates run-scoped
rehearsal tenants and
API keys after wake, masks those keys in the runner, and deletes or deactivates
every marker-recorded tenant during its always-run cleanup. The only durable
rehearsal credential is the encrypted `STAGING_ADMIN_API_KEY`, an `ak_...` key
created by the one-time staging first-admin route and supplied out of band;
the AWS `FIRST_ADMIN_BOOTSTRAP_TOKEN` remains a separate Secrets Manager
handoff credential and is never generated, copied into GitHub, or echoed by CI.
After the initial pilot apply, the operator handoff first proves GitHub
repository-secret write access with a disposable secret that is deleted and
verified absent, then consumes the one-time route and writes the returned key
directly to `STAGING_ADMIN_API_KEY`. The lifecycle validates it live through
`/v1/me` before any publication, migration, or rehearsal-tenant mutation;
planning and provisioning do not require this post-bootstrap runtime key.

The lifecycle, infrastructure-apply, and application-delivery contracts are
intentionally separate. `AetherStagingPlan` owns remote plan and read-only state
access and is the dedicated metadata-only inspector for the effective IAM
contracts and Amplify app state. The staging Terraform apply role applies only
the exact reviewed Terraform plan. `AetherStagingDeploy` owns the canonical immutable
application delivery: ECR image validation/pull, migration task, ECS rollout,
readiness and smoke gates, and private static-origin publication. Its effective
policy is checked against the explicitly declared application-delivery and
apply-state-backend contracts before mutation. `AetherStagingLifecycle` owns
the bounded awake lease, lifecycle inspection and cleanup, autoscaling-floor
handling, and evidence collection; it cannot create IAM roles, read application
secret values, or mutate non-staging resources. During a rehearsal, the
pre-wake gate first binds the release to the exact current `main` SHA, verifies
the successful immutable-build run and manifest checksum, checks that the
manifest profile/lane match the selected staging lane, and hashes each packaged
SPA, migration, and runtime-configuration artifact. It validates explicit
Kyber deferral evidence for pilot before any reviewed wake plan is dispatched.
The gate then assumes `AetherStagingDeploy` and verifies its identity and live
ECR pull grants, validates the selected lane's current ECS task/secret contract,
and checks all runtime delivery credentials. In the pilot lane it also proves
repository-secret write access with a disposable GitHub secret, then verifies
that secret was removed. The preflight's `iam:SimulatePrincipalPolicy` call
runs under `AetherStagingDeploy` and is covered by the application-delivery and
apply-state-backend contracts; it is intentionally absent from the
`AetherStagingLifecycle` policy.

`AetherStagingDeploy` is managed outside Terraform, so its trust policy is
mirrored in `config/staging_application_delivery_trust_policy.json` and pinned
by a unit test. The immutable build job in `deploy.yml` has no environment, so
on a push to `staging` it presents the branch subject
`repo:DammnThatsCrazy/AETHER:ref:refs/heads/staging`; the role must trust that
subject (alongside `main`, `environment:staging` and
`environment:staging-terraform`) or the build stops at "Configure AWS
credentials" with `AssumeRoleWithWebIdentity` denied. Change the live role and
the manifest together.
`AetherStagingLifecycle` is also managed outside Terraform; its trust policy is
mirrored in `config/staging_lifecycle_trust_policy.json`, and a unit test derives
the required subjects from every workflow job that assumes the role. Lifecycle
dispatches must come from merged `staging`, so the environment-less
`select-profile`, `wake-apply` and `sleep` jobs present
`repo:DammnThatsCrazy/AETHER:ref:refs/heads/staging`; the scheduled TTL guard
presents `ref:refs/heads/main`; the rehearsal and delivery jobs present
`environment:staging`. A live role missing the staging branch subject fails every
lifecycle run at "Verify lifecycle role assumption before dispatch" while the
TTL guard keeps passing. The checked-in
IAM manifests are validated against the workflow action inventory so adding a
new lifecycle AWS call without its least-privilege grant fails CI before a
rehearsal can start. AWS evaluates several lifecycle namespace/read APIs against
`Resource: "*"` (`ecs:ListServices`, `ecs:DescribeTaskDefinition`,
`logs:DescribeLogGroups`, and the application-autoscaling APIs); those global
scopes are intentional and are constrained by request conditions where AWS
supports them. Before changing the external `AetherStagingLifecycle` inline
policy, render the checked-in manifest for the account and confirm it with IAM
simulation; the live role must match the rendered statements exactly. State
reconciliation is always followed by a fresh plan; no plan generated before an
import or untaint may be reused.

The canonical deploy workflow re-reads and validates the bounded staging awake
lease immediately before each private S3 publication operation (`sync` and
`index.html` copy). This closes the gap where a lease was valid before ECS
rollout but expired during readiness or a long-running static upload.

Before any staging wake plan, the lifecycle preflight reads the current ECS
service task roles and cache configuration, verifies that the exact
`AETHER-staging-cache` table is active, and runs
`scripts/release/check_staging_runtime_iam.py` against every distinct live task
role. Its IAM simulation covers all nine cache operations, including
`dynamodb:DescribeTable`, on the exact table ARN. After Terraform apply, the
promotion workflow derives the role and table from Terraform outputs and runs
the same check again against the newly applied configuration. The two gates
catch both an existing permission gap before wake and a provisioning drift
before rehearsal. If `/v1/ready` is non-200 after migrations, the lifecycle
keeps the sanitized readiness response in its rehearsal evidence so the
failing dependency is identified in the same run.

The plan role is externally managed rather than Terraform-owned, so changing
its reviewed manifest is not enough by itself. The confirmation-gated
`.github/workflows/reconcile-staging-plan-role.yml` workflow must be run from
the exact current `main` SHA; it renders the reviewed
`AetherStagingPlanContract` into the target account through the dedicated
`AetherStagingPlanReconcile` role in `AWS_STAGING_PLAN_RECONCILE_ROLE_ARN`, and
then switches to the read-only `AetherStagingPlan` role to verify the effective
policy, including Terraform state access. The bootstrap role can update only
that one inline policy; it cannot inspect application secrets or apply
Terraform. Pilot and lifecycle entry gates run
the same effective-policy verification before dispatching any child plan, so
external IAM drift stops at the boundary instead of surfacing as a later
Terraform 403.
The effective-policy verifier also requires every attached `Allow` action
pattern to be a subset of the reviewed action inventory; broad wildcards,
`NotAction`, and unreviewed namespace grants fail closed even when the required
actions are present.

Secret payload validation is deliberately performed by the separate
`AetherStagingSecretPreflight` OIDC role. Its reviewed policy grants only
`secretsmanager:GetSecretValue` for the `aether/*` staging prefix plus a
customer-managed-key-scoped `kms:Decrypt` grant constrained by the staging
Secrets Manager alias and environment tag. It forbids secret mutation, every
other KMS operation, and IAM actions. This keeps the lifecycle role's
no-secret-values boundary intact while still proving that the actual values
mounted by ECS are raw, non-placeholder staging values before a plan, wake, or
smoke path proceeds. The post-apply ECS task-definition check is metadata-only
and proves the registered API and `lean-worker` revisions match the selected
pilot/full lane. It checks each family's latest ACTIVE revision
(`--revision family-latest`), the one delivery clones: the API service ignores
Terraform task-definition drift and still runs its previous revision until
delivery rolls it. Delivery's pre-mutation check and the lifecycle preflight do
the same; post-delivery checks verify the running revision.

The direct immutable application-delivery path has its own supplemental
contract at `config/staging_application_delivery_iam_policy.yaml`. It covers
the ECR client and exact backend image pull/publish operations (including
`ecr:GetDownloadUrlForLayer` for immutable runtime validation), `ecs:RunTask`,
`ecs:DescribeTasks`, and the S3 list/object operations used to publish the two
protected SPAs; the workflow checks that contract before it assumes
`AetherStagingDeploy`. The apply role's state access is separately described by
`config/terraform_state_access_policy.yaml`, while the read-only plan role uses
`config/terraform_plan_state_access_policy.yaml`. The effective verifier loads
all applicable contracts and rejects any attached Allow action outside their
union, so a new AWS call or attachment must be added deliberately to a reviewed
contract before a run can proceed.

The apply-role effective-policy check runs after the workflow assumes
`AetherStagingDeploy`, so that role must also have the narrowly scoped
self-audit reads declared by `AuditStagingApplyRoleContract` and
`ReadStagingApplyManagedPolicies`. Those reads cover only the apply role and
the reviewed `AetherStagingDeployContract*` / `AetherStagingApplyMissingOps`
managed-policy names; they do not grant IAM role mutation. This bootstrap
surface is part of the apply contract because omitting it would prevent the
fail-closed verifier from inspecting the policy it is about to trust.

ECS task execution roles do not receive account-wide KMS access. The
`KMSDecrypt` statement contains only the required decrypt operation, while the
separate staging apply role uses `kms:Encrypt` only for Secrets Manager
re-encryption; both are restricted to the customer-managed
CMKs that encrypt Secrets Manager values mounted by that profile: the shared
application-secrets key, the active Aurora or legacy-RDS key when present, and
the Redis key when that backend is enabled. Express-mode Aurora contributes no
customer-managed database key. This list is assembled by the root module and
is checked by the Terraform wiring tests, so adding a profile backend requires
its key to be named explicitly rather than widening the execution role to `*`.

The backend image runs on CPUs, so its build removes NVIDIA's NCCL, a 337 MB library
that xgboost installs on Linux and loads only to train across several GPUs.

The backend image preserves the repository-relative source depth used by its
canonical asset readers and explicitly ships the root `config/`, shared JSON
contracts, delivery schemas, and release metadata. Flattening
`services/api` into `/app` or leaving `packages/shared/contracts/` excluded
from the Docker build context makes startup/request-time authorities silently
fall back or fail only after ECS launch, so the image layout is covered by the
backend guard tests and the hosted immutable build. Inline-ML profiles also
ship the `common`, `edge`, `monitoring`, `server`, and `serving` source trees
together; the route-policy catalog includes the inline ML prefixes so enabling
`ML_SERVING_INLINE=true` is validated before an ECS task becomes healthy.

The apply manifest also covers ECR scan configuration and the account-plan
probe used by the staging free-plan guard. On a free AWS account, the guard
checks the reviewed plan for customer-managed KMS resources; express mode
(`aurora_express_mode = true`) uses AWS-managed encryption and passes the
guard, while a plan containing customer-managed Aurora KMS keys fails closed
before any Terraform mutation. Free-tier accounts that cannot provision Aurora
at all (the `WithExpressConfiguration` API parameter forces Internet Access
Gateway mode, incompatible with the VPC topology) set `skip_aurora = true` in
their profile tfvars; the rest of the stack validates without it and Aurora is
added back when the account is upgraded. Existing Secrets Manager
objects are reconciled by metadata only in Terraform state/apply: exact names,
the staging CMK, and an `AWSCURRENT` version are checked before state import;
the apply role does not read or write secret values. A separate,
read-only `AetherStagingSecretPreflight` role validates raw payload shape and
Stripe test-mode prefixes before a plan or smoke path. The ECS module uses
`lookup()` for secret ARN
references so that `terraform import` can evaluate the full configuration
graph while secrets are imported incrementally.
If a legacy allowed secret was created under an AWS-managed key, an explicitly
confirmed reconcile may re-encrypt it under the reviewed staging CMK before
import (`MIGRATE-STAGING-SECRETS`); that path rechecks metadata and never reads
or changes the plaintext value. Its apply-role decrypt grant is limited to
Secrets Manager requests whose encryption context is the `aether/*` staging
secret namespace, and the destination encrypt grant remains limited to the
staging-tagged CMK.

## Scope — three different things live under `docs/archive/legacy-architecture/aws-deployment/`

Read this section before anything else. Conflating these three is the single
most common way to end up describing infrastructure that does not exist.

| Path | What it is |
|---|---|
| `infra/aws/terraform/` | **The live Terraform root.** One VPC, one account, profile-driven. Everything in this page's *Live infrastructure* sections describes this and only this. |
| `infra/aws/{README.md,main.py,config/aws_config.py}` and the `scripts/` package | A **reference/demo model**, not provisioning code. `main.py` is a demo runner that prints a six-account, five-VPC architecture from constants in `config/aws_config.py`. It does not wrap `terraform`, it has no `plan`/`apply` commands, and nothing it prints is provisioned by the live root. See [Reference model](#reference-model--described-not-provisioned). |
| `infra/aws/terraform/environments/{dev,staging,production,demo}/` and `docs/archive/legacy-architecture/aws-deployment/main.tf` | A **dead second Terraform tree**. See [Dead second tree](#dead-second-terraform-tree). |

`infra/aws/main.py` does **not** deploy anything, and there is
no `dr_failover.py` anywhere in the repository.

---

## Live infrastructure

### Profile selection

Nearly every cost- and shape-relevant decision in the root is made by one
variable:

```hcl
deployment_profile = "staging" | "production"
```

`profiles.tf` derives `enable_*` locals and backend selectors from it and
`main.tf` wires those into module `count` and module inputs, so a
`production` plan structurally cannot contain a forbidden resource.
Both profiles are Terraform-selectable from this root; the parity contract
pins the selectable set to exactly `staging` and `production`. Production
grows by changing variables (see "How production grows" in
[Deployment Profiles](../architecture/DEPLOYMENT-PROFILES.md)), not by adding
profiles.
Canonical policy data is `config/deployment_profiles.yaml`;
`config/terraform_resource_contracts.yaml` maps each policy key to the module
address and cardinality a conforming plan must show. The per-profile matrix is
[Deployment Profiles](../architecture/DEPLOYMENT-PROFILES.md).

| | staging | production |
|---|---|---|
| Database | Aurora Serverless v2 | Aurora Serverless v2 |
| Aurora ACU floor / ceiling | 0 / 2 | 0.5 / 4 |
| Cache | DynamoDB | DynamoDB |
| Events | SNS → SQS | SNS → SQS |
| Graph | Aurora Postgres | Aurora Postgres |
| Analytics | Postgres | Postgres |
| ML serving | inline in backend | inline in backend |
| Egress | `public_ip` — **0 NAT** | `public_ip` — **0 NAT** |
| Legacy RDS | never | never |
| Public web | Amplify shells + app/status; private S3 artifacts | Amplify shells + app/status; private S3 artifacts |
| Log retention | 3 days | 3 days |

Apply a profile with its checked-in variable file:

```bash
cd "infra/aws/terraform"
terraform plan -var-file=profiles/production.tfvars -out=tfplan
```

`backend_image_digest` is always required and is validated against
`^sha256:[0-9a-f]{64}$`. `ml_image_digest` may be left empty while `remote_ml`
is disabled (both profiles today). Every digest
that is supplied is still pinned to the exact release-manifest value.

The apply preflight verifies the selected profile's exact Terraform state key
(`profiles/<profile>/terraform.tfstate`) and the reviewed state backend names
against the assumed role. It does not
probe a synthetic object path or broaden access beyond the reviewed state
prefix.

### Account and environment topology

**One AWS account and one region per workspace.** `var.aws_region` defaults to
`us-east-1`, `var.project` to `AETHER`, and `var.environment` to `production`
(validated to `production | staging | dev | demo | preview`). Resource names
are built as `${var.project}-${var.environment}`.

Only `profiles/staging.tfvars` overrides `environment`. **The three
production-class profiles all inherit `production` and therefore generate
identical resource names** — ECS cluster, ALB, log groups, IAM roles, SQS
queues, S3 buckets. Separate Terraform state keys
(`profiles/<profile>/terraform.tfstate`) keep the *state* apart and do nothing
about the *names*. Two production-class profiles cannot be applied into the same
account and region; **they require separate AWS accounts.** This is a known,
unfixed constraint recorded in `DECOMMISSION.md`, and it is why a side-by-side
comparison of two production-class profiles is not currently possible.

Remote state is mandatory (`backend "s3" {}` with no inline configuration);
bucket, key, lock table and region are injected per profile at `init` time by
the workflows. Terraform `~> 1.5`, AWS provider `~> 5.0`, plus the `random`,
`auth0` and `archive` providers.

### Networking

**One VPC per workspace**, `var.vpc_cidr` default `10.0.0.0/16`, with three
subnet tiers computed as `/20`s across the region's availability zones:

| Tier | Purpose |
|---|---|
| public | ALB, and NAT gateways when the profile has any |
| private | ECS tasks |
| isolated | Aurora, and ElastiCache / MSK / Neptune where provisioned. No default route. |

Egress is chosen by `var.network_egress_mode`, which replaced the old
`enable_nat_gateway_ha` boolean because that could only choose between one NAT
and three and had no way to express "no NAT at all" — the posture the
cost-capped profiles actually want.

| Value | NAT gateways | Elastic IPs | ECS task networking |
|---|---|---|---|
| `public_ip` | 0 | 0 | public IP on the task ENI |
| `single_nat` | 1 shared | 1 | private, egress via NAT |
| `ha_nat` | 1 per AZ | 1 per AZ | private, egress via NAT |
| `vpc_endpoints` | 0 | 0 | private, no general egress |
| `none` | 0 | 0 | private, no egress |

Omit the variable to take the profile default. `nat_gateway_unless_explicit` is
a forbidden resource for `production` and `staging`; **setting this
variable to a NAT mode on a cost-capped profile is that explicit opt-in** and
must be reviewed as a cost-policy exception.

The private default route is a standalone `aws_route.private_nat`, counted
independently, which is what makes a private route table with no egress path
expressible at all. VPC flow logs are enabled on the VPC.

### Compute — ECS Fargate

All application compute is ECS Fargate. There are no EC2 instances to manage,
and no self-managed Prometheus or Grafana servers at any profile.

The deployable unit is a **service**, not a role, and the service count depends
on the profile's `execution_mode` in `config/runtime_deployment.yaml`:

**`consolidated` — `staging`, `production`, `demo` and `preview`: two always-on tasks.**

| Service | Roles hosted | vCPU / MiB (lean) | Desired | Max | Capacity |
|---|---|---|---|---|---|
| `api` (ECS service `AETHER-<env>-backend`) | `api` | 1024 / 2048 | 1 | 4 | FARGATE only |
| `lean-worker` | `outbox-relay`, `stream-worker`, `identity-worker`, `graph-writer`, `measurement-worker`, `semantic-worker`, `materializer`, `maintenance` | 2048 / 8192 | 1 | 4 | FARGATE only |

Staging runs the same shape one size down (`lean-worker`
at 1024 / 4096, max 2).
`lean-worker` never uses Spot at any capacity because it hosts `outbox-relay`,
the at-least-once delivery path.

**`dedicated` — reserved for dedicated customer deployments: nine services.** No checked-in profile selects this mode today; it is the topology a customer-isolated deployment would use.

| Service | Desired | Max | vCPU / MiB | Surge capacity (scale) |
|---|---|---|---|---|
| `api` | 3 | 12 | 2048 / 4096 | FARGATE |
| `outbox-relay` | 2 | 6 | 1024 / 2048 | FARGATE |
| `stream-worker` | 3 | 12 | 2048 / 4096 | FARGATE_SPOT |
| `identity-worker` | 2 | 8 | 1024 / 2048 | FARGATE_SPOT |
| `graph-writer` | 2 | 8 | 1024 / 2048 | FARGATE_SPOT |
| `measurement-worker` | 2 | 8 | 1024 / 2048 | FARGATE_SPOT |
| `semantic-worker` | 2 | 8 | 1024 / 2048 | FARGATE_SPOT |
| `materializer` | 2 | 8 | 1024 / 2048 | FARGATE_SPOT |
| `maintenance` | 1 | 1 | 1024 / 2048 | FARGATE (no queue to drain) |

A fully isolated deployment would use the same sizing with **no Spot anywhere**: a
reclaimed surge task is an availability event to explain, not a discount to
report. Spot is forbidden outright on `api` and on any service hosting
`outbox-relay`, enforced by
`scripts/release/check_delivery_topology.py::SPOT_FORBIDDEN_ROLES`.

Autoscaling is `alb-request-count-per-target` at 800 requests/target for `api`
and `sqs-queue-depth` for workers (500 messages/task on the delivery path, 1000
elsewhere), with 180 s / 300 s cooldowns. `min_capacity` equals the desired
count and is the always-on floor; `max_capacity` is the surge ceiling.

A dedicated `aether-ml-serving` service, its ALB target group and its
`/v1/ml/*` listener rule exist only in dedicated mode, which no current profile selects. On `staging`
and `production` there is no rule and ML runs inline in the backend process.

`staging_state = "asleep"` multiplies every desired count, both autoscaling
bounds, and every capacity-provider base count by zero, so target-tracking
policies cannot bring a sleeping service back up. The service and role
topology stays the same; waking restores the matrix's declared capacity
envelope, including `max_capacity`.

### Data stores

| Store | Provisioned on | Notes |
|---|---|---|
| Aurora Serverless v2 Postgres + writer | **all profiles** | Database, graph and analytics of record. Isolated subnets, customer-managed KMS key (or AWS-managed in express mode), AWS-managed master password rotation into the RDS-managed `rds!cluster-*` Secrets Manager secret. |
| DynamoDB cache table | **all profiles** | Read/write autoscaling, TTL-backed. The staging and production `shared.store` durable-store path uses this table when `CACHE_BACKEND=dynamodb`; it does not enable an in-memory fallback. |
| SNS fanout topic → per-role SQS queues + DLQs | **all profiles** | One queue per role, so a consolidated task binds one queue per hosted role. |
| S3 object lake, log archive, SPA origins | **all profiles** | Public access blocked, SSE configured. |
| Secrets Manager + KMS | **all profiles** | Stubs created empty; rotation Lambda. |
| ElastiCache Redis 7.x | gated — raise via variables, not a profile | TLS in transit, AUTH token in Secrets Manager only, KMS at rest. `cache.t3.micro` default. |
| MSK Kafka | gated — raise via variables, not a profile | 3 brokers (`kafka.m5.large`, Kafka 3.5.1), TLS, KMS, CloudWatch metrics. |
| Neptune | gated — raise via variables, not a profile | `db.r6g.large`, cluster size 1 by default, IAM auth, KMS. |
| Legacy RDS Postgres | **never** | `enable_legacy_rds` is the literal `false`. Retained in code only as an importable rollback target — see `DECOMMISSION.md`. |

There is **no OpenSearch, no SageMaker, no Athena, no TimescaleDB and no
ClickHouse resource** in this root. `analytics: clickhouse` on the two uncapped
profiles is a *selector* that drives `local.analytics_backend`; no module
provisions ClickHouse at any profile.

Gating a module with `count` turns its outputs into a list, so nothing reads a
gated module's output directly — everything goes through normalized locals
(`local.redis_host`, `local.kafka_bootstrap_servers`, `local.neptune_endpoint`,
…) that resolve to `""` when the backend is absent. The idiom is
`try(module.x[0].out, "")`, deliberately not `try(one(module.x[*].out), "")`:
`one([])` returns `null` and `try` only traps errors, so the `one()` form feeds
a null into a string input.

Which backend a running task uses is passed explicitly (`event_broker`,
`cache_backend`, `graph_backend`, `analytics_backend`), never inferred from
whether a host string happens to be empty.

### Static frontends and public web surfaces

The public Olympus, Aether, documentation, end-user application, and status
surfaces are separate Amplify applications. They build from the monorepo root
using their app-specific `appRoot` entries in `amplify.yml`; staging reuses the
verified `*.staging.olympuslabsml.com` associations and production associates
the canonical `*.olympuslabsml.com` hosts.

The protected tenant application release and private Kyber operator release
remain immutable object-store artifacts at **every** profile —
`aws_s3_bucket.static_frontend` with public access blocked, server-side
encryption, and SSM parameters the deploy workflow resolves bucket names from.
Kyber has no public DNS record and is not an Amplify application; its operator
access is a separate internal delivery path. An unauthenticated request to the
Kyber hostname therefore has no public application route. `frontend_ecs_services`
is a forbidden resource everywhere; the root creates no frontend ECS service at
any profile.

**The CDN distribution is provisioned outside this root.** The S3 origins and
their SSM pointers are the Terraform-owned half of the contract, as
`config/terraform_resource_contracts.yaml` states explicitly. There is no
CloudFront resource in the live tree.

### AWS Amplify hosting

The public web surfaces are provisioned as five Amplify apps: `olympus-marketing`
(`www.*`), `aether-marketing` (`aether.*`), `docs` (`docs.*`), `aether-app`
(`app.*`), and `status` (`status.*`). Each app builds
from the monorepo root with an app-specific `appRoot` in `amplify.yml` and
builds from the profile's promotion branch (`staging` for the staging profile,
`main` otherwise; see `amplify_branch`). Custom domain associations map each app to its
canonical subdomain under `var.amplify_domain_name`. SSM parameters export
Amplify app IDs and default domains for downstream consumption.

On staging, one Amplify app (`AETHER-staging-web`, key `aether-marketing`,
building `apps/public-site`) serves the whole public web: the Olympus pages,
Aether marketing, pricing, docs, status, and the product itself under
`aether.*/app` (the `apps/public-site` entry in `amplify.yml` builds
`apps/aether-web` with `VITE_BASE_PATH=/app/` and publishes it into the site's
`dist/app`). One association (`aws_amplify_domain_association.site`) holds
`aether`, `www`, `docs`, `status` and `app`. `www` shows the Olympus pages, and
the site itself sends the retired hosts on (Amplify does not apply host-based
rewrite rules that carry a path):
- `docs.*` to the matching `aether.*/docs` page (the retired portal's
  `/doc/<slug>` pages map to site page ids, and pages with no public
  equivalent open the docs home);
- `status.*` to `aether.*/status`;
- `app.*` to the same path under `aether.*/app`.

The old `olympus-marketing`, `docs`, `status` and `aether-app` staging apps are
deleted. The post-apply staging Amplify check fails if one still exists; the
pre-apply preflight allows them, and the app's previous name, so the first
rollout can delete and rename them. Amplify maps
a host to one app, so the site association depends on the others: when a host
moves, Terraform removes the old app's association before the site claims it.
The deploy role holds `route53:ListHostedZones` because Amplify calls it with
the caller's credentials when it updates a domain association.
Route 53 records are keyed by host. Production also runs one app,
`AETHER-production-web` (the former `aether-status` app), with the same build
and the five hosts under `olympuslabsml.com`; Squarespace holds their CNAMEs.
It has one branch, `main`, which builds the unified site (with the product under
`/app`) for all five hosts; the site picks Olympus Labs or Aether from the
hostname at runtime. `amplify-status-production.yml` deploys it on each `main`
push: it binds the branch in `PRODUCTION` stage and starts and waits for a
commit-pinned release job. It verifies, without changing, that every host maps
to `main`. The former `production-olympus` branch is retired; before deleting
it, an administrator remaps `www` to `main` in Amplify. The staging
lifecycle preflight checks the production settings, exact commit and host
mappings. It is not Terraform-managed yet.

Each production page is a prerendered file (`scripts/prerender.mjs` in
`apps/public-site`): `/platform` is served from `platform.html` with its own
title, description, canonical URL, Open Graph and Twitter cards and JSON-LD,
and each site build writes its `sitemap.xml` and `robots.txt`. The catch-all
rule is therefore a `404-200` rewrite to `/index.html`: a path with no file
gets the app shell with a `404` status, and the app renders the route (such as
a docs alias) or its not-found page. A plain `200` rewrite would hide the
prerendered files. Retired Aether marketing URLs are prerendered as redirect
pages to their new pages.

Until the production backend exists, the production site is pilot-only
(`VITE_PILOT_ONLY=true`). It shows no sign-in, sign-up or status links, and the
pricing page's plan choices open a pilot request. Its routing rules send `/app`,
`/login`, `/signup` and `/forgot-password` to `/contact?type=pilot`, and the
status page says status is shared with pilot partners. The production API
values stay in its settings for when production opens; the pilot-only site
does not call them. To open production, remove the flag and restore the
staging web app's product rules (keeping the `404-200` page fallback) in that
workflow.

Transactional email goes through Amazon SES from the verified
`olympuslabsml.com` domain identity (`email_enabled`, on in the staging
profile). The tasks send from `noreply@olympuslabsml.com`, contact and pilot
requests notify `lead_notification_email` (`osaze@olympuslabsml.com` on
staging; the default `team@olympuslabsml.com` elsewhere), and the
task role may only call `ses:SendEmail` on that identity, in the deployment
region (the tasks get `EMAIL_AWS_REGION`). The staging release manifest
resolves `EMAIL_ENABLED` on. While the SES account is in the
sandbox, only verified recipient addresses receive mail.

Staging also gets a repository-unconnected app for per-PR previews of the
Aether app (`enable_frontend_previews` in `profiles/staging.tfvars`).
`frontend-preview.yml` deploys its `pr-<N>` branches and deletes them when the
pull request closes. The same apply adds the preview domain's wildcard
callback, logout and origin URLs to the staging Aether Auth0 application and
sets the API's `CORS_PREVIEW_ORIGIN_SUFFIX`. See
[Preview Environments](PREVIEW-ENVIRONMENTS.md).

The apex domain remains on Squarespace and redirects to the canonical
`www.olympuslabsml.com` Amplify surface. The `www` host itself is served by
Amplify when the custom-domain association is enabled. Staging uses the
verified `*.staging.olympuslabsml.com` association of the one web app; the
import-only state reconciliation workflow adopts it before the reviewed plan
(its repair never adds `app`, which Terraform moves to the web app after
deleting the retired product app's association). If an existing association is missing
one of its reviewed staging hosts (served from the `staging` branch), the lifecycle passes the explicit `REPAIR-STAGING-AMPLIFY` token;
reconciliation preserves the association, adds only the missing reviewed
mapping, waits for `AVAILABLE` and a live mapping, and then imports state. A
mapping is live when Amplify marks it verified or its public CNAME already
resolves to the subdomain's `dnsRecord` target: Amplify leaves `verified`
false on every association it has updated, even while the host serves traffic.
It never creates or deletes a domain association and never changes Squarespace
DNS. Production leaves Squarespace authoritative by default; the
Amplify association's DNS targets are exported for the controlled manual DNS
change. The public status application consumes its profile's verified
`status_api_url`; a missing or unverified API origin renders an explicit
unverified state. After a reviewed staging apply, the promotion workflow
first rebuilds every Amplify app whose build spec or build variables the plan
changed (`scripts/release/release_changed_amplify_apps.py` waits out any
running or cancelling branch job, starts a RELEASE job for the reviewed commit,
and fails unless the finished job reports that exact commit), because Amplify builds
only on a push and would otherwise keep serving a bundle built from the old
inputs. It then checks the live branch-level API, Auth0, unified-site, and
custom status-shell origins before publishing apply evidence. The separate `amplify-status-production.yml`
workflow binds the existing public status app to this repository, pins its
`main` branch to `PRODUCTION`, deploys the exact main SHA, and verifies the
production runtime links, the AVAILABLE status association, and the live
`status` CNAME on `olympuslabsml.com`; its AWS caller is required to be
`AetherStagingDeploy`. Because this app was historically created by a manual
static deployment, the workflow performs a read-only state assessment before
binding. A clean, unbound app (no manual branches and no live domain mappings)
gets a one-time repository bootstrap and stops before release. A reviewed
administrative step then restores `status -> main`; the next dispatch deploys
the exact merge SHA. If legacy branches or mappings remain, CI fails closed
instead of attempting a domain mutation. Repository-backed runs never delete
branches or call `UpdateDomainAssociation`; they verify the AVAILABLE
association and canonical `main` mapping before release. Amplify performs a
dependent `iam:PassRole` authorization for domain mutations, so the status
workflow intentionally does not make that API call from its OIDC deploy role.
The workflow binds `main` with auto-build off, so a push never goes live before
the integration authority passes; only its commit-pinned release publishes.
Because a job can still be active (started from the console, or by auto-build
before this setting), the workflow first reuses an active job for the exact reviewed SHA,
but only one that started after it applied the build settings: a job reads its
environment variables when it starts, so an earlier auto-build would publish
the previous settings. It waits for any other active branch job to clear, and
only then starts a new release when needed. This prevents Amplify's
one-job-per-branch race without weakening exact-commit or settings provenance.
The dedicated empty `AETHER-staging-amplify-domain-role` remains constrained
to Amplify-only trust for the staging infrastructure contract, and has no
permissions or Route 53 access. Staging DNS is a delegated Route 53 zone whose
records Terraform manages; see [Route 53 and Squarespace DNS](#route-53-and-squarespace-dns).
The staging apply contract grants `amplify:CreateApp` only at the API-required
global scope, keeps existing-app and branch operations constrained to the
generated staging Amplify app and branch ARN families, and scopes custom-domain
association operations to the generated staging domain-association ARN family.
The Amplify applications and the private S3 artifacts are both gated by the
same `enable_static_frontends` toggle, but they are separate delivery paths:
Amplify serves the public web surfaces; S3 stores the protected tenant and Kyber
release archives.

Routing is app-specific. Olympus marketing and status serve prerendered files
without a catch-all rewrite. On staging, the `aether-marketing` app builds the
unified site (`apps/public-site`) for the `aether` host, with the product under
`/app`. It redirects `/app/signin` and the legacy `/login` and
`/forgot-password` paths to `/app/login`, the legacy `/signup` to
`/app/signup` (Auth0 sign-up, keeping the pricing page's `?plan=` so a new
account lands on that plan's checkout) and `/app` to `/app/`. It rewrites
product routes (`/app/...` without a file extension) to `/app/index.html`
with a `200`, so the product's bundles under `/app/assets/` are still served
as files. It rewrites every other page route to
`/index.html` with a `200` (AWS's single-page-app pattern: paths without a
file extension, or whose extension is not a static asset), so routes are not
404s and bundles, images and fonts are still served as files; the site's
router redirects the previous
marketing app's URLs to their new pages. Its status page reads the backend's 90-day per-component uptime feed (`VITE_STATUS_HISTORY_URL`, `GET /v1/status/history`). Because the product is served from `aether.*/app`, the staging Auth0 callback,
logout and web-origin lists, the API's app URL and the Stripe checkout return
URLs all use `https://aether.<domain>/app`, and the site build carries the
product's `VITE_AUTH0_*` and `VITE_AETHER_*` settings (`VITE_AUTH0_SOCIAL_CONNECTIONS`
only when the Auth0 social connections are provisioned; `VITE_AUTH0_ENTERPRISE_CONNECTIONS`
and `VITE_AUTH0_PASSWORDLESS_CONNECTION` only when company SSO connections or the
passwordless email connection exist in the Auth0 tenant). Other environments keep the
prerendered `apps/marketing-aether` build, with index rewrites for its
`/login`, `/signup` and `/forgot-password` routes, until the site prerenders
its own route metadata. The end-user app and docs portal
also use an index fallback, because they resolve client routes at runtime. That fallback is a `404-200` rewrite: it
serves `index.html` only when no file exists at the path, so built bundles
under `/assets/` are still served as files (a plain `200` rewrite of `/<*>`
returns HTML for them and the app renders blank). This keeps route-specific
marketing metadata intact while preserving direct navigation for the
runtime-routed apps.

The Aurora module pins the standard provisioned Aurora PostgreSQL 16.13 engine
release (the release live staging runs after AWS's automatic minor upgrade from
16.8) and ignores `engine_version` after creation, so automatic minor upgrades
can never make a reviewed apply attempt a minor-version downgrade; the
major-family parameter group remains `aurora-postgresql16`. Because the ignore
covers every version change, a major upgrade must remove `engine_version` from
`ignore_changes` for that reviewed apply (and move the parameter-group family),
then restore it. The imported legacy `aether-staging` cluster follows the same
rule (pinned at its live 16.13, `engine_version` ignored), so a staging plan
never proposes moving it back after an automatic minor upgrade.

### Production lead intake

The production contact and pilot forms post to an always-on lead intake
(`VITE_LEAD_URL`), not the API. It is the CloudFormation stack
`aether-production-lead-intake` from `infra/aws/lead-intake/template.yaml`:

- A Lambda function URL accepts the same body as `POST /v1/contact/lead` for
  the site's six contact topics. CORS allows only the three production site
  origins.
- Each valid lead is stored in the DynamoDB table `aether-production-leads`
  (on-demand, point-in-time recovery, retained if the stack is deleted). The
  intake reports success only once the row is stored.
- It then emails `LeadNotificationEmail` (default `osaze@olympuslabsml.com`)
  through SES from `noreply@olympuslabsml.com`, with the visitor as reply-to.
  An email failure leaves the lead stored with status `email_failed`.
- Logs carry the lead id, type and status but no contact details, and are
  kept for 30 days. The account's concurrency limit of 10 bounds the function.

At pilot volume it costs cents a month. Deploy or update it with:

```bash
aws cloudformation deploy --stack-name aether-production-lead-intake \
  --template-file infra/aws/lead-intake/template.yaml --capabilities CAPABILITY_IAM \
  --no-fail-on-empty-changeset --tags Project=aether Purpose=production-lead-intake
```

If the stack is ever recreated, its `LeadUrl` output changes. Update
`VITE_LEAD_URL` in `amplify-status-production.yml` and `PRODUCTION_LEAD_URL` in
`scripts/release/check_amplify_app_contract.py` to match. Read leads with
`aws dynamodb scan --table-name aether-production-leads`. When the production
backend opens, point the form back at the API and retire the stack. The table
is retained.

### Route 53 and Squarespace DNS

**Staging.** `staging.olympuslabsml.com` is a Route 53 zone delegated from
Squarespace (four `staging` NS records). The zone is created outside this root;
the resource contract keeps hosted zones out of it. `product_dns_zone_id` in
`profiles/staging.tfvars` hands the zone to Terraform, which manages its records:

- each Amplify subdomain, pointing at its custom-domain association target;
- `api`, pointing at the ALB;
- the Amplify and ACM certificate validation CNAMEs (`product_dns_validation_cnames`).

The apply role (`AetherStagingDeploy`) may change records in that one zone only.
The plan role may only read it. Both contract checkers
(`check_staging_apply_policy.py`, `reconcile_staging_plan_role.py`) reject any
hosted-zone grant other than `product_dns_zone_id` from `staging.tfvars`. See [Domain & DNS Readiness](DOMAIN-DNS-READINESS.md)
for the delegation steps.

**Production.** Squarespace remains the authoritative DNS provider for
`olympuslabsml.com` (it also carries the Google Workspace mail records). After
the Amplify custom-domain association is created, add the exported
`amplify_custom_domain_dns_records` CNAME targets in Squarespace for `www`,
`aether`, `docs`, `app`, and `status`; keep the apex redirect in Squarespace.
The `amplify_custom_domain_dns_records` output is the source for those records,
not the Amplify app default domain. `kyber` has no record.

If `var.squarespace_hosted_zone_enabled` is explicitly set to `true`, the root
instead creates a Route 53 hosted zone for `var.amplify_domain_name` and
populates it with:

- **Apex A records** — four Squarespace IPs for the marketing site
- **www CNAME** — `ext-cust.squarespace.com`
- **Verification CNAME** — optional, gated by `var.squarespace_verification_code`
- **Product subdomain CNAMEs** — point each Amplify app's subdomain to the
  DNS target returned by its Amplify custom-domain association
- **API CNAME** — `api.*` points to the ALB automatically (wired from the same
  root module)
- **Status** — managed by the Amplify status app when static frontends are
  enabled; the legacy external CNAME is used only when that app is absent
- **Kyber** — no record by default. An internal CNAME can be enabled only with
  the explicit `kyber_internal_dns_enabled` control and target; otherwise a
  visitor to `kyber.olympuslabsml.com` has no application route

### Terraform modules

Seventeen module directories exist under `terraform/modules/`. Modules marked
**gated** are provisioned only for the profiles listed.

| Module | Manages | Gate |
|---|---|---|
| `vpc` | VPC, three subnet tiers, security groups, flow logs, NAT per `nat_mode` | always; NAT and the redis/msk/neptune SGs gated |
| `ecr` | 4 private ECR repositories with lifecycle policies | always |
| `secrets` | Secrets Manager stubs (KMS-encrypted), rotation Lambda | always |
| `kms_credentials` | Customer-managed KMS CMK + alias for provider-credential envelope encryption (surfaced as `CREDENTIAL_KMS_KEY_ID`); least-privilege `Encrypt`/`Decrypt`/`GenerateDataKey` grant bound to the five-key encryption context, attached to the ECS task role. The apply role is **not** injected into the CMK key policy by default; the account-root statement remains the lockout-safe administrator. The reviewed staging identity policy permits key-rotation status and a separate 30-day key-deletion request, both constrained to staging-tagged keys. Supplying `kms_key_admin_role_arns` is an explicit, separately reviewed administrative grant; removing the role from the plan-time principal list therefore does not remove root authority or task-role cryptographic access. | always; disabled only by `enable_credential_kms = false`, which the throwaway `terraform test` apply run passes so its teardown can delete every created resource (the key carries `prevent_destroy`) |
| `aurora` | Aurora Serverless v2 cluster + writer, KMS (skipped in express mode) | **gated** — `skip_aurora = false` (default); free-tier accounts set `skip_aurora = true` to defer Aurora while validating the rest of the stack |
| `dynamodb_cache` | DynamoDB cache table with read/write autoscaling | always |
| `sqs` | SNS fanout topic, shared + per-role SQS queues, DLQs | always |
| `alb` | Internet-facing ALB, HTTP→HTTPS redirect, backend target group | always; **gated** ML target group + `/v1/ml/*` rule |
| `ecs` | Fargate cluster, backend service, per-service task definitions, IAM roles, autoscaling | always; **gated** dedicated ML service |
| `monitoring` | SNS alerts, CloudWatch alarms, dashboard, S3 log archive | always; per-backend alarms **gated** |
| `ml_drift_lambda` | Nightly PSI drift check → `Aether/MLDrift` namespace | always; the schedule is disabled while staging is asleep |
| `auth0` | Aether and Kyber SPA clients, public Aether CLI Native client with Device Authorization, and the API resource server | always |
| `elasticache` | Redis 7.x, TLS in transit, AUTH token, KMS at rest | **gated** — off in both profiles; enabled only by a reviewed production variable change |
| `msk` | 3-broker MSK Kafka, TLS, KMS, CloudWatch metrics | **gated** — off in both profiles; enabled only by a reviewed production variable change |
| `neptune` | Neptune cluster + instances, IAM auth, KMS | **gated** — off in both profiles; enabled only by a reviewed production variable change |
| `rds` | Legacy RDS Postgres | **never** — superseded by Aurora |
| `s3` | — | **not instantiated by this root** |
| `tfmcp` | tfmcp MCP server (ECS Fargate, IAM, Secrets, ALB rule) | **not wired** into the live root; neither profile provisions it |
| `access_mcp` | Customer-facing Access Kit MCP (dedicated ECR, Fargate, task/execution roles, security group, log group, ALB target/rule) | **opt-in** — production and staging each own their account's ECR/state; immutable image digest required; staging runs it under the wake/sleep lifecycle |
| `vpc_endpoints` | — | **not instantiated by this root** |

The Auth0 module's CLI client is a public Native application with no client
secret. Terraform enables the Device Authorization grant, grants the API
audience, associates the configured database/social connections, and exposes
the non-secret `aether_cli_auth0_client_id` root output. A CLI installation
also needs the Auth0 domain and API audience. Auth0 provisioning alone does not
enable customer login: the API must advertise and issue revocable human
sessions, and the user must have an existing tenant membership or invitation.

Social connections are created per provider (`social_providers`). The root
module enables a provider when its credentials are provisioned: Google from the
`TF_AUTH0_GOOGLE_CLIENT_ID` / `TF_AUTH0_GOOGLE_CLIENT_SECRET` repository secrets
(a Google OAuth client whose redirect URI is `https://<auth0-domain>/login/callback`),
Apple from `TF_AUTH0_APPLE_CLIENT_ID` / `_CLIENT_SECRET` / `_TEAM_ID` /
`_KEY_ID` (a Services ID and its key). In the pilot lane only provisioned
providers are created; with `enable_social_connections=true` every provider is.
The Google connection is enabled for the Aether web and CLI clients, plus the
Kyber client outside the pilot (`social_kyber_enabled`); the pilot defers Kyber
identity, and its plan policy refuses any association change that enables
Kyber or drops an already enabled client.
The module's `aether_social_connections` output feeds
`VITE_AUTH0_SOCIAL_CONNECTIONS`, so the sign-in and sign-up screens show
exactly the buttons that work.
This CLI client is customer identity configuration; it is not the operator
`tfmcp` service or its privileged runtime role.

### Customer Access Kit MCP service

The optional `modules/access_mcp` service is the hosted customer MCP endpoint
for the Access Kit. It uses its own immutable ECR image, task definition,
roles, security group, CloudWatch log group, target group, and HTTPS path rule.
It is not `tfmcp`: the Access Kit task has no shared Aether credential and no
workload AWS permissions, while `tfmcp` can operate Terraform with a privileged
operator policy. The customer endpoint requires a request-scoped Aether API key
or revocable session and forwards that same identity to tenant APIs. Optional
delegated OAuth uses a distinct Auth0 MCP audience and a KMS-backed Secrets
Manager key injected into the MCP and API tasks. Each OAuth downstream call is
signed so the MCP token cannot be used directly on the public REST API with a
spoofed surface header. `enable_access_mcp_dcr` adds MCP host
self-registration (Auth0 DCR and Client ID Metadata Documents): registered
hosts are third-party clients limited to a read-only default grant on the MCP
audience. `enable_access_continuations` separately opens the
existing tenant continuation route on the API task; the continuation tools
still require the caller's read or write permission.

`enable_agent_deployment_registry` (default `true`) sets
`AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED=true` on the API and worker tasks for
every non-staging profile; staging gets it from
`config/release/feature_flags/staging.yaml` `task_environment` instead. Set it to
`false` to keep the agent deployment registry, its lineage jobs and
attestation-key registration off.

Staging tasks also carry the named string settings in
`config/release/feature_flags/staging.yaml` `runtime.flags.task_settings`
(staging only; production keeps the source defaults). It sets
`AETHER_MUTATION_GATEWAY_MODE=shadow`, so staging ledgers every graph write
beside the projection and ledger/projection parity can be measured before
`enforce`; a ledger failure does not block the write in shadow.
`scripts/release/check_resolved_feature_flags.py` rejects a non-mapping, a
non-UPPER_SNAKE name, an empty value, or a gateway mode other than
`off`/`shadow`/`enforce`.

The image is built from a clean reviewed commit by
`infra/aws/terraform/scripts/publish_access_mcp_image.sh`; Terraform consumes
the returned immutable digest. `.github/workflows/terraform-promote.yml`
accepts these opt-ins on a reviewed `action=plan`, then applies only the exact
stored plan by run ID and checksum. The service and the account-scoped ECR
repository are allowed only on the persistent state owner of each account,
`production` or `staging`; one owner per account prevents profile-state races
for that repository. In staging the lifecycle manages its task count (1 awake,
0 asleep) and its exact inventory; see [Staging wake/sleep](STAGING-WAKE-SLEEP.md).
The route shares the existing API hostname and TLS listener. See the
[deployment runbook](../../infra/aws/terraform/ACCESS_KIT_MCP_DEPLOYMENT.md)
for the repository-first, image-publish, service-enable sequence and cost gate.
The clean hosted container workflow builds the linux/amd64 image, verifies
the npm package contents, and checks the container's health, readiness, and
headless CLI entrypoint. The publisher, plan, and apply gates verify the
immutable ECR digest's completed scan and reject HIGH
or CRITICAL findings.

### tfmcp — Terraform MCP server

`modules/tfmcp` deploys [tfmcp](https://github.com/nwiizo/tfmcp) v0.2.2 as an
optional ECS Fargate service serving the MCP protocol over Streamable HTTP on
port 8080. It lets Aether's agentic workflow (Claude Code, Codex, Cursor) plan,
apply and inspect state against this Terraform root with profile awareness, IAM
scoping and CloudWatch audit logging.

**Gate.** The module exists under `modules/tfmcp` but the live root does not
instantiate it (no `enable_tfmcp*` variable or `profiles.tf` local exists), so
neither `staging` nor `production` provisions it. Wiring it in is a reviewed
change to `main.tf` and `profiles.tf`.

**Image.** The tfmcp binary is built by
`infra/aws/build-tfmcp.sh` into a dedicated ECR repository
(`aether-tfmcp`) managed by `terraform/modules/ecr`. The task definition pins
the immutable `sha256` digest (`var.tfmcp_image_digest`). The runtime image
includes the Aether Terraform configuration via `docker-entrypoint.sh`, so the
container can plan and apply against the live root without an external git clone
at runtime. `AETHER_REPO_REF` is still honored as a fallback ref for the
embedded git clone path.

**IAM.** The task role grants:
- Scoped Terraform state access — S3 `ListBucket` constrained to the configured
  `terraform_state_key` prefix, object-level `GetObject`/`PutObject`/`DeleteObject`
  on that exact key, DynamoDB lock-table access, and a conditional KMS statement
  that is entirely omitted when `terraform_state_kms_key_arn` is empty.
- A separate `tfmcp_apply` policy with mutation actions scoped to the resource
  classes this root manages (ECS service/task-definition, ALB listener rules and
  target groups, DynamoDB tables, RDS instances/clusters, SQS/SNS,
  S3 buckets/objects, ECR repositories/images, CloudWatch alarms/dashboards/logs,
  KMS keys/aliases/grants) plus IAM read-only; IAM writes, Organizations and
  Billing are explicitly denied.
- `secretsmanager:GetSecretValue` on the auth-token and GitHub-PAT secrets,
  attached both to the task role (for in-process secret reads) and to the ECS
  execution role (for container secret injection).

Secrets are stored as raw strings (`secret_string = var.tfmcp_auth_token != "" ? var.tfmcp_auth_token : random_password.tfmcp_auth_token[0].result`), not JSON-wrapped, so ECS `valueFrom` injects the token directly. The auth token is generated by a `random_password` resource when left empty, so it stays stable across applies rather than rotating on every evaluation via `uuid()`.

**Networking.** The target group uses `target_type = "ip"` (Fargate + awsvpc),
the health check hits `GET /` on port 8080 via `curl` (the runtime image
installs `ca-certificates` and `curl`; `pgrep` is not available), the ECS
service depends on the listener rule so the target group is associated before
tasks are scheduled, `ignore_changes = [desired_count]` is not set so operators
can scale the service to zero, and `assign_public_ip` is driven by the profile's
egress mode (`var.assign_public_ip`) rather than hardcoded to `true`.

**Endpoint.** The `mcp_endpoint_url` output uses the configured
`var.domain_name` (cert-backed HTTPS) when set, falling back to the ALB DNS name
otherwise — the ALB DNS name is not covered by the custom ACM certificate and
clients following it would fail TLS hostname verification.

**Cost.** One 512 CPU / 1024 MiB Fargate task at us-east-1 Fargate rates is
roughly USD 18.02/month, raising the `production` fixed baseline from the
pre-tfmcp USD 187.13 to approximately USD 205.15. Enabling tfmcp in lean
therefore exceeds the USD 200 hard ceiling and must be reviewed as a cost-policy
exception; re-run `scripts/release/check_cost_model.py` and confirm the total
before applying. The two uncapped profiles already carry no budget block.


### Observability

CloudWatch-native at every tier. `modules/monitoring` declares ten alarm
resources: seven always created — `alb_5xx`, `aurora_max_acu`, `ml_drift`,
`dynamodb_cache_throttled`, `sqs_queue_depth`, `sqs_oldest_message_age`,
`sqs_dlq_depth` — and three created only when the matching store exists:
`elasticache_memory`, `msk_offline_partitions`, `neptune_cpu`.

Alarms follow the backend by design. A profile that swaps Redis for DynamoDB and
Kafka for SQS must ship alarms for DynamoDB and SQS, or the cost reduction has
silently bought an observability gap; and an alarm pointing at a dimension that
does not exist sits permanently in `INSUFFICIENT_DATA` and masks real alerts.

Alarm wiring has never been observed firing and resolving in a deployed account.
`COND-OBSERVABILITY-LIVE` is unmet.

### Verification

```bash
make test-terraform-profiles          # terraform validate + terraform test
make validate-cost-policy-terraform   # static: profiles.tf locals encode the policy
make validate-terraform-profile-policy # a real plan JSON scored against the contracts
make validate-cost-model              # that inventory priced against the budget
```

`terraform validate` passes, and `terraform test -filter=tests/profile_plan.tftest.hcl`
passes for both selectable profiles across the run blocks
(`staging`, `staging_asleep`, `production_profile_plan`, plus the applied-state
and egress-rejection blocks). Assertions read the **planned module graph** —
`length(module.msk) == 0`, `length(module.vpc.nat_gateway_ids) == 3`,
`module.vpc.nat_mode == "ha"` — not the locals that produced it, so a local that
stops being wired into a `count` is caught rather than passed over. They are
mutation-proven: forcing `count = 1` on MSK fails the lean run block with
`module.msk is tuple with 1 element`. No AWS credentials are required.

### Cost

`production`'s fixed baseline measures **USD 187.13/month** — over the
USD 150 design target, under the USD 200 hard ceiling; the gate warns and
passes, and the deviation is reviewed and accepted. Staging is budgeted at
USD 25 target / USD 50 ceiling against 40 scheduled awake hours per month. The
two uncapped profiles carry no budget block by design. The full model, the
per-line breakdown, the usage-variable band and the deviation record are in
[Cost Optimization](COST-OPTIMIZATION.md); it is not restated here.

No AWS invoice exists for any profile. Every figure is a modelled projection
from a pinned price book against a plan inventory.

---

## Promotion and apply

`.github/workflows/infrastructure.yml` **plans and validates only; it never
applies.** The `apply-production` job that once auto-applied on every push
to `main` has been deleted. On a push to `main` its
`require-production-credentials` job gates *promotability*, not an apply. When
pushes and PR finalization intentionally hold the credentialed remote-plan lane;
they do not pretend that a live plan exists. An explicit remote-plan dispatch
must provide the exact immutable backend digest and commit SHA and must have
the complete credential set. Missing or malformed inputs fail closed before any
AWS or Terraform work, while provider-mocked configuration plans remain
available on pushes and PR finalization.

The path-scoped provider-mocked plan runs on PR finalization
(`ready_for_review`), matching pushes to `main`, or explicit dispatch. Draft
PR pushes do not start `infrastructure.yml`.

`.github/workflows/terraform-promote.yml` is the **sole apply path**:
`workflow_dispatch`-only, per-profile GitHub environment
(`staging-terraform`, `production-lean-terraform` — production's name predates
the consolidation and GitHub environments cannot be renamed), and an apply that
consumes the exact reviewed binary plan and **never re-plans**. Before applying
it re-verifies the plan digest against the dispatched checksum, the profile, the
state key, the plan's own recorded commit (which it checks out rather than
trusting the dispatch ref), the Terraform version, the `.terraform.lock.hcl`
digest and the 24-hour expiry, and it re-runs the policy and cost validators at
the reviewed commit.

Operator procedure: [Deployment Runbook](DEPLOYMENT-RUNBOOK.md). Staging's
wake/validate/sleep cycle: [Staging Wake / Sleep](STAGING-WAKE-SLEEP.md).

Staging keeps one canonical Terraform profile and state key while accepting the
explicit `deployment_lane` token (`full` or `pilot`). The full lane preserves
the existing release rehearsal and Kyber/workforce gates. The pilot lane is a
complete lean AWS staging provision for the Aether customer surface — including
durable state, networking, secrets, Stripe billing/webhooks/entitlements,
tenant isolation, observability, lifecycle/redeploy controls, migrations and
smoke coverage — and intentionally defers only Kyber operator/workforce
identity plus GCP/Google hosting and credentials. Its validator and apply
preflight fail closed if the required ECS/bootstrap Stripe wiring is absent or
if any of the four real self-service Stripe test price secrets is missing or
stale. The full lane does not require those pilot-only price secrets; it
requires the twelve base application secrets plus the two Kyber workforce
secrets. The secure bootstrap rejects malformed or placeholder IDs before
writing them; the pilot task also arms the staging-only first-admin route from
the Secrets Manager token and approved alert email. The operator stores its
generated `ak_...` key as `STAGING_ADMIN_API_KEY` before bootstrap; the
token-protected route binds it to a durable marker, and identical retries
return that same key. The lifecycle checks it against `/v1/me` with admin
scope before any rehearsal mutation. The
workflow preflight reads metadata only and never invents, reads, or prints a
price ID or credential value.

Before a pilot Terraform apply, the plan-policy validator also rejects any
`aws_ecs_service` or `aws_appautoscaling_target` replacement, Application Auto
Scaling tag/tag-all drift, destructive Aether Auth0 change, or Auth0 change
outside the Aether pilot path. The database connection's complete
enabled-client set is not rewritten by the pilot: a singular
`auth0_connection_client` appends only Aether's database association. Both
legacy full-set resource addresses are forgotten with `destroy = false`,
preserving every existing remote association. The guard rejects any other
Auth0 mutation, including changes to deferred operator identity. Awake/asleep
pilot plans keep capacity-provider strategy fixed and change only task counts
and autoscaling floors.

### Staging apply prerequisites and collision safety

The staging apply role is deliberately narrower than a general administrator.
Its checked-in contract is `config/staging_apply_iam_policy.yaml`; the apply
workflow validates that manifest before assuming the role and re-validates the
resolved plan immediately before mutation. The staging promotion workflow also creates (or
waits for) the ECS service-linked role before capacity-provider operations and
verifies the Auth0 management token has every scope required by the reviewed
Auth0 resources. These checks fail closed; a missing external-provider scope
or service prerequisite is a blocked apply, not a partial deployment.
For sleep cleanup applies, the wrapper may skip value-dependent preflights, but
the apply job accepts only the explicit `secret_preflight_required=false`
bypass after its downloaded reviewed artifact proves `staging_state=asleep`;
the dispatch's requested state is not trusted for that decision.

Terraform backend access is a separate reviewed contract in
`config/terraform_state_access_policy.yaml`. The confirmation-gated state
migration workflow and the apply role may read/write only profile state objects,
read the state-bucket metadata it needs, and lock the dedicated Terraform lock
table; the policy checker rejects wildcard actions or resources and derives the
bucket/table names from the canonical backend configuration. Before any apply
or state migration, the workflow also runs
`scripts/release/verify_terraform_state_role.py` through IAM policy simulation
against the assumed role, so a checked-in manifest cannot be mistaken for an
attached/effective permission. The verifier accepts the canonical backend pair
and the explicitly reviewed, account-qualified staging pair already in use;
both are still checked by IAM simulation against the assumed role. Plan-only
runs do not use this write policy.

The reviewed plan requires `TF_AMPLIFY_GITHUB_ACCESS_TOKEN`. AWS Amplify's
GitHub-backed app API requires a repository access token for public and private
repositories alike, so the workflow rejects an absent value, the historical `-`
placeholder, or a value containing whitespace before AWS credentials are
assumed. When a real token is supplied, it is used only by the plan job as a
sensitive Terraform input; the exact plan artifact is therefore secret-bearing
and follows the existing short-lived reviewed-plan retention and checksum
controls. The actionable alert endpoint is `TF_ALERT_EMAIL`, currently set to
`team@olympuslabsml.com`.

Every selectable apply profile also bootstraps the account-level ECS
service-linked role before Terraform creates capacity providers. Each protected
profile apply role must therefore carry the reviewed, least-privilege
`CreateServiceLinkedRole` (restricted to `ecs.amazonaws.com`) and `GetRole`
permissions; a missing grant fails before any profile resource is changed.

The lifecycle role's migration-task grant is constrained twice: task-definition
resources are limited to the staging prefix and the `ecs:cluster` condition
must equal `AETHER-staging`. This prevents a staging task definition from being
run on another cluster even if a caller supplies a different cluster name.

The backend target group keeps the stable
`aether-staging-backend` identity used by the import-only reconciliation
workflow and remains at the stable state address
`module.alb.aws_lb_target_group.backend[0]`. If a workspace still has the
unindexed legacy address, the promotion plan fails closed; run the explicit,
confirmation-gated `terraform-state-migrate.yml` state-only workflow first.
Staging migrates to the indexed staging address, while production-class
profiles migrate to
`module.alb.aws_lb_target_group.backend_replacement[0]`. Staging intentionally disables
`create_before_destroy`: AWS cannot create a replacement with that deterministic
name while the old group exists, and the listener still points at the existing
group. A ForceNew staging change must
therefore use a separately reviewed listener-detach/replacement/reattach
transition; an ordinary apply fails closed instead of risking a listener
cutover or an in-use target-group deletion.

For an intentional ForceNew change, use three reviewed plans: first set
`staging_listener_target_group_arn` to an existing maintenance target group and
apply so the HTTPS listener is detached from the backend; then replace the
backend while that ARN remains selected; finally clear the variable and apply
again to reattach the listener. Before the destructive middle step, the
promotion workflow verifies the live HTTPS listener already points at that
validated maintenance target; otherwise it fails closed and asks for the
detach-only apply first. The normal promotion workflow never invents a
maintenance target group or performs this transition implicitly.
An interrupted run must use `staging-state-reconcile.yml` to import the
existing group or an exact reviewed ECR repository, and produce a fresh
reviewed plan. Every reconcile also imports a live staging Amplify branch that
Terraform does not yet own (`aws_amplify_branch.main["<app>"]`, ID
`<app-id>/staging`), import-only, so the reviewed apply never tries to create a
branch that already exists. The legacy Aurora path is separate and exact: it accepts only
`aether-staging` with the `IMPORT-LEGACY-STAGING-AURORA` confirmation, checks
live cluster and writer metadata plus staging-state ownership, and imports only
that cluster at
`module.aurora[0].aws_rds_cluster.legacy_staging[0]`. The request must be
isolated from ECR, secret, target-group, and Amplify imports, so it cannot
silently reconcile unrelated state. Import is metadata/state-only and does not
change AWS; `terraform-promote.yml` then requires the canonical address and
generates a new plan. `check_terraform_plan_policy.py` requires exactly one
owner and permits only the intended auto-pause capacity-range update (min 0,
max 2, 300 seconds) or a no-op after it is applied. Creation, deletion,
replacement, duplicate ownership, or unrelated cluster drift fails closed.
The imported resource intentionally ignores only its existing global/local
write-forwarding and final-snapshot settings, so provider defaults cannot turn
the scale-only plan into an unrelated database configuration change. The plan
guard accepts the provider's `0` auto-pause value only as a legacy before-state
representation; the desired state must still set 300 seconds.
After apply, the promotion gate independently verifies the canonical and
retained legacy clusters both report min 0, max 2, and a 300-second pause
interval; the canonical cluster must also retain encryption, deletion
protection, and an active RDS-managed credential. These are metadata-only
checks and do not connect to either database.
If a repository already exists in staging state at a legacy
Terraform address, the workflow adopts it only when exactly one staging owner
is found, moving that state entry to the reviewed canonical module address;
the complete digest, provider, and root-module input contract is validated
before that move, and every candidate is checked before any move begins. Tainted
or otherwise non-managed legacy instances fail closed instead of being carried
forward. An already-canonical healthy entry is a verified retry no-op, while
mismatched or ambiguous/cross-profile ownership still fails closed. If an
existing ECR repository is already at the canonical address but marked tainted
after an interrupted replacement, use the workflow's explicit
`untaint_ecr_repository_names` input instead. That input clears taint only after
the repository's live encryption and KMS key match both the reviewed staging
configuration and the Terraform-managed ECR KMS key in state; it uses
Terraform's top-level `untaint` command and never imports, deletes, or applies a
repository. Both import and untaint paths verify that the repository is not
owned by demo or preview state; staging is the intended owner for an untaint
repair and its canonical address is checked for duplicate staging owners before
any state mutation. Comma-separated targets are normalized and deduplicated,
and every requested untaint target is validated up front so a later invalid
entry cannot leave a partial repair. Both import and untaint mutations run under
the protected `AWS_TERRAFORM_APPLY_ROLE_ARN` state-write role; the read-only
plan role is never used to persist reconciliation changes. Comma-separated
targets are normalized and deduplicated before the mutation loop. ECR imports additionally require
matching the reviewed staging KMS key. The workflow validates
`config/terraform_state_access_policy.yaml` and simulates the assumed role's
effective bucket/table permissions before any state mutation. The import runner carries the same Auth0 provider environment
as a normal remote plan, because Terraform configures every root provider even
when importing a single AWS address. Aurora alarms and dashboard widgets are
likewise selected by a static profile flag rather than an unresolved cluster
output, keeping state-only imports graph-resolvable. This applies to both
Aurora and DynamoDB monitoring; table and cluster outputs are alarm dimensions,
not cardinality gates. One exit cleanup removes every temporary state snapshot
created by the import ownership checks. The apply workflow refuses to adopt an
unmanaged group or repository. The uncapped production profiles retain
replacement-before-destroy behavior for availability and use separate
accounts when their names would otherwise collide.

## Post-deploy steps

1. **Confirm the SNS email subscription.** AWS sends a confirmation to
   `alert_email`; alarms deliver nothing until the link is clicked.
2. **Inject secret values.** Secrets Manager stubs are created empty. Store raw
   secret strings, not JSON objects — ECS `valueFrom` injects the entire secret
   string, so a JSON wrapper needs a JSON-key suffix on the ARN and is
   error-prone. Aurora's RDS-managed `MasterUserSecret` is populated
   automatically by managed rotation; `aether/redis-auth-token` exists only on profiles that
   provision Redis. Pilot staging additionally requires the four self-service
   `aether/stripe-price-{alpha,beta,gamma,delta}` values, plus the Stripe API and
   webhook secrets. Contract-tier mappings (`epsilon`, `omicron`, and `omega`)
   remain optional and are only needed when those operator-managed tiers are enabled.
   Yearly prices (`aether/stripe-price-{beta,gamma,delta}-annual`) are
   optional too: tasks mount them only when the profile sets
   `stripe_annual_prices_enabled = true`, and only in the pilot lane, which is
   the one that runs Stripe billing. A tier without a yearly price bills
   monthly only. The staging profile turns the flag on with the sandbox yearly
   Price IDs; no production profile sets it. With the flag on, the three
   secrets must hold a Price ID before the pilot plan, exactly like the monthly
   ones: create them through the secure bootstrap (raw `price_...` string,
   staging secrets CMK), then run `staging-state-reconcile`, which discovers
   existing price secrets and imports their metadata. The pilot plan refuses
   to run until each yearly secret is at its canonical Terraform address, and
   the plan and apply preflights (`check_staging_lane_contract.py`) fail closed
   on a yearly secret without an `AWSCURRENT` version, so an empty stub is
   never mounted. Turning the flag on in a profile whose first apply would
   create the stubs is not a supported order.
   Optional feature keys follow the same order in both staging lanes. Tasks
   mount one only when the profile lists it in `feature_secrets_enabled`:

   | Secret | Env var | Feature | Value |
   |---|---|---|---|
   | `aether/work-evidence-signing-key` | `WORK_EVIDENCE_SIGNING_KEY` | Work Evidence report signing (without it, signing refuses `signing_unavailable`) | generated by the bootstrap |
   | `aether/serpapi-api-key` | `SERPAPI_API_KEY` | AI visibility SERP source | from SerpAPI |
   | `aether/dataforseo-login`, `aether/dataforseo-password` | `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD` | AI visibility Google AI Overview engine and SERP source | from DataForSEO |
   | `aether/dune-api-key` | `DUNE_API_KEY` | Dune feeds and the trading platform-label refresh | from Dune |

   The staging profile lists all five; no production profile lists any. Each
   listed secret must hold a value before a staging plan: run the secure
   bootstrap (`scripts/bootstrap_aws_secrets.py --env staging --from-env
   <file>`; it generates the Work Evidence key and preserves an existing one),
   then `staging-state-reconcile`, which discovers and imports their metadata.
   The plan requires each listed key at its canonical Terraform address, and
   the plan and apply preflights fail closed on a listed key without an
   `AWSCURRENT` version. To stage a key later, remove it from the list. The
   non-secret `WORK_EVIDENCE_SIGNING_KEY_ID` defaults to `default`, and
   `AETHER_OLYMPUS_TRADING_PLATFORM_QUERY_IDS` stays empty until a reviewed
   Dune query is approved.
   Each environment uses its own Stripe account, and staging never holds
   live-mode keys or prices:

   | Environment | Stripe account | Mode | Webhook endpoint |
   |---|---|---|---|
   | Staging (test bed) | Olympus Labs sandbox (`acct_1TOploG4IgWgDCUX`) | test (`sk_test_`) | `https://api.staging.olympuslabsml.com/v1/admin/billing/stripe/webhook` |
   | Production | Olympus Labs (`acct_1TOpldQIy0mqIx3U`) | live (`sk_live_`) | `https://api.olympuslabsml.com/v1/admin/billing/stripe/webhook` |

   Both accounts carry the same product IDs, and prices matching
   `shared/plans/catalog.py` in cents: monthly $0 / $299 / $899 / $3,449, and
   yearly $3,050 / $9,170 / $35,180 for Beta, Gamma and Delta.
   `scripts/validate_stripe.py` checks each configured Price ID's product,
   amount, interval and mode against the key in use.
   The secure bootstrap creates new
   secrets with the Terraform staging CMK; it validates price-ID shape before
   writing and never prints values. Full staging and production-class Kyber
   workloads additionally require `aether/kyber-google-client-id` and
   `aether/kyber-google-client-secret`. The Google Web OAuth client must allow
   the backend callback `https://<api-domain>/v1/kyber/auth/callback`; the
   browser's Kyber origin is a separate `TF_KYBER_APP_URL` input used for
   WebAuthn. Kyber accepts only the `olympuslabsml.com` Workspace (`hd`
   claim; override with the `KYBER_GOOGLE_HOSTED_DOMAIN` variable), and
   Workspace 2-Step Verification should be enforced in the Google admin
   console, because sign-in is identity-approved (no device approval). Set the
   `KYBER_BOOTSTRAP_FOUNDER_EMAIL` repository variable: that address's first
   Google sign-in into an empty workforce becomes the founder operator. Populate those values through the secure bootstrap, then let the
   reviewed state-reconciliation workflow import only their metadata. Do not
   put any secret value in Terraform variables, state, plans, or logs.
   The same bootstrap creates `aether/identity-verification-token-key` and
   `aether/identity-verification-token-key-previous`, initially with the same
   generated key. For the first rollout, plan and apply with
   `identity_verification_secrets_enabled=false`, populate both values through
   the secure bootstrap, and create a fresh reviewed plan with the input true.
   The workflow checks both `AWSCURRENT` versions using metadata only before
   creating or applying ECS task definitions that mount them as
   `IDENTITY_VERIFICATION_TOKEN_KEY` and
   `IDENTITY_VERIFICATION_TOKEN_KEY_PREVIOUS`. During rotation, keep the
   previous value until stored verification evidence no longer needs it (see
   [Secret Rotation](SECRET-ROTATION.md)).
3. **Push images.** Task definitions pin an immutable digest, so a new digest is
   a new task definition and deploys itself. The ML image is only needed on
   profiles that run the dedicated ML service.
4. **Run migrations** from inside the VPC (ECS Exec, bastion, or a one-off
   Fargate task). On a `public_ip` profile set `assignPublicIp=ENABLED` — there
   is no NAT to egress through.
5. **Verify `/v1/ready`**, which fails unless the database alembic revision
   equals the packaged head.

## Migration hazards and decommissioning

Removing applied infrastructure — including turning a backend off by changing
the deployment profile — goes through
`infra/aws/terraform/DECOMMISSION.md`. **A profile flip that
shows `Plan: … 1 to destroy` on a data store is a stop-the-line event**, not a
diff to skim.

- **Seven ECS services are destroyed** the first time a workspace moves from the
  per-role shape to the consolidated one. This is correct and intended, and it
  is deliberately *not* hidden behind `moved` blocks: it is a change of
  deployment unit, not a rename. Queues, DLQs, consumer groups and retry
  policies survive; in-flight messages stay in their queues and are drained once
  the consolidated task is stable.
- **The private default route migration is a maintenance window.** The route
  moved from an inline `route` attribute to a standalone `aws_route`, which
  `moved` cannot express — an inline block is an attribute, not an addressable
  resource. On the first apply against a NAT-carrying workspace Terraform
  performs two unordered operations on the live egress path. Apply it alone,
  expect brief egress unavailability, and verify afterwards that each private
  route table has exactly one `0.0.0.0/0` route to the intended gateway — in
  `ha` mode, the NAT in the same AZ. `nat_mode = "none"` workspaces are
  unaffected.
- **`moved.tf` covers fourteen addresses**: the four gated root modules (`rds`,
  `elasticache`, `msk`, `neptune`), five dedicated-ML resources inside
  `module.ecs`, two inside `module.alb`, and three VPC data-store security
  groups. Without them, adding `count` would rename state addresses and plan a
  destroy-and-recreate of live clusters. Do not delete them until every
  pre-existing workspace has applied at least once.
- **"Kept for rollback safety" must be time-bounded.** Every retained resource
  needs a named owner, an explicit expiry in `config/implementation_ledger.yaml`
  and a decommission ticket. An expired retention is unowned cost, and must be
  escalated rather than silently extended.

## Security posture

What the live root implements:

- No secret values in Terraform state or code; all secrets fetched from Secrets
  Manager at container start-up.
- Data stores in isolated subnets with no default route.
- Customer-managed KMS keys for Aurora (unless express mode) and Secrets;
  per-store KMS on ElastiCache, MSK and Neptune where provisioned.
- ECS tasks use dedicated IAM roles with least-privilege policies scoped to the
  queues, tables and secrets the selected profile actually provisions.
- ALB enforces TLS 1.3 minimum (`ELBSecurityPolicy-TLS13-1-2-2021-06`).
- VPC flow logs capture all traffic.
- On `public_ip` profiles ECS tasks carry a public IP for egress; inbound access
  is governed entirely by the task security group, which accepts traffic only
  from the ALB.
- Fargate has no IMDS access, so IMDSv2 hardening is not applicable to it.

Not implemented by this root, and therefore not claimed: GuardDuty, Security
Hub, Inspector, Macie, an organisation CloudTrail, organisation-level SCPs,
cross-account log forwarding, or WAF. There is one account, not an
Organization. No compliance certification, external attestation or audit
coverage is claimed anywhere.

## Disaster recovery

**The live root provisions no DR posture.** There is no cross-region read
replica, no S3 Cross-Region Replication, no us-west-2 standby, no Route 53
health-check failover, and no `dr_failover.py` script. Aurora carries a
`backup_retention_days` default of 7 and `db_multi_az` is a variable;
that is the whole of the durability story in Terraform
today.

RPO/RTO targets, DR regions and drill cadences appear in the reference model
below. They are **aspirational targets, not implemented controls**, and no drill
has been run.

---

## Reference model — described, not provisioned

`infra/aws/README.md` and `config/aws_config.py` describe a
larger target architecture: six AWS accounts under one Organization
(dev/staging/production/data/security/demo), five VPCs, nine named ECS
services, eight managed data stores including SageMaker Serverless and Athena,
SCP guardrails, budget configurations, DR strategies and compliance controls.
`main.py --stub-aws` prints that model; the operational packages under
`scripts/{network,monitoring,cost,security,capacity,dr}` operate against it.

**None of it is provisioned by the live Terraform root**, and the account IDs in
it (`111111111111` … `666666666666`) are placeholders. Treat that material as a
design reference and a demo surface. Do not quote its cost estimates, account
topology, data-store inventory or DR posture as a description of Aether's
infrastructure.

## Dead second Terraform tree

`infra/aws/terraform/environments/{dev,staging,production,demo}/`
and `docs/archive/legacy-architecture/aws-deployment/main.tf` are a second, dead Terraform tree. Between them they
reference seven modules that do not exist in this repository — `cloudfront`,
`opensearch`, `dynamodb`, `sagemaker`, `api_gateway`, `iam`, `waf` — so
`terraform init` fails there, and `environments/demo/main.tf` is not valid HCL.

They are not the deployment path, nothing applies them, and they describe an
architecture Aether does not run. Do not modify, extend, "fix" or copy patterns
out of that tree. The live root is
`infra/aws/terraform/`, and the live variable surface is
`variables.tf` plus `profiles/*.tfvars`.

## What is not claimed

- No environment has been applied, billed, load-tested or rolled back. No
  credentialed plan has been produced against real remote state.
- No multi-region, active-active or DR posture exists in Terraform.
- No compliance certification, external attestation or audit coverage.
- Readiness is reported as a code-complete column and an externally-verified
  column and is never merged into one number; `deployment_ready` is `false`.
  See [Release Evidence](RELEASE-EVIDENCE.md).

## See also

- [Setup From Zero](../../infra/aws/SETUP.md) — the guided from-scratch procedure that provisions the state backend and drives the live root
- [Deployment Profiles](../architecture/DEPLOYMENT-PROFILES.md)
- [AWS Lean Production](AWS-LEAN-PRODUCTION.md)
- [Staging Wake / Sleep](STAGING-WAKE-SLEEP.md)
- [Cost Optimization](COST-OPTIMIZATION.md)
- [Deployment Runbook](DEPLOYMENT-RUNBOOK.md)
