---
title: Operations Runbook
slug: operations/runbook
section: operations
visibility: I
audience: [ops]
status: stable
since_version: "0.1.0"
source_files:
  - services/api/main.py
  - services/api/config/settings.py
  - services/api/actions/agent/deployment_routes.py
  - services/api/actions/delivery/adapters/webhook.py
  - services/api/actions/delivery/outcome_processor.py
  - services/api/actions/agent_marketplace/catalog.py
  - services/api/actions/agent_marketplace/lineage.py
  - services/api/actions/agent_marketplace/projection.py
  - services/api/actions/agent_marketplace/authority.py
  - services/api/actions/agent_marketplace/identity_binding.py
  - services/api/actions/agent_marketplace/graph_state_check.py
  - services/api/ingestion/ingestion/lifecycle_worker.py
  - services/api/ingestion/silver/projectors/agent_execution_projector.py
  - services/api/ingestion/silver/projectors/silver_graph_projector.py
  - services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py
  - services/api/alembic/versions/20261011_agent_delegated_to_namespace.py
  - services/api/repositories/repos.py
  - services/api/repositories/tenant_row_keys.py
  - services/api/graph/platform_vertex_owners.py
  - services/api/value/x402/provenance.py
  - services/api/workers/profile360_workers/workers.py
  - services/api/workers/runtime/roles.py
  - services/api/workers/runtime/specs.py
  - services/api/connectors/provider_runtime/
  - infra/legacy-staging/bootstrap.sh
canonical_owner: platform@aether
estimated_read_minutes: 12
toc_depth: 3
reviewed_source_commits:
  - commit: "482948261"
    reason: "Reviewed 482948261 (Codex findings on fleet hypotheses, bounded lineage reads and journey handoff): repositories/repos.py only gains the additive BaseRepository.insert_if_absent and replace_if_matches conditional-write primitives, deployment_routes.py reads lineage through a shared bounded reader that reports truncation, middleware.py lets site-bound publishable keys reach the two journey-handoff POSTs, and route_registry.yaml classifies the /sdk/journey-handoff prefix; nothing this doc describes changed behavior, so no body change was required."
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - commit: "7a8c1db94"
    reason: "Reviewed a581439c6 and 7a8c1db94 (Workstream B origin attribution): main.py only mounts the origin router beside the agent correlation router when agent correlation is enabled and adds X-Aether-Origin-Receipt to the CORS expose list; nothing this doc describes changed, so no body change was required."
  - commit: "2db88c7cc"
    reason: "Reviewed 2db88c7cc (Workstream B origin coverage): repositories/repos.py only gains the additive BaseRepository.find_page_desc newest-first keyset read (JSONB-mode tables; explicit-column tables raise NotImplementedError); no repository this doc describes changed behavior, so no body change was required."
  - {'commit': '1e1db6a97', 'reason': 'Reviewed b1b72ff3e..1e1db6a97 (Workstream E): main.py mounts the read-only runtime reads router; it adds no environment variable, flag, job or operational procedure.'}
source_hashes:
  "infra/legacy-staging/bootstrap.sh": "sha256:33e18270618ab4ff6af6836c173d2b116fdcf700230cf040cae5ab06cd4b1e3a"
  "services/api/actions/agent/deployment_routes.py": "sha256:664d111a58021273145f2e8b7551d18a03a939c7f9392ab01de4a85d906f9b0a"
  "services/api/actions/agent_marketplace/authority.py": "sha256:b136984919ab302e7140815f5984f4cfad11494c3a591853af33d4c741a88b29"
  "services/api/actions/agent_marketplace/catalog.py": "sha256:b80db998c39a966ff19a25a64487b005b049bba96f6ca51cba18c15554cdce82"
  "services/api/actions/agent_marketplace/graph_state_check.py": "sha256:595617063afe604a7a5b1c421fa73916141a37b374a008606bb6dab460cd0983"
  "services/api/actions/agent_marketplace/identity_binding.py": "sha256:1738b9c6391dc8890a6766e09ecd479c3b2b703933790200ba818d503e34dcca"
  "services/api/actions/agent_marketplace/lineage.py": "sha256:bfe247f42c3360f30b3f4fa92b1f39e95f654be0862303d6f74b9fb2363e6566"
  "services/api/actions/agent_marketplace/projection.py": "sha256:92a5f5e457beebde9d161bf26f40ccb39fc5b76bc8ae4abfccc3e572b3c29de0"
  "services/api/actions/delivery/adapters/webhook.py": "sha256:e3ecc854d8b57fa74ba2a88b0867a81e40ce3f2a1a08dc675dd525085c3bc7f5"
  "services/api/actions/delivery/outcome_processor.py": "sha256:01f7965be2c0bb762072bc1d3ac206c30b24004771434e915e500aeb17f05f80"
  "services/api/alembic/versions/20261011_agent_delegated_to_namespace.py": "sha256:446edfe924829cc75d627af169fb12c975f11f2ab13cf17b735ff14a8fed1c10"
  "services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py": "sha256:ab8553556c2c9d6e0e46fe55899132946dcfef9c432b8aed72d394da8e5a3269"
  "services/api/config/settings.py": "sha256:6a2315e11e89eec4af016da360ec23c21761a8fab1162d6c7720858cd37c4aeb"
  "services/api/connectors/provider_runtime/": "sha256:3b2a0642dc3f3fa0f03e6f5bb5f93dd828b502a37f257ada8469daccaae4eaf0"
  "services/api/graph/platform_vertex_owners.py": "sha256:838aad5b76eb7470349ad42fafa95a01e840491736dba059cc3e0c2eef1b68b1"
  "services/api/ingestion/ingestion/lifecycle_worker.py": "sha256:1379b9641e1102039be7dd4e6b380c01ec6892e16333d9c19d4c531370a489a3"
  "services/api/ingestion/silver/projectors/agent_execution_projector.py": "sha256:b4fe68a9c8ea2faa3e4e2c6ad4b3f2e865d0b15dfe2563efd565bdea86fa06ba"
  "services/api/ingestion/silver/projectors/silver_graph_projector.py": "sha256:19298353ed250633350fb16bfed920d930465fb6c837ccdf1cd6f171b2e774e3"
  "services/api/main.py": "sha256:701142951b1ac8ebd8c5da478a88c5515706557c884906162446006324d159ac"
  "services/api/repositories/repos.py": "sha256:f8487c964200d563bfd258b17742d2f91e1ff779c8db05f8bdcdb558fa7a3ea6"
  "services/api/repositories/tenant_row_keys.py": "sha256:e2da7b934edd8738e078817b9f01d52040624242f0f2d78c113bf76dc7fcf4e0"
  "services/api/value/x402/provenance.py": "sha256:fe227df986d4c03f770d97d6236bc4c5c5ee4410db66415dd38b7a697779d556"
  "services/api/workers/profile360_workers/workers.py": "sha256:2e38b6a9e27174adb31de0cc93582d0515fbc8a00c17e0986a9ec0b96de3ade5"
  "services/api/workers/runtime/roles.py": "sha256:04d4d8e5d287d4fb309dfa995cfe6e9367bb75d387c33e17eac94c3824728a1a"
  "services/api/workers/runtime/specs.py": "sha256:7cecf1732a89f5cacf27ebff93266dea1c35fc2817ed21b6b1f4173d52b4bc8c"
---
# Operations Runbook v0.1.0-alpha.0

Operations guide for the Aether backend services.

## Extraction Defense Mesh Operations

### Enabling the Mesh

Set `ENABLE_EXTRACTION_MESH=true` in environment. The mesh requires Redis for distributed budget enforcement in staging/production. In local mode, it falls back to in-memory counters.

### Monitoring

- **Dashboard**: `GET /v1/intelligence/extraction/overview` — system-wide overview
- **Alerts**: `GET /v1/intelligence/extraction/alerts` — recent extraction alerts
- **Actor profiles**: `GET /v1/intelligence/extraction/actor/{id}` — per-actor risk
- **ML Serving**: `GET /v1/defense/metrics` — defense layer metrics

### Alert Response

| Alert | Action |
|-------|--------|
| Red band spike | Check `/v1/intelligence/extraction/alerts` for affected actors. Consider adding to blocklist. |
| High block rate (>30%) | Verify thresholds aren't too aggressive. Check for false positives. |
| Canary hit | Investigate the API key. Check lineage records for extraction patterns. |
| Cluster escalation | Review linked identities in `/v1/intelligence/extraction/clusters`. |
| `ledger_chain_integrity` (P1) | A tenant's Bronze/outbox hash chain failed `verify_chain` — a chained row was deleted, edited, or reordered. Inspect `GET /v1/security/ledger/chain-verification?tenant_id=<id>` for `break_location`/`broken_record_ids`, then investigate that tenant's ingestion path. |

### Ledger chain verifier

The `ledger_chain_verifier` supervised worker re-walks each tenant's append-only
Bronze/outbox hash chain and pages a P1 `ledger_chain_integrity` alert on any
break. It is **off by default**; enable with `LEDGER_CHAIN_VERIFIER_ENABLED=1`
(cadence `LEDGER_CHAIN_VERIFIER_INTERVAL_SECONDS`, default 6h). The read
surface `GET /v1/security/ledger/chain-verification` (operator-gated) exposes
per-tenant status and the verified / verification-failure dashboard aggregate.

### Audit archive (write-once copy of the audit ledger)

