---
title: Profile 360 Aggregation Layer
slug: api/profile-360-aggregation
section: reference
visibility: P
audience: [dev-senior, architect]
status: stable
since_version: 0.1.0
source_files: [services/api/identity/profile/aggregator.py, services/api/identity/profile/routes.py, services/api/identity/profile/intelligence.py, services/api/identity/profile/read_result.py, services/api/replay/reconciliation/expectations.py, services/api/replay/reconciliation/coverage.py, services/api/value/card_linked_payments/profile_summary.py]
canonical_owner: backend@aether
estimated_read_minutes: 8
toc_depth: 3
source_hashes:
  "services/api/identity/profile/aggregator.py": "sha256:ea48a893bee139e7f93c353ebcf245397fbdfe08254108aea06a2eb56cd77c73"
  "services/api/identity/profile/intelligence.py": "sha256:b58b044f084d01d8816b6b9f8086efef8a0ca4b560b2135b3d3f5a18d42457b7"
  "services/api/identity/profile/read_result.py": "sha256:be38b15f1b60afa0743471e48ac1e9dfddfddd42880b4f78e6e848761b72d056"
  "services/api/identity/profile/routes.py": "sha256:93ed0d6c79c4ebc2187ce67dcc630e61d8996ded6fab38c8838528afe2ac2e3f"
  "services/api/replay/reconciliation/coverage.py": "sha256:f0d8fa44c1570a9fbf06e7a10c4e5ca1fbc0dc5f6f4549096d8d845b9cec94c9"
  "services/api/replay/reconciliation/expectations.py": "sha256:ccc747594faf8575f23c9726c02a3f50a9370715950c4a801926b2eaaa999c00"
  "services/api/value/card_linked_payments/profile_summary.py": "sha256:ec9e72fb5b100e02f42f03c4c6c392a249a43f9a3c5449381f348e689b7216de"
---

# Profile 360 Aggregation Layer

The Profile 360 aggregation layer is the frontend-facing read API for any
entity in Aether — human, agent, organization, wallet, or system actor. It
sits on top of the existing Profile 360 subsystems (entities, identity
clusters, delegations, flows, behavior, journey chains, agent executions,
payment intents, settlements, analytics, graph) and exposes normalized
drill-down endpoints that a UI can render directly.

This document is the source of truth for the response shape, the dimensions
the layer surfaces, and the migration story for older Profile 360 callers.

---

## Why a dedicated aggregation layer

The Profile 360 backend (entities/delegations/flows/behavior/etc.) was
already implemented service-by-service. Frontend code was paying the cost
of stitching those services together — three to seven round-trips just to
render a single profile header — and was making cross-tenant filtering
decisions client-side.

The aggregator does that stitching once, in one place, tenant-scoped, with
a single response envelope. Frontends now fetch one endpoint per dimension
and never join data themselves.

The aggregator is **additive and read-only**. It does not mutate any
state, does not duplicate any repository, and does not replace any
existing endpoint.

---

### Linked wallet activity

The wallet response includes a recorded proof time when a matching active,
unexpired server signature record exists for the same tenant, profile,
address and exact chain. A proof describes control at the time of signing.
Recent EVM activity uses the latest 500 profile observations, including
resolved SDK user IDs. Each linked wallet displays up to ten connection
events and ten transactions with receipt status and available USD value.
Only callers with `campaign:read` receive campaign references. A failed
activity read sets `summary.activity_state` to `unavailable`.

## Architectural position

```
┌──────────────────────────────────────────────────────────────┐
│  /v1/profile/{user_id}/...   (this layer)                    │
│  Profile360Aggregator                                        │
└──────────────┬───────────────────────────────────────────────┘
               │ reads
               ▼
┌──────────────────────────────────────────────────────────────┐
│  Existing Profile 360 subsystems (unchanged)                 │
│                                                              │
│  EntityRepository       IdentityClusterRepository            │
│  DelegationRepository   WalletRepository  AssetRepository    │
│  TransferRepository     AgentConfigRepository                │
│  AgentExecutionRepository  BehaviorProfileRepository         │
│  JourneyChainRepository    PaymentIntentRepository           │
│  SettlementEventRepository AnalyticsRepository  GraphClient  │
└──────────────────────────────────────────────────────────────┘
               ▲                              ▲
               │                              │
               │ writes                       │ events
               │                              │
       /v1/entities  /v1/delegations  /v1/flows  /v1/behavior
       /v1/agents    /v1/realtime     /v1/ingest ...
```

Existing direct endpoints (`/v1/entities`, `/v1/delegations`, …) remain
the source of writes. The aggregator only reads, so it cannot drift from
the canonical state.

---

## Endpoints

Profile timelines and activity-backed dimensions query analytics through the
canonical entity assignment. SDK events retain their original source IDs; the
identity worker maps each resolved event to its canonical entity, and reads
follow merge lineage. A later anonymous-to-known bind therefore makes prior
sessions and page views visible on the known profile without rewriting Bronze.

All routes mount under `/v1/profile/{user_id}` and require the `read`
permission on the active tenant. Every response is wrapped in the
standard `APIResponse` envelope (`{ok, data, ...}`); the `data` payload
is what is documented below.

