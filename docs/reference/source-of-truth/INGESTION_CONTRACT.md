---
title: Ingestion Contract
slug: source-of-truth/ingestion_contract
section: reference
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
source_files:
  - services/api/ingestion/ingestion/batch.py
  - services/api/identity/identity/ingestion_worker.py
  - services/api/identity/identity/resolver.py
  - services/api/workers/runtime/consumer_specs.py
  - services/api/ingestion/ingestion/outbox_relay.py
  - services/api/intelligence/analytics/routes.py
  - services/api/repositories/repos.py
  - services/api/ingestion/ingestion/replay.py
  - services/api/ingestion/ingestion/replay_routes.py
  - services/api/ingestion/ingestion/adapters/replay.py
  - services/api/ingestion/ingestion/workers.py
  - services/api/shared/temporal/instant.py
---
# Ingestion Contract

All first-party SDKs use one public ingestion path. Python's
`aether_agentic.IngestionClient` sends batches with stable event IDs, registry
purpose checks and server-side surface metadata. Its receipt requests go to
`/v1/consent/records` before event delivery.

The [MCP feed reader](../../product/public/developers/mcp-feeds.md) uses a separate,
authenticated observation route. It sends selected metrics and labels to
the same durable outbox as agent observations. Both normalization modes
derive `validated_mcp_feed` from the server-owned source stamp. A batch
client cannot enable that projection through properties or context.
A feed's channel label describes its upstream reader. It never authenticates
the upstream system. A tenant receipt read uses a single Bronze key per
report and allows at most one linked predecessor with shared participants.

A mapped observation can declare `basis`, `metric_units` and a private
`correlation_id` derived from a shared namespace and source reference.
The record key still controls replay. A correlation reference supports
comparison across separate receipts. Intelligence reads recheck current
access and stored payload integrity before using private reports.

## Endpoint

```
POST {endpoint}/v1/batch
Authorization: Bearer {apiKey}
Content-Type: application/json
```

Default `endpoint` = `https://api.olympuslabsml.com`.

## Request body

```ts
{
  batch: BaseEvent[];    // 1..500 events
  sentAt: string;        // ISO8601
  context?: { library: { name: string; version: string } }
}
```

`BaseEvent` is defined in `packages/shared/events.ts`:

```ts
interface BaseEvent {
  id: string;              // UUID (client-generated)
  type: EventType;         // from canonical enum
  timestamp: string;       // ISO8601 client clock
  sessionId: string;       // UUID per session
  anonymousId: string;     // UUID per install / browser
  userId?: string;         // after hydrateIdentity
  properties?: Record<string, unknown>;
  context: EventContext;   // library + page/device/campaign/consent/...
}
```

## Auth

Bearer token = `apiKey` from Aether dashboard. Rate-limited server-side via
token bucket (`aether:ratelimit:{api_key}`).

## Response body

```json
{
  "accepted": 2,
  "duplicates": 1,
  "rejected": 0,
  "events": [
    { "id": "client-event-id", "status": "accepted" },
    { "id": "client-event-id-2", "status": "duplicate" },
    { "id": "client-event-id-3", "status": "accepted" }
  ],
  "batchId": "server-batch-uuid",
  "receivedAt": "2024-06-01T12:00:01.000Z"
}
```

Statuses:
- `accepted` — event validated, written to Bronze, published to event bus.
- `duplicate` — same `(tenant_id, event_id, schema_version)` was already accepted. No double billing.
- `rejected` — event failed validation (unknown type, malformed payload, etc.). `reason` field explains why.

A single bad event does **not** fail the whole batch.

## Durability

The accepted path is:
1. Validate per-event
2. Check tenant-scoped idempotency in Redis (Postgres fallback on miss)
3. **Write to durable Bronze tier** (`bronze_sdk_events`)
4. Publish to Kafka `aether.sdk.events.validated`
5. Return `accepted`

If step 3 or 4 fails, the server returns 503 and the SDK retries. Bronze writes are idempotent — retries are safe.

## Idempotency

Key: `SHA256(tenant_id:event_id:schema_version)` — tenant-scoped so two tenants sending the same event_id are tracked independently. Dedup window: 24 hours.

## Backend routing

