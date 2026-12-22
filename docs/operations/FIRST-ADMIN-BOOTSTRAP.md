---
title: AETHER First-Admin Bootstrap
slug: operations/first-admin-bootstrap
section: operations
visibility: I
audience: [ops, dev-senior, architect]
status: experimental
since_version: "0.1.0"
estimated_read_minutes: 5
canonical_owner: platform@aether
source_files:
  - services/api/tenancy/auth/routes.py
  - services/api/repositories/repos.py
  - infra/aws/terraform/modules/ecs/main.tf
  - .github/workflows/infrastructure.yml
  - .github/workflows/staging-lifecycle.yml
  - .github/workflows/terraform-promote.yml
  - scripts/release/bootstrap_staging_admin_key.py
  - scripts/release/check_staging_runtime_iam.py
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR repository diff: the changed AgentConfig and AgentExecution methods do not affect first-admin bootstrap storage, credentials, or the staging bootstrap flow."
  - commit: "f63d631"
    reason: "Reviewed f63d631 (DSR completeness): repositories/repos.py only gains the additive BaseRepository.delete_for_tenant_where DSR-erasure primitive used by the consent.erasure job; no repository this doc describes changed behavior, so no body change was required."
  - commit: "609a3ad37"
    reason: "Reviewed the optional session_required guard on the SSO callback. This page now explains its CLI-only fail-closed behavior while preserving browser sign-in and first-admin bootstrap behavior."
  - commit: "482948261"
    reason: "Reviewed 482948261 (Codex findings on fleet hypotheses, bounded lineage reads and journey handoff): repositories/repos.py only gains the additive BaseRepository.insert_if_absent and replace_if_matches conditional-write primitives, deployment_routes.py reads lineage through a shared bounded reader that reports truncation, middleware.py lets site-bound publishable keys reach the two journey-handoff POSTs, and route_registry.yaml classifies the /sdk/journey-handoff prefix; nothing this doc describes changed behavior, so no body change was required."
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - {'commit': 'ddb2934b', 'reason': 'Reviewed ddb2934b: staging can own the Access Kit MCP under the wake/sleep lifecycle (customer_services.access-mcp, fixed count times staging_state, no autoscaling target, exact inventory, image check, plan policy, apply IAM roles, staging publish target); this document needs no other change (the staging worker matrix and its costs are unchanged; customer_services.access-mcp is disabled by default).'}
  - {'commit': '03b42818', 'reason': 'Reviewed 03b42818: opt-in MCP host self-registration (enable_access_mcp_dcr, Auth0 DCR and CIMD with a read-only third-party default grant, MCP audience denies client credentials, domain-level DB connection only while on), its promotion input and pilot plan-policy allowance. Documents that describe the Access Kit MCP options are updated; the others need no change.'}
  - {'commit': '547276e8', 'reason': 'Reviewed f28b09f3..547276e8 (Codex review follow-ups on #882): expiring, releasable objective-repair lease; Profile360 value freshness bound to computed economic results and AI execution facts (conversions no longer advance it); full staging Access Kit MCP state carried through lifecycle wake/sleep plans with a stricter Terraform agreement guard; W3 leak check across slot states and admin key for reconciliation. Docs describing these behaviors are updated; the rest need no change.'}
  - {'commit': 'ce7513cd', 'reason': 'Reviewed ce7513cd: the staging wake-plan job installs PyYAML before the Access Kit MCP helper, and Profile360 economic freshness advances at the computed-results processing boundary (including unchanged re-materializations). No behavior described here changes; this document needs no other change.'}
  - {'commit': 'd8f94809', 'reason': 'Pilot and remote CI staging plans now carry the declared MCP state; MCP docs updated to name every planner, other docs describe the workflows generally and are unchanged.'}
  - {'commit': '36e2cf2b', 'reason': 'Access Kit scorecard text now records the passing hosted ci / verdict; staging planners read MCP inputs at the release commit; the W3 runbook seeds its tenants explicitly. Docs that name these were updated in the same change; others describe them generally and are unchanged.'}
  - commit: "2db88c7cc"
    reason: "Reviewed 2db88c7cc (Workstream B origin coverage): repositories/repos.py only gains the additive BaseRepository.find_page_desc newest-first keyset read (JSONB-mode tables; explicit-column tables raise NotImplementedError); no repository this doc describes changed behavior, so no body change was required."
