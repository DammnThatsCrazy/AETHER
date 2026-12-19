---
title: Execution Explain and Devices API Reference
slug: api/execution-explain
section: reference
visibility: I
audience: [dev-senior, dev-junior]
status: experimental
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 8
toc_depth: 3
source_files: [services/api/actions/agent/execution_explain.py, services/api/actions/agent/execution_explain_routes.py, services/api/ingestion/mobile/inventory.py, services/api/ingestion/silver/projectors/ai_client_observation_projector.py]
source_hashes:
  "services/api/actions/agent/execution_explain.py": "sha256:dd5d7b7b27dbd5f053373943f39bfba7a9b011cece6ae06d7164ff4f9e599b40"
  "services/api/actions/agent/execution_explain_routes.py": "sha256:ec3f09dbeed9021b530434bed5ee9ea5920ba275ea80221d9116ef6ec649148d"
  "services/api/ingestion/mobile/inventory.py": "sha256:5bd25de72f2976a055c517169c0112934db57f2fbfc2b248fe40ec7d182cd8f0"
  "services/api/ingestion/silver/projectors/ai_client_observation_projector.py": "sha256:f846bb91bab26456110225f6bf28cee75859fb3f4c3393f143cde8995f0d2d2b"
---

# Execution Explain and Devices API Reference

Two reads answer the runtime questions about one action and one person's
devices: what ran, where, on which model, for whom, under which grant, at
what cost, and which installations took part. Both are read-only.

> Both routes need the `read` permission. Delegated MCP OAuth sessions reach
> them through the read allowlist. CLI and MCP calls are the named query
> capabilities `executions.explain.read` and `devices.list.read` and are
> audited as reads.

## Evidence grades

Every value carries a grade.

| Grade | Meaning |
|---|---|
| `observed` | A server fact recorded it (the execution record, a server model-call fact, an installation or delegation record). |
| `declared` | A client report or a configured reference claims it (a client model-call report, the agent configuration's owner). |
| `unavailable` | Nothing recorded it, or the source could not be read. Nothing is guessed: an on-device model the OS does not disclose stays `unavailable`. |

A client report never upgrades a server field and is never promoted to a
server fact.

## `GET /v1/executions/{action_id}/explain?run=RUN_ID`

`run` is required (400 without it). 404 when no server execution or server
model-call fact exists for this action and run in the caller's workspace; a
client report alone does not make an action explainable. 503 when the
sources that would prove or disprove the action could not be read.

| Field | Content |
|---|---|
| `state` | `complete`, or `partial` when there is at least one gap. `reason` is the first gap's code. |
| `action` | `action_id`, `workflow_run_id`, `status`, `started_at`, `ended_at`, `grade`. |
| `agent` | `agent_id`; `instances` (distinct deployments seen: clones and concurrent instances are not new agents); `creator` and `owner` from the agent configuration (`declared`); `operator`, the initiating principal (`observed`); `parent`, the delegation's grantor (`observed`). Each is `{id, grade}`. |
| `request_origin` | `principal_id`, `triggered_by_event_id`, and the requesting `installation` (platform, app kind, environment, state; never a device name). |
| `attempts[]` | Ordered by the `retry_of_invocation_id` chain: `invocation_id`, `requested_model`, `provider`, `model`, `model_version`, `compute_site` (`device`, `edge`, `cloud`, `unknown`), `routing_reason`, `status`, `cost`, `currency`, `client_report` (`none`, `matched`, `unmatched`), `executing_installation`, `grades`. |
| `cost_total` | `{amount, currency}` only when every attempt has an observed server cost in one currency; otherwise `null`. |
| `total_state` | `complete`, `partial` (an attempt has no observed cost), `mixed_currency`, `no_attempts` or `unavailable`. `known_cost_by_currency` shows the observed part. Client estimates appear per attempt as `declared` and are never totalled. |
| `grant` | The delegation the execution ran under: scope, window and `revoked`/`not_revoked`. Whether it was in force at action time stays with the delegation authority. |
| `outcome` | Outcome IDs named by the model-call facts. |
| `gaps[]` | `attempt_missing` (a retry names a parent the reader cannot see), `retry_cycle`, `agent_conflict`, `installation_unresolved`, `source_unavailable`, `execution_record_missing`, `attempts_truncated` (more than 200). |
| `snapshot` | `read_at` and each source's state (`read`, `unavailable`, `not_needed`). |

Example, the T14 scenario (the phone's local model times out; the cloud retry
costs $0.012): two attempts, one action, `cost_total: null`,
`total_state: "partial"`, `known_cost_by_currency: {"USD": "0.012"}`. The
full response is the shared fixture `tests/fixtures/runtime/explain-v1.json`,
checked by the API, Access Kit and web tests.

## `GET /v1/devices?start=&end=&cursor=&limit=`

The caller's own installations only: the principal comes from the session,
never from the query. `start` and `end` are required timezone-aware instants
with `start < end` (400 otherwise); `limit` is 1–200 (default 50); `cursor`
is the previous page's `next_cursor`.

| Field | Content |
|---|---|
| `devices[]` | Every installation registered for the caller, revoked ones included: `installation_id`, `platform`, `app_kind`, `environment`, `app_version`, `roles` seen in the window (`reporter`: a client model-call report came from it; `executor`: a server model-call fact ran on it; `requester`: one was requested from it), `registered_at`, `last_evidence_at`, `state` (`registered`/`revoked`), `gaps`. Evidence joins on the exact installation ID only. No device name, push token or bundle identifier is returned. |
| `coverage` | `with_evidence`, `eligible` (installations not revoked) and `ratio`. `ratio` is `null` when either count cannot be known (a source is down, or more than 500 installations) or `eligible` is zero. |
| `state` | `complete`, `partial` (evidence incomplete) or `unavailable` (the installation list could not be read). |

## Client model-call reports

`ai_invocation_client_observed` (`sdkEmitable`, family `agent`) is a client
app's report of one model call. The projector keeps it in
`ai_client_observations`, never in `ai_execution_facts`. The tenant comes
from the authenticated envelope, and a mismatched claim is rejected. A
repeated report with the same content is a duplicate; a repeated report with
different content is a conflict, kept separately. Each row records
`installation_state` (`resolved`, `revoked`, `unresolved`) and
`server_fact_state` (`matched`, `pending`); a pending report is linked when
its server fact arrives. It shares the `execution_facts_enabled` switch with
server model-call facts.

## Access Kit

| Surface | Read |
|---|---|
| CLI | `aether executions explain ACTION_ID --run RUN_ID`, `aether devices list [--start --end] [--cursor] [--limit]` (default window: the last seven days) |
| MCP | `execution_explain`, `devices_list` |
| Node client | `client.executions.explain(id, { run })`, `client.devices.list(input)` |

The kit drops tenant identifiers and adds `deep_link`: `/executions/{id}?run=`
(the web explain page, linked from Agent 360) or `/devices`.