`POST /v1/batch` is implemented in:
```
services/api/ingestion/ingestion/batch.py
```

From there events flow into Kafka (`aether.sdk.events.validated`) and into
Bronze/Silver/Gold lake tiers via ingestion workers.

## Operator replay of durable Bronze events

Kyber's operator-only replay route reads stored Bronze SDK events. It defaults
to a dry run; live publishing also requires the replay feature flag and an
explicit local in-memory runtime. Occurrence-window bounds must be timezone
aware and ordered. The runner compares offsets as UTC instants, treats legacy
naive Bronze timestamps as UTC through the shared temporal kernel for selection,
and excludes missing or malformed occurrence times from a bounded replay.
Selection normalization does not rewrite the stored event: replay preserves its
event ID and original occurrence timestamp while assigning fresh delivery time
and replay provenance. The Bronze writer skips the replay source because the
original durable row already exists. The process-local run journal is not a
durable idempotency boundary, so hosted replay and exactly-once delivery remain
disabled until a durable replay identity and consumer idempotency boundary exist.

## Deprecated aliases (server-to-server only, not for SDKs)

```
POST /v1/ingest/events        — deprecated single-event alias
POST /v1/ingest/events/batch  — deprecated batch alias
POST /v1/ingest/feed          — server-to-server external feed (requires external_id;
                                first use of a source needs a grant for feed:<source>;
                                once a source has had any grant, a revoked, expired or
                                lake-denying grant stops it, and only feed rows written
                                before governance qualify it for the tenant-only legacy
                                fallback; a rights lookup failure denies)
```

SDKs **must** use `/v1/batch`. These aliases are retained for internal tools only and are marked deprecated in the OpenAPI schema.

## Retries & offline

- Web: localStorage persistence up to 1000 events; 3x exponential backoff
  (1s → 2s → 4s, cap 30s).
- Native: in-memory queue with coroutine/async flush on lifecycle events.
- RN: delegates to native.

## Batch response correlation

`POST /v1/batch` returns the accepted/duplicate/rejected event results and may
include the server request ID, usage event/evidence IDs, and persisted audit
event ID. `consentReceiptIds` lists only real tenant-scoped consent receipts
used to admit accepted observations. The same receipt references are stored on
the accepted observation and copied into the batch audit metadata. A reference
is omitted when its owning authority did not return a durable record; ingestion
does not invent authorization decisions, usage, audit rows, or receipts.

## Schema version

Every SDK sets `context.library.name = '@aether/{platform}'` and
`context.library.version = <semver>`. The contract schema version lives in
`packages/shared/schema-version.ts` and is bumped only on breaking changes.

## Cross-device journey continuity

Canonical journey lifecycle events are first-class `EventType` values and are accepted on
`POST /v1/batch`. The ingestion validator also accepts legacy `track` envelopes whose
`properties.event` is a journey lifecycle name and annotates them as normalized legacy
journey records.

Ingestion safeguards:

- Event IDs are used for idempotency/deduplication.
- Tenant/API-key scope is preserved before any stitching decision.
- Journey payload shape is validated (`confidence` is 0..1, handoff latency is
  non-negative, known journey fields have stable scalar/array types).
- Journey events remain subject to analytics consent by default; commerce/web3/agent
  payloads must continue to use their stricter canonical event families.
- SDKs continue to use `/v1/batch`; server-to-server ingestion endpoints are not an SDK
  transport path.

Backend stitching is transparent and conservative: `userId`, wallet, and email-hash
matches are strong signals; `anonymousId` is medium/high within the same install;
fingerprint, campaign/referrer, timestamp proximity, and behavior are support signals.
Fingerprint alone must never promote a sensitive identity link to high confidence.

## Post-ingestion identity resolution

After an accepted event is durably recorded, the `identity-worker` consumes its
`SDK_EVENTS_VALIDATED` delivery and invokes the canonical resolver. V1 persists
Bronze before publishing; V2 commits typed Bronze and an event-outbox row in
one transaction, then the outbox relay publishes it. Both versions use the same
identity consumer, outside the synchronous `POST /v1/batch` response.

### Resolution pipeline