source_hashes:
  ".github/workflows/infrastructure.yml": "sha256:92f140fd0db133d881197c15f370cb89f97f2eee9a42d2b8b9574fafc1c055fc"
  ".github/workflows/staging-lifecycle.yml": "sha256:3a07c77a56df785623f3909c27b79e5755e89df1d8e3f1009e13214f62050a88"
  ".github/workflows/terraform-promote.yml": "sha256:e0877d6c1f31a6aa95d9dfe9dd180a8270e3fdbfdc60434098ba48f6f19efbd2"
  "infra/aws/terraform/modules/ecs/main.tf": "sha256:4fe45766d02b96e3ea2b5887f35f1d1d790265f33b0647b38e6904e435cbd4e4"
  "scripts/release/bootstrap_staging_admin_key.py": "sha256:096541627176be35c7699c30495602740fa0e44df25233c2d369258d1491f2e6"
  "scripts/release/check_staging_runtime_iam.py": "sha256:85aa09eb552d0d57d87a169c250d97bb2d9790b865530bcf3ab5b61760e97d60"
  "services/api/repositories/repos.py": "sha256:88400538b62219851635978bd98803bd5040e75b7c5de42a18c4c2ccd169058a"
  "services/api/tenancy/auth/routes.py": "sha256:e8f5424fefbeaf021f5b0271a903f29a4a8f9219c8924321e9b9cb4bb6f34060"
---

# AETHER first-admin bootstrap

The staging API key is not a value that can be invented in AWS, Auth0, or
Stripe. It is registered by the AETHER backend so the tenant, durable key
hash, permissions, and authentication cache all agree. Keep the two
credentials distinct: the AWS bootstrap token authorizes creation once; the
generated `ak_...` value is the durable GitHub Actions secret used by the
lifecycle.

## Contract

`POST /v1/auth/bootstrap/first-admin` is a one-time, staging-only route. It
requires all of the following:

1. `FIRST_ADMIN_BOOTSTRAP_ENABLED=true` in the pilot staging task only. The
   Terraform pilot overlay supplies this flag and the full/production lanes
   explicitly set it to `false`.
2. `FIRST_ADMIN_BOOTSTRAP_TOKEN`, injected from
   `aether/first-admin-bootstrap-token` in Secrets Manager, in the request
   header `X-Aether-First-Admin-Bootstrap-Token`.
   This credential is distinct from the identity verification key, which is
   separately mounted for wallet proof and checked by hosted preflight. The
   identity-key mounts are gated by the reviewed
   `identity_verification_secrets_enabled` Terraform input; first-time setup
   populates both key secrets before creating the plan that enables those
   mounts.
3. `FIRST_ADMIN_BOOTSTRAP_EMAIL` set to the approved operator address.
4. A backend running with the staging database and cache available.
5. The durable marker is unclaimed for a new bootstrap. If a prior request
   claimed it but stopped mid-write, only the exact same key and request may
   resume; any different or unverifiable candidate fails closed.

The endpoint creates the staging tenant, an admin user, and an API key with
the fixed `read`, `write`, `ingest`, `analytics`, `billing`, and `admin`
permissions. The operator generates the raw key and stores it as the GitHub
repository secret before calling the endpoint. The backend stores only its
hash. The durable marker binds the tenant and key hash to the request, making
an identical retry safe after a lost HTTP response while rejecting a different
key or request. A token-protected status read prevents overwriting an already
claimed credential.