| Method | Path                                                       | Returns                                            |
|--------|------------------------------------------------------------|----------------------------------------------------|
| GET    | `/v1/profile/{id}`                                         | Full omniview (existing, unchanged)                |
| GET    | `/v1/profile/{id}/summary`                                 | Dashboard-ready snapshot                           |
| GET    | `/v1/profile/{id}/graph`                                   | Graph nodes + edges                                |
| GET    | `/v1/profile/{id}/timeline`                                | Event timeline                                     |
| GET    | `/v1/profile/{id}/agents`                                  | Owned agents                                       |
| GET    | `/v1/profile/{id}/wallets`                                 | Owned wallets across chains                        |
| GET    | `/v1/profile/{id}/journeys`                                | Cross-session journey chains                       |
| GET    | `/v1/profile/{id}/unified-journey`                         | Current typed-identity journey, ordered steps, source evidence, and quality metadata |
| GET    | `/v1/profile/{id}/behavior`                                | Latest derived behavior snapshot                   |
| GET    | `/v1/profile/{id}/predictions`                             | Predicted next + anomaly flags                     |
| GET    | `/v1/profile/{id}/rewards`                                 | Reward events by lifecycle step (evaluated, eligible, granted, claimed, expired, revoked), summed per unit, with an available balance; `total_value` is the granted value in a single unit. The balance comes only from a complete read: when the latest events were read (`complete: false`), `available_balance` is null and `available_balance_state` is `not_established_history_truncated` (a grant outside the read with its claim inside would read negative) |
| GET    | `/v1/profile/{id}/platforms`                               | Platform attribution                               |
| GET    | `/v1/profile/{id}/protocols`                               | Protocol interactions                              |
| GET    | `/v1/profile/{id}/devices`                                 | Devices (deterministic + observed)                 |
| GET    | `/v1/profile/{id}/sessions`                                | The most recently active sessions, read per session from the analytics rollups of every SDK user id resolving to the profile (`limit` counts sessions); `summary.basis` is `session_rollups`, or `event_sample` when no rollup can be read |
| GET    | `/v1/profile/{id}/financials`                              | Inflow/outflow/settlement summary; settlement attempts resolve per payment intent (retries are one operation, reversals leave settled value), with each actor's share in `by_actor` |
| GET    | `/v1/profile/{id}/delegations`                             | Granted / received delegations                     |
| GET    | `/v1/profile/{id}/external-deployments`                    | External agent deployment activity (flag-gated: `AETHER_AGENT_DEPLOYMENT_PROFILE360_ENABLED`) |
| GET    | `/v1/profile/{id}/payment-rails`                           | Funding-session rollup: counts by provider/rail/status/reconciliation + per-currency native totals (flag-gated: `AETHER_PAYMENT_RAILS_ENABLED`) |
| GET    | `/v1/profile/{id}/relationships`                           | Typed normalized relationships                     |
| GET    | `/v1/profile/{id}/drill/{object_type}/{object_id}`         | Generic deep drill                                 |
| GET    | `/v1/profile/{id}/identifiers`                             | All linked identifiers                             |
| GET    | `/v1/profile/{id}/provenance`                              | Source attribution                                 |
| GET    | `/v1/profile/{id}/intelligence`                            | Risk + features + models                           |
| GET    | `/v1/profile/{id}/lake/{domain}`                           | Gold-tier lake data                                |
| GET    | `/v1/profile/{id}/flows`                                   | Asset transfers (raw list)                         |
| GET    | `/v1/profile/{id}/campaigns`                               | Campaign attribution (derived from event stream)   |
| GET    | `/v1/profile/resolve`                                      | Resolve any identifier to canonical id             |
| POST   | `/v1/profile/resolve`                                      | Same, with one identifier in the body (keeps PII out of URLs) |

### Identity cluster and quality endpoints

Added after v8.8.0 (`services/api/identity/profile/routes.py`):

| Method | Path                                                | Returns                                                   |
|--------|-----------------------------------------------------|-----------------------------------------------------------|
| GET    | `/v1/profile/{id}/cluster`                          | Primary identity cluster (confidence, membership)         |
| GET    | `/v1/profile/{id}/clusters`                         | All cluster memberships for this entity                   |
| GET    | `/v1/profile/{id}/identity-confidence`              | Confidence breakdown by identifier type. `overall_confidence` is null, not 0, when no cluster is scored; `evidence_state` is `no_identity_clusters`, `unscored`, `partially_scored` or `scored`, with `scored_cluster_count`. An unscored cluster is unknown, not 1.0. |
| GET    | `/v1/profile/{id}/merge-history`                    | Historical merge events (pagination supported)            |
| GET    | `/v1/profile/{id}/split-history`                    | Historical split events (pagination supported)            |
| GET    | `/v1/profile/{id}/attribution`                      | Campaign touchpoints in `?window=` on event occurrence time: `first_touch` and `last_touch` chronologically, `most_frequent` separately, `complete: false` when the read reaches its bound |
| GET    | `/v1/profile/{id}/consent`                          | Consent state, allowed/blocked use cases, DSR state       |
| GET    | `/v1/profile/{id}/activation-eligibility`           | Whether the entity may be activated for a given use case  |
| GET    | `/v1/profile/{id}/quality`                          | Profile completeness, freshness, and confidence scores. `freshness_by_dimension` gives each present dimension `fresh`, `aging`, `stale`, `unknown` (missing, unreadable or future time), `unavailable` (the read failed) or `not_applicable` (a wallet link or past transfer does not decay). Unknown or unavailable freshness gives `readiness_status: freshness_unknown`, never `ready` |
| GET    | `/v1/profile/{id}/data-freshness`                   | Per-dimension freshness: `last_updated`, `freshness_state`, the dimension's own `freshness_sla_hours`, and `unknown_freshness_count` |
| GET    | `/v1/profile/{id}/data-status`                      | Canonical per-dimension `DimensionEnvelope` (state + reason + freshness) with a worst-wins `overall_state` |
| GET    | `/v1/profile/{id}/reconciliation`                   | Per-dimension expectation-vs-actual (declared min-events + freshness SLA against the actual reading), with `met` / `unmet_dimensions` |
| GET    | `/v1/profile/{id}/recommendations`                  | Active intelligence recommendations                       |
| GET    | `/v1/profile/{id}/outcomes`                         | Observed outcomes from executed recommendations           |
| GET    | `/v1/profile/{id}/outcome-ledger`                   | Paginated outcome ledger with attribution                 |
| GET    | `/v1/profile/{id}/agent-executions`                 | Agent executions owned or observed by this entity         |
| GET    | `/v1/profile/{id}/actions`                          | Discrete profile actions (pagination supported)           |
| GET    | `/v1/profile/{id}/events`                           | Profile-scoped events (alternative to timeline)           |