```
POST /v1/batch
  │
  ├─ validate → consent/privacy → Bronze + validated event
  │                                  │
  │                        V1 publish / V2 outbox relay
  │                                  │
  │                                  ▼
  │                    identity-worker (at-least-once)
  │                                  │
  │                    register SourceIdentity + claims
  │                                  │
  │                    IdentityResolutionService
  │                                  │
  │                    create / link / merge / review
  │                                  │
  │                    save source → canonical ownership
  │                    publish IDENTITY_RESOLVED after decision
  └──────────────────────────────────┘
```

The backend stamps `context.identity_namespace` from the authenticated site
binding (`X-Aether-Site`), never from caller-provided event context. Tenant-wide
credentials use a tenant-local namespace. Stable source-event keys make worker
retries idempotent, including first-seen anonymous events that create a
provisional canonical entity. Events without usable identity evidence remain
Bronze observations and do not invent a person.

### What the ingestion layer stamps vs. what the resolver stamps

| Field | Stamped by ingestion | Stamped by resolver |
|-------|---------------------|--------------------:|
| `event_id` | Yes (from client) | — |
| `tenant_id` | Yes (from API key) | — |
| `received_at` | Yes | — |
| `batch_id` | Yes | — |
| `anonymous_id` | Yes (from event) | — |
| `user_id` | Yes (from event, if present) | — |
| `context.identity_namespace` | Yes (authenticated site binding) | — |
| `canonical_entity_id` | **Never** | Yes, after resolution |
| `confidence_tier` | — | Yes, on `identity_aliases` row |
| `merge_decision` | — | Yes, in audit log |

### `canonical_entity_id` contract for downstream consumers

- **Silver/Gold lake tiers**: `canonical_entity_id` is joined from
  `identity_subjects` during Silver promotion. Events that arrive before
  resolution is complete carry a null `canonical_entity_id` in Silver and are
  backfilled on the next recompute cycle.
- **Analytics queries**: always filter by `canonical_entity_id`, not
  `user_id` or `anonymous_id`, to get a deduplicated view of entity behavior.
- **Profile360 / graph services**: read `canonical_entity_id` from
  `identity_subjects` as the graph vertex key.
- **SDK**: never reads or emits `canonical_entity_id`. See
  [`SDK_SCOPE.md`](./SDK_SCOPE.md) for the full SDK boundary.

### Recompute

If resolution policy changes (e.g., a new signal type added, confidence
threshold updated), `POST /v1/identity/recompute` replays Bronze events for
an entity and re-stamps `canonical_entity_id` and `identity_aliases`. This is
an operator action; it does not re-invoke `POST /v1/batch`.
## Canonical validation boundary

The Silver outcome worker may submit canonical outcome facts for Profile360
adjudication. It supplies the server-owned policy version; the truth recorder
re-reads the exact prediction and verifies persisted inference-policy evidence
before recording a derived claim. Caller event fields cannot authorize
adjudication. A recorded claim does not by itself establish predicted-state
correctness.

Both the legacy and transactional-outbox batch branches call
`services/api/ingestion/ingestion/validation.py` before any Bronze write or downstream
publish. The shared result owns schema/type validation, execution-claim
normalization, recursive sensitive-field scrubbing, server-authoritative consent,
live `Sec-GPC`/`DNT` request signals, fingerprint-signal classification,
tenant-policy evaluation, and deployment-context validation. A branch may decide
how it persists an accepted event, but it may not reimplement or bypass these
decisions.

Both ingestion paths distinguish omitted batch grants from an empty list.
An omitted `consents` field adds no restriction. A supplied list must include
every purpose required by the event, so `[]` allows only events that require
no purposes, including consent updates.

For a multi-purpose event, validation checks each required grant. The first
failed purpose appears in the rejection. Accepted events keep the primary
receipt in `privacy.consent_snapshot` and the available server receipt IDs
by purpose in `consent_receipts`. The batch response deduplicates these IDs.

Live privacy headers are normalized to booleans at the request boundary; raw
header values are never persisted. Fingerprint-like keys are classified
recursively in `properties` and `context`. When a tenant policy does not
explicitly authorize that purpose, validation fails closed with a stable privacy
decision code. Client consent snapshots remain evidence only—the current
server-side receipt and tenant compliance profile are authoritative.