The `audit_archive` supervised worker (maintenance role) copies each tenant's
audit-ledger events to the object-locked bucket named by
`STORAGE_AUDIT_ARCHIVE_BUCKET` (`aws_s3_bucket.audit_archive` in Terraform). Every
`AUDIT_ARCHIVE_INTERVAL_SECONDS` (default 900) it writes one sealed segment per
chain for the events that settled more than two minutes ago. Each segment names
the SHA-256 of the one before it. Before writing a segment, a worker creates its
claim, `audit-archive-claims/<chain>/<previous segment sha256 or genesis>.json`,
holding the whole segment. Only one claim can follow a given segment, so lean
workers running the pass at once cannot fork a chain, and a claim whose segment
was never written is finished by the next pass. Writes are conditional
(`If-None-Match: *`). The bucket policy refuses any put without that condition
and any delete that would add a delete marker, for every principal, so no one can
put a new current version over a segment. The worker's role cannot delete or
shorten a retention either. Every `AUDIT_ARCHIVE_VERIFY_SECONDS` (default 86400)
it compares the copy with the ledger and raises a P1 `audit_archive_mismatch`
alert if an archived event is missing or altered (its `created_at` included), a
row dated inside a window already archived was
written after it (a backdated insert: `inserted`), or a segment link is broken.
S3 lifecycle expires a segment once it is past the bucket's retention. So the first
segment left in a chain may name a predecessor that is gone: that is reported as
`expired_before` (not a broken link) only when the predecessor is past
`AUDIT_ARCHIVE_RETENTION_DAYS` (default 2555, the Terraform
`audit_archive_retention_days`). Every later link is still checked. Keep the two
values equal.

It runs when the bucket is set, unless `AUDIT_ARCHIVE_ENABLED=0`. On demand:

```bash
python -m governance.security.audit_archive archive
python -m governance.security.audit_archive verify --tenant <tenant_id>
```

On `audit_archive_mismatch`: the copy is the reference. Compare the reported
event ids with the ledger rows, and treat a changed or missing ledger row as a
security incident ([Breach notification](runbooks/BREACH-NOTIFICATION.md)).
The bucket is not applied in any environment yet.

### Tuning

- Budget limits are in `shared/rate_limit/budget_policies.py`
- Signal weights are in `shared/scoring/extraction_score.py`
- Band thresholds are in `shared/scoring/extraction_models.py`
- Privileged callers: `EXTRACTION_PRIVILEGED_TENANTS`, `EXTRACTION_PRIVILEGED_API_KEYS`

### Redis Key Schema

All extraction mesh keys use prefix `aether:exbudget:`:
- `aether:exbudget:{axis}:{id}:{window}:{bucket}` — budget counters
- `aether:exbudget:fp:{axis}:{id}` — feature fingerprint HLL
- `aether:exbudget:models:{axis}:{id}` — model enumeration sets
- `aether:exhist:{actor_key}` — actor request history (2h TTL)

### Failure Modes

| Component | Failure | Behavior | Recovery |
|-----------|---------|----------|----------|
| Redis | Unreachable | Falls back to in-memory budgets | Auto-reconnect on next request |
| Budget engine | Timeout | Request allowed (fail-open) | Redis recovery |
| Expectation engine | Error | Signals empty, score defaults green | Automatic |
| Policy engine | Error | Default allow policy | Automatic |

---

> **Infrastructure status:** All infrastructure backends are production-implemented: PostgreSQL (asyncpg) for repositories, Redis (redis.asyncio) for cache and rate limiting, Neptune (gremlinpython) for graph, Kafka (aiokafka) for events, Prometheus for metrics. In local development (`AETHER_ENV=local`), the system falls back to in-memory backends automatically. In staging/production, real backends are required — missing connections produce a `RuntimeError` at startup (fail-closed). See `PRODUCTION-READINESS.md` for the full deployment checklist.

---

## Verify staging connector discovery

1. Confirm that the deployed maintenance task runs `reconciled_control_scheduler`.
   Check the staging release profile and the running task for the V2 consent,
   discovery, control plane, reconciler and scheduler flags.
2. Use an existing disabled test connector or create one through tenant
   onboarding. Wait one scheduler
   cycle (default 300 seconds) and call `GET /v1/integrations/connectors/discovery/detections`
   with that tenant's credentials. For Stripe, expect separate pull and webhook
   detections. Expect `manifested` and one new draft from
   `GET /v1/integrations/connectors/manifests` for a previously unseen connector.
   Confirm the draft has no approved purposes, allowed fields or installation grant.
3. Repeat after another cycle. Check that rows are unique by tenant, connector
   and capability. Confirm another tenant cannot see those detections. Verify
   that no credentials, approvals or subject receipts appeared.
4. If the scan fails, check maintenance logs for `connector discovery`. Disable
   `AETHER_INTEGRATION_DISCOVERY` to stop scanning or
   `AETHER_RECONCILED_CONTROL_SCHEDULER_ENABLED` to stop the entire loop.
   Apply the updated task environment through the normal deployment workflow.

## Failure Mode Matrix

| Service | Failure | System Behavior | Recovery |
|---------|---------|----------------|----------|
| **Campaign Attribution** | No touchpoints for campaign | Returns `conversions: 0, touchpoints: []` (graceful) | Normal — no touchpoints recorded yet |
| | Invalid attribution model | Returns `400 Bad Request` with valid model list | Client corrects model parameter |
| | Campaign not found / wrong tenant | Returns `404 Not Found` (no data leak) | Client uses correct campaign ID |
| **Analytics Export** | Query fails mid-export | Job status set to `failed`, error sanitized (no internal details) | Retry via `POST /export` (idempotent) |
| | Duplicate export request | Returns existing job (idempotency) | No action needed |
| | Job not found / wrong tenant | Returns `404 Not Found` | Client uses correct export ID |
| **Analytics GraphQL** | Introspection attempt | Returns `400 Introspection is disabled` | By design — blocks schema enumeration |
| | Query too deep (>5 levels) | Returns `400 Query too deep` | Client simplifies query |
| | Invalid/unknown fields | Returns `400 Unknown fields` with specifics | Client corrects field names |
| **Agent Tasks** | Invalid worker type | Returns `400 Unknown worker type` with valid list | Client corrects worker_type |
| | Kafka publish failure | Task created in store but event not published | Monitor Kafka health; task visible via `GET /tasks/{id}` |
| | Task not found / wrong tenant | Returns `404 Not Found` | Client uses correct task ID |
| **IP Geo-Enrichment** | MaxMind DB missing | Enrichment returns empty geo fields (graceful) | Install GeoLite2 DB at `GEOIP_DB_PATH` |
| | maxminddb not installed | Enrichment disabled, warning logged once | `pip install maxminddb` |
| | Private/reserved IP | Returns immediately with empty geo (fast path) | Normal — private IPs have no geo data |
| | Invalid IP format | Returns empty geo, debug log | Normal — malformed IP from proxy headers |
| **ML Serving Proxy** | ML API unreachable | Returns `503 Service Unavailable` | Check ML serving container health |
| | ML API returns non-200 | Returns `503` with status code detail | Check ML model loading status |
| | ML API returns invalid JSON | Returns `503 Malformed response` | Check ML serving logs |
| | Cache miss + ML API down | Returns `503` (no stale cache fallback) | Restore ML serving container |

---

## Environment Variables Checklist

### Required in Production

| Variable | Service | Notes |
|----------|---------|-------|
| `JWT_SECRET` | All | Must differ from default `change-me-in-production` |
| `WATERMARK_SECRET_KEY` | ML Serving | Must differ from default when defense enabled |
| `PROVIDER_GATEWAY_ENCRYPTION_KEY` | Backend | Must be set when provider gateway enabled |
| `GEOIP_DB_PATH` | Ingestion | Path to MaxMind GeoLite2-City.mmdb |
| `GEOIP_ASN_DB_PATH` | Ingestion | Path to MaxMind GeoLite2-ASN.mmdb |

### Recommended

| Variable | Default | Service |
|----------|---------|---------|
| `ML_SERVING_URL` | `http://localhost:8080` | Backend ML proxy |
| `REDIS_HOST` | `localhost` | All caching |
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | Event bus |
| `ENABLE_EXTRACTION_DEFENSE` | `false` | ML Serving |
| `PRICING_OPTION` | `B` | Backend (A/B/C — Market Entry / Ideal / Premium) |
| `QUOTA_FLUSH_INTERVAL_S` | `60` | Backend (Redis → `tenant_usage` flush cadence) |
| `ACCESS_KIT_CREDENTIAL_RPM` | `120` | Backend (requests per minute one credential may make to one Access Kit operation, under the tenant burst limit; `0` disables) |

---

## Self-Serve Plans & Rate Limiting

Aether enforces three layers in the middleware chain (auth → burst RPM →
feature gate → monthly quota → handler). All four self-serve plans
(P1-P4) share one configuration; pricing is selected globally via
`PRICING_OPTION`.

### Per-Plan Limits

| Plan | Burst RPM | Monthly Quota | Members | Services |
|------|-----------|---------------|---------|----------|
| P1 Hobbyist | 100 | 25,000 | 1 | 10 |
| P2 Professional | 500 | 100,000 | 3 | 19 |
| P3 Growth Intelligence | 1,200 | 250,000 | 5 | 29 |
| P4 Protocol Master | 3,000 | 500,000 | 10 | 34 |

### Redis Key Schema (rate limiting)

| Key | Type | TTL | Purpose |
|-----|------|-----|---------|
| `rl:burst:{tenant_id}:{minute_ts}` | INCR | 120s | Burst RPM counter |
| `rl:quota:{tenant_id}:{YYYY-MM}` | INCR | 35 days | Monthly request counter |
| `rl:overage:{tenant_id}:{YYYY-MM}` | HASH | 35 days | Per-service overage counts |
| `rl:notified:{tenant_id}:{YYYY-MM}` | SET | 35 days | Threshold notification dedup |

### Quota Flusher

A background task in `dependencies/providers.py` calls
`QuotaFlusher.flush_once()` every `QUOTA_FLUSH_INTERVAL_S` seconds. It
upserts each Redis quota counter into the `tenant_usage` PostgreSQL
table (created idempotently on first run by `quota_flush.py`).

To trigger an immediate flush during an incident:
```python
from dependencies.providers import get_registry
await get_registry().quota_flusher.flush_once()
```

### Failure Modes

| Layer | Redis down | Behavior |
|-------|-----------|----------|
| Burst RPM | Unreachable | Fail open + `aether_redis_fallback{layer="burst"}` increments |
| Feature gate | N/A (in-memory) | Always available |
| Monthly quota | Unreachable | Fail open + `aether_redis_fallback{layer="quota"}` increments |