### Unified journey source evidence

`GET /v1/profile/{id}/unified-journey` preserves the generic `items` envelope
and also returns stable `steps` and `meta` fields for the Aether journey hook.
Each eligible step can include `source_class`, referral mediation, AI
provider/product, verification level, evidence confidence, classifier version,
and `attribution_eligible`. Net revenue is joined from the tenant's active,
immutable attribution credits by captured touchpoint ID; it is not inferred
from journey-step data. Discovery crawlers, scanners, link previews, and other
explicitly ineligible source evidence remain auditable in canonical activity
but are omitted from primary steps and counted in
`meta.excluded_source_noise_count`.

Paging and filters: `after` and `before` must carry a UTC offset; a date-only
bound needs `tz` (an IANA zone) and is resolved to that local day's start (an
end date covers the whole local day). A naive or unzoned bound is a 400. Each
page returns `pagination.next_cursor`, `has_more` and `complete`; the cursor is
tied to the journey version, so a version change between pages is a 409 and
the client restarts at page 1. `meta.journey_bounds` gives the journey's first
and last step whatever page is loaded, so "first" and "latest" never come from
a partial page.

### Summary activity

`GET /v1/profile/{id}/summary` carries `snapshot.activity`, computed from the
session rollups of every SDK user id that resolves to the profile:
`sessions_7d`, `sessions_30d`, `active_days_30d` (UTC days), `events_30d`,
`avg_session_duration_ms`, `first_seen_at` and `last_seen_at`. When the
rollups cannot be read every count is null with `available: false`; a read
that reached its bound has `complete: false` and its counts are lower bounds.
The web profile page reads this and the other drill envelopes through
`apps/aether-web/src/pages/user-profile/profile-contract.ts`, tested against
fixtures regenerated from this aggregator
(`tests/profile360/test_profile_contract_fixtures.py`).

### Economic intelligence endpoints

All economic sub-routes accept `?window=30d|60d|90d|lifetime`. Profile
intelligence windows use when the measured activity happened (`occurred_at`,
`observed_at`, `period_end`, `last_activity_at`, `last_seen_at`), falling back
to the record's processing time only when it carries none, compared as UTC
instants; a record with no readable time is outside a bounded window:

| Method | Path                                                | Returns                                                   |
|--------|-----------------------------------------------------|-----------------------------------------------------------|
| GET    | `/v1/profile/{id}/economic`                         | Unified economic breakdown (Web2 + Web3 + Agentic)        |
| GET    | `/v1/profile/{id}/economic/web2`                    | TradFi economic breakdown                                 |
| GET    | `/v1/profile/{id}/economic/web3`                    | On-chain economic breakdown                               |
| GET    | `/v1/profile/{id}/economic/agentic`                 | Agentic spend, service calls, settlement success (served by `services/api/value/economic`) |
| GET    | `/v1/profile/{id}/economic/campaigns`               | Campaign spend, attributed revenue, ROAS (served by `services/api/value/economic`) |
| GET    | `/v1/profile/{id}/economic/warnings`                | Economic risk flags for this entity                       |

Sensitive economic surfaces are consent-gated. The web2/credit surface
(`economic/web2`) evaluates a central consent `PolicyDecision`
(`services/api/governance/policy`): its envelope summary carries a `policy_decision_id`, and on
missing `credit` consent it returns `{consent_required: true, granted: false,
policy_decision_id, denied_reason, fence, redacted_fields}` rather than the data.
The same decision also checks the tenant's data-boundary fence for the `credit`
category (`services/api/governance/policy/fences.py`). If the tenant raised that
fence to `vault`, the surface is withheld with `consent_required: false` and
`denied_reason: "fence_blocked:vault:view"`. Granting consent cannot reopen a
fence the tenant raised.

Other Profile360 sections apply only tenant raises, because their floors are
already enforced by consent. Location history (`precise_location`), asset
composition, P&L and on-chain trading profile (`onchain`), device performance
(`device`), and journey economics (`journey`) are each withheld when the tenant
has raised that category to a fence that forbids viewing. A withheld section
keeps its envelope, with `items: []` and
`summary: {withheld: true, denied_reason, fence, data_category}`. An unreadable
fence store withholds the section (`fence_unavailable`).

A section the fence lets through is then shaped for the viewer. A tenant can set
a viewer rule per category (`PUT /v1/policy/viewer-rules/{category}`,
`services/api/governance/policy/viewer_rules.py`): members who hold the rule's
permission, and admins, see the section in full. Every other caller of the
tenant, whatever its credential (session, API key or service credential), sees
the same items with values replaced by `[redacted]` (nested maps and lists
masked whole, since their keys can be data) and a summary of
`{view, data_category, count}`, or only whether any items exist, or nothing
(`denied_reason: "viewer_not_permitted"`). With no rule, or in background work
with no request, the section is returned as the fence allows. Unreadable rules
show the section to no one but admins.

### Kyber Profile360 surface

The full Kyber operator surface (`ProfileComposer.get_profile360_surface`) is available at:

