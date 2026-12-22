---
title: Agent Layer Production Readiness
slug: operations/agent-layer-production
section: operations
visibility: I
audience: [ops, architect]
status: stable
since_version: 0.1.0
---

# Agent Layer production readiness

As of June 4, 2026, the Agent Layer is **not production-ready unless the hosted control-plane additions are enabled and backed by durable storage**. The controller model remains intact (Governance, Nous, Intake, Discovery, Enrichment, Verification, Commit, Recovery, Kinesis, Catalyst, and Cycle), but production operation requires Kyber to use the `/v1/agent/*` control-plane routes and the durable repository boundary.

## What is now durable

The hosted control plane persists tenant-scoped records for:

- `agent_objectives`
- `agent_plans`
- `agent_plan_steps`
- `agent_checkpoints`
- `agent_events`
- `agent_review_batches`
- `agent_staged_mutations`
- `agent_controller_heartbeats`
- `agent_worker_runs`
- `catalyst_wake_triggers`

Local mode (`AETHER_ENV=local`) may use the in-memory store for demos and mocked Kyber. Hosted modes must configure Redis through `REDIS_HOST`/`REDIS_URL` or another implementation of the shared durable store. In-memory fallback outside local mode is blocked unless `AETHER_ALLOW_INMEMORY_STORE=1` is deliberately set.

## Kyber operator workflows

Kyber points to the backend with `VITE_API_BASE_URL` when `VITE_KYBER_ENV` is `local`, `staging`, or `production`. The Agent Command Center can use:

- `GET /v1/agent/health` for aggregate health, queues, kill switch, active/blocked/failed objectives, and review counts.
- `POST /v1/agent/objectives` to submit objectives.
- `GET /v1/agent/objectives` and `GET /v1/agent/objectives/{id}` for the Objective Board and Run History.
- `POST /v1/agent/objectives/{id}/pause|resume|cancel` for supervised lifecycle control.
- `POST /v1/agent/dispatch` to dispatch a controller step.
- `GET /v1/agent/review-batches` plus approve/reject routes for the Review Queue. Only a signed-in person can approve; a key or service credential is refused.
- `GET /v1/agent/events` for the Feed / Timeline.
- `POST /v1/agent/kill-switch` for tenant-scoped emergency stop/release. Any admin credential can stop; only a signed-in admin can release. The answer also covers a fleet-wide stop, which only a Kyber operator can release.
- `POST /v1/agent/controllers/heartbeat` and `GET /v1/agent/controllers/status` for worker/controller status.

All routes require an authenticated tenant context. Mutating routes require action-specific permissions such as `agent:dispatch`, `agent:pause`, `agent:approve`, `agent:heartbeat`, or `admin` for the kill switch.

## Worker operation

Local worker examples:

```bash
cd services/agents
celery -A task_queue.celery_app worker -l info -Q discovery,enrichment,verification,commit,recovery,default
celery -A task_queue.celery_app beat -l info
```

First install the queue support, from the repository root:
`pip install -e ".[agent-celery]"`. The API needs Celery too, because it sends
jobs through the same Redis.

Each worker needs `CELERY_BROKER_URL` (the same broker the API uses) and
`AETHER_BACKEND_URL`. It needs no key. The API puts a signed pass in every job,
valid for six hours and only for asking about a stop and reporting on that one
run, so one worker pool serves every tenant.

- A pass travels inside the job, so anyone who can read the broker can use the
  passes of the jobs in it. Keep the broker private to the API and the workers.
- Passes are signed with a key derived from `JWT_SECRET`. During a rotation keep
  the old value in `JWT_SECRET_PREVIOUS` for at least six hours.
- A job that waits longer than six hours is refused. Its run shows as stuck;
  replay it.
- Calls made with a pass are Aether's own: they do not count towards the
  tenant's request limit or monthly usage.
- `AETHER_WORKER_TOKEN` is used only for a job without a pass, one queued by an
  older API. Such a key belongs to one tenant and holds `agent:run_update` only.
- Per-source call limits (`services/agents/guardrails`) are counted per worker
  process and shared by all tenants, so a busy tenant can use them up.

Hosted workers should run separate queue pools for `discovery`, `enrichment`, `verification`, `commit`, `recovery`, and `default`. Workers must heartbeat through `/v1/agent/controllers/heartbeat` with controller name, worker id, status, queue depth, and non-secret metadata. Catalyst cron/wake scheduling should persist triggers in `catalyst_wake_triggers` and replay missed fires after restart.

## Graph mutation safety

Agents must never write canonical graph state directly. They stage mutation proposals with mutation classes 1-5 into review batches. Human approval or rejection is required before any canonical commit path runs. Every staged, approved, rejected, committed, quarantined, or rolled-back mutation must emit an agent timeline event and an audit record. Secrets are redacted before persistence and before Kyber display.

## Failure modes and recovery

- **Process restart:** objectives, runs, review batches, events, and heartbeats are reloadable from the durable store.
- **Worker lost/stuck:** queue depth and heartbeat age identify stale controllers; recovery should create a new worker run with the same idempotency key.
- **Redis unavailable in hosted mode:** startup/request handling fails closed instead of silently switching to in-memory state.
- **Kill switch engaged:** objective submission and dispatch are blocked until a signed-in admin releases the switch, or a Kyber operator releases a fleet-wide one. Running steps halt before their next outside call and end as `failed`; replay them after the release.
- **Worker cannot reach the backend:** the step halts, because it cannot confirm that the agent may run. Outside local mode this includes a worker with no `AETHER_BACKEND_URL`. Deploy the backend before the workers: an older backend has no stop check.
- **Rejected mutation:** mutation remains non-canonical and is auditable in the timeline.

## Launch checklist

1. Run migrations, including `20260604_agent_control_plane`.
2. Set `IG_AGENT_LAYER=true` and configure Auth/RBAC for operator-only routes.
3. Set Redis/Celery URLs and start all queue pools.
4. Configure Kyber with `VITE_KYBER_ENV=staging|production` and `VITE_API_BASE_URL`.
5. Verify tenant isolation by listing objectives/events/reviews from two tenants.
6. Submit a staged mutation and confirm it requires approval before commit.
7. Engage and release the kill switch.
8. Confirm Prometheus metrics and structured logs include request correlation IDs and no secrets.