The `RateLimitRedisFallbackActive` alert fires within 1 minute of any
fallback event. While Redis is degraded, billing data is captured
in-memory only and is **not durable** until Redis returns.

### Switching Pricing Options

`PRICING_OPTION` is read once at startup. To switch:
1. Update env var (e.g. `PRICING_OPTION=C`).
2. Restart all backend pods. The validator in `Settings.__post_init__`
   raises if the value is not `A`, `B`, or `C`.
3. Existing in-flight overage Redis counts are unaffected; only the
   `OverageCalculator` rate sheet changes.

---

## Health Checks

| Service | Endpoint | Expected |
|---------|----------|----------|
| Backend | `GET /v1/health` | `{"status": "healthy"}` |
| Ingestion funnel | `GET /v1/health/pipeline` | `{"probe": "ingestion-pipeline", "status": healthy/degraded/disabled, "enabled": true/false}` — `disabled` with zeroed counters while `AETHER_INGESTION_OBSERVABILITY_ENABLED` is OFF |
| ML Serving | `GET /health` | `{"status": "healthy", "models_loaded": [...]}` |
| Defense | `GET /v1/defense/status` | `{"enabled": true/false}` |

---

## Model Runtime Operations (v8.12.0)

The multi-model intelligence harness (`services/api/intelligence/model_runtime/`) is
feature-gated OFF by default (`MODEL_RUNTIME_ENABLED=false`, ADR-008 D9).
While OFF the `/v1/model-runtime/*` routes are inert — every request returns
HTTP 503 `model_runtime_disabled` and no data is served.

**Enabling in staging/production.** Set `MODEL_RUNTIME_ENABLED=true` and —
because the runtime fails closed in non-local environments — a
production-safe credential backend (`MODEL_RUNTIME_CREDENTIAL_BACKEND=env` or
`aws_secrets`, never `in_memory`/`disabled`) and a real default provider
(never `deterministic`, which is test-only). A violation raises `ConfigError`
at startup and the process refuses to serve rather than falling back to an
insecure default. With `credential_backend=aws_secrets`,
`MODEL_RUNTIME_CREDENTIAL_AWS_REGION` is also required. All `MODEL_RUNTIME_*`
variables are declared in `config/environments/.env.example` and
`infra/model-runtime/.env.example`; `services/api/intelligence/model_runtime/config.py` is the
single source for defaults and the fail-closed rules.

**Tenant scoping.** Tenant scope is server-authoritative: the tenant is derived
from the authenticated request state (bound by the auth middleware) — a client
can never select tenant scope from headers, body, or query. The Aether tenant
surfaces (`models`, `tenant-default`) reject with HTTP 400 `tenant_required`
when no authenticated tenant is present (fail-closed). The Kyber operator
surfaces `registry`/`health`/`usage` are global — operator-authorized only, no
per-tenant data, no tenant scope required — so a tenantless workforce operator
is served. The tenant-scoped Kyber surfaces (`entitlements`, `traces`) resolve
their scope from the Kyber workforce access context when a workforce session is
present (a workforce actor is intentionally tenantless), else the legacy tenant
binding; a workforce session whose access context carries no tenant scope fails
closed with HTTP 403 `tenant_scope_required`.

**Credential hygiene.** Responses are credential-free; health/entitlement
reasons are sanitized. Never place API keys or secrets in the env templates —
placeholders only.

**Health.** `GET /v1/model-runtime/health` reports per-provider
configured/healthy state over the deterministic seed set until real adapters
are wired; `status` ∈ `ok` / `degraded` / `unhealthy`. Probes are
liveness-light and never invoke a provider `complete` call.

**Circuit breakers.** Provider dispatch is gated by a circuit registry keyed
per provider + model (+ tenant scope). After
`MODEL_RUNTIME_CIRCUIT_FAILURE_THRESHOLD` (default 5) consecutive failures a
circuit opens and calls are blocked fail-closed until
`MODEL_RUNTIME_CIRCUIT_RECOVERY_TIMEOUT_S` (default 60s) elapses, then a
single half-open probe is allowed. Misconfigured thresholds (threshold < 1 or
recovery < 0) fail closed at startup.

---

## Incident Playbooks

### Failed Exports

1. Check `GET /v1/analytics/export/{id}` for job status
2. If `status: "failed"`, check backend logs for `Export query failed for job`
3. Verify Redis connectivity (exports depend on query cache)
4. Re-submit export — idempotency returns existing completed jobs

### Kafka Topic Provisioning

All 135 Kafka topics are provisioned by `infra/legacy-staging/kafka_topics.sh`, called automatically from `bootstrap.sh` after leader election. If topics are missing:

1. Run `infra/legacy-staging/kafka_topics.sh` manually — it uses `--if-not-exists` so re-running is safe
2. Required env var: `KAFKA_BOOTSTRAP` (default: `localhost:9092`)
3. Partitions: 12 for high-throughput topics, 6 for standard, 3 for audit
4. Retention: 7 days (standard), 14 days (high-throughput), 90 days (audit)

### Kafka Backlog

1. Check `docker compose logs kafka` for consumer lag
2. Verify consumer group offsets: `kafka-consumer-groups --bootstrap-server localhost:9092 --describe --group aether-backend`
3. If agent task events are stuck, tasks are still in `_task_store` — accessible via `GET /v1/agent/tasks/{id}`

### GeoIP Database Issues

1. Check ingestion logs for `GeoIP city database loaded` on startup
2. If missing: `maxminddb package not installed` or `Failed to load GeoIP database`
3. Download from MaxMind: `https://dev.maxmind.com/geoip/geolite2-free-geolocation-data`
4. Set `GEOIP_DB_PATH=/path/to/GeoLite2-City.mmdb`
5. Restart ingestion service — lazy loading will pick up the new DB

### ML Serving Down

1. Check `GET /health` on ML serving (port 8080)
2. Check `docker compose logs ml-serving` for model loading errors
3. Backend proxy returns `503` — clients should retry with exponential backoff
4. Cached predictions still served for previously-seen entities

---

## Security Boundaries

| Boundary | Implementation |
|----------|---------------|
| Tenant isolation | All data stores filter by `tenant_id`; cross-tenant access returns `404` |
| Permission checks | `require_permission()` called before state-mutating operations |
| Export job access | Job retrieval checks `tenant_id` match |
| Agent task access | Task retrieval checks `tenant_id` match |
| Campaign access | GET, attribution, touchpoint all verify `tenant_id` |
| GraphQL introspection | Disabled (`__schema`, `__type` blocked) |
| GraphQL depth | Limited to 5 levels, 20 fields per query |
| Error messages | Internal details never leaked to clients |
| WebSocket auth | First message must authenticate; errors are generic |
| IP data | Raw IPs never logged; only hashed values persisted |

### No-auth endpoints (registration & recovery)

These endpoints intentionally bypass API-key auth — operators should monitor them
for abuse. The email/password endpoints under `/v1/auth` carry their own small
limits (`shared/rate_limit/auth_throttle.py`: per client IP per minute, and per
address (and address-from-one-client) for failed logins, wrong verification codes and
codes mailed), keyed on the load-balancer-appended `X-Forwarded-For` hop and held in
the platform's shared cache (`CacheClient`: DynamoDB when `DYNAMODB_CACHE_TABLE` is
set, otherwise Redis), so every API process counts against one budget; they fall back
to per-process memory only if the cache errors. Emailed sign-in and sign-up codes live
in the same cache and are accepted once, even for overlapping requests. Five failed logins from one client lock only
that client out of that address for 15 minutes; the account holder on another network
is not affected until 25 failures have arrived from anywhere. A wrong-code lockout on
verification waits out the same window; there is no operator reset. Other public endpoints still depend on an
edge or IP rate limit:

| Endpoint | Purpose |
|---|---|
| `GET /v1/kyber/auth/login`, `GET /v1/kyber/auth/callback`, `POST /v1/kyber/workforce/invitations/accept`, `POST /v1/kyber/auth/bootstrap` | Kyber operator sign-in; each verifies the Google identity or invitation itself |
| `POST /v1/tenants` | Public tenant sign-up |
| `POST /v1/auth/register` | Email sign-up step 1 (send OTP) |
| `POST /v1/auth/verify-email` | Email sign-up step 2 (verify OTP, create tenant) |
| `POST /v1/auth/resend-verification` | Resend OTP |
| `POST /v1/auth/login` | Email + password → API key (429 after 10 attempts/min per IP, 5 failures/15 min per address and client, or 25 failures/15 min per address) |
| `POST /v1/auth/sso/callback` | SSO via Auth0 JWT → API key |
| `GET  /v1/auth/sso/providers` | List configured SSO providers |
| `POST /v1/auth/recover` | Recover lost API key via email |

The Stripe webhook (`POST /v1/admin/billing/stripe/webhook`) is also unauthenticated
at the HTTP layer but verifies a Stripe-signed payload — failures should alert.

### Background tasks running in the app lifespan

| Task | Module | Cadence |
|---|---|---|
| Monthly overage invoice cron | `services/api/billing/billing/cron.run_monthly_overage_cron` | end-of-month billing cycle |
| SLA expiry worker | `services/notification_intelligence.lifecycle.start_sla_worker` | continuous (event-driven) |
| Dune polling worker | `services/dune_feeder.scheduler.start_dune_polling_worker` | 60 s tick; per-schedule cadence ≥ 300 s |
| Trading platform label refresh (WO-18) | `services/api/connectors/dune_feeder/scheduler` → `platform_labels` (only with `FEATURE_TRADING_PLATFORM_LABELS`) | hourly per authorized feed, inside the Dune polling worker tick |
| AI visibility scheduler | `services/api/intelligence/ai_visibility/scheduler.run_forever` (only with `FEATURE_AI_VISIBILITY`, `_PROBES` and `_SCHEDULER` on) | hourly sweep (`AI_VISIBILITY_SCHEDULER_INTERVAL_SECONDS`, minimum 300 s); each due question set runs once per cadence period, admitted atomically so several API replicas never double-run it |

These start during app `lifespan` startup and are cancelled on shutdown. Restart loops
during deploys are normal; persistent failures should page billing oncall.

---