| Method | Path                                                | Returns                                                   |
|--------|-----------------------------------------------------|-----------------------------------------------------------|
| GET    | `/v1/profile360/{entity_type}/{entity_id}`          | Full kyber_internal surface — identity, system, financial, graph, timeline, analytics, debug |
| GET    | `/v1/profile/{entity_id}/agent`                     | Full agent profile (agent-specific view)                  |
| GET    | `/v1/profile/{entity_id}/agent/identity`            | Agent identity sub-section                                |
| GET    | `/v1/profile/{entity_id}/agent/delegation`          | Agent delegation chain                                    |
| GET    | `/v1/profile/{entity_id}/agent/subagents`           | Spawned sub-agents                                        |
| GET    | `/v1/profile/{entity_id}/agent/tasks`               | Current and historical tasks                              |
| GET    | `/v1/profile/{entity_id}/agent/tools`               | Tool inventory and usage stats                            |
| GET    | `/v1/profile/{entity_id}/agent/resources`           | MCP resources accessed                                    |
| GET    | `/v1/profile/{entity_id}/agent/x402`                | x402 payment activity                                     |
| GET    | `/v1/profile/{entity_id}/agent/trust`               | Agent trust score breakdown                               |
| GET    | `/v1/profile/{entity_id}/agent/outcomes`            | Agent execution outcomes                                  |
| GET    | `/v1/profile/{entity_id}/agent/graph`               | Agent graph context                                       |

The `kyber_internal` surface response carries `surface: "kyber_internal"` and
`visibility: "internal_full"`, signalling that no redaction has been applied.
End-user surfaces will require a separate redaction pass before exposure.
Every response includes `alignment_audit.end_user_surface_requires_redaction: true` as a guard.

Graph nodes returned by the Kyber surface include `profile_id`, `entity_type`,
`display_label`, and `profile_links` (with `summary` and `full` URLs) so the
frontend can open a Profile360 preview card directly from a graph node selection
without an additional round-trip.

### Intelligence extension endpoints

These endpoints are powered by `IntelligenceAggregator` (`services/api/identity/profile/intelligence.py`)
and query the Gold-tier intelligence repositories.  All support `?window=30d|60d|90d|lifetime`.
When no Gold data exists for an entity they return an empty `items` list — never an error.

| Method | Path                                              | Returns                                                     |
|--------|---------------------------------------------------|-------------------------------------------------------------|
| GET    | `/v1/profile/{id}/tier`                           | Entity tier (Whale/Shark/Dolphin/Fish/Shrimp) + percentile  |
| GET    | `/v1/profile/{id}/asset-composition`              | On-chain portfolio by asset category + USD values           |
| GET    | `/v1/profile/{id}/pnl`                            | Realized + unrealized PNL, TVL delta (FIFO cost basis)      |
| GET    | `/v1/profile/{id}/trading-profile`                | Favorite pairs, protocol loyalty, gas strategy, slippage    |
| GET    | `/v1/profile/{id}/trading-activity`               | Reported trading observations (WO-18, flag-gated)           |
| GET    | `/v1/profile/{id}/agent/trading`                  | Agent trading decisions, strategy, desk roles (WO-18)       |
| GET    | `/v1/profile/{id}/location-history`               | City-level location history with classification             |
| GET    | `/v1/profile/{id}/temporal-heatmap`               | Weekday × hour activity, see below                          |
| GET    | `/v1/profile/{id}/timezone`                       | The person's timezone now, with evidence; see below         |
| GET    | `/v1/profile/{id}/routine`                        | Established local routine and recent change; see below      |
| GET    | `/v1/profile/{id}/social-intelligence`            | Cross-platform social (Twitter/Farcaster/Lens/Discord/GH)   |
| GET    | `/v1/profile/{id}/journey-economics`              | Per-journey ROAS, CPA, LTV, retarget score; the summary gives the per-journey mean (`avg_roas`) and the spend-weighted `aggregate_roas`, each with its sample size, over every journey in the window |
| GET    | `/v1/profile/{id}/device-performance`             | Conversion rate + avg value per device type                 |
| GET    | `/v1/profile/{id}/funnel`                         | Staged funnel (Impression→Click→Visit→Connect→Swap→LP); empty stages are kept, each rate is from the stage just before, and a stage after an empty one has no rate (`after_empty_stage`) |
| GET    | `/v1/profile/{id}/time-to-convert`                | Median + nearest-rank P90 time between funnel stage transitions |
| GET    | `/v1/profile/{id}/retarget-recommendations`       | Pending/historical retargeting recommendations              |
| GET    | `/v1/profile/{id}/web2`                           | TradFi portfolio + credit signals (requires `credit` consent) |
| GET    | `/v1/profile/{id}/protocol-metrics`               | Protocol TVL, volume, fee revenue (DAO/DEX entity types)    |
| GET    | `/v1/profile/{id}/governance-activity`            | Governance proposals + votes (DAO/Protocol entity types)    |

The `/web2` and `/economic/web2` endpoints enforce `credit` consent via a **hard gate** at
the route layer: `require_consent(consent_repo, tenant_id, user_id, "credit")` is called
before any data is fetched.  Callers without an active `credit` consent grant receive
**HTTP 403** (`"Credit consent required for this resource"`).  This is a deliberate
fail-closed gate — not a soft empty-envelope fallback.

Gold-tier data is populated by external ETL pipelines (Moralis, CoinGecko, DeFiLlama, Snapshot,
Plaid).  Until an ETL pipeline has run for a given entity, these endpoints return an empty items
list — this is correct behavior, not an error.

Realtime fan-out for any of these dimensions is available via
`/v1/realtime/sse?entity_id={id}` and `/v1/realtime/ws?entity_id={id}`,
unchanged from before.

---

## Response envelope

Every drill endpoint (`summary` excepted, see below) returns the same
top-level shape:

```json
{
  "entity_id": "user-1",
  "tenant_id": "tenant-a",
  "kind": "wallets",
  "items": [
    {
      "id": "w-1",
      "type": "wallet",
      "displayLabel": "0xabc…",
      "chain": "evm",
      "address": "0xabc…",
      "timestamps": { "linkedAt": "2026-01-01T00:00:00Z" },
      "metadata": { "...": "raw row" },
      "links": { "transfers": "/v1/profile/user-1/flows" }
    }
  ],
  "summary": { "wallet_count": 1, "chains": ["evm"], "activity_state": "available" },
  "pagination": { "limit": 100, "count": 1, "has_more": false },
  "computed_at": "2026-05-13T...Z",
  "provenance": { "sources": ["entity_wallets", "canonical_activity", "web3_observations", "identity_verification_evidence"] }
}
```

Items always include `id`, `type`, `displayLabel`, `timestamps`,
`metadata`, and `links`. The UI should depend only on this normalized
projection — not on the underlying repository row layout — so future
schema changes do not propagate to the client.

### `/summary` is shaped differently

`/summary` is the one endpoint that does not return a list. Instead it
returns a single `snapshot` object with:

- `entity` — the normalized canonical entity record
- `canonical_entity_id` — stable backend-assigned UUID from `services/api/identity/identity/resolver.py`; falls back to `entity_id` if the identity system has not yet resolved this entity
- `counts` — pre-computed counts for every Profile 360 dimension
- `financials` — currency-safe inflow / outflow / net values. USD-first fields
  (`inflow_usd`, `outflow_usd`, `net_usd`, `settled_usd`, `rollup_status`,
  `by_native_currency`, `unpriced_count`) are canonical. Settled value counts
  each payment intent once, at its furthest lifecycle state, and only when it
  ended settled and not reversed (`settlement_lifecycle`); owned agents' share
  is in `by_actor`. Legacy scalar fields
  (`inflow_total`, etc.) are deprecated and populated only for a single native
  currency (null when mixed — see
  [`FINANCIAL_VALUE_SEMANTICS.md`](../reference/source-of-truth/FINANCIAL_VALUE_SEMANTICS.md))
- `behavior` — latest behavior signals
- `links` — drill URLs for every other dimension

This is meant to power a header / tile bank in one call.

---

## Tenant isolation

Every aggregator method takes `tenant_id` and filters every repository
result on it before returning. Legacy rows with no `tenant_id` at all are
permitted (they pre-date the multi-tenant rollout) but the aggregator
inherits the existing `_compose_graph` alignment audit so operators can
backfill them. Cross-tenant rows are silently dropped, never surfaced.
The drill endpoint is stricter: an object, or the agent or wallet whose related
rows it would expand, must carry the caller's `tenant_id`; a row with no tenant
answers `found: false`.
Behavior snapshots and journey chains are stored per tenant (row id
`{tenant}:{entity}`, chain id `journey_chain:{tenant}:{entity}`) and read with
`find_for_entity(tenant_id, entity_id)`, so the same entity id in two tenants
has two independent snapshots; the profile workers keep their rolling counters
per `(tenant, entity)` as well.

The graph aggregator additionally respects the existing alignment audit
counters (`cross_tenant_neighbors_excluded`,
`legacy_unscoped_neighbors`).

---

## Graceful degradation

Every repository read inside the aggregator is wrapped in a `_safe()`
helper. If a backing store is briefly unavailable, the affected dimension
returns an empty list with the matching summary set to zero — the rest
of the response still succeeds. This keeps Profile 360 surfaces useful
during partial outages rather than 500-ing whole pages.

Degradation is reported, not hidden: the unified-journey envelope carries
`degraded_dimensions` (e.g. `attribution_credits` when the revenue join
failed), so zeroed attribution revenue reads as "unknown", never as a
verified zero.

The composer (`get_full_profile`) applies the same principle across its
dimensions: each is assembled under `asyncio.gather(return_exceptions=True)`,
so a single subsystem raising degrades only its own dimension to a typed
default. Rather than erasing the failure, the response carries an additive
`readiness` block — `{state: "ready" | "degraded", degraded_dimensions: [...]}`
— so callers can see which dimensions degraded and why.

The `/quality` and `/data-freshness` surfaces compute freshness for real: a
present dimension whose newest record exceeds the 24h freshness SLA is
reported stale (`stale_dimensions` / per-dimension `stale`). `/quality` reports
behavior anomaly flags as `anomaly_count`; they describe the subject, not
sources that disagree, so they are never counted as contradictions. No
source-contradiction check runs on this path, so `contradiction_count` is
`null` (unknown), not a claimed 0. `/economic/warnings` turns anomalies into
a `behavioral_anomaly` warning (severity `warning`) and reserves
`data_contradiction` (severity `error`) for a measured contradiction count.

`/data-status` reports the same slices in the canonical **dimension-state**
vocabulary (`packages/shared/dimension-state.ts` ↔ `shared/dimension_state.py`,
parity-tested): each dimension is a `DimensionEnvelope`
(`{state, reason_code, freshness, count}`) whose state is one of `ready`,
`empty`, `partial`, `stale`, `insufficient_data`, `degraded`, `suppressed`,
`not_applicable`, `pending`, or `error`, and the surface rolls them into a
worst-wins `overall_state`. A dimension that fails to compute degrades to an
`error` envelope rather than 500-ing or silently reading empty
(`services/api/replay/reconciliation/dimension_status.py`).

Staleness and sufficiency are judged **per dimension** from an expectation
registry (`services/api/replay/reconciliation/expectations.py`): each dimension declares
its minimum volume and freshness SLA (sessions go stale in a day, a wallet link
stays fresh a week, campaign attribution a month). `/reconciliation` reports
that expectation against the actual reading per dimension — `met` /
`unmet_dimensions` — so an operator sees exactly which slices fall short and
why.

This is verified by `test_aggregator_degrades_on_repo_failure_without_raising`,
`tests/unit/test_profile_360_truth.py`, `tests/unit/test_dimension_status.py`,
and `tests/contracts/test_dimension_state_parity.py`.

---

## Drill semantics

