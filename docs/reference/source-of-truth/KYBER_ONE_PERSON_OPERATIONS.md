---
title: Kyber One Person Operations
slug: source-of-truth/kyber_one_person_operations
section: reference
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
source_files: [services/api/actions/agent/runtime_repository.py, services/api/actions/agent/worker_bridge.py, services/api/actions/agent/worker_routes.py, services/api/actions/agent/mutation_commit.py, services/api/actions/agent/briefings.py, services/api/actions/agent/ops_alerts.py, scripts/ops_readiness.py]
last_synced_commit: HEAD
---

# Aether / Kyber One-Person Operations — Source of Truth

## Overview

One operator supervises, approves, recovers, and steers Aether through Kyber
without babysitting every subsystem. One-person ops **reduces operator load;
it never removes human control** — approval gates are mandatory and cannot be
disabled by these features.

Execution loop:

```txt
Kyber/operator objective → backend dispatch → durable run record
→ queue publish (Celery) → worker execution → heartbeat/status callbacks
→ timeline/checkpoint/review output → operator approval → governed commit
```

Objective submission binds a tenant-scoped idempotency key to the semantic
request content. An exact retry returns the existing objective; reusing the key
with changed goal, type, severity, priority, or payload returns a conflict.
Before writing, the repository claims the key in `agent_objective_idempotency`
with a conditional write (`atomic_update` over `get_versioned` /
`set_if_unchanged`), so simultaneous first submissions across instances create
one objective and one plan; the losing requests return the winner's objective,
or a conflict if their content differs. If the winner stops between claiming
and writing, a later caller takes over the write under a lease that expires
after 30 seconds and is released if the write fails, so the key always
recovers.
Objectives created before claims existed are still found by scan.

## Worker execution bridge

- `services/api/actions/agent/worker_bridge.py` publishes objective steps to the Agent
  Layer's Celery broker **by task name** (`aether.agent.execute_objective_step`)
  with a canonical envelope: `tenant_id, objective_id, run_id, controller,
  queue, idempotency_key, attempt, payload, created_at, request_id, run_pass`
  (+ optional `plan_id`/`step_id`). No cross-package import — the Agent Layer
  remains separately deployable.
- Dispatch (`POST /v1/agent/dispatch`) publishes only when the runtime
  repository reports a **newly created** run (`record_dispatch` idempotency);
  duplicate dispatch with the same idempotency key never enqueues twice.
  Paused/cancelled/blocked/awaiting-review/failed/completed objectives cannot
  dispatch; the kill switch blocks all dispatch. Any admin credential can
  engage it. Only a signed-in admin can release it, so a stopped agent cannot
  start itself again. Kyber's `activate_kill_switch` command stops one tenant, or
  every tenant when none is named. A Kyber operator with
  `kyber.command.kill_switch` releases either one with `POST
  /v1/kyber/ops/containment/deactivate`: control `agent_runtime`, scope `global`
  (or `tenant` with its id as the target). A stop from Kyber is kept apart
  from the tenant's own, so a tenant can neither lift it nor replace it, and
  releasing it leaves a stop the tenant set. The tenant sees that it is in place
  (`scope` is `fleet` or `kyber`) but not who engaged it or why.
  Any other `agent_runtime` switch, such as one for an environment or a region,
  is refused, because the agent would keep running under it.
- **Hosted fail-closed:** a missing/unreachable broker raises
  `BridgeUnavailableError` outside local mode and the run is marked
  `dispatch_failed`; local mode logs and continues (in-memory development).
- Workers report back over HTTP with the **run pass** the API signs into each
  job. It names one tenant and one run (`agent:run_update` permission), so one
  worker pool serves every tenant:
  `POST /v1/agent/runs/{run_id}/status` (`running|completed|failed|retry`)
  with sanitized output/error. Operator tokens cannot spoof worker updates. A
  pass reaches this route and the stop check below for its own run, and is
  refused everywhere else. Jobs without one use `AETHER_WORKER_TOKEN`, a key
  confined to those two routes for one tenant.
- **A stop reaches running steps.** Before each step and each outside call the
  worker asks `GET /v1/agent/runs/{run_id}/stop-check` (same permission). On a
  stop it halts, and the run ends as `failed` with no retry; an operator replays
  it after the release. A call already in flight finishes or times out first. If
  the backend cannot answer, the step halts and is retried. While the stop is
  engaged the backend also refuses the run's result, so nothing from it reaches
  review. A graph commit checks again before every write.
- Stuck-run detection: runs in `queued|running` beyond `RUN_STALE_SECONDS`
  surface via `GET /v1/agent/runs/stuck` and `sweep_stale_runs`; replay
  helpers create a fresh run from the same envelope. `GET /v1/agent/health`
  exposes queue depth, worker count, stale workers, and active/failed/stuck
  run counts.

## Approval-to-commit graph mutation pipeline