## Concurrency Safety

All data access goes through `BaseRepository` (asyncpg PostgreSQL) which provides connection pooling and transactional safety. In-memory fallbacks are only used in `AETHER_ENV=local` for development:

| Layer | Backend | Concurrency Model |
|-------|---------|-------------------|
| Repositories | PostgreSQL (asyncpg pool) | Connection pool with async I/O |
| Cache | Redis (redis.asyncio) | Atomic INCR/EXPIRE for rate limiting |
| Graph | Neptune (gremlinpython) | Connection per query |
| Events | Kafka (aiokafka) | Producer/Consumer with async I/O |
| ML Serving Proxy | `httpx.AsyncClient` | Connection pooling with `_client_lock` |

All stores support horizontal scaling natively through their backend implementations.

A repository write replaces an existing row only when the row's `tenant_id`
column matches the writing tenant, and graph vertex writes never change a
vertex's owner; both raise a `409 Conflict` with the generic `Conflict` text
instead. Rolling out that rule runs the idempotent steps in
`services/api/repositories/tenant_row_keys.py` twice: once through migration
`20261015_tenant_owned_row_keys` before the API and workers roll to the new
code, and once more after the rollout has finished, to pick up rows old pods
wrote meanwhile. Alembic never re-runs an applied revision, so the second run
uses the module directly:

```bash
# Before the rollout: the usual migration (RUN_MIGRATIONS=1 one-off task)
alembic upgrade head
# The same task then moves legacy JSONB campaigns into the registry
# (idempotent; exits non-zero unless every row is verified):
python -m journeys.campaign.legacy_migration

# After the rollout, from a host that can reach the database:
DATABASE_URL=postgresql://... make tenant-row-keys
# or as a one-off task of the API image (the entrypoint builds DATABASE_URL):
python -m repositories.tenant_row_keys
```

The steps backfill empty tenant columns and re-key per-tenant rows
(`behavior_profiles`, `journey_chains`, `profiles`, `behavioral_signals`,
`event_envelopes`, x402 objects), and mark `chain:`, card catalog and
derivatives venue/market vertices in the Postgres graph backend `platform`
owned. Shared recommendation evidence vertices (`policy:`, `profile360:`,
`graph:`) are not relabelled; new writes use `{tenant}:`-prefixed ids and the
old vertices are left in place. While old pods are still
serving, they cannot read re-keyed x402 objects, profiles or signals by id
(lists still work) and they write behavior snapshots, journey chains, profiles
and replay envelopes under the old ids. New pods still read an x402 row stored
under its bare id when it belongs to the tenant. A burst of `409`s on updates
after a deploy usually means the migration was skipped: rows whose tenant lives
only in their JSON cannot be updated until it runs. The run time grows with the
number of rows that have an empty tenant column.

The steps do not touch a Neptune graph. On a Neptune lane, relabel the existing
`chain:`, card catalog and derivatives venue/market vertices once, after the
migration, or the platform writers of those vertices keep failing with
`409 Conflict`:

```bash
NEPTUNE_ENDPOINT=... make graph-platform-owners           # dry run: lists the vertices
NEPTUNE_ENDPOINT=... make graph-platform-owners APPLY=1   # writes the platform owner
# or in the API image: python -m graph.platform_vertex_owners [--apply]
```

Derivatives venue and market vertices are written only from the registry
tables. Nothing in the application creates registry rows, so after rows are
added (or after the relabel above), project them; tenant account and position
edges to a venue or market appear only once its vertex exists:

```bash
DATABASE_URL=postgresql://... make derivatives-registry-graph
# or in the API image: python -m value.derivatives.registry_graph
```

---

## Kafka Consumer Lag Spike

### Detection

- Prometheus alert: `aether_kafka_consumer_lag > 10000` sustained for 5 minutes
- Grafana "Event Bus" dashboard → Consumer Group Lag panel
- `GET /v1/diagnostics/report` → `event_bus` field shows `"degraded"` or `"error"`

### Triage

1. Check overall lag: `GET /v1/diagnostics/health` → inspect `event_bus` status
2. Identify the lagging consumer group:
   ```
   kafka-consumer-groups.sh --bootstrap-server $KAFKA_BOOTSTRAP \
     --describe --group aether-backend
   ```
3. Check ECS task count for the backend service — unexpected scale-in causes consumer group rebalancing, which temporarily stalls progress

### Remediation

| Lag Pattern | Cause | Action |
|-------------|-------|--------|
| Steady lag growth | Consumer is slower than producer | Scale ECS tasks; check for expensive downstream calls |
| Lag spikes then recovers | Rebalancing after scale event | Wait 60s for group to stabilise |
| Lag frozen on one partition | Poison-pill message | Use console consumer to inspect the offset, skip with `--to-offset` |
| Lag spike after deploy | Schema change in event envelope | Restart consumers after confirming schema compatibility |
| Lag > 50K, not recovering after 10 min | Broker-side issue | Check CloudWatch MSK metrics for broker CPU and disk; page on-call |

### Recovery Verification

Lag should return to < 1000 within 5 minutes of remediation. Monitor via Grafana dashboard.

---

## Neptune / Graph DB Unavailable

### Detection

- `GET /v1/diagnostics/health` → `"graph": "error"` or `"graph": "degraded"`
- `GET /v1/diagnostics/circuit-breakers` → graph breaker in `"open"` state
- CloudWatch Neptune metric `ServerlessDatabaseCapacity` drops to 0

### Impact Scope

Services affected (degraded responses, not errors):
- `GET /v1/identity/profiles/{id}/graph` — profile graph traversal
- `POST /v1/identity/merge` — identity merge edge writes
- `GET /v1/agent/*` routes that query A2H relationships

Services **unaffected** (Neptune is not in the hot path):
- All ingestion, analytics, ML serving, billing, fraud, attribution, rewards, oracle endpoints continue normally

### Triage

1. Confirm graph client state: `GET /v1/diagnostics/circuit-breakers` — if breaker is `"open"`, the graph client has already tripped and is preventing cascading load
2. Check Neptune cluster status in AWS Console → Amazon Neptune → Clusters
3. Review CloudWatch metrics: `GremlinRequestsPerSec`, `CPUUtilization`, `DatabaseConnections`

### Remediation

| State | Action |
|-------|--------|
| Circuit breaker `"open"` | Self-heals after the breaker's fixed 30s recovery window — no action required |
| Neptune cluster stopped | Start cluster via AWS Console; graph client reconnects automatically on next request |
| Neptune cluster unreachable (VPC issue) | Check security group rules — port 8182 must be open from ECS task SG to Neptune SG |
| Half-open, single request fails | Breaker re-opens; wait another 30s cycle |

### Post-Recovery Verification

Circuit breaker transitions to `"closed"` automatically after the first successful Gremlin request. Confirm via `GET /v1/diagnostics/circuit-breakers`.

---

## Reward Enablement (A6) Operations

### Oracle Signer Key Safety

The reward proof signer uses `ORACLE_SIGNER_KEY`. In non-local environments, the default Hardhat/Anvil test key (`ac0974bec...`) is **blocked at startup** — the process raises `RuntimeError` before accepting traffic.

| Env | Behavior |
|-----|----------|
| `AETHER_ENV=local` | Default test key allowed (development only) |
| `AETHER_ENV=staging/production` | `ORACLE_SIGNER_KEY` must be set via secret manager; test key rejected |

If the backend fails to start with `ORACLE_SIGNER_KEY not set` or `Default Hardhat/Anvil test key detected`, set the key via the configured secret manager ref in `REWARD_SIGNER_KEY_REF`.

### Reward Delivery Monitoring

| Alert | Action |
|-------|--------|
| Webhook delivery failures | Check `reward_action_payloads` rows where `status='failed'`; review `last_delivery_error`; re-trigger via `POST /v1/rewards/actions/{id}/deliver` |
| Dead-letter queue depth | Kafka DLT `aether.rewards.delivery.dlq` — inspect failed payloads; fix rail config → re-enqueue |
| Proof generation failures | `ORACLE_SIGNER_KEY` misconfigured or contract not in tenant registry; check `reward_proofs` status |
| Fraud block rate spike | Legitimate `blocked_fraud` — review fraud thresholds; check `reward_eligibility_decisions` where `decision='blocked_fraud'` |

### Durable Storage Guard

`REWARD_REQUIRE_DURABLE_STORE=true` causes startup failure in non-local environments if database is unreachable. All reward state (campaigns, rules, decisions, proofs, payloads, audit log) requires PostgreSQL — there is no in-memory fallback in production.

---

## Stripe Key Mode Mismatch (startup failure)

Staging must use the Stripe sandbox (test-mode keys) and production the live
account (live-mode keys). The API refuses to start when `STRIPE_SECRET_KEY` is a
live key under `AETHER_ENV=staging`, or a test key under `AETHER_ENV=production`,
and the error names the environment but never prints the key. Fix it by putting
the right key in that environment's own secret (staging: `aether/stripe-secret-key`;
production: its own namespace, never the staging one), then redeploy. Price IDs
and the webhook secret must come from the same Stripe mode as the key.

## Stripe Webhook Retry / Stuck Event

### Detection

- Stripe Dashboard → Developers → Webhooks → select endpoint → Failed deliveries tab
- Prometheus counter `stripe_webhook_sig_failures` spiking (signature failures, not handler errors)
- Application logs: `ERROR Stripe webhook handler failed` on `POST /v1/admin/billing/stripe/webhook`

### How Retries Work

The handler uses an idempotency claim: it inserts `event_id` into `stripe_webhook_events` before processing. On handler failure (5xx), the claim is released (`DELETE` from the table) so Stripe's next retry attempt is treated as new. This means **Stripe retries heal automatically** for transient failures.

### Triage