`/v1/profile/{user_id}/drill/{object_type}/{object_id}` resolves any
related Profile 360 object and returns:

```json
{
  "entity_id": "user-1",
  "tenant_id": "tenant-a",
  "kind": "drill",
  "object_type": "agent",
  "object_id": "a-1",
  "found": true,
  "object": { "...raw record..." },
  "related": {
    "executions":     [ {...} ],
    "payment_intents":[ {...} ]
  },
  "computed_at": "..."
}
```

Supported object types:

| Object type          | Backing repository                |
|----------------------|-----------------------------------|
| `agent`              | `AgentConfigRepository`           |
| `wallet`             | `WalletRepository`                |
| `delegation`         | `DelegationRepository`            |
| `transfer` / `flow`  | `TransferRepository`              |
| `asset`              | `AssetRepository`                 |
| `entity`/`human`/`org` | `EntityRepository`              |
| `journey` / `chain`  | `JourneyChainRepository`          |
| `payment_intent`     | `PaymentIntentRepository`         |
| `settlement`         | `SettlementEventRepository`       |
| `agent_execution`    | `AgentExecutionRepository`        |

The drill route returns 404 when the record is not found or belongs to a
different tenant. Adding a new drillable type means adding a branch in
`Profile360Aggregator.drill` — no schema or route change required.

---

## Realtime composition

The aggregator is pull-based. For push updates, frontends subscribe to
`RealtimeHub` topics via SSE or WebSocket. The hub already fans out
every Profile 360 topic that mutates aggregator state:

- `ENTITY_CREATED`, `ENTITY_UPDATED`, `ENTITY_IDENTIFIER_LINKED/UNLINKED`
- `DELEGATION_CREATED`, `DELEGATION_REVOKED`
- `FLOW_TRANSFER`, `FLOW_WALLET_LINKED`
- `AGENT_EXECUTION_STARTED/COMPLETED/FAILED/RECOVERED`
- `BEHAVIOR_PROFILE_UPDATED`, `PROFILE_UPDATED`

A typical UI flow is:

1. Open SSE/WS subscription for the profile.
2. Call `/summary` for the initial paint.
3. On a relevant `<topic>` event, re-fetch the affected drill endpoint
   (e.g. `/wallets`, `/financials`) — not the entire summary — to keep
   bandwidth low.

---

## Migration strategy

The aggregator is **additive**, so there is no destructive migration.
Existing callers do not have to change anything. The recommended
incremental migration path is:

1. **Phase 1 — Co-existence (now).** New `/v1/profile/{id}/*` drill
   endpoints are live. The original `/v1/profile/{id}` omniview and the
   `/v1/profile360/{entity_type}/{entity_id}` Kyber surface continue to
   serve their existing clients.
2. **Phase 2 — Frontend cutover.** New Profile 360 UI surfaces (header
   tiles, drill panels, relationship explorer) call the aggregator
   directly. Legacy UI keeps calling the omniview.
3. **Phase 3 — Deprecate cross-service client joins.** Any frontend code
   that combines two or more direct service routes (e.g.
   `/v1/entities` + `/v1/flows/transfers`) for a single view migrates to
   the aggregator. Direct service routes remain available for writes and
   non-profile use cases.
4. **Phase 4 — Optional caching.** When `/summary` traffic dominates, the
   aggregator gains an opt-in cache decorator keyed on
   `(tenant_id, entity_id, dimension)`. The shape stays the same; only
   the source of the response changes.

No database migration is required. Every repository the aggregator reads
through is already provisioned. No new tables, no new topics, no new
columns.

---

## Extending the aggregator

To add a new dimension:

1. Add a method to `Profile360Aggregator` that returns the standard
   envelope from `_envelope(...)`. Use `_safe()` for every repository
   read.
2. Register the route under `services/api/identity/profile/routes.py` following the
   pattern of the existing drill endpoints (tenant guard → aggregator
   call → `APIResponse`).
3. Add a row to the endpoints table above and a test in
   `tests/profile360/test_aggregator.py`.
4. If the new dimension changes when a topic fires, list that topic in
   `RealtimeHub.DEFAULT_TOPICS` so subscribers can refetch.

That's it — no graph schema change, no event schema change, no
repository change unless the underlying read pattern is new.

---

### Silver-backed sub-resource endpoints (v8.10.0+)

These endpoints read directly from Silver fact tables populated by the Silver projector layer.
They return `{entity_id, items, count, source, source_status}`. `source_status`
distinguishes three states honestly: `available` (rows returned), `empty`
(Silver consulted, no rows for this entity), and `missing` (the Silver read
failed — the empty list is *not* a confirmed absence). A store outage
degrades to an empty list with `source_status: "missing"` rather than
masquerading as confirmed-empty. All require the `read` permission on the
active tenant. Rows come from `AnalyticsRepository.query_silver`: only the
active tenant's rows for this entity (`user_id`), newest `occurred_at` first,
from the fact table itself (or the Silver writer's local store without a
database); an unknown table or column fails the read rather than widening it.

| Method | Path                              | Silver table                    | Returns                                    |
|--------|-----------------------------------|---------------------------------|--------------------------------------------|
| GET    | `/v1/profile/{id}/exposures`      | `silver_exposure_facts`         | Content and recommendation exposures       |
| GET    | `/v1/profile/{id}/revenue`        | `silver_revenue_facts`          | Revenue and subscription facts             |
| GET    | `/v1/profile/{id}/friction`       | `silver_friction_facts`         | UX friction observations                   |
| GET    | `/v1/profile/{id}/accounts`       | `silver_account_activity_facts` | B2B account activity facts                 |
| GET    | `/v1/profile/{id}/communications` | `silver_comms_facts`            | Communication facts (filterable: channel, category, direction, campaign, state, `human_qualified`; cursor paginated; includes summary counts) |
| GET    | `/v1/profile/{id}/communication-state` | `communication_state`      | Rebuildable per-channel state: subscription, deliverability, engagement counters, suppression scopes |
| GET    | `/v1/profile/{id}/integrations`   | `silver_server_operation_facts` | Integration and server operation facts     |
| GET    | `/v1/profile/{id}/data-quality`   | `silver_data_quality_facts`     | Data quality and schema completeness       |