The bootstrap tenant is the platform's own administrative tenant, so in
staging it is a **platform operator** (top plan, no burst limit, quota metering
or extraction budget, and access to the operator-only `/v1/admin/**` and
`/v1/diagnostics/**` routes; see [Access Control](../architecture/ACCESS-CONTROL.md#platform-operators)).
Signing in to `app.staging` through Auth0 with the bootstrap email, verified by
the identity provider, links that Auth0 identity to the admin user and lands in
this tenant. On the login page enter the email, then use **Use another
sign-in method** (Auth0 Universal Login; sign up or reset the password there),
or **Continue with Google** when the address is a Google account. Because the
email links to an existing user, no sign-up code is asked. Do not use **Create
a workspace** (`/signup`): it registers a new customer tenant on a plan, and a
first-time sign-up there must enter the 6-digit code emailed to it. Teammates and advisors are invited from it with
`POST /v1/account/organization/invitations`; their first Auth0 sign-in joins it.
Founders and internal staff need no invitation: their addresses are listed in
Terraform `platform_operator_emails` (`PLATFORM_OPERATOR_EMAILS`, pilot lane
only), and their first verified Auth0 sign-in (for example **Continue with
Google** with a Workspace account) joins this tenant as `owner`. The list lives
in reviewed configuration, so that access returns after a database reset.

The customer CLI uses a separate Auth0 Device Authorization client and
exchanges its access token through the same SSO callback with
`session_required: true`. This option refuses the exchange before token
validation or membership side effects when revocable human sessions are
disabled; it does not change browser sign-in or the first-admin bootstrap
contract. CLI sign-in still requires an existing tenant membership or
invitation and never accepts a client-selected tenant.

## Automated lifecycle

Before a staging rehearsal dispatches a wake plan, the lifecycle workflow
validates the exact release run and manifest, requires its commit and lane to
match the selected staging/profile inputs, verifies every packaged artifact
checksum, and checks the lane's explicit identity evidence. It also validates
the delivery and rehearsal credential contracts, confirms the configured
`AetherStagingDeploy` principal and ECR pull policy, and checks the ECS
task-definition/secret-mount contract on the revisions delivery will clone
(each family's latest ACTIVE revision), and validates the configured identity
provider inputs before wake planning. It verifies the active staging
DynamoDB cache table and simulates the live application task-role permissions
against that exact table before planning a wake. The pilot lane additionally
proves that the GitHub credential can create and remove the disposable secret
used by the post-readiness admin bootstrap. Any failed gate stops before
Terraform wake planning; none of these checks reads secret values.

Before any staging apply, the canonical `terraform-promote.yml` workflow
preflights the AWS one-time bootstrap secret and GitHub repository-secret
writeability. The AWS preflight reads the pilot-required
`aether/first-admin-bootstrap-token` under the dedicated value-read-only
Secrets Manager role, which also proves the configured KMS decrypt path; it
checks that the raw token is at least 32 characters with no surrounding
whitespace, without printing values. For pilot apply, GitHub access
uses `WORKFLOW_DISPATCH_TOKEN` first and `TF_AMPLIFY_GITHUB_ACCESS_TOKEN`
second, never the underprivileged workflow `GITHUB_TOKEN`. The helper writes a
random disposable repository secret, deletes it, and confirms by listing
secret names that it is absent. Failure at any part of either preflight blocks
Terraform apply. Lifecycle-triggered and direct Terraform applies pass through
the same gate.

The pilot plan is also revalidated immediately before apply and fails closed if
the wake/sleep plan would replace an ECS service or scaling target, remove
workflow-managed Application Auto Scaling tags, delete an Aether Auth0 resource,
or mutate deferred Auth0 resources. This guard protects the bootstrap lifecycle
from partial infrastructure replacement; it does not change the one-time
key/marker contract below.

The reviewed Terraform plan has a lane-specific credential-shape contract. The
pilot plan accepts a missing or stale `STAGING_ADMIN_API_KEY`, because the
durable key is created only after the backend is awake and `/v1/ready`; the full
lane still requires a pre-existing `ak_...` key before planning. This exception
does not relax the post-readiness `/v1/me` verification or the one-time marker
rules below.

After the approved release is running, migrations complete, and `/v1/ready`
returns ready, the lifecycle workflow runs
`scripts/release/bootstrap_staging_admin_key.py`:

1. If the configured `STAGING_ADMIN_API_KEY` authenticates through `/v1/me`
   with admin scope, the workflow preserves it and passes it to later steps via
   a masked `GITHUB_ENV` entry.
2. If it is absent, malformed, or definitively rejected with HTTP 401/403, the
   pilot helper checks the token-protected marker. For a shape-valid stored
   candidate, the status endpoint reports only whether its hash matches the
   marker; it never returns the hash or key. A matching candidate resumes the
   identical idempotent request. A claimed marker bound to another candidate,
   network errors, non-authentication HTTP errors, malformed status responses,
   and an authenticated non-admin key fail closed without replacing the secret.
3. If the marker is unclaimed, the helper generates a fresh key, writes it to
   the GitHub repository secret through stdin, and confirms the secret name is
   present before the one-time POST. It does not promote a rejected saved key
   when there is no durable claim proving that key belongs to this bootstrap.
   If the marker is claimed and matches the saved candidate, it resumes the
   identical request without rewriting the GitHub secret. The bootstrap token
   comes from AWS Secrets Manager and is passed only to the helper process.
4. The helper verifies `/v1/me` admin scope, registers the key with the Actions
   runner's mask command, and writes it to `GITHUB_ENV`. Later rehearsal,
   capability, and cleanup steps use that job-scoped value; it is never
   uploaded as an artifact or printed as ordinary output.

The full lane does not enable the bootstrap route and still requires a
pre-existing durable admin key. The pilot route may remain configured after the
handoff: the durable database marker allows only an identical request retry
and rejects a different key or request. If an operator elects to close the
route afterward, do so through a reviewed Terraform change; never edit the
running task out of band.

The fixed `SMOKE_API_KEY` remains required for the standalone smoke action and
live redeploy action, but not for the full rehearsal because that path creates
isolated run-scoped data-plane keys. The canonical delivery the rehearsal
dispatches therefore names its own run as `rehearsal_run_id`. Delivery verifies
that run is an in-progress `staging-lifecycle.yml` run on the same commit, then
defers only its fixed-key golden-path smoke to the rehearsal's authenticated
capability checks; if the check fails, delivery fails instead of skipping the smoke.
A staging delivery the rehearsal does not own runs the same smoke with a
run-scoped tenant key created from the durable admin key
(`scripts/release/staging_delivery_smoke.py`), then removes that tenant. Never put the raw admin key or AWS
bootstrap token in source, plans, logs, or artifacts.

If a retry is needed, reuse the same saved key and request from the helper. Do
not generate a second key after the marker is claimed, change the token, or
widen IAM permissions. A marker bound to a different key is a recovery stop,
not permission to overwrite the durable GitHub secret.