`services/api/actions/agent/mutation_commit.py` (flag
`AETHER_STAGED_GRAPH_MUTATION_REVIEW_ENABLED`):

- Commit runs **only after an explicit operator approval** of a review batch;
  there is no path from staged → committed that skips approval.
- Approving, re-approving, rolling back and closing a repair need a signed-in
  person as well as `agent:approve`. An API key (an admin key too), a service
  credential, a service token or a connected agent is refused, so an agent
  cannot approve its own work. The person may be the one who submitted the
  objective. Rejecting and quarantining need only the permission.
- Each approved mutation is validated (`GraphWriteValidator`, mutation-class
  checks, staged-action-specific edge idempotency keys) and — when CIS is
  enabled — evaluated by the CIS mutation gateway; quarantine-band mutations
  become `quarantined`, never committed. The commit owner records the graph
  gateway outcome and advances status/version only when that outcome says the
  write was applied.
- Per-mutation transitions `approved → committed | quarantined | failed_commit
  | rolled_back` are durably audited; partial batch failures are reported
  per-mutation, never as silent partial success. Commit still does not resolve
  or carry Rights Authority ancestry, and the global mutation-gateway setting
  may leave graph-ledger enforcement off. `rollback_mutation` still uses raw
  graph drop operations outside the gateway; an unavailable verification read
  now opens a repair task instead of reporting `rolled_back`. Neither path is
  ready to serve as a customer-facing governed action.
- Rejected batches never commit anything.

## Durable briefings, alerts, and Catalyst/Cycle

- `services/api/actions/agent/briefings.py` — operator briefings persisted in the
  `agent_briefings` durable store (replacing the Agent Layer's in-memory
  prototype for backend surfaces): generated from live state (objectives by
  status, stuck runs, pending review batches, staged mutation counts,
  kill-switch state, recent alerts). `GET /v1/agent/briefings` +
  `POST /v1/agent/briefings/generate`.
- `services/api/actions/agent/ops_alerts.py` — alert compression (same `dedupe_key`
  within the window increments a count instead of duplicating) + notification
  routing through the existing notification service seam; per-channel state
  in `ops_notification_state`.
- Catalyst wake triggers (durable since migration `20260604`) and Cycle
  runtime consume the same governed dispatch path — automation stages and
  proposes; operators approve.

## Kyber Agent Command Center (flag `KYBER_AGENT_COMMAND_CENTER_ENABLED` /
`enableAgentCommandCenter`)

Live operator surfaces across `local | staging | production`
(`VITE_KYBER_ENV` + `VITE_API_BASE_URL`): worker/runtime health
strip (queue depth, workers, stale, active/failed/stuck runs), run history
with stuck highlighting, review queue with confirm-gated approve/reject,
staged-mutation commit visibility, kill-switch state and control, briefings
feed with on-demand generation, compressed ops alerts.

## Storage

Migration `20260712_ops_runtime.py`: `agent_briefings`, `ops_alerts`,
`ops_notification_state` store-backing tables + additive stale-run index on
`agent_worker_runs`. All runtime stores fail closed outside local mode when
Redis/durable backing is missing (`shared/store.py` invariant).

## Feature flags (default OFF)

`AETHER_AGENT_RUNTIME_DURABLE_ENABLED`, `AETHER_AGENT_WORKER_BRIDGE_ENABLED`,
`AETHER_STAGED_GRAPH_MUTATION_REVIEW_ENABLED`,
`AETHER_CATALYST_CYCLE_AUTOMATION_ENABLED`,
`KYBER_AGENT_COMMAND_CENTER_ENABLED`, `KYBER_ONE_PERSON_OPS_ENABLED`.

## Release gates

- `make ops-readiness` (`scripts/ops_readiness.py`): flags present +
  default-OFF, ops modules importable, runtime stores reachable, worker
  bridge fails closed in hosted mode, mutation commit approval-gated,
  all six source-of-truth docs present, and
  `infra/aws/terraform/profiles/production.tfvars` pins at least one
  `platform_operator_tenant_ids` entry. Wired into `make release-gate`
  after repo consistency and strict production status.
- Backend suites: `BE/tests/one_person_ops/` (dispatch idempotency,
  lifecycle-state dispatch blocks, kill switch, fail-closed bridge, worker
  callback permissions, run lifecycle + stuck sweep + replay, commit/
  quarantine/rollback/rejection, briefing durability, alert compression,
  flag gating) plus `tests/agent/` regression.

## Known limitations / non-goals

- Live Celery round-trips require a Redis broker; this environment verifies
  the bridge contract with fail-closed/fail-open tests and an in-memory
  broker fallback. The worker task executes the controller seam where
  cleanly reachable and otherwise acknowledges the envelope — the
  bridge/callback contract is the release surface.
- Notification routing uses the existing delivery/notification seams;
  channel credentials remain tenant/operator-configured.
- No autonomous approval: Catalyst/Cycle automation stages work and
  generates briefs; humans approve every canonical commit.
