---
title: Account Lifecycle and Erasure
slug: source-of-truth/account-lifecycle
section: reference
visibility: I
audience: [dev-senior, ops, architect]
status: experimental
since_version: 0.1.0
source_files: [services/api/tenancy/account_lifecycle/models.py, services/api/tenancy/account_lifecycle/storage_registry.py, services/api/tenancy/account_lifecycle/service.py, services/api/tenancy/account_lifecycle/tenant_rows.py, services/api/tenancy/account_lifecycle/worker.py, services/api/tenancy/account_lifecycle/routes.py, services/api/alembic/versions/20260813_account_deletion_workflow.py]
canonical_owner: platform@aether
estimated_read_minutes: 4
toc_depth: 3
---

# Account Lifecycle and Erasure

Deleting a workspace is one state machine. A customer who signed in within the
last 15 minutes asks for it. The workspace is suspended and its access ends at
once, its paid subscription is set not to renew, and it can be restored for 30
days. After that an hourly worker erases it. Repeating a request with the same
idempotency key returns the same workflow.

A platform operator can also delete a workspace immediately
(`DELETE /v1/admin/tenants/{tenant_id}`). Both use the same steps, the same
list of stores and the same receipt.

## Durable evidence

`account_deletion_workflows` stores the request and recovery timestamps,
status, actor and re-authentication evidence metadata, idempotency key,
per-storage-domain results, retry count, completion/failure/cancellation
timestamps, and a versioned machine-readable erasure manifest. Raw passwords,
bearer tokens, and MFA assertions are never stored. The server reads the proof
of a recent sign-in from the caller's own session record. Nothing in the
request body can claim it, and an API key or service credential is refused.

## Storage boundary

## Storage boundary

`storage_registry.py` lists the domains in the order they run. Most tables need
no entry there: the `workspace_records` domain asks the database for every table
with a tenant column and applies that table's rule in
`config/storage_policies.yaml` (`tenant_rows.py`). Rows under `legal` retention
or `preserve` stay. So do rows that a kept row refers to. All others are
deleted. What stayed, how many rows and why is stored in the domain's `kept`. A
table with no rule is left alone and named, and the workflow then says
`fully_erased: false`.

Sessions, service credentials, public ingest identifiers, and
API keys are revoked immediately using their safe service calls. Everything else
is erased only after the recovery window: the graph, stored files (uploads,
exports, reports and packed events), cached views and every table. The tenant
and its users go last, so a run that stops part-way can be resumed. Billing and audit records
are preserved as detached retention stubs with a pseudonymous tenant reference
and a legal-obligation reason; they are not treated as ordinary application
data.

Connected financial accounts are erased with their stored keys, and so are the
rules for on-chain campaign actions. Their scheduled checks stop as soon as the
tenant is suspended and resume if the deletion is cancelled.

When the `dsr_erasure_markers` domain is processed, a tenant-level erasure
fence is written first (it holds no subject data and outlives the tenant), the
deletion is copied to the erasure journal in object storage
(`governance/consent/erasure_journal.py`, so a database restore can replay it),
and the tenant's revocation epoch advances with reason `tenant_offboarded`, so
any export built before the deletion is refused at download.

A legal hold over the whole workspace stops the deletion before anything is
erased. A hold on one type of data keeps that data, and the workflow stays
`failed` until the hold is released. Then the worker finishes it.

If a ClickHouse warehouse is connected, its domain is `deferred`: an operator
drops the tenant's partitions, and until then the manifest says
`fully_erased: false`. No current deployment has one.

## The paid subscription

The request sets the Stripe subscription not to renew. If Stripe does not
confirm, the request fails and nothing else changes. Restoring the workspace
turns renewal back on. The erasure cancels the subscription outright as its
first step, so a deleted customer is never charged again.

## The worker

`account_deletion` runs hourly in the `maintenance` role, in every environment,
with no off switch. It erases workspaces whose 30 days are over, retries one
that failed, resumes one whose process died (no progress for two hours) and
finishes a request that stopped before all access had ended. If the workspace is
active again, it closes the workflow and erases nothing. Each pass counts
`account_deletions_total` by outcome.

## Routes

| Route | Who | Does |
|---|---|---|
| `DELETE /v1/me/account` or `POST /v1/account-lifecycle/deletion` | Signed-in customer, last 15 minutes | Starts the 30 days |
| `POST /v1/admin/tenants/{tenant_id}/deletion/cancel` | Platform operator | Restores the workspace within the 30 days |
| `DELETE /v1/admin/tenants/{tenant_id}` | Platform operator | Erases now, without the 30 days |

The request ends the customer's own access, so a customer who changes their
mind asks an operator to restore the workspace. They then sign in again and
create new API keys; revoked keys stay revoked. The
`/v1/account-lifecycle/deletion/{workflow_id}` status, cancel and retry routes
need a session that still works.