| Symptom | Likely Cause | Next Step |
|---------|-------------|-----------|
| 400 responses | Invalid `Stripe-Signature` — webhook secret mismatch | Verify `STRIPE_WEBHOOK_SECRET` matches the endpoint secret in Stripe Dashboard |
| 503 responses (`stripe_webhook_config_errors`) | `STRIPE_WEBHOOK_SECRET` empty or Stripe SDK missing — server misconfiguration, not a bad signature | Populate `stripe-webhook-secret` for that environment and redeploy; Stripe retries automatically |
| 500 responses, then 200 on retry | Transient DB error or downstream unavailability | Monitor — retries self-heal; check DB health |
| 500 responses, not recovering | Tenant not found in `tenant_billing_accounts` | Tenant was not provisioned before subscription creation; manually upsert the billing account row |
| Event appears stuck in DB | Idempotency claim not released (process killed mid-handler) | Run: `DELETE FROM stripe_webhook_events WHERE event_id = '<id>';` |

### Manual Re-Trigger

Use Stripe Dashboard: select the failed event → "Resend" button. Alternatively, use the Stripe CLI:
```
stripe events resend <evt_xxxxxxxx> --webhook-endpoint=<we_xxxxxxxx>
```

### Escalation

If an event type is consistently failing after 3 Stripe retry cycles (Stripe retries over 72 hours with exponential backoff), investigate the specific handler (`_handle_<event_type>` in `services/api/governance/admin/webhook_routes.py`) and consider adding the event to a dead-letter queue for manual reprocessing.

---

## Outbound Webhook Signing and Callback Dead Letters

The outbound webhook adapter signs a delivery only with the secret named by the
job's `provider_config.secret_ref` (copied from the channel's `credentials_ref`).
A job without one is sent unsigned: the adapter logs `webhook_unsigned` and
increments `delivery_webhook_unsigned_total`. An outcome callback for such a
delivery can never verify, so the inbox processor dead-letters it with
`signature_unverified`. A callback that matches no stored delivery (or
deliveries in more than one tenant) is dead-lettered with `unbound_delivery`.
Both increment `delivery_inbox_dead_lettered_total{provider,reason}`; the
callback route still answers 200. The Jira inbound webhook and the Telegram
callback have no per-connection secret yet, so they answer 404 until
`INBOUND_JIRA_WEBHOOK_ENABLED` / `INBOUND_TELEGRAM_CALLBACK_ENABLED` is set to
`true`.

The manual `POST /v1/delivery/outcomes/ingest` path records outcomes with
`producer_provenance="caller_asserted"` and no signature authority; the
caller-provided outcome is not signature-verified evidence. For inbox
callbacks, a valid provider signature alone does not establish trusted outcome
provenance. `verified_callback` is recorded only when the callback also binds
to exactly one canonical stored receipt and job with matching tenant, intent,
provider, and external ID. Missing, conflicting, or ambiguous binding
candidates are rejected as `unbound_delivery`; a legacy callback binding that
does not satisfy the complete receipt/job checks can retain its routing
behavior but its outcome remains caller-asserted.

### Before deploying

List webhook jobs still to be sent and active webhook channels that carry no
secret reference, and give each channel a signing secret first:

```sql
-- Webhook jobs that would be sent unsigned
SELECT id, tenant_id, data->>'state' AS state
FROM delivery_jobs
WHERE data->>'provider_adapter' = 'webhook'
  AND data->>'state' IN ('queued', 'leased', 'failed')
  AND COALESCE(data->'provider_config'->>'secret_ref', '') = '';

-- Active webhook channels whose new jobs would carry no secret_ref
SELECT id, tenant_id, channel_name
FROM user_notification_channels
WHERE channel_type = 'webhook'
  AND active IS NOT FALSE
  AND COALESCE(credentials_ref, '') = '';
```

### After deploying

A rising `delivery_webhook_unsigned_total`, or
`delivery_inbox_dead_lettered_total{reason="signature_unverified"}` for
`provider="webhook"`, means a channel is still unsigned: rerun the queries
above. A rising `reason="unbound_delivery"` points to callbacks for deliveries
Aether does not hold (wrong endpoint, deleted delivery, or a shared id).
Inbox rows written before `received_at` was recorded are judged against their
`created_at`, so a pre-deploy backlog drains instead of being rejected as stale.

---

## Fraud Intelligence Services

These services mount conditionally in `main.py` based on feature flags:

```
FEATURE_FRAUD_NETWORKS=true    → mounts services/api/intelligence/fraud_networks router at /v1/fraud/networks
FEATURE_FLOW_TRACE=true        → mounts services/api/value/flow_trace router at /v1/flow-trace
FEATURE_RISK_OVERLAYS=true     → mounts services/api/graph/risk_overlay router at /v1/risk-overlays (classified in config/route_registry.yaml; on in staging)
FEATURE_TENANT_SURFACES=true   → mounts services/api/tenancy/surfaces router at /v1/tenant-surfaces (WO-15; on in staging, off in production until the WO-15 staging pass)
FEATURE_AGENT_COMMUNICATIONS=true → mounts services/api/actions/agent_communication router at /v1/agent-communications (WO-15; on in staging, off in production until the WO-15 staging pass). AGENT_COMMUNICATIONS_MAX_PAYLOAD_BYTES (default 262144) caps a stored body; a larger one keeps its fingerprint only and is recorded not_captured / outside_capture_coverage. AGENT_COMMUNICATIONS_TRANSLATION_MODEL (default empty: translation off) names the model-registry model used for literal translation; the tenant must be entitled to it and every call reserves and settles against the tenant's model token budget. AGENT_COMMUNICATIONS_RETENTION_PRESET (metadata_only, bodies_7d, bodies_30d default, bodies_90d) sets how long bodies are kept; run POST /v1/agent-communications/retention/apply (admin) per tenant to delete expired bodies and their translations; when the response has complete: false, call it again with the returned cursor until it is complete. Active legal holds on agent_communication_payloads or agent_communication_translations (or tenant-wide holds) keep what they cover; the response counts bodies_held and translations_held and lists the legal_holds, and a held body or translation is deleted by the first sweep after its hold is released (pass translation_cursor back with cursor when a run is incomplete). Alert AgentCommunicationOffRosterContact (info) fires when a structural analysis finds an agent messaging a peer outside its run's declared tree; review the contacts in GET /v1/agent-communications/analysis — nothing is blocked
FEATURE_TRADING_OBSERVABILITY=true → mounts services/api/connectors/external_account_observability/trading_routes at /v1/observability/external-accounts/trading-observations[/batch|/coverage], /v1/web3/trading-platforms, /v1/web3/classify/trading-platform, /v1/integrations/connectors/dune/platform-feed[/refresh|/schedule|/rollback|/revoke], /v1/profile/{id}/trading-activity, /v1/profile/{id}/agent/trading and the admin registry at /v1/admin/trading-platforms (WO-18; on in staging, off in production). FEATURE_TRADING_PLATFORM_LABELS=true additionally shows platform labels and enables the hourly Dune label refresh in the dune_polling worker; it has no effect while FEATURE_TRADING_OBSERVABILITY is off
FEATURE_WORK_EVIDENCE_ECONOMICS=true (with FEATURE_WORK_EVIDENCE) → mounts services/api/intelligence/work_evidence/economics router at /v1/work-evidence/economics (WO-17; on in staging, off in production). Only tenants in WORK_EVIDENCE_ECONOMICS_TENANTS (IDs separated by commas) get an answer; an empty list admits nobody. The daily retention worker deletes records past the retention a tenant set. For each tenant that ran `POST /intake` once with `dry_run: false`, it also brings in new grants, attempts, costs, AI calls, order payments, x402 receipts and the linked accounts of agents on record; a tenant that never did is left alone. For every tenant on the list it then sends one notification for each new signal (category agent-economics, at most 20 a run and a line about the rest). Turning it off and rolling it back: docs/architecture/plans/AGENT_ECONOMICS_PROGRAM.md
AGENT_SESSION_IMPORT_ENABLED=true → mounts services/api/actions/agent_sessions router at /v1/agent-sessions (signed-in people only; development only, off in staging and production); the daily retention worker deletes each record 90 days after its session's last event
CHOICE360_ENABLED=true → mounts services/api/intelligence/agent_choice at /v1/choice360 and offers the choice360 product surface (development only, off in staging and production), and turns on three in-app alerts about agent choices, whose content never leaves Aether. When it is off, the catalog leaves the surface out and its frames return 404
CHOICE360_ALERT_EMAILS_ENABLED=true → also emails that a new Choice 360 alert needs a look, without saying what (off by default; needs EMAIL_ENABLED)
OBSERVED_MODELS_HUB_IDS=owner/name,… → the maintenance role reads those public Hugging Face model descriptions once a day (empty: no request; each ID is sent to the Hub, so never a private one)
OBSERVED_MODELS_VENDORS=openai,anthropic → the same worker reads those vendors' own model lists once a day with the platform's key (names only; empty: no request)
AGENT_ATTRIBUTION_PAUSED=collection,enrichment,resolution,reads,accounting (any of them; default empty) → stops only that part of agent attribution after a restart: collection and reads answer 503 with `paused`, resolution keeps records without joining them, enrichment and accounting start no new pass, and attribution jobs stay queued with no attempt used. /v1/batch is never paused. Take the part out again and the repair passes finish what waited; the AgentAttributionPaused alert opens after a day
AGENT_CITY_ENABLED=true → mounts services/api/governance/demo_seed/agent_city_routes.py at /v1/agent-city (read only; development only, off in staging and production). Seed first with `AGENT_CITY_PASSWORD=… make agent-city-seed`; visitors also need HUMAN_SESSIONS_ENABLED, and the stories need CHOICE360_ENABLED and AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED
AETHER_PATTERN_DISCOVERY_ENABLED=true → mounts services/api/intelligence/pattern_discovery routers at /v1/intelligence/patterns, /v1/kyber/patterns and the /v1/profile|agent|risk360/.../patterns sections
PATTERN_DISCOVERY_SCHEDULER_ENABLED=true (default) → the pattern_discovery_sweep worker (materializer role) enqueues one pattern_discovery.run job per tenant every PATTERN_DISCOVERY_INTERVAL_MINUTES; inert while AETHER_PATTERN_DISCOVERY_ENABLED is off
AETHER_PATTERN_NOTIFICATIONS_ENABLED=true (default) → a run that surfaces high or critical patterns raises one in-app notification per tenant per day (category pattern_discovery)
```

