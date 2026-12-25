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
  "services/api/actions/agent/execution_explain.py": "sha256:5b0f03c05b2e3f7a91e1dcc3acb3aef8cfafb061c4fd64462e033faf61240c99"
  "services/api/actions/agent/execution_explain_routes.py": "sha256:ec3f09dbeed9021b530434bed5ee9ea5920ba275ea80221d9116ef6ec649148d"
  "services/api/ingestion/mobile/inventory.py": "sha256:bcf087f3f503c4256d8b7f7c7818e8ab7a1cd16cf96f71f701de07bb683aba17"
  "services/api/ingestion/silver/projectors/ai_client_observation_projector.py": "sha256:7398811475a671e6ffe5f0d12bbf25018e205ccf166f6c01350a64db05de3a80"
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
server fact. When the server recorded the call too, the attempt holds only the
server's values: a field it left out stays `unavailable`, and the client's own
account sits beside it in `client_reported`.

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
| `request_origin` | `principal_id`, `triggered_by_event_id`, and the requesting `installation` (platform, app kind, environment, state, `grade`; never a device name). |
| `attempts[]` | Ordered by the `retry_of_invocation_id` chain: `invocation_id`, `requested_model`, `provider`, `model`, `model_version`, `compute_site` (`device`, `edge`, `cloud`, `unknown`), `routing_reason`, `status`, `cost`, `currency`, `retry_of_invocation_id`, `observed_at`, `client_report` (`none`, `matched`, `unmatched`), `client_reported` (the client's values with `grade: declared`, only beside a server fact; otherwise `null`), `executing_installation`, `model_record`, `model_file`, `grades`, and what the provider's own answer said: `wire_protocol`, `endpoint`, `provider_response_id`, `finish_reason`. `model` is `null` when the answer named no model; the one asked for stays in `requested_model`. A call to a local engine can carry the loaded file: `artifact_digest`, `artifact_format`, `quantization`, `adapter_digests`, `artifact_loaded_at`. `model_file` then says which listed model revision holds exactly that file (`matched`, `ambiguous`, `not_listed`, `unavailable`); without a digest it is `null`, and a name never stands in for one. `model_record` is what the observed-model history knew about that provider's model name on the day of the call: `state` (`matched`, `listed` with `listed_model`, `ambiguous`, `removed`, `unknown`, `unavailable`), `revision`, `license`, `parents` and the fields it does not know in `unknown`. It is `null` when the call names no provider or model, it never fills `model_version`, and an unreadable history changes neither `state` nor `gaps`. Without a server fact, the reporting device is the executing one only when the report says `compute_site: device`, and is then `declared`. |
| `cost_total` | `{amount, currency}` only when every attempt has an observed server cost in one currency and no attempt may be missing; otherwise `null`. |
| `total_state` | `complete`, `partial` (an attempt has no observed cost, client reports could not be read, or a gap means an attempt may be missing: `attempt_missing`, `retry_cycle`, `attempts_truncated`, `attempts_without_run`), `mixed_currency`, `no_attempts` or `unavailable`. `known_cost_by_currency` shows the observed part. Client estimates appear per attempt as `declared` and are never totalled. |
| `grant` | The delegation the execution ran under: scope, window and `revoked`/`not_revoked`. Whether it was in force at action time stays with the delegation authority. |
| `outcome` | Outcome IDs named by the model-call facts. |
| `gaps[]` | `attempt_missing` (a retry names a parent, or the execution record lists a call, that the reader cannot see), `retry_cycle`, `agent_conflict`, `installation_unresolved`, `source_unavailable`, `execution_record_missing`, `attempts_truncated` (more than 200 in this run), `attempts_without_run` (`count` calls of this action name no run, so they may belong to this one), `client_report_conflict` (`fields` where the client and the server disagree about one call). |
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
| `state` | `complete`, `partial` (evidence incomplete, including more evidence in the window than one read holds; evidence outside the window never uses up that limit) or `unavailable` (the installation list could not be read). |

## Client model-call reports

`ai_invocation_client_observed` (`sdkEmitable`, family `agent`) is a client
app's report of one model call. The projector keeps it in
`ai_client_observations`, never in `ai_execution_facts`. The tenant comes
from the authenticated envelope, and a mismatched claim is rejected. A
repeated report with the same content is a duplicate; a repeated report with
different content is a conflict, kept separately; the first report stays, also
when both arrive at once. Each row records
`installation_state` (`resolved`, `revoked`, `unresolved`) and
`server_fact_state` (`matched`, `pending`) as of when the report arrived. No job
updates `pending` later; explain matches reports to server facts by invocation
ID on every read, so it does not depend on that field. It shares the `execution_facts_enabled` switch with
server model-call facts.

## Access Kit

| Surface | Read |
|---|---|
| CLI | `aether executions explain ACTION_ID --run RUN_ID`, `aether devices list [--start --end] [--cursor] [--limit]` (default window: the last seven days) |
| MCP | `execution_explain`, `devices_list` |
| Node client | `client.executions.explain(id, { run })`, `client.devices.list(input)` |

The kit drops tenant identifiers. An explanation also carries `deep_link`,
`/executions/{id}?run=` (the web explain page, linked from Agent 360). The web
app has no devices page, so a device list carries no link.