### Economic intelligence sub-resource endpoints (v8.12.0+)

Observation-only economic sub-resources backed by the typed domain
repositories. Each is flag-gated by its domain's `profile360_enabled`
setting (`404` when the domain is disabled), requires the `read`
permission, is tenant-scoped, and serializes Decimals as strings. All
return `{entity_id, items, summary, count, computed_at, provenance}`.

| Method | Path                                   | Backing data                          | Attribution                                    |
|--------|----------------------------------------|---------------------------------------|------------------------------------------------|
| GET    | `/v1/profile/{id}/stablecoin`          | stablecoin observations               | entity refs / wallet ids on observations       |
| GET    | `/v1/profile/{id}/derivatives`         | derivatives positions + fills         | trading accounts with `owner_entity_id == id`  |
| GET    | `/v1/profile/{id}/interoperability`    | interop intents + asset legs          | initiator refs and from/to addresses           |

Silver fact tables are populated asynchronously by the `SilverDispatcher` projector chain
(`services/api/ingestion/silver/dispatcher.py`), attached to `SDK_EVENTS_VALIDATED` via the
`silver_fact_projector` ingestion worker. One event may fan out to several projectors
(communications lifecycle first — ADR-C3); rows are persisted by
`services/api/ingestion/silver/writer.py`. Until a projector has written records for a given entity the
endpoint returns `source_status: "empty"` — this is correct behavior, not an
error. A failed Silver read is reported as `source_status: "missing"` instead,
so consumers can tell "no data yet" from "could not check".

Communication items never contain raw addresses (tenant-scoped alias hashes with
redacted displays only) and carry machine-activity classification so reported
engagement and human-qualified engagement are always distinguishable.

### Card-linked activity sub-resource endpoints (v8.12.0+)

Card-linked (crypto-card) economic observability surfaces under
`Profile360 → Economic Activity → Payment Rails → Card-linked Activity`.
Gated by **both** `AETHER_CARD_LINKED_PAYMENT_RAILS_ENABLED` and
`AETHER_CARD_LINKED_PROFILE360_ENABLED` (`404` when either is off);
backed by `services/api/value/card_linked_payments/profile_summary.py`.

| Method | Path                                              | Purpose                                                            |
|--------|---------------------------------------------------|--------------------------------------------------------------------|
| GET    | `/v1/profile/{id}/card-linked-activity`           | Summary, filtered flows, and the entity story (campaign → provider → top-up → spends) |
| GET    | `/v1/profile/{id}/economic/card-linked`           | Alias of the above under the economic sub-tree                     |
| GET    | `/v1/profile/{id}/drill/card-linked/{object_id}`  | Single-flow drilldown with evidence refs, provenance, reconciliation records |

Every row carries `basis` (`topup`/`funding`/`spend`/`settlement`/`clearing`/
`refund`/`reversal`/`mixed`/`benchmark_only`/`unknown`), `source`, and
`confidence`; top-up and spend are never merged, and a top-up-only entity
response includes an explicit "top-up volume is not card spend" warning.
Filters: program/issuer/network/basis/source/confidence/chain/asset/
campaign/journey plus `volume_min`/`volume_max`/`since`/`until`. The
card-linked drill route is registered before the generic
`/drill/{object_type}/{object_id}` route so it wins path matching.

---

## Agentic Observability Dimensions (v8.9.0+)

The Agentic Observability Layer writes to `obs_*` repositories that Profile 360
can surface as additional read dimensions on `agent` entity types. These are
**observation-only** — all data was recorded by the observability ingestion layer,
never executed by AETHER.

Planned future drill-down endpoints for agent profiles:

| Endpoint | Description | Source Repository |
|----------|-------------|-------------------|
| `GET /v1/profile/{id}/agent/mcp-connections` | MCP server connections observed for this agent | `obs_agent_mcp_connections` |
| `GET /v1/profile/{id}/agent/activities` | Observed activity timeline | `obs_agent_activities` |
| `GET /v1/profile/{id}/agent/risk-signals` | Risk signals produced from observations | `obs_agent_risk_signals` |
| `GET /v1/profile/{id}/agent/inboxes` | Observed agent inboxes | `obs_agent_inboxes` |
| `GET /v1/profile/{id}/agent/x402-interactions` | Observed x402 protocol interactions | `obs_x402_interactions` |
| `GET /v1/profile/{id}/agent/trade-observations` | Observed trade intents and orders | `obs_trade_observations` |
| `GET /v1/profile/{id}/agent/portfolio-snapshots` | Observed portfolio state | `obs_portfolio_snapshots` |

**Clarification on "agent executions" dimension:** The existing
`GET /v1/profile/{id}/agent-executions` endpoint reads `AgentExecutionRepository`,
which stores externally-observed agent task outcomes. AETHER records these
observations but does not originate, authorize, or execute any of the tasks itself.
## Dependency availability and tenant expectations

Profile360 dependency reads use `DimensionReadResult` so a legitimate empty
dimension remains `available`, while a failed repository read is
`unavailable` with a stable error code. Summary, quality, and freshness
responses surface dependency status instead of making an outage
indistinguishable from “this tenant has no data.”

Dimension readiness expectations inherit checked-in defaults and can be
overridden per tenant through
`config/reconciliation_expectations.json`. Overrides are validated and scoped
by exact tenant id; an invalid operator configuration fails closed.