### Enabling

Set the flags in your environment and restart the service. No migrations are required — repositories auto-create their stores at startup.

### Health

When enabled, check network build latency via Prometheus counter `fraud_network_built_total` and `flow_trace_created_total`. Elevated latency on `POST /v1/fraud/networks/build` usually indicates graph client saturation — check `GET /v1/health` for the `graph` component.

### Disabling

Set the flag to `false` and restart. Existing stored artifacts are preserved in their respective stores and become accessible again if the flag is re-enabled. No data is deleted on disable.

---

## External Agent Telemetry Plane

Two additional routers mount conditionally in `main.py` (all default OFF):

```
AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED=true  → mounts services/api/actions/agent/deployment_routes at /v1/agent/deployments
AETHER_FINANCIAL_ACCOUNT_SYNC_ENABLED=true     → the financial_account_sync worker reads each connected financial account once an hour with its own read-only key (off by default; "Check now" works without it; alert on financial_account_sync_errors_total)
AETHER_SOURCE_SNAPSHOTS_ENABLED=true          → the source_snapshots worker keeps one source inventory per workspace and day for 400 days (off by default; alert on source_snapshot_errors_total)
AETHER_WEB3_CAMPAIGN_REFRESH_ENABLED=true      → the web3_campaign_refresh worker rechecks approved on-chain campaign actions at each tenant's interval (off by default; needs a node for each network used)
KYBER_EXTERNAL_AGENT_TELEMETRY_ENABLED=true    → mounts Kyber diagnostics at /v1/admin/kyber/agent-telemetry
AETHER_AGENT_MARKETPLACE_CATALOG_ENABLED=true  → starts the public xAI catalog observer and mounts its read route
AETHER_AGENT_BEHAVIOR_JOBS_ENABLED=true         → the maintenance role records daily agent behavior snapshots, drift and Risk360 evidence
```

Enable by setting the flags and restarting; the deployment registry persists
via the shared durable store (`agent_deployments` / `agent_deployment_audit`
tables — run Alembic migrations first in hosted modes). Disable by clearing
the flags and restarting; registry data is preserved. See
`docs/reference/source-of-truth/EXTERNAL_AGENT_TELEMETRY_PLANE.md` for the full runbook.

### Recheck stored permission findings

When the agent permission check changes, a finding stored by the earlier check
stays in `risk_signals` and keeps counting in the agent's risk. Its
`detector_version` differs from `AUTHORITY_VERSION` in
`services/api/intelligence/risk360/agent_behavior_signals.py`. Run this once per
tenant after deploying such a change, from `services/api`, with the environment's
own settings:

```bash
python -m intelligence.agent_behavior.recompute --tenant <tenant>
python -m intelligence.agent_behavior.recompute --tenant <tenant> --apply
```

1. Back up `risk_signals`: `--apply` deletes the earlier findings that the
   current check no longer makes.
2. The first command only counts. `superseded` is the number of earlier findings.
3. The second judges each earlier finding again, over everything the agent
   reported. A finding that still holds takes the current version (`confirmed`).
   One that does not is removed (`removed`). The agent, and the canonical Agent
   that holds a copy, are then assessed again.
4. `not_rechecked` findings stay as they are, because the agent has more than
   20,000 reports, a cited event is no longer stored, or the binding of a copy is
   gone. A person has to judge them.
5. If old events have been deleted from the store, earlier spends of the same day
   may be missing. Compare `removed` with the backup before you delete it.

Earlier assessments stay as history. The command sends no alert. If it stops
half-way, run it again.
Behavior snapshots and Value 360 activity need nothing: snapshots do not hold
permission results, and Value 360 activity is computed on every read. A fund
trace stored before transfers were followed by ID shows `partial: null`; run the
trace again to replace it.

### Recompute saved propagation runs

When the propagation calculation changes (`ALGORITHM_VERSION` in
`services/api/intelligence/propagation/contracts.py`), a run saved by the earlier
version is still returned, with `stale: true` and the reason
`algorithm_changed`. Nothing is recomputed by itself. For each tenant, with the
tenant's own credential:

1. List the saved runs: `GET /v1/social360/propagation/runs`.
2. Read each one: `GET /v1/social360/propagation/runs/{run_id}`.
3. For each run with the reason `algorithm_changed`:
   `POST /v1/social360/propagation/runs/{run_id}/recompute`. This saves a new run
   with `supersedes` set to the old one, and counts as usage. The old run stays
   as a record of what was shown.

The list holds the newest 100 runs. A new run uses the fills and links of today,
so it can also differ because those changed.

Graph layer counts are computed on every read, so they need no recompute. After
the change that stopped counting cluster membership as human contact, expect the
`H2H` count to drop and `EXCLUDED` to rise by the same number. Compare trends
only from that deployment on.

The catalog observer is independent from tenant telemetry collection. It reads
the public xAI Marketplace JSON-LD index every six hours by default (override
with `AETHER_AGENT_MARKETPLACE_CATALOG_POLL_SECONDS`, bounded 900–86400
seconds) and stores listing names, public URLs, positions, hashes, and
observation times only. It does not collect bot instructions or configuration.
Check the authenticated `GET /v1/agent/deployments/marketplace/catalog` response
for `source_status`, `observed_at`, and `listing_count`. A failed fetch leaves
the last successful snapshot available and marks the status unavailable. An
unsupported or over-limit JSON-LD shape is treated as a failed observation so
it cannot turn parser omissions into listing-removal claims.

When `AETHER_AGENT_DEPLOYMENT_GRAPH_ENABLED=true`, new catalog observations
enter the durable graph outbox and the `graph-writer` role applies them through
`GraphMutationGateway`. Kyber can inspect and recover coverage with
`GET /v1/admin/kyber/agent-telemetry/graph-projection/reconcile?tenant_id=platform`
and the corresponding `repair` route. Follow `source_next_cursor` to page
append-only catalog transitions and `outbox_next_cursor` to page tenant outbox
status. Each request fetches and decodes at most the requested number of
records; a page can contain no matching rows and still return a continuation
cursor. Responses include
`scan_consistency=best_effort_non_snapshot`: cursor exhaustion is not a
snapshot guarantee, and concurrent writes can fall behind the cursor. Restart
from the first page after writes settle when complete coverage is required.
The store caps fetched and decoded rows per request. Redis `SCAN COUNT` is only
a hint, so a Redis scan response itself can contain more keys than the request.
Reconcile checks each source mutation's outbox key directly, so its
missing-mutation result does not depend on which outbox status page is being
viewed. Follow each non-null cursor until its corresponding
`source_scan_truncated` or `outbox_scan_truncated` field is false. This
validates source-to-outbox coverage; it does not certify graph contents or make
platform-scoped catalog nodes visible in tenant graph queries. The catalog
feature is default OFF and requires the configured Redis/Dynamo store for
cross-process durability in hosted profiles.

Run evidence uses the same reconcile and repair surfaces. The expected source
mutations are rebuilt from tenant Silver rows, and reference resolution is
repeated against the tenant deployment, delegation, and server-authoritative
x402 repositories. Follow the source and outbox cursors until each scan is
complete. A successful repair confirms that expected mutations reached the
outbox; it does not confirm the graph contains them, prove a referenced
delegation authorized the action, or establish economic causality.

### Independent graph-state check

After outbox reconciliation or repair, compare canonical tenant evidence with
the persisted graph using the separate read-only check:

```http
GET /v1/admin/kyber/agent-telemetry/graph-projection/state-check?tenant_id=<tenant>&limit=5000
```

The caller must pass the Kyber `admin` gate and the Kyber external-agent
telemetry route must be enabled. The check reads tenant-scoped execution facts,
deployment identity bindings, canonical delegation and economic records, and
persisted graph edges/endpoints. It does not consult the outbox, enqueue work,
or mutate graph state. Review the `missing`, `extra`, `mismatched`,
`unresolved`, and `unauthorized` finding groups and the corresponding scan
coverage fields.

Treat `consistent` as evidence only when coverage is `complete`; the scan is a
best-effort comparison across non-snapshot stores. A bounded, truncated, or
unavailable source/graph scan is `partial`, and cannot establish that all
links are present. The route accepts a limit from 1 to 5,000; raising the
limit increases scan work but does not remove the checker's backend bounds.
Use `reconcile` to diagnose source-to-outbox coverage and `repair` only when
that report identifies mutations to recover. The state check is read-only and
does not replace a deliberate repair followed by another independent check.

For delegated-run findings, the resolver compares tenant-bound canonical
Agents and the canonical delegation grant at the source-reported event time,
using the reported action/resource and authoritative economic amount when the
grant has an amount limit. An `within_scope` result means the claim fits the
recorded grant; execution occurrence remains `source_reported` and
unverified unless a server-authoritative external execution receipt exists.
Economic links are checked against tenant-owned canonical payment and
settlement records, not against SDK-provided payment status.

---

## Universal Provider Runtime

The provider runtime mounts conditionally in `main.py` (all default OFF):

```
AETHER_PROVIDER_RUNTIME_ENABLED=true       → mounts provider_runtime router at /v1/provider-connections
                                              + webhook gateway at /v1/provider-webhooks
KYBER_PROVIDER_RUNTIME_HEALTH_ENABLED=true → additionally mounts the operator plane at
                                              /v1/admin/kyber/provider-connections
```

Enable by setting the flags and restarting; provider registries auto-populate
at startup from local plugins plus (when entry points are enabled) installed
distribution entry points. Disable by clearing the flags and restarting;
stored provider connections/raw records are preserved. Webhook delivery is
fail-closed: a signature scheme without a configured secret denies the
delivery, and `endpoint_secret` providers require a constant-time-matching
presented token. In staging and production, `AETHER_PROVIDER_RUNTIME_ENABLED`
also requires `OUTBOX_RELAY_ENABLED=true`; API and split worker startup refuse
provider ingress without the relay flag. Start the `outbox-relay` role and
verify its independent readiness, pending-row age, publish/retry/dead-letter
metrics, and a scoped test delivery before enabling tenant traffic. The flag
alone cannot prove delivery health. Provider events remain deferred by
SDK-only projections until source authority and graph admission are wired.
See the [provider outbox rollout](../architecture/blueprints/universal-connector-runtime/provider-outbox-rollout.md)
and
`docs/architecture/UNIVERSAL-PROVIDER-RUNTIME.md` for the full runtime guide.

