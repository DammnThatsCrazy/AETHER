---
title: Backend Execution Model
slug: architecture/backend-execution-model
section: architecture
visibility: I
audience: [dev-senior, architect, ops]
status: beta
since_version: "0.1.0"
source_files:
  - services/api/config/settings.py
  - services/api/main.py
  - services/api/workers/runtime/roles.py
  - services/api/workers/runtime/run_role.py
  - services/api/workers/runtime/specs.py
  - services/api/actions/agent_marketplace/catalog.py
  - services/api/workers/runtime/consumer_specs.py
canonical_owner: platform@aether
estimated_read_minutes: 6
toc_depth: 3
reviewed_source_commits:
  - commit: "7a8c1db94"
    reason: "Reviewed a581439c6 and 7a8c1db94 (Workstream B origin attribution): main.py only mounts the origin router beside the agent correlation router when agent correlation is enabled and adds X-Aether-Origin-Receipt to the CORS expose list; nothing this doc describes changed, so no body change was required."
  - {'commit': '1e1db6a97', 'reason': 'Reviewed b1b72ff3e..1e1db6a97 (Workstream E): main.py mounts the read-only runtime reads router (/v1/executions/{id}/explain, /v1/devices) in the API role; no runtime role, worker, scheduler or cron changes.'}
  - {commit: "08d841b66", reason: "Reviewed 33f94fd1a..08d841b66 (agent sessions import, merged from development): settings.py adds the default-off AgentSessionImportConfig, main.py mounts /v1/agent-sessions only with AGENT_SESSION_IMPORT_ENABLED (development only; off in the staging and production flag files), and the route registry and service classification list it as experimental intake. Nothing this document describes changes."}
source_hashes:
  "services/api/actions/agent_marketplace/catalog.py": "sha256:b80db998c39a966ff19a25a64487b005b049bba96f6ca51cba18c15554cdce82"
  "services/api/config/settings.py": "sha256:6a2315e11e89eec4af016da360ec23c21761a8fab1162d6c7720858cd37c4aeb"
  "services/api/main.py": "sha256:701142951b1ac8ebd8c5da478a88c5515706557c884906162446006324d159ac"
  "services/api/workers/runtime/consumer_specs.py": "sha256:cfcf795d08fbeb4a13c7392f8b5d0cfd916a79f3b5765f7802aed245e42583b5"
  "services/api/workers/runtime/roles.py": "sha256:04d4d8e5d287d4fb309dfa995cfe6e9367bb75d387c33e17eac94c3824728a1a"
  "services/api/workers/runtime/run_role.py": "sha256:0dbd934bb3f10af14c781326f6a2f4eda9d33b3de4d73e75f3457394b9445e07"
  "services/api/workers/runtime/specs.py": "sha256:7cecf1732a89f5cacf27ebff93266dea1c35fc2817ed21b6b1f4173d52b4bc8c"
---

# Backend Execution Model

Aether's backend is a single codebase that runs in one of several **runtime
roles**. Local and dev run everything in one process (`AETHER_ROLE=all`);
staging and production split the HTTP API from the background workers so the
API process no longer starts every worker, consumer, and cron in-request.

## Runtime roles (`AETHER_ROLE`)