Tenant SDK coverage uses an exact census when the population fits under the
configured threshold. Larger tenants use a deterministic hash-ranked sample over
the complete tenant population—not the first N rows. Responses report population
size, method, seed version, and per-dimension Wilson confidence intervals.
Coverage is nullable for an empty or unavailable sampling frame; it is never
invented as zero.

## Activity heatmap and sessions

`GET /v1/profile/{id}/temporal-heatmap` and `/sessions` read the profile's
analytics session rollups (`identity/profile/session_activity.py`), not raw
events and not the Gold place counters:

- **Window.** A session counts when it began inside `window`
  (`window_basis: activity_time`); a long-lived session touched recently does
  not pull its whole history in.
- **Measure.** Each session adds the events the person did to the weekday
  and hour its first event fell in (`measure: session_event_volume`): its
  `event_count` less its `automated_event_count`, the events a validated
  agent performed in it, and its `unknown_actor_event_count`, events that
  claimed an agent the registry did not validate (see the actor block
  below): neither is the person's. It is bucketed at the
  person's own first event (`person_first_seen_at`), in the zone their own
  events reported (`person_device_timezone`), so an agent that opened the
  session, or acted in it from another region, moves neither the hour nor the
  zone. A session automation filled entirely adds nothing; the summary reports
  `excluded_automated_events`, `excluded_unknown_actor_events` and
  `excluded_automated_sessions`, with
  `actor_basis: person_events_only`.
- **Time zone.** Ingestion keeps the SDK's device zone (`context.timezone`)
  on an event only when it is a valid IANA zone, and the session rollup
  carries it. Each session is bucketed in its own zone, with DST resolved for
  the instant, so a person who travels keeps their local hours. Items carry
  `basis: utc` and `basis: subject_local`. The summary's `timezone`,
  `timezone_known`, `timezone_state`, `timezone_reason`, `timezone_source`
  and `timezone_confidence` are the shared resolution below itself
  (`resolve_subject_timezone`, the one `GET /timezone` and action
  prerequisites read: its own evidence window, device and residence
  evidence), so an even split between two offsets, or device evidence that
  disagrees with the residence, is `conflicted`, not the larger share, and a
  sample cut by its read bound is `unknown` (`device_evidence_truncated`), not
  known; `timezones_observed` and `local_coverage` are also given.
  No zone is assumed: with no zoned session, `peak_hour_local` is null and
  `aggregation_basis` is `utc`.
- **Peaks.** `peak_hour_*` comes from each hour's total across weekdays, not
  from the single biggest cell; ties go to the earliest hour.
- **Completeness.** A read that reaches its per-user bound or the SDK user id
  limit is `complete: false`; an identity that cannot be resolved is reported
  as unavailable, not as an empty profile.

### The person's timezone

`GET /v1/profile/{id}/timezone` is the one resolution that the heatmap
summary and action checks read (`identity/profile/subject_timezone.py`).
Evidence: the zones the person's own devices reported over 90 days, weighed
by the person's own events, and the zone the location authority asserted for
their residential place (never a network place). The leading device zone is
`known` when it holds at least 60% of the activity or the others share its
offset; devices split across offsets, or devices and residence at different
offsets, are `conflicted` with every candidate listed; no evidence is
`unknown` with the reason. A residence zone alone is `known` at confidence
0.5. `effective_from` and `last_observed_at` bound the evidence, and device
evidence older than 30 days reads `stale`. Historical events still keep their
own session's zone.

### Routine

`GET /v1/profile/{id}/routine` reads the last 90 days of the person's own
events, each in its session's device zone. A slot (weekday or weekend, local
hour) is routine when it held activity in at least three distinct weeks of
the baseline (the days before the last 14). `change` compares the share of
activity inside routine slots: a drop of 0.3 or more in the last 14 days is
`shifted`. Fewer than three baseline weeks is `insufficient_history`.

### Who acted

Each analytics event row stores an `actor` block (`shared/activity/actor.py`)
derived from the server-validated deployment marker only: a validated agent
is the performer with the person as principal (`automation: automated`); a
person in their own session is `human`; an agent the client claims but the
registry did not validate is `unknown`, with the claim under
`sourceReported`, reduced to a few identity fields (`id`, `name`,
`deploymentId`, `version`, `provider`, `model`, `namespace`, `kind`) that
pass the same filter as event properties (emails and IPs dropped, URLs cut
to scheme, host and path), so the block never brings back what that filter
removed. The filter decides only what is stored: a claim it empties is still
a claim, and the event stays `unknown`. The timeline returns the block and counts by class (rows
from before it existed are `not_recorded`). Its `automation=` filter is
matched in the event query, on the class ingestion also stores at the top
of the event row, so `limit` counts only matching events. Session rollups
count `automated_event_count`, and `activity_totals` reports
`automated_events_30d`.

When no session can be read the heatmap returns the older Gold
`temporal_heatmap` rows, labelled `measure: recorded_place_observations`,
`window_basis: lifetime_not_windowed`: they are lifetime counts
of recorded place observations, which no window applies to. Their UTC items
carry `basis: utc`. Where the network lookup named the place's IANA zone, the
same observations also come as `basis: place_local` items (each observation
in its place's zone at its own instant), and the summary takes
`peak_hour_local`, `timezone`, `timezones_observed` and `timezone_source:
place_network_lookup` from them; `sample_size` counts the UTC bins only. The
location history's summary carries a `location_basis` naming the Gold rollup:
its `primary_location` is the rollup's own classification, not the
Geographic360 primary.

### Attribution view

Profile 360 pages the journey with the server cursor. Only explicitly eligible
steps with a captured touchpoint ID and an observed, confirmed, finalized or
adjusted status can take an attribution role. The final page establishes the
latest or sole touch. The UI keeps detailed quality reasons and separates
referral mediation from medium. Unpriced credit leaves net revenue unknown.