A provider reaches staging only at readiness level 4, backed by a committed
live record. Re-record before the 90-day expiry, or certification (and every
CI run that certifies plugins) fails the claim:

```bash
python scripts/certify_provider_live.py check
STRIPE_SANDBOX_SECRET_KEY=... STRIPE_SANDBOX_ACCOUNT_ID=acct_... \
  python scripts/certify_provider_live.py record --provider stripe.api.charges_read
```

Credentials come only from the environment; the record holds no secrets.

Experience360 `Source360Provider` and `Connection360Provider` read existing
tenant-scoped UPR state through projection interfaces. They do not use the UPR
enable flags, dispatch provider work, or write connection/sync state. If their
frame slots are unknown or degraded, inspect the canonical source/connection
records and projection evidence; enabling connector execution does not repair
missing lineage.

The API also mounts authenticated Workflow360 definition registration under
`/v1/workflows/definitions` and Social360 evidence assertion writes under
`/v1/social360/evidence`. A definition read is an exact tenant revision read,
not proof of an executed run. A social evidence write validates its cited
entity, event, path, and risk records and remains a source assertion. If a 360
frame is unknown or degraded, inspect the owning authority and its evidence
and coverage state before treating the value as an operational incident.

### Provider raw-retention rights gate

Raw provider payloads are retained only after the canonical Effective Rights
Resolver allows `tenant_lake` use for purpose `provider_raw_ingestion` and
destination `tenant_lake`. The grant must be active, tenant-scoped, use the
`tenant_byod_data` connector class, and match the provider identity and account
source `provider-account:{connection_id}:{account_id}`, or
`provider-stream:{connection_id}:{stream_id}` for a manifest-declared accountless
stream. Operator-onboarded `olympus_provider` and `partner_feed` grants are
admitted to `olympus_baseline` or `tenant_lake` by their class (`olympus_provider`
only under the reserved `olympus` tenant); other classes are denied, and records under the reserved `olympus` tenant are never forwarded to
the tenant pipeline. A grant whose `source_relationship` is inconsistent with its
class also denies. BYOK credential access does not supply this data-retention grant.

The canonical Data Rights grant service persists grants and append-only
create/revoke events in the migration-owned tenant-scoped repository. Raw
provider retention remains fail-closed in staging and production unless the
database and required schema are available; do not enable tenant provider
ingestion until the migration is applied and readiness is confirmed. Missing,
ambiguous, expired, revoked, or cross-tenant grants deny admission. Investigate
`provider_raw_rights_denials_total` using its bounded `reason` label. A denied
grant or invalid source does not create a Bronze raw payload or retain the
webhook body. A webhook inbox body is written only after signature verification,
connection/account binding, stream validation, and raw rights admission succeed.

Provider replay is internal and has no public/operator route. It reads only
Bronze rows with valid provenance and no quarantine marker, requires the
original persisted RightsDecision, then resolves current rights again against
the same grant before normalization. Revoked/missing grants and historical
rows without admission evidence are not replayed; there is no automatic
re-admission path for those rows. Provider raw updates are immutable except
for appending confirmation IDs used by commerce confirmation replay checks.

### Follow-on program flags

New flags from the UPR follow-on build (shipped state). They default OFF, so
the runtime stays additive until activated:

```
AETHER_PROVIDER_SYNC_SCHEDULER_ENABLED=true   → starts the `provider_sync_scheduler`
                                                 WorkerSpec (WS5): a periodic sweep
                                                 that syncs credentialed, sync-eligible
                                                 connections that have never completed
                                                 a sync or are past the global interval;
                                                 runs use the same durable ledger as
                                                 manual syncs
AETHER_PROVIDER_MIGRATIONS_ENABLED=true       → gates the config/secret migration
                                                 projection + apply routes (WS6)
AETHER_PROVIDER_LEGACY_DECOMMISSION=true      → gates the per-provider legacy
                                                 connector decommission route (WS7)
KYBER_PROVIDER_RUNTIME_UI_ENABLED=true        → enables the Kyber manifest-driven
                                                 provider UI (WS3)
```

Cadence for the scheduler is set by `AETHER_PROVIDER_SYNC_INTERVAL_SECONDS`
(default 3600s) and is re-read each pass, so a runtime toggle takes effect
without a restart. There is no cron setting — this build is interval-driven only.

**Scheduler role:** the `provider_sync_scheduler` loop rides the existing
**`materializer`** role (exact precedent: `payment_rail_sync`,
`bronze_object_compaction`, and the four Kyber loops all ride existing roles).
A single periodic loop does not justify a new runtime role and its
deploy-profile/compose/Terraform/topology-validator fan-out; running under
`materializer` keeps scheduled sync on the same durable ledger without a new
deploy artifact. Because it runs as the `materializer` principal (not a tenant
principal), scheduled sync never elevates a tenant principal's rights.

### Provider raw-rights denial

Pull sync resolves tenant raw-data rights before writing any provider payload.
A record without an allowed `RightsDecision` and an active `tenant_byod_data`
grant for its connection and account — or any record in staging/production
while the grant store is not durable — is not retained. The sync run closes as
`failed` with `error_code=provider_raw_persist_failed` (detail
`ProviderRawRightsDenied`); the provider cursor and connection last-success
timestamp remain unchanged. Inspect `provider_raw_rights_denials_total` by
`reason` (`rights_denied`, `grant_scope_mismatch`, `grant_store_not_durable`,
`authority_unavailable`, `admission_evidence_mismatch`, `grant_lookup_failed`,
`grant_revoked_before_write`; the last means the grant was revoked between
admission and the write, and nothing was retained). Retrying does not
help until the tenant grants the account's rights; then the next sync resumes
from the unchanged cursor.

### Reconciled Control Plane reconcile scheduler (flag-gated OFF)

The Reconciled Control Plane lane adds `reconciled_control_scheduler`, a
periodic loop that reconciles managed integrations against desired state,
plans actionable drift, and rides the governed §34/§35 execution path:

```
AETHER_RECONCILED_CONTROL_PLANE_ENABLED=true        → plane master switch (gates the
                                                      scheduler factory)
AETHER_RECONCILED_CONTROL_SCHEDULER_ENABLED=true    → scheduler kill-switch; the loop
                                                      runs only when the master switch
                                                      AND this flag are both on
```

Both default OFF. Pass-to-pass sleep is
`AETHER_RECONCILED_CONTROL_SCHEDULER_INTERVAL_SECONDS` (default 300s, mirrors
the §32 freshness window). Each pass also resolves the durable activation
decision for the integration's tenant/environment scope: `shadow` observes
only, `detect` reconciles, `plan` may persist a ChangeSet, `r0` and above may
execute, and `disabled`/`emergency_frozen` stop the runtime loop. A tenant row
may narrow the global activation but never exceed it. The scheduler reports
`skipped_inactive` rows rather than inventing work. Architecture + flag
semantics: `docs/architecture/RECONCILED_CONTROL_PLANE.md`; production
activation sits behind the §41+ blueprint review — no deploy flips these today.

### SDK manifest requests while the control plane is enabled

When `AETHER_RECONCILED_CONTROL_PLANE_ENABLED=true`, the legacy synchronous
`PUT /v1/config/sdk/manifest` refuses with a conflict. An admin requests the
change through `POST /v1/config/sdk/manifest/requests` (optional
`Idempotency-Key`); the response is `202` with the ChangeSet/rollout ids and
`manifest_published: false`. `GET /v1/config/sdk/manifest/requests/{id}` reads
the tenant-scoped request state. The request needs the effective `plan`
capability; `shadow`/`detect`/`disabled` refuse it. It records a stage-zero
rollout and does **not** publish or advance a manifest — request execution and
rollout projection remain Program C work.

**Scheduler role:** `reconciled_control_scheduler` rides the existing
**`maintenance`** role (exact precedent: the UPR/provider loops above — a
single periodic loop does not justify a new runtime role and its
deploy-profile/compose/Terraform/topology-validator fan-out). It runs as the
`maintenance` principal (never a tenant principal), and it executes nothing
until admission, tenant update policy, and §21 approvals admit a change.

## Ingestion Bronze Replay (Kyber operator)

An operator can re-drive one tenant's durable Bronze SDK events through the
universal ingestion gateway with **original occurrence times preserved**
(`AETHER_INGESTION_REPLAY_ENABLED`, default **false**):

- `POST /v1/kyber/ingest/replay/events` — Kyber-operator run/preview.
  `dry_run` defaults to **true** (counts only, zero publishes). A real run
  (`dry_run=false`) is refused with HTTP 403 until the flag is ON. With a
  database it becomes a durable job that queues deliveries in `event_outbox`;
  the outbox relay (`OUTBOX_RELAY_ENABLED`) publishes them, so nothing leaves
  while the relay is off. A worker that takes over after a crash continues from
  the saved page, and a repeated page queues nothing twice. A preview reads at
  most 10,000 rows and says when it stopped there. Without a database (local
  development) the run stays in the request with a process-local journal.
  Every row is checked again: erased people, withdrawn consent and withdrawn
  source rights are not replayed. If one of those stores cannot be read, the
  page is retried instead of skipped.
  Optional `occurred_from` and `occurred_to` are inclusive original-occurrence
  bounds with required timezones. Malformed or reversed bounds fail before
  publishing; rows with no valid original occurrence are excluded from a
  bounded run. Preview the same bounds before a live run.
- `GET /v1/kyber/ingest/replay/runs/{job_id}?tenant_id=` — counts, failed event
  ids and outcome of one hosted run. `partial` means some rows `failed` or were
  `unreadable`; fix the cause and start a new run over the same bounds.
- `GET /v1/kyber/ingest/replay/status` — kill-switch state and the
  `source_service` replayed events carry.