| Role | Runs |
| --- | --- |
| `all` | Everything in one process (local/dev default). Rejected in staging/production. |
| `api` | The FastAPI HTTP server only — no supervised workers, no stream consumers. |
| `outbox-relay` | Outbox relay workers: the notification outbox, the ingestion `event_outbox` relay (FT-6), and the reward delivery outbox (drains `reward_delivery_jobs` through the rail-sender registry — the at-least-once delivery path for the reward plane). |
| `stream-worker` | Stream loops plus Bronze/Silver projection, the analytics event-store projection (`analytics_event_recorder` → the `events`/`sessions` tables the analytics API reads), notification consumers, safe SDK x402 request/intent observations, and the default-off public agent marketplace catalog observer. |
| `identity-worker` | Source-identity registration and canonical resolution for validated SDK observations; emits `IDENTITY_RESOLVED` only after a real decision. |
| `graph-writer` | Profile/graph projection and delegation mutation consumers, including retryable card-linked and external-agent graph projection outboxes. |
| `measurement-worker` | Identity merge/split journey rebuild and attribution restatement consumers; the connected ad account sync (`campaign_source_sync`). |
| `semantic-worker` | Semantic classification + identity-restatement consumers plus the `semantic_reconciler` (Gold recompute sweep, gated by `settings.semantic.reconciler_enabled`), `semantic_retention` (Silver tombstone / Gold delete sweep, gated by `settings.semantic.retention_enabled`), and `semantic_graph_projector` (per-tenant Gold relationship-state projection into the intelligence graph via the canonical mutation gateway, gated by `settings.semantic.graph_projector_enabled`) loop workers. |
| `materializer` | Artifact materialization sweeps (export expiry, payment-rail sync, object-backed Bronze compaction + scheduled storage reconciler — FT-8, gated by the `settings.storage_plane` flags — and the flag-gated pattern discovery sweep). |
| `maintenance` | Cross-cutting crons/sweepers (retention — including the flag-gated FT-8 storage-lifecycle retention pass, the 90-day deletion of imported agent sessions, the deletion of agent economics records past the retention a tenant set, the daily intake of new agent economics sources for tenants that started it and the notifications about new agent economics signals, billing overage, the daily Access Kit audit-versus-usage reconciliation (`access_reconciliation`, read-only, logs gaps), SLA, jobs — plus the reward-plane/credential sweeps: stale reward-budget reservation release, reward DLQ depth gauge, expired credential rotation-overlap tombstoning, and the opt-in ledger chain verifier). Also the Reconciled Control Plane continuous-reconcile scheduler (`reconciled_control_scheduler` — one periodic §32/§35 reconcile→plan→execute loop that rides `maintenance` rather than justifying a runtime role of its own; gated on the plane master switch AND its scheduler kill-switch, both default OFF, so it stays idle until flipped). Also the Rights Authority retention deletion executor (`rights_deletion_executor` — one periodic sweep that executes the pending `delete_at_expiry` impact rows the retention seam only schedules; default OFF). Also the audit archive (`audit_archive` — copies each tenant's audit-ledger events to the object-locked bucket in `STORAGE_AUDIT_ARCHIVE_BUCKET` and verifies the copy daily; idle while that bucket is unset). |

The staging maintenance worker runs the connector metadata scan and managed
integration scheduler. Discovery writes tenant-scoped detections. It grants
neither subject consent nor permission to execute changes.

The canonical role set lives in `config/settings.py::RUNTIME_ROLES`; the
role → loop-worker mapping lives in `services/api/workers/runtime/roles.py`; canonical
stream ownership lives in `services/api/workers/runtime/consumer_specs.py::CONSUMER_SPECS`.
The catalog observer is registered only when
`AETHER_AGENT_MARKETPLACE_CATALOG_ENABLED` is true (default OFF); the API mounts
the read endpoint when either the catalog observer or deployment registry is
enabled.

The API also mounts `support_cases_router` at `/v1/support/cases`. This is a
request-path evidence ingress, not a worker role: authenticated tenant callers
need `write` permission and an exact verified provider connection before an
allow-listed support case lifecycle event is accepted.

The API mounts the tenant-scoped Social360 evidence router and Workflow
definition router as request-path authorities. These additions do not create
new runtime roles; they persist governed evidence and versioned definitions for
the 360 read providers.

The stream worker also projects public SDK x402 request and intent stages through
`services/api/ingestion/ingestion/lifecycle_worker.py` into the canonical durable lifecycle
mapper. This path records client-originated evidence as observed. It does not
accept SDK assertions of authorization resolution, settlement, receipt
verification, or resource delivery as authoritative outcomes; those require a
source-authoritative verification path.

## Entry point

Boot exactly one role:

```bash
python -m workers.runtime.run_role api            # HTTP server (uvicorn main:app)
python -m workers.runtime.run_role stream-worker  # supervised stream workers
python -m workers.runtime.run_role maintenance    # cron/sweeper workers
```

- `api` boots `uvicorn main:app` (host/port from `AETHER_API_HOST` /
  `AETHER_API_PORT`, defaults `0.0.0.0:8000`).
- A worker role builds `services/api/workers/runtime/specs.py::build_worker_specs`, filters
  it to the specs that role owns, and runs them under the existing
  `WorkerSupervisor` (crash → backoff restart; required workers fail-closed in
  staging/production). It also selects and attaches only that role's canonical
  `ConsumerSpec` pipelines. Replicas use stable role-specific consumer groups.
- Every process registers the durable job handlers through
  `services/api/workers/jobs/bootstrap.py::register_durable_job_handlers`:
  the API lifespan in `main.py` and, before its workers start, every worker
  process in `run_role` (the handler registry is per process). A worker that
  hosts the `maintenance` role's `job_worker` (for example `lean-worker`)
  therefore runs the jobs the API enqueues — `consent.erasure`, exports,
  imports, `journey.handoff_continuation` — instead of failing them as
  `unknown job_type`. Registration is idempotent and keeps each handler's
  existing flag gate. `journey.handoff_continuation` is queued by a
  successful journey-handoff redemption (idempotent per handoff, internal
  only) and rebuilds the cross-device continuation journey.
- With `JOURNEY_ACTIVITY_REBUILD_ENABLED`, the process that emits canonical
  activity (the silver projector path) also debounces one journey compile per
  identity (`journeys/measurement/activity_rebuild.py`). It is process-local
  and best effort, not a worker spec.

## Lifespan gating (`WORKER_ROLES_ENABLED`)

`main.py`'s FastAPI lifespan is gated by `WORKER_ROLES_ENABLED`:

- **Off** (default in local/dev): `all` retains the historical single-process
  topology. An explicit `api` role remains pure and never attaches consumers.
- **On** (default in staging/production): an `api` process starts **no** stream
  consumers and **no** supervised workers; the `all` role still starts
  everything; workers run in their own role processes.

`should_start_workers(role)` and `should_start_consumers(role)`
(`services/api/workers/runtime/roles.py`) are the pure gates the lifespan consults.

## Backend selectors

Each subsystem binds an explicit backend, declared via env and surfaced on
`settings.runtime`:

| Env var | Default | Notes |
| --- | --- | --- |
| `DATABASE_BACKEND` | `postgres` | `memory` rejected in production. |
| `CACHE_BACKEND` | `memory` | Local convenience; `memory` rejected in production. |
| `EVENT_BACKEND` | `sns_sqs` | Deployment-profile selector read by the release profile tooling, not by the backend; the bus the backend uses is `EVENT_BROKER` (`sns_sqs`, `kafka`). |
| `GRAPH_BACKEND` | `postgres` | |
| `OBJECT_BACKEND` | `s3` | |
| `ML_MODE` | `inline` | `inline` or `remote`. |
| `DEPLOYMENT_PROFILE` | `local` | Drives compose/helm wiring & ops tooling. |

`ANALYTICS_BACKEND` (`postgres` | `clickhouse`) is a deployment-profile
selector only, not a backend setting: Terraform uses it to gate the ClickHouse
appliance and the `CLICKHOUSE_HOST` / `CLICKHOUSE_PORT` task environment, and
the release profile tooling (`scripts/release/profile_doctor.py`,
`scripts/release/check_profile_config.py`) checks it. The backend process does
not read it: the analytics event store (`AnalyticsRepository`) is PostgreSQL
in every profile, and ClickHouse is reached through `CLICKHOUSE_HOST`
(`services/api/shared/cis/clickhouse.py`).

## Ingestion event-outbox relay (FT-6)

The `/v1/batch` V2 path (FT-5) writes typed Bronze rows plus a transactional
`event_outbox` row in one transaction and never publishes in-request. The
Universal Provider Runtime now uses that same typed Bronze/outbox transaction
after preserving a verified provider raw record and normalizing it. In
staging/production, enabling provider ingress without `OUTBOX_RELAY_ENABLED`
fails both API and split worker startup; local/dev/integration warn. This
configuration check does not prove that a separate relay process is healthy.
The
**event-outbox relay** (`services/api/ingestion/ingestion/outbox_relay.py`, WorkerSpec
`event_outbox_relay`, owned by the `outbox-relay` role, gated by
`OUTBOX_RELAY_ENABLED`) drains that table and publishes each row to the event
bus, where the idempotent consumers run Bronze→Silver projection and
measurement fan-out. The identity worker registers source identity and invokes
the canonical resolver on the same validated event — downstream work becomes
replayable instead of riding the request.

- **Claiming:** one `UPDATE … FROM (SELECT … FOR UPDATE SKIP LOCKED)` claims a
  batch, so any number of relay processes cooperate without double-claiming.
- **Leases:** a claim pushes `available_at` forward by
  `OUTBOX_RELAY_LEASE_SECONDS`; a crashed relay's rows are reclaimed when the
  lease lapses.
- **Backoff / dead-letter:** publish failures move rows to `retry` with
  exponential backoff; after `OUTBOX_RELAY_MAX_ATTEMPTS` a row parks in
  `dead_letter` (terminal, kept for ops). `attempt_count` increments at claim
  time, so poison rows converge instead of looping.
- **Delivery:** at-least-once. Relay-published events carry
  `source_service="ingestion.outbox_relay"`; the Bronze-writer consumer skips
  them because the V2 ingest transaction already persisted the typed Bronze row.

Provider `AetherEvent` payloads share the transport topic but are deliberately
deferred by SDK-only Silver, analytics, and identity consumers. That deferral
is metered and leaves the canonical Bronze/outbox evidence available for a
provider-aware authority/projector path. A relay publish does not itself
create order, payment, or graph truth.

### Which records take this path

Not every record is a raw event. Each way in has one durable record of its own,
and nothing writes the same record to two of them.

| Way in | Its durable record | Handed on by the relay | Made from it | Sent again |
|---|---|---|---|---|
| SDK events, `POST /v1/batch` | `bronze_sdk_events` | Yes | Silver facts, sessions, identity | Counted under `duplicates` |
| A provider's order or payment, by webhook or by sync | Its raw provider record, then `bronze_sdk_events` | Yes | A revenue fact and the order's payment ledger | Not accepted twice |
| An origin record, `POST /v1/observability/agent/origins/records` | `agent_origin_records` | No | One correlation observation | `duplicate: true`, same observation ID |
| A record from another system, `POST /v1/observability/agent/correlation/observations/{provider}/{kind}` | `agent_correlation_observations` | No | Links to other observations | `duplicate: true` on each |
| An imported agent session, `POST /v1/agent-sessions` | `agent_session_records` | No | Nothing: it is read as it is, by its own person | `unchanged` |

A fact, an observation and a link each keep the ID of the record they came
from, so an answer can always name its evidence.
`tests/unit/experience360/test_seeded_ways_in_journey.py` sends one record down
each path twice, has the relay deliver its stored events once more, and checks
every step.

Tuning env vars: `OUTBOX_RELAY_BATCH_SIZE` (100),
`OUTBOX_RELAY_POLL_INTERVAL_S` (2), `OUTBOX_RELAY_LEASE_SECONDS` (60),
`OUTBOX_RELAY_MAX_ATTEMPTS` (8) — all on `settings.ingestion_v2`.

## Ingestion-level replay (WS-B4)

Operator-triggered re-delivery of a tenant's durable Bronze SDK events
(`services/api/ingestion/ingestion/replay.py`, mounted in `main.py` at
`POST /v1/kyber/ingest/replay/events` and `GET /v1/kyber/ingest/replay/status`,
Kyber-operator-only) is **not** a runtime role. With a database a real run is a
job of the durable jobs platform (`services/api/ingestion/ingestion/replay_jobs.py`,
type `ingestion.replay`); without one it runs in the request. A dry run
(counts only, zero publishes) is always available; a real run
(`dry_run=false`) republishes the Bronze rows onto `SDK_EVENTS_VALIDATED` with
their original occurrence timestamps preserved (Invariant #15) only when
`AETHER_INGESTION_REPLAY_ENABLED` (`settings.ingest_replay.enabled`, default
OFF) is on — otherwise refused with 403. The job queues deliveries in
`event_outbox` under an id made of the run and the event, then saves its page, so
a crash or a second worker repeats a page without queueing anything twice. The
outbox relay delivers at least once, so consumers still deduplicate by event id.
Republished events carry
`source_service="ingestion.replay"`, and the Bronze-writer consumer
(`services/api/ingestion/ingestion/workers.py`) skips them for the same reason it skips
relay-originated events: the durable Bronze row already exists, so writing
again would mint a second Bronze row for the same original event.

## Analytics event-store projection

The `stream-ingestion-projection` consumer (role `stream-worker`, hosted by
the `lean-worker` execution group in the staging profile) also subscribes
`analytics_event_recorder` (`services/api/ingestion/ingestion/workers.py`) on
`SDK_EVENTS_VALIDATED`. It is the only writer of the `events` and `sessions`
tables that `AnalyticsRepository` serves to `POST /v1/analytics/events/query`,
`GET /v1/analytics/dashboard/summary` and the Profile 360
`/v1/profile/{user_id}/events|timeline` reads.

The same consumer subscribes `location_fact_recorder`
(`services/api/graph/geo/location_producers.py`). It turns the coarse
network-egress place on an identified user's event into a governed location
fact, but only when the tenant enabled that source and the subject holds a
`location` consent. A failure never fails ingestion
([LOCATION-FACTS.md](LOCATION-FACTS.md)).

- **Idempotency:** the `events` row id is a tenant-scoped digest of
  `(tenant_id, event_id)` inserted with `ON CONFLICT DO NOTHING`; the
  per-session rollup row (`(tenant_id, session_id)` digest, with
  `first_seen_at`, `last_seen_at`, `event_count`) advances in the same
  transaction only when the event row is new. SQS redelivery, relay (V2) and
  ingestion-replay deliveries therefore never duplicate an event or its count;
  unlike the Bronze writer, the recorder does not skip relay or replay events,
  so V2 ingestion and replays reach analytics too.
- **Privacy:** only identifiers, event type/family, canonical UTC timestamps,
  schema version and a scalar, PII-filtered subset of `properties` are
  recorded. `context` (IP, user agent, device, fingerprint signals) is never
  copied. Consent was enforced before the event reached the topic.
- **Failure:** a store failure raises, so the consumer retries and then
  dead-letters the message; the insert-if-absent write makes retries safe.
- **DSR erasure:** the `consent.erasure` job erases both tables for the data
  subject under the `analytics_events` DSR propagation component (see
  `SUBSYSTEM-DATABASE.md`, "Analytics event store").

## Reward & commerce plane workers

Five supervised loops (`services/api/workers/runtime/specs.py::build_worker_specs`, builders
in `services/api/value/rewards/workers.py` and `services/api/value/rewards/delivery_outbox.py`) close
the reward/x402/credential planes so activation stays credential-only rather than
depending on an operator manually draining a queue:

- **`reward_delivery_outbox`** (`outbox-relay`) — drains `reward_delivery_jobs`
  through the rail-sender registry each tick. It is the reward plane's
  at-least-once delivery path; before it was supervised a reward left the durable
  outbox only when an operator hit the drain route.
- **`pattern_discovery_sweep`** (`materializer`, gated by
  `AETHER_PATTERN_DISCOVERY_ENABLED` + `PATTERN_DISCOVERY_SCHEDULER_ENABLED`
  (default on, so the master flag decides), re-read every pass) — enqueues one durable `pattern_discovery.run` job per
  tenant with analytics events every `PATTERN_DISCOVERY_INTERVAL_MINUTES`; the
  interval bucket is the idempotency key, so a restart never doubles a pass.
- **`reward_reservation_release`** (`maintenance`) — returns stale,
  never-committed budget reservations to the tenant's available balance.
- **`reward_dlq_sweeper`** (`maintenance`) — samples reward-outbox dead-letter
  depth as a gauge; replay stays an explicit operator action.
- **`credential_expiry_sweep`** (`maintenance`) — tombstones expired PREVIOUS
  credential versions across tenants once their rotation-overlap window closes.
- **`journey_handoff_sweep`** (`maintenance`) — hard-deletes cross-device
  journey handoff rows older than 90 days (they hold anonymous IDs). Runs even
  when `JOURNEY_HANDOFF_ENABLED` is off so disabling the feature never strands
  rows.
- **`account_deletion`** (`maintenance`, no flag) — erases workspaces whose 30-day
  recovery window has ended, and resumes a deletion that failed or stopped. A
  customer who asked for deletion has no access left, so nothing else can finish
  it.
- **`x402_recheck`** (`maintenance`, runs where `POST /v1/x402/capture` is
  mounted) — reads the chain again for x402 payments that were not final when
  reported. The wait doubles from one minute and the checks stop after three
  days. Read-only RPC calls with the tenant's own credential; the observation id
  makes a repeat harmless.
- **`web3_campaign_refresh`** (`maintenance`, `AETHER_WEB3_CAMPAIGN_REFRESH_ENABLED`,
  default off) — for each tenant with an enabled campaign policy, rereads the
  chain for the transactions its SDK reported in the rolling window. Read-only
  RPC calls with the tenant's own credential. One process claims a tenant's pass,
  and results that were decided an hour after the report are not read again.
- **`financial_account_sync`** (`maintenance`, `AETHER_FINANCIAL_ACCOUNT_SYNC_ENABLED`,
  default off) — once an hour per connected account, reads what is new with the
  tenant's own read-only key and submits it as financial reports. A pass is claimed
  by one process and stops after five minutes; the next check continues. Read-only
  provider and RPC calls; replaying a window queues nothing twice.
- **`source_snapshots`** (`maintenance`, `AETHER_SOURCE_SNAPSHOTS_ENABLED`, default
  off) — keeps one source inventory per workspace and day and drops those older
  than 400 days. It reads the source ledgers and writes only the snapshot, without
  labels. A day that is already kept is skipped, so a repeat is harmless.
- **`agent_behavior_jobs`** (`maintenance`, `AETHER_AGENT_BEHAVIOR_JOBS_ENABLED`,
  default off) — per active deployment agent, records the last complete UTC day
  as a stored behavior snapshot, fills in up to 7 earlier days it missed (it looks
  back 31 days and reports how many still wait), reads the 3 stored days before it
  again and stores those whose facts changed since, compares the two latest stored windows for
  drift, and persists a deterministic Risk360 assessment when the behavior
  evidence yields signals. Derived, rebuildable writes only; one failing agent
  never stops a pass. Not `required`: a stalled pass leaves the last snapshots. Each
  pass also expires open `agent_continuity_candidate` review items not reported
  for `AETHER_AGENT_CONTINUITY_REVIEW_EXPIRY_DAYS` (default 30, `0` disables).
- **`agent_correlation_repair`** (`maintenance`, `AGENT_CORRELATION_ENABLED`,
  default on) — every 15 minutes, finishes cross-source correlation that stopped
  part way, with no second delivery: a proven link whose graph write failed, and
  a record saved but never joined. A failing link waits longer each time and is
  set aside as `dead_letter` after 12 tries. A link whose record was erased is
  closed, not written. Records wait while the role has no
  `AGENT_CORRELATION_TOKEN_KEYS`, because joining without them loses the task.
  A pass reads at most 1,000 rows per queue and the next one goes on below them,
  so rows that keep failing never hide older ones.
- **`observed_model_refresh`** (`maintenance`, `OBSERVED_MODELS_HUB_IDS` and
  `OBSERVED_MODELS_VENDORS`, both empty by default) — once a day, reads the public description of each named Hugging
  Face model, one per second, into `observed_model_history`. It reads no weights
  and makes no model selectable. A model that cannot be read keeps its last
  good record. It also reads the named vendors' own model lists; a whole list
  closes the names it leaves out. A workspace's private list is never sent anywhere.
- **`campaign_source_sync`** (`measurement-worker`,
  `AETHER_CAMPAIGN_SOURCE_SYNC_ENABLED`, default off,
  on in staging) — every minute, syncs the
  connected ad accounts that are due or were asked to sync, four at a time. Google,
  Meta and TikTok are due every 6 hours, the others every 12, a failed one after
  an hour. A claim is a 15-minute lease on the source's row, so several workers
  can run it and a stopped one loses nothing.
- **`attribution_run_repair`** (`maintenance`,
  `ATTRIBUTION_AUTO_ON_CONVERSION_ENABLED`, default on) — every hour, finds
  conversions of the last seven days that still have no attribution run after 30
  minutes, and queues each again once a day.

`AGENT_ATTRIBUTION_PAUSED` stops one part of this work without stopping its role
(see the operations runbook). A job type registered with `held` stays queued, with
no attempt used, for as long as that function says so; the worker takes the others. Every worker process serves its own metrics at
`/metrics` on its health port, `worker_oldest_pending_seconds` among them.

Every loop is cancellation-safe and isolates a failing tick (one bad tick logs
and continues rather than killing the supervised loop). The `/v1/ready`
component report (`services/api/ingestion/gateway/component_status.py`) folds each plane's
worker roles into the `rewards`, `commerce`, and `provider_credentials`
component statuses, so an unsupervised or failed loop is observable rather than
silent.

## Rights Authority retention deletion executor

**`rights_deletion_executor`** (`maintenance`, WorkerSpec in
`services/api/workers/runtime/specs.py`) closes the other half of the
Rights Authority retention seam: `services/api/tenancy/rights_authority/retention.py`
computes an expiry and persists a **pending** `delete_at_expiry` impact item but
deletes nothing, so this periodic sweep
(`services/api/tenancy/rights_authority/deletion_executor.py`) claims those
rows and deletes through a registered deletion adapter. Deletion is
irreversible, so it requires **all three** gates, re-read every pass: rollout
`RIGHTS_AUTHORITY_ROLLOUT=enforce`, the opt-in
`RIGHTS_AUTHORITY_DELETION_EXECUTOR_ENABLED` (default OFF, under
`settings.rights_authority`), and a registered adapter for the row's
`component_type`. Only the `raw_object` byte-plane dimension has a real,
tenant-scoped delete path today; the other eight cascade dimensions are
unsupported and their rows stay `pending`. The row is flipped `in_progress`
*before* the bytes are removed and `complete` only after the adapter reports
them gone, so a crash never leaves bytes silently missing under a row that still
advertises them. Interval: `RIGHTS_DELETION_EXECUTOR_INTERVAL_SECONDS` (default
3600). Not `required=True`: a stalled sweep leaves rows pending and surfaced,
and must never abort a fresh process's startup.

## Production fail-closed rules

`Settings.__post_init__` (`config/settings.py`) enforces, at process start:

- **Every environment:** `AETHER_ROLE` must name a known role.
- **Staging & production:** `AETHER_ROLE=all` is rejected — run an explicit role.
- **Production:** `CACHE_BACKEND=memory` and `DATABASE_BACKEND=memory` are
  rejected — a memory backend is never a correctness source in production.

Local/dev keep the single-process default (`all`, memory cache) working.

## Remaining validation

The identity, graph, and measurement consumer boundaries are implemented and
covered by ownership tests. Broker-backed staging evidence for assignment,
processing lag, restart counts, and bounded deployment drain remains required;
the ledger therefore remains `implementation_in_progress` rather than claiming
production validation.

## Model runtime execution flow

The provider-neutral multi-model harness
(`services/api/intelligence/model_runtime/`, ADR-008) runs
**in-process via a feature-flagged router mount — not a runtime role.** `main.py`
mounts `/v1/model-runtime` **unconditionally**: the real guarded router from
`services/api/intelligence/model_runtime/routes.py` when `ModelRuntimeSettings().enabled` is
true, otherwise a `model_runtime_disabled` surface that returns 503 for every
route (so the disabled state is explicit, never a 404). The gate lives in
`services/api/intelligence/model_runtime/config.py` (`MODEL_RUNTIME_ENABLED`, default OFF per
ADR-008 D9) rather than `config/settings.py`, and the import is lazy and
`ImportError`-guarded so `main` stays importable. There is no model-runtime
entry in `config/settings.py::RUNTIME_ROLES` — the harness has no supervised
loop or consumer; it executes on the request path, and the mounted surface is
the control plane under `/v1/model-runtime` (registry, health, entitlements,
usage, traces, model list, tenant default).

The package holds the stages (routing, context, grounded synthesis,
verification, evaluation), but nothing chains them into one run yet. Every stage is tenant-scoped (server-authoritative — the tenant
comes from the authenticated request state, never from client-supplied
headers) and evidence-backed; see `docs/architecture/PLATFORM-ARCHITECTURE.md` → "Intelligence
planes".

Fail-closed settings (`services/api/intelligence/model_runtime/config.py`, `MODEL_RUNTIME_*`):

- `MODEL_RUNTIME_ENABLED=false` by default (ADR-008 D9) — fail-closed while
  OFF: `main.py` still mounts `/v1/model-runtime`, but as the disabled surface
  that returns 503 `model_runtime_disabled` for every route (never a 404, never
  a leak of response shape or data).
- A non-local environment (`staging`/`production`/`test`) with
  `MODEL_RUNTIME_ENABLED=true` must use a production-safe credential backend
  (`env` or `aws_secrets`, never `in_memory`/`disabled`) and a real default
  provider (never `deterministic`); a violation raises `ConfigError` at startup
  — the process refuses to serve.
- `credential_backend=aws_secrets` requires a non-empty
  `MODEL_RUNTIME_CREDENTIAL_AWS_REGION` in every environment.