Replay reads Bronze only and republishes to `aether.sdk.events.validated` with
`source_service="ingestion.replay"`; the `sdk_bronze_writer` consumer **skips**
those rows (the durable Bronze row already exists), incrementing
`ingestion_bronze_replay_skip_total`, so a replay re-delivers the downstream
pipeline without double-persisting. The `analytics_event_recorder` consumer
does not skip replays: it inserts the analytics `events` row only if absent
(tenant-scoped `(tenant_id, event_id)` id), so a replay backfills events the
analytics API is missing and is a no-op (`analytics_events_duplicate_total`)
for events already recorded.

## Source reconciliation and source authority (Kyber operator)

- `GET /v1/admin/kyber/connectors/sources?tenant_id=` lists every source of one
  tenant with its connections, accounts and recorded rights. Without a tenant it
  lists the sources Olympus runs for itself. A system that could not be read has
  the status `unavailable` under `systems`, never shown as empty.
- These routes are mounted without the connector switches. Once operator
  authorization is enforced, an operator without the named capability gets `403`,
  and changing a rule or key needs a fresh step-up.
- A collector the tenant runs can say how it is doing. `silent` means its own
  statement is overdue, `failing` that its last reads failed, `paused` that someone
  paused it there. Aether cannot restart it: tell the tenant.
- `GET /v1/admin/kyber/connectors/sources/reconciliation?tenant_id=&hours=24`
  compares delivered evidence with the semantic facts made from it and changes
  nothing. `facts_missing` should be 0. To store missing facts, run
  `python scripts/backfill_semantic_facts.py` for the window, or turn on
  `SEMANTIC_RECONCILER_ENABLED`, which does it on a schedule.
- `/v1/admin/kyber/connectors/source-authority/rules` keeps the rules that decide
  which source is believed when several contradict each other. A rule starts now
  unless a time is given, and is closed rather than edited, so an answer for an
  earlier time does not change. Two open rules of the same scope and start time
  decide nothing (`ambiguous_rules`); close one.
- `/v1/admin/kyber/connectors/source-authority/equivalence-keys` keeps the keys
  that say which statements are about one occurrence. They are closed, like rules.
- `GET /v1/admin/kyber/connectors/sources/operations?tenant_id=` shows what is
  repeated, stuck, corrected or still to be cleaned up, and what rests on each
  source. Kyber shows the same on **System Sources**. Look first at
  `dead_letter` in the event outbox, `drift` in provider syncs, `blocked` in the
  clean-up and `graph_shows_replaced`, which should be 0. If it is not, replay the
  window: a replay restates the corrected report.
- `?as_of=` on `/sources` answers from daily snapshots. They exist from the day
  `AETHER_SOURCE_SNAPSHOTS_ENABLED` was turned on and are never filled in later.
  A day on which one system could not be read is tried again each hour and
  otherwise left out, so a broken store never looks like removed sources. A
  workspace that removed its last source keeps an empty day from then on.

## Ingestion Funnel Observability & SDK Version Tiers (WS-E)

The ingestion-observability slice records **nothing** until enabled:

```
AETHER_INGESTION_OBSERVABILITY_ENABLED=true   → records per-stage ingestion-funnel
                                                 telemetry (RECEIVED → VALIDATED →
                                                 BRONZE → NORMALIZED → PROJECTIONS)
                                                 and per-observation traces keyed by
                                                 {tenant_id}:{event_id}
AETHER_SDK_VERSION_COMPAT_ENABLED=true        → /v1/batch consults context.library.version
AETHER_SDK_VERSION_COMPAT_MODE=off            → off | shadow | warn | enforce
                                                 (enforce rejects past blocked-after date)
```

While the observability flag is OFF the operator surfaces stay mounted but
report `enabled: false` / empty bodies (never an error), so dashboards keep a
stable liveness surface:

- `GET /v1/kyber/ingest/observability` (+ `/funnel`, `/traces`,
  `/traces/{event_id}`) — Kyber-operator-only (Observation Inspector / control
  plane), gated on `require_kyber_operator`.
- `GET /v1/health/pipeline` — funnel health summary: `healthy` when no rejected
  or degraded stage, `degraded` otherwise, `disabled` while the flag is OFF.
- `GET /v1/config/sdk/versions` — always served: the tier table is static,
  non-secret policy data. Only the `/v1/batch` ingress consultation
  (advisory `sdk_tier` label / enforce-mode rejection) is flag-gated.

The ledger is in-process and never rejects, drops, or changes event
dispositions — it is observation-only by construction.

---

## Data Exchange Plane

The governed tenant import/export plane mounts conditionally in `main.py`
(flag-gated, all default OFF):

```
DATA_EXCHANGE_ENABLED=true                  → mounts the envelope routers at
                                              /v1/data-exchange/settings, /capabilities,
                                              /usage, /imports, /import-mappings,
                                              /exports, /artifacts; registers the
                                              data_exchange.migrate_legacy_artifact job
                                              handler and the canonical envelope exporters
DATA_EXCHANGE_SIGNED_TRANSFERS_ENABLED=true → additionally mounts /v1/data-exchange/transfers
DATA_EXCHANGE_REPORTS_ENABLED=true          → additionally mounts /v1/data-exchange/reports
                                              and registers the report.generate job handler
```

`DATA_EXCHANGE_OBJECT_STORE_ENABLED` and `DATA_EXCHANGE_PARQUET_ENABLED` switch
transport/storage features within the enabled plane (object-store file upload,
parquet export); the envelope routers mount as soon as
`DATA_EXCHANGE_ENABLED` is on. Routes enforce the `data_exchange` RBAC domain —
auto-granted to tenant owner / admin / viewer — with each dotted
`data_exchange.*` grant resolved to the legacy read/write/admin permission by
`services/api/ingestion/data_exchange/authz.py`, so existing tenant tokens keep working.

**Migration required in hosted modes:** run Alembic before enabling — the
`20260905_data_exchange` migration creates `data_artifacts`,
`data_exchange_saved_mappings`, and `report_renders` (envelope metadata only;
payload bytes live in the shared ObjectStore, never Postgres). Enable by
setting the flags and restarting; disable by clearing the flags and restarting
— stored artifacts, saved mappings, and report renders are preserved and become
reachable again when the flags are re-enabled.

When enabled, artifact history is visible at `GET /v1/data-exchange/artifacts`
and per-tenant usage at `GET /v1/data-exchange/usage`; failed export/report
renders surface as `failed`-status artifacts with the durable job recorded on
the artifact envelope. See `docs/reference/BACKEND-API.md` (the "Data Exchange Plane"
section) and `docs/architecture/plans/data-exchange-api.md` for the full contract.

## Rights Authority (`/v1/rights`) — rollout gate

The Rights Authority tenant surface is **always mounted** in `main.py` (beside
`/v1/dsr`) but is **inert by default**: while `RIGHTS_AUTHORITY_ROLLOUT` is
unset or invalid every `/v1/rights/*` request returns HTTP 503
`rights authority disabled: rollout=off ...`. This is fail-closed by design
(blueprint §13) — mounting the router changes nothing operationally until an
operator deliberately activates a phase. A `503` on `/v1/rights` with this body
is the expected default, not an incident.

**Activation.** Set `RIGHTS_AUTHORITY_ROLLOUT=shadow|warn|enforce` and restart.
`off` is the default and the only inert value; `shadow`/`warn` are staged
pre-enforcement phases and `enforce` engages the resolver's consent seam and
the §66 revocation pipeline end-to-end.

**Scoping.** Routes enforce the granular `rights.*` grants (with the legacy
`read`/`write` scopes preserved as aliases) and the caller's tenant server-side;
unknown or cross-tenant decision reads and grant revocations return `404`.
Endpoint reference: `docs/reference/BACKEND-API.md` (the "Rights Authority" section).

### Retention deletion executor — `RIGHTS_AUTHORITY_DELETION_EXECUTOR_ENABLED`

The Rights Authority retention seam schedules deletions; it never performed
them. The supervised `rights_deletion_executor` sweep
(`maintenance` role) now executes them, and it stays **OFF** until an operator
opts in explicitly — deletion is irreversible.

| Env var | Default | Effect |
| --- | --- | --- |
| `RIGHTS_AUTHORITY_DELETION_EXECUTOR_ENABLED` | `false` | Opt-in for the deletion sweep (`settings.rights_authority.deletion_executor_enabled`). Read at call time, so unsetting it stops the next sweep without a restart. |
| `RIGHTS_DELETION_EXECUTOR_INTERVAL_SECONDS` | `3600` | Sweep interval; an unset or non-positive value falls back to `3600`. |

The flag is **one of three** gates — all must hold or the row is left `pending`
and nothing is deleted (no partial or best-effort path): the rights rollout
phase must be `enforce` (`RIGHTS_AUTHORITY_ROLLOUT=enforce`), the flag must be
set, and the row's `component_type` must have a registered deletion adapter.
Only the `raw_object` byte-plane dimension is executable today; the other eight
cascade dimensions are explicitly unsupported and are reported as such rather
than stubbed to a fake success. Per-row safety preconditions on top of the gates
(due instant provable, artifact provably in the row's own tenant scope, no
active storage legal hold) all fail closed. A sweep reports counters
(`rows_scanned`, `deleted`, `already_absent`, `gate_blocked`, `not_due`,
`held`, `refused_out_of_scope`, `blocked`) rather than what it attempted; rows
that could not be deleted stay in a state that still surfaces them.

## Financial MCP imports

For **Explore → Pull from MCP**, first verify that the browser can reach the
user's local bridge at `127.0.0.1:8765` with the exact app origin. Never
collect the temporary token or raw exports for troubleshooting. A successful
preview only confirms the read. Check API availability, write access,
`AGENTIC_OBSERVABILITY_ENABLED`, `AGENTIC_MCP_OBSERVABILITY_ENABLED`,
tenant vertices and human financial activity consent for failed submissions.
For accepted receipts missing from the graph, check the agentic Bronze
outbox, relay, Silver projection and active filters. Compare the latest
sample time with the receipt. See the [integration guide](../product/public/developers/mcp-feeds.md).
