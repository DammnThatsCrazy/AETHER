---
title: Universal Provider Runtime
slug: architecture/universal-provider-runtime
section: architecture
visibility: I
audience: [architect, dev-senior]
status: stable
since_version: "0.1.0"
source_files:
  - services/api/main.py
  - services/api/config/settings.py
  - services/api/shared/rate_limit/feature_gate.py
  - services/api/shared/integration_contracts/
  - services/api/shared/commerce_contracts/
  - services/api/connectors/provider_runtime/
  - services/api/connectors/providers/
  - services/api/connectors/providers/shopify/
canonical_owner: platform@aether
estimated_read_minutes: 14
toc_depth: 3
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR main.py diff: it mounts Social360 evidence and Workflow definition routers. Universal Provider Runtime connection, credential, and webhook mounts are unchanged."
  - commit: "7a8c1db94"
    reason: "Reviewed a581439c6 and 7a8c1db94 (Workstream B origin attribution): main.py only mounts the origin router beside the agent correlation router when agent correlation is enabled and adds X-Aether-Origin-Receipt to the CORS expose list; nothing this doc describes changed, so no body change was required."
  - commit: "7a8c1db94"
    reason: "Reviewed 7a8c1db94 (Workstream B origin records): shared/integration_contracts/ only gains origin.py, the origin record models for agent origin attribution; no provider runtime contract changed, so no body change was required."
  - {'commit': '1e1db6a97', 'reason': 'Reviewed b1b72ff3e..1e1db6a97 (Workstream E): main.py mounts the read-only runtime reads router; provider runtime wiring is unchanged.'}
  - {commit: "08d841b66", reason: "Reviewed 33f94fd1a..08d841b66 (agent sessions import, merged from development): settings.py adds the default-off AgentSessionImportConfig, main.py mounts /v1/agent-sessions only with AGENT_SESSION_IMPORT_ENABLED (development only; off in the staging and production flag files), and the route registry and service classification list it as experimental intake. Nothing this document describes changes."}
source_hashes:
  "services/api/config/settings.py": "sha256:ce2b01abd8552b4500cc3b7f9691677579bd6a7550b422c95b2cb6ed14d9a5a5"
  "services/api/connectors/provider_runtime/": "sha256:9e59fc8bc5262fe7b45344b9c8287f66e53684c92eb2df54c801bf0d56cb61d3"
  "services/api/connectors/providers/": "sha256:d99cf12c647c41e01a3a847d26bc8cec2798c5e233a7e72befcc102f4100d5e8"
  "services/api/connectors/providers/shopify/": "sha256:7db2d0b01c9c89970f866a4a5bd9c62495603fa9351cae608f3554c15a619eb6"
  "services/api/main.py": "sha256:701142951b1ac8ebd8c5da478a88c5515706557c884906162446006324d159ac"
  "services/api/shared/commerce_contracts/": "sha256:d526680b50a3c4c5d334545c38df8872f1a1ab67d681a0fb61311323a8ade5b9"
  "services/api/shared/integration_contracts/": "sha256:51c94e7bc4e7d41faf5e4498caeb39dddfebb7139c9138bc13a1ccf9f0262912"
  "services/api/shared/rate_limit/feature_gate.py": "sha256:8cc037fcab180fd9949d448f8c90d8b419faebdf056d28a4dab8e8af823dfec9"
---

# Universal Provider Runtime

## Overview

The **Universal Provider Runtime (UPR)** is a provider-neutral integration
runtime that executes **self-contained provider plugins**. It is an
**additive** layer over the existing Aether authority — the legacy
`BaseConnector` system stays untouched and working (see
[ADR-009](decisions/ADR-009-universal-provider-runtime.md)). The UPR becomes
the **authoritative** surface for new providers: a provider is a plugin
package declaring identity, a manifest, capability adapters, and a normalizer,
registered and certified as a unit.

The [MCP feed reader](../product/public/developers/mcp-feeds.md) accepts
source-reported observations alongside the SDK. Providing a feed mapping
confers no plugin certification, account grant or authority to mutate
provider state.

Local plans select fixed public reads, reviewed exports, approved MCP
tools or credentialed research reads. The CLI can also subscribe to a
reviewed MCP resource or receive verified JSON pages. The template
inventory describes normalized data requirements. Only configured
readers can access upstream data.

The layer map:

| Layer | Location | Role |
|---|---|---|
| Plugin contract | `services/api/shared/integration_contracts/` | `ProviderPlugin` protocol, manifest + honesty invariants, capability adapters, canonical results, normalization, events, certification contracts |
| Commerce vocabulary | `services/api/shared/commerce_contracts/` | Provider-neutral Money / Order shapes and the canonical `commerce.*` event-type set |
| Runtime service | `services/api/connectors/provider_runtime/` | Registry → orchestrator → pipeline → engines → API; registers, certifies, and executes plugins |
| Plugin modules | `services/api/connectors/providers/*/` | One package per provider capability (reference: `services/api/connectors/providers/shopify/`) |
| Legacy compat | `services/api/connectors/provider_runtime/legacy.py` (`LegacyConnectorPlugin`) | Exposes every existing `BaseConnector` as a plugin with zero code changes |

### Intelligence Projection consumers

`Source360Provider` and `Connection360Provider` read tenant-scoped UPR source,
connection, credential-presence, and sync-run state for Experience360 frames.
They are read-only Intelligence Projection providers, separate from the UPR
`ProviderPlugin` registry and its certification lifecycle. They do not invoke
connectors, create source events, mutate connection state, or change the UPR
feature flags. A 360 frame can therefore report unknown or degraded provider
context without enabling connector execution. For a past `asOf`, Source360 shows
the connection states of the last daily source snapshot at or before that moment
and says when it was taken. Everything else stays unknown, and so does all of it
when no snapshot was kept.

## Components

### System map

```
                        ┌─────────────────────────────────────────────┐
                        │                 main.py                      │
                        │  feature-gated wiring (flag default OFF)    │
                        └──────────────┬──────────────────────────────┘
                                       │ AETHER_PROVIDER_RUNTIME_ENABLED
                                       ▼
┌──────────────────────────────────────────────────────────────────────────┐
│                     services/api/connectors/provider_runtime                             │
│                                                                          │
│   ┌──────────────┐   discover   ┌───────────────┐   invoke    ┌───────┐  │
│   │   Registry   │ ───────────▶ │  Orchestrator │ ───────────▶ │Pipeline│ │
│   │ (register /  │              │ (sync, webhook│              │(raw → │  │
│   │  load_all)   │              │  routes, certify)             │normalize│ │
│   └──────┬───────┘              └───────────────┘              │→ bridge)│ │
│          │ register_provider                                   └───┬───┘  │
│          ▼                                                        │     │
│   ┌──────────────┐        ┌─────────────┐                         ▼     │
│   │   Engines    │        │   API       │   ┌──────────────────────────┐ │
│   │ health/read- │        │ /v1/provider│   │   Engines (persistence)  │ │
│   │ iness · cert │        │ -webhooks/  │   │ BronzeRepository · bus   │ │
│   └──────────────┘        └─────────────┘   └──────────────────────────┘ │
└───────────────────────────┬──────────────────────────────────────────────┘
                            │ plugin discovery
                            ▼
   ┌────────────────────────────────────────────────────────────────┐
   │ Plugin modules (services/api/connectors/providers/*/)                          │
   │   services/api/connectors/providers/shopify/   (native plugin)                 │
   │   ...future native plugins...                                    │
   │   LegacyConnectorPlugin          (wraps BaseConnector, identity │
   │                                    (connector_type,"ingestion", │
   │                                    "connector") — byte-identical │
   │                                    to catalog-derived manifest)  │
   └────────────────────────────────────────────────────────────────┘
```

### Package layout

```
services/api/
├── shared/
│   ├── integration_contracts/          # plugin contract layer (additive)
│   │   ├── plugin.py                   #   ProviderPlugin, BaseProviderPlugin,
│   │   │                               #   CapabilitySet, plugin_identity_key
│   │   ├── manifest.py                 #   ProviderManifest + validate_manifest (§32)
│   │   ├── identity.py                 #   ProviderIdentity (family.product.capability)
│   │   ├── capabilities.py             #   Auth/Account/Pull/Webhook/Report/Stream/
│   │   │                               #   Reconciliation adapter protocols
│   │   ├── results.py                  #   AdapterResult + bridge mappers
│   │   ├── normalization.py            #   EventNormalizer, NormalizationResult
│   │   ├── events.py                   #   RawProviderRecord, ReadBatch, AetherEvent
│   │   ├── streams.py                  #   stream mode/cursor/source-role declarations
│   │   ├── source_roles.py             #   source roles, role/domain-pack rules
│   │   ├── correlation.py              #   role-pair join rules (no vendor pairs)
│   │   ├── correlation_token.py        #   tenant-bound agent correlation tokens
│   │   ├── source_objects.py           #   non-identity object refs, logical event key
│   │   ├── certification.py            #   CertificationReport, readiness tokens
│   │   ├── catalog.py                  #   derived catalog — 5 groups (connectors, ad-platforms, payment-rails, derivatives venues, credit bureaus)
│   │   ├── experience.py               #   ExperienceCategory + experience_category_for (customer-facing projection)
│   │   ├── aliases.py                  #   boundary-family aliases (twitter_ads→x_ads, …) + canonical_family_id
│   │   └── ...                         #   lifecycle, deployment, health
│   ├── commerce_contracts/             # commerce vocabulary (additive)
│   │   ├── money.py                    #   Money, Currency, sum_money, money_from_cents
│   │   ├── order.py                    #   CommerceOrder, OrderSnapshot, order_to_snapshot
│   │   └── events.py                   #   COMMERCE_EVENT_FAMILIES (9 canonical types)
│   └── rate_limit/feature_gate.py      # one sanctioned change: /v1/provider-webhooks/
├── services/
│   ├── provider_runtime/               # NEW — the runtime service
│   │   ├── acquisition.py              #   account discovery/selection coordinator
│   │   ├── bridge.py                   #   canonical event → typed Bronze + outbox
│   │   ├── certification.py            #   certification harness (certify_provider)
│   │   ├── connection.py               #   connection lifecycle
│   │   ├── credential_broker.py        #   credential resolution via credential_service
│   │   ├── errors.py                   #   typed runtime errors
│   │   ├── health.py                   #   health engine (ProviderHealthReport)
│   │   ├── legacy.py                   #   LegacyConnectorPlugin (wraps every BaseConnector)
│   │   ├── manifest_service.py         #   merged manifest view (catalog + installed plugins)
│   │   ├── metering.py                 #   usage metering
│   │   ├── normalization.py            #   normalization engine (applies plugin normalizer)
│   │   ├── plugin.py                   #   BaseProviderPlugin + register_provider
│   │   ├── rate_limit.py               #   per-provider rate limiting
│   │   ├── raw_store.py                #   raw-before-canonical Bronze persistence
│   │   ├── registry.py                 #   ProviderRegistry — register/load_all, entry points
│   │   ├── retry.py                    #   retry policy
│   │   ├── routes.py                   #   /v1/provider-connections, /v1/admin/kyber/
│   │   │                               #   provider-connections (incl. /certify),
│   │   │                               #   /v1/provider-webhooks
│   │   ├── scheduler.py                #   pull scheduler (manual triggers; sync-run ledger)
│   │   ├── validation.py               #   §32 honesty validation (capability_violations)
│   │   └── webhook.py                  #   inbound webhook gateway — fail-closed verify
│   ├── providers/
│   │   ├── shopify/                    # NEW — reference native plugin
│   │   │   ├── plugin.py               #   plugin class + manifest (shopify.admin.orders_read)
│   │   │   ├── auth.py                 #   AuthAdapter (credential validation + connectivity)
│   │   │   ├── account.py              #   AccountAdapter (shop discovery/selection)
│   │   │   ├── pull.py                 #   PullAdapter (page_info / since_id cursors)
│   │   │   ├── graphql_pull.py         #   opt-in version-pinned GraphQL orders
│   │   │   ├── app_token.py            #   graphql_app: Admin tokens from the client pair
│   │   │   ├── products.py             #   shopify.admin.products_read (catalog)
│   │   │   ├── webhook.py              #   WebhookAdapter (HMAC-SHA256 verify + parse)
│   │   │   ├── normalizer.py           #   Shopify order → commerce.order.*
│   │   │   └── payloads.py             #   strict Shopify REST payload models
│   │   ├── stripe_payments/            # Stripe charges (stripe.api.charges_read)
│   │   │   ├── client.py               #   pinned-version API access, account verification
│   │   │   ├── auth.py / account.py    #   key checks, connection test, verified account
│   │   │   ├── pull.py                 #   charges backfill, then charge.* events
│   │   │   ├── normalizer.py           #   charge → commerce.order.*
│   │   │   └── products.py             #   products + prices → commerce.product.updated
│   │   └── ...                         #   future native plugins
│   └── integrations/connectors/        # LEGACY — untouched, still working
└── config/settings.py                  # AETHER_PROVIDER_RUNTIME_ENABLED=False
```

## Data flow

### Consent policy discovery

Discovery pages over verified and sync-eligible connections using only the
connection ID, tenant and catalog identity. Matching connector policies yield
a draft for tenant review. This read has no effect on lifecycle state or the
provider sync schedule.

### Raw-before-canonical pipeline

```
Provider adapter
  (pull/webhook/report/stream)
        │  RawProviderRecord (provider's own payload, untouched)
        ▼
BronzeRepository("provider_records")      ← idempotent (raw idempotency key)
        │  raw rights are resolved before insert; a denied record is never written
        │  (staging/production require the migrated durable grant schema)
        │  normalize only if the persisted row is valid / not_quarantined
        ▼
Tenant rights admission (ProviderRawRightsAdmission — the single admission gate)
  ├─ missing / denied / non-durable grant store → ProviderRawRightsDenied:
  │    nothing retained, run fails, cursor and last-success unchanged
  └─ allowed RightsDecision + active tenant_byod_data grant + valid persisted evidence
        ▼
Normalization engine (EventNormalizer.normalize)
        │  deterministic, network-free; NormalizationResult
        ▼
Event bridge
  1. consent-admitted canonical AetherEvent → typed bronze_sdk_events
     (+ Envelope-B `observation_envelope` when the adoption flag is on: source
     type connector/webhook, relationship and instance from the grant that
     admitted the raw record, its source/grant/`rdec_` refs, raw-record lineage)
     (+ `context.tenant_surface` when FEATURE_TENANT_SURFACES is on: assigned
     from the provider source account, the account record's shop domain or
     else the provider account id, in the account's live/test realm; one
     registry read per call)
  2. SDK_EVENTS_VALIDATED outbox row in the same database transaction
  3. supervised event-outbox relay → event bus when enabled
  4. per-source ingestion outcome (accepted / duplicate / rejected) →
     source_ingestion_outcomes → source reliability evaluation (Risk360
     source_trust); best effort, never fails the delivery
        ▼
Downstream consumers (analytics, outbox, intelligence)
```

The pipeline honors three invariants:

- **Idempotency.** Legacy raw keys remain readable. A v1 record is keyed by its
  connection, account and native id, so two accounts that reuse an id never
  share a record. Schema v2 raw keys include
  the verified source account, object, and source revision, so a changed
  source object is retained while a duplicate revision returns the original
  Bronze lineage ID. The typed canonical Bronze/outbox transaction deduplicates
  the event ID. Provider-specific semantic duplication still needs source
  authority and reconciliation.
- **Bronze-before-publish.** Pull and webhook ingress persist a raw record,
  then admit it to normalization only if the persisted Bronze provenance and
  quarantine statuses pass the fail-closed check below. For an admitted record,
  the bridge commits a typed canonical Bronze row
  and an outbox row atomically. A persistence failure leaves the pull cursor or
  webhook inbox receipt unadvanced. Bus delivery requires the existing
  supervised relay, and downstream projection is a separate authority.
- **Account-scoped raw keys.** A v1 raw record is keyed by connection, account
  and native id (by stream when it names no account), so two accounts of one
  tenant that reuse a native id stay two records. Rows stored earlier keep their
  key and still resolve.
- **Replay asks again.** Every replay path checks erasure, consent and source
  rights as they are now. A rights store that cannot be read raises
  `ProviderRightsAuthorityUnavailable`, and the record is retried rather than
  counted as refused.
- **Deterministic normalization.** A normalizer must not depend on wall-clock,
  randomness, or provider I/O. Dropped or invalid records remain a visible
  normalization outcome; provider-specific quarantine and repair are still
  required before a stream is promoted.
- **Source provenance.** Callers pass the persisted raw records with the
  events (`ingest_events(..., raw_records=...)`). `ProviderIngressAdapter`
  builds each event's Envelope-B from the rights admission stored on its raw
  record (`metadata.aether_rights_admission`); nothing in the event payload can
  set the relationship or rights references. An event without its raw record is
  `unclassified` and cites no rights. Selecting an account on a tenant's own
  connection creates its `organization_system` grant, export of the tenant's own data included
  (`organization_grants.py`, under a per-source claim in the shared cache so
  overlapping selections create one grant), and deleting a tenant revokes its grants and
  closes its connections (`tenant_offboarding.py`).
- **Ingress consent gate (WS-B3).** The event bridge scrubs sensitive values
  from each `AetherEvent`'s `data`/`context` in place before the durable dump
  (mandatory and unconditional — Bronze and the publish carry only scrubbed
  payloads) and runs the shared ingress decision
  (`services/api/ingestion/ingestion/validation.evaluate_ingress_decision`) per event. A
  denied event is rejected — no canonical Bronze/outbox row or publish,
  `provider_runtime_consent_blocked_total` incremented. Any already-admitted
  provider raw record remains available only while its rights/retention basis
  permits; it is not preserved indefinitely as an audit exception. The internal
  raw replay service has no public/operator authorization surface today. The
  per-subject (S) server-receipt rejection applies only when
  `PROVIDER_RUNTIME_CONSENT_ENFORCEMENT_ENABLED` is set (default True) AND the
  authoritative consent flag is on. Each mapped purpose needs a server grant.
  A missing subject cannot satisfy these checks.
  Provider raw retention and deletion remain governed separately by rights and
  data-use policy.

**Current raw-rights admission gate:** UPR resolves the provider account at
`source_id="provider-account:{connection_id}:{account_id}"`. The required
`DataRightsGrant` is tenant-scoped to the verified connection, sets
`connector_id` to the provider identity and `connector_class` to
`tenant_byod_data`, and grants tenant-lake permission. Raw payload is retained
only after an allowed, immutable `RightsDecision` is recorded; the persisted
Bronze row must also have `provenance_status=valid` and
`quarantine_status=not_quarantined` before normalization. Replay requires the
tenant-scoped decision reference and a fresh rights check. `DataRightsService`
persists canonical grants and create/revoke events through its migration-owned
tenant-scoped repository. Staging/production raw admission also checks that the
database and required schema are available, and fails closed when they are not.
Omitted use permissions default to false. This persistence change does not
enable the provider runtime or alter environment flags.

**Admission by rights-source class.** The grant's `connector_class` chooses the
retention use: `tenant_byod_data` retains to `tenant_lake`, `olympus_provider`
to `olympus_baseline` only when the grant tenant is the reserved `olympus` scope
(otherwise it is denied), and `partner_feed` to `olympus_baseline` when the grant
tenant is the reserved `olympus` scope, otherwise `tenant_lake`. Every other
class is denied. The grant's `source_relationship` is descriptive and can only
deny: an inconsistent relationship and class pairing refuses admission, and a
consistent one authorizes nothing. Legacy grants without a relationship
(`unclassified`) still admit only as `tenant_byod_data`. The source scope is
`provider-account:{connection_id}:{account_id}` for records naming an account;
accountless records resolve to `provider-stream:{connection_id}:{stream_id}`
only when the capability manifest declares that stream. The event bridge never
forwards `olympus`-scope evidence into the tenant pipeline, and a replay dry run
counts such events as not admitted; the evidence stays in raw storage for
governed replay. The revocation fence below applies to every class.
See `docs/architecture/target/source-authority.md`.

**Revocation fence.** Admission decides at one instant and Bronze is written
later. `RawProviderRecordStore` therefore holds the admitting grant
(`ProviderRawRightsAdmission.hold_grant`) across the final grant re-read, the
Bronze insert and `verify_persisted`. `DataRightsGrantRepository.revoke` takes the
same per-grant lock exclusively inside its transaction. A revocation either
committed first, so the write is refused with `grant_revoked_before_write` and
nothing is retained, or it waits until the in-flight write has committed and then
sees the row. On PostgreSQL writers take a session-level shared advisory lock and
revocation takes `pg_advisory_xact_lock`; local mode uses a per-grant asyncio
lock. A writer pins one pooled connection while it holds the lock, so concurrent
holders are capped below half of the pool size. Replay does not write new raw
rows and still requires a fresh admission.
Rows created under the earlier path remain quarantined because they have no
persisted admission evidence or referenced allowed `RightsDecision`. Replay
rejects their quarantine state and requires the original tenant-scoped decision
reference plus a fresh current-grant check. No historical-row re-admission
path exists, so operators cannot unquarantine or replay these rows manually. A
future governed path must resolve immutable decision evidence for each
unchanged Bronze row and perform a fresh rights check; it must not rewrite the
raw row to bypass replay admission. `BronzeRepository.update` rejects
post-insert changes to provider raw, source, provenance, and quarantine fields.
Its only exception appends IDs to `payload.metadata.confirmed_signal_ids`.
Quarantine does not grant an audit-retention exception: current rights and
retention rules govern preservation, deletion, and suppression. The runtime
flag remains default-off; an adapter payload or manifest cannot grant
admission.

Provider credentials use a separate secret reference. New credential writes use
opaque refs scoped to tenant, provider identity, and connection. Persisted
legacy tenant/provider refs remain resolvable for existing connections, but
new writes do not reuse or rewrite them. This credential boundary does not
grant raw-data retention rights.

Operator fleet views may enumerate credential-version **presence and lifecycle
state** across tenants (provider, tenant, environment, slot, state) to
distinguish configured-but-never-observed sources. Such inventory reads return
only safe metadata — never secret material, masked values, or connection
payloads — and are operator-gated.

## Feature flag & wiring

- `main.py` wires the UPR **conditionally**: when
  `AETHER_PROVIDER_RUNTIME_ENABLED=True`
  (`config/settings.py` `ProviderRuntimeConfig`, default **False**), the
  runtime calls `provider_registry.load_all()`, mounts the connections router
  (`/v1/provider-connections`) and the public webhook router
  (`/v1/provider-webhooks`).
- The **admin** router (`/v1/admin/kyber/provider-connections`, including the
  `/certify` route) mounts only when a second flag
  `KYBER_PROVIDER_RUNTIME_HEALTH_ENABLED` is also `True` (default **False**).
- With the flag off, no UPR route is mounted and no plugin is registered —
  the legacy system is byte-for-byte unaffected.
- Staging and production list the flag as `credential_gated`. Under route
  enforcement every mounted route must classify or startup fails
  (`ROUTE_POLICY_UNCLASSIFIED`), so `config/route_registry.yaml` classifies
  `/v1/provider-connections` (sensitive, audited), `/v1/provider-webhooks`
  (public, signature-verified) and the catalog prefixes. `/v1/integrations`
  stays the payments domain's gated prefix; its connector, connector-webhook,
  data-rights and Slack-notify surfaces classify through `known_sub_prefixes`
  while payment-rails sub-paths stay gated, so `AETHER_CONNECTORS_ENABLED` can
  boot under enforcement.
- `POST /v1/provider-connections` refuses (403
  `provider_not_available_in_environment`) a provider whose manifest does not
  mark the current environment available; existing connections keep running.
  The manifest validator only allows availability at readiness level 3 or
  higher (staging needs level 4). A level 4 or 5 claim (`sandbox_validated`,
  `partner_live`) also needs a committed live record: `certify_provider`
  fails the claim unless `config/provider_live_certification.json` holds a
  passing, version-matching record no older than 90 days, in the realm the
  claim names (`shared.integration_contracts.live_evidence`).
  `scripts/certify_provider_live.py record` writes that record by running the
  plugin's own adapters against the provider sandbox with a credential from the
  environment (validation, connection test, account discovery and selection, one
  pull page, normalization), keeping only check results, counts, event types and
  the API host. Stripe charges and products and Shopify products are recorded,
  so they are connectable in staging; production stays off until a live-mode
  record exists.
  `tests/unit/experience360/test_seeded_provider_journey.py` boots the runtime
  with staging's flags and drives a TikTok Shop connection (a provider marked
  available in the local environment; connection creation enforces availability)
  and a signed order webhook through these routes.
- Account discovery and selection give every plugin its stored credential
  (revealed server-side, never returned), so providers that resolve the account
  from credential fields, such as TikTok Shop's `shop_id`, can be connected.
- A Shopify order paid through a test gateway in a live shop is not a sale: it is
  dropped before any event is made, and named in the result. A shop connected as a
  test account is a sandbox as a whole, and its orders keep the test realm.
- Provider `commerce.order.*` deliveries are projected by the out-of-band
  `ProviderCommerceOrderProjector` into `silver_revenue_facts` with the
  provider's `commerce_order_ref` (created/updated/paid → `order_completed`,
  idempotent per order; cancelled; refunded). They emit no canonical activity:
  the storefront SDK order carrying the same `commerceOrderRef` owns it
  (ADR-C4). Provider `commerce.product.updated` deliveries write immutable
  Commerce 360 catalog revisions (one offer per variant). Provider products
  and offers are keyed `{provider}:{account}:{native_id}` (for example
  `shopify:shop:acme.myshopify.com:101`), with the native ID and account kept
  on the record, so the same native ID from two providers or two shops never
  collides. Each delivery is a product snapshot: offers it no longer lists
  are written `retired` (skipped when Shopify marks the variant list
  incomplete), and an archived product's offers are retired with it. The SDK
  `product_viewed` gap fill reports the storefront's native ID and is skipped
  when a provider product carries that native ID, and Commerce 360 reads SDK
  cart/checkout observations keyed by that native ID when exactly one provider
  product owns it. Every offer of a product is scanned for retirement, and a
  later omission re-retires an offer so a delayed older snapshot cannot revive
  it. Migration `20261123_commerce_catalog_qualified_ids` only indexes
  `data->>'native_id'`. An ordinary sync does not rebuild unchanged products
  (Bronze deduplicates the re-normalized event), so after deploying run
  `python -m value.commerce.catalog_backfill` once (or have each tenant admin
  enqueue the tenant-invocable `commerce.catalog_backfill` job through
  `POST /v1/jobs`, which touches only that tenant's catalog): it replays the stored
  `commerce.product.updated` events under qualified IDs and then removes the
  legacy native-keyed rows per tenant. Two providers emit
  them today, both recorded live and available through staging:
  `stripe.api.products_read` (a product with its prices; one offer per price)
  and `shopify.admin.products_read` (GraphQL products with variants, keyed by
  numeric id, `graphql` or `graphql_app` credential profile). Two more are
  replay-validated from recorded fixtures and stay local/integration only:
  `woocommerce.admin.products_read` (`modified_after` window, variations read
  per variable product) and `tiktok.shop.products_read` (signed product search,
  one offer per SKU). Every product stream treats a product as a mutable
  snapshot: the account (Shopify shop, WooCommerce store host, TikTok shop) keys
  the source and the snapshot checksum is the revision, so an edited price or
  title lands as a new Bronze revision while an exact re-read stays idempotent.
  Each offer revision carries the variant's price and currency, its `available`
  flag and stock quantity when the provider reports them (TikTok Shop SKU stock
  included); Commerce360 `availability_price` reads them as the snapshot's terms.
  Shopify reads every variant page of a product (up to 20 extra pages, past
  which the snapshot is marked `variants_incomplete`), WooCommerce every
  variation page (up to 20, past which the read fails retryably) and Stripe
  every price page before persisting it. A Stripe product event persists the
  current product, never the event's historical object, so an older state
  cannot replace a newer one (a deletion keeps its object). A Silver row whose
  projection had any failed projector stays in flight in the outbox ledger.
  `tests/unit/experience360/seeded_provider_journey.py`
  syncs TikTok Shop products through `POST /v1/provider-connections/{id}/sync`
  against a locally served response and asserts the provider revision keeps the
  catalog entry after a later SDK view of the same product. WooCommerce
  collection responses are bare JSON arrays; the orders pull now reads them
  (it previously parsed only objects and synced nothing). Other provider events
  stay deferred from SDK-only projections.
- **One sanctioned feature-gate change**: `/v1/provider-webhooks/` is added to
  `PUBLIC_PATH_PREFIXES` in `shared/rate_limit/feature_gate.py`. Like the
  existing `/v1/integrations/webhooks/` entry, the route is unauthenticated by
  API key and MUST self-verify inbound calls **fail-closed** inside the handler:
  a signature scheme without a configured secret, or an `endpoint_secret`
  scheme without a matching per-connection token, is DENIED with a closed 4xx
  and no "no secret ⇒ trust" path. Before verification proves connection
  ownership, the public response is a generic closed denial. Internal
  telemetry may record a bounded reason label with no tenant label; it does
  not write tenant-scoped Bronze denial rows or inbox bodies. A webhook body
  is retained only after successful verification, binding, and raw-rights
  admission. Later tenant-scoped metadata-only failure evidence is retained
  only after successful verification and binding and only if its own raw-rights
  admission succeeds; a rights denial creates no such evidence.

## How a new provider lands

1. **Build the plugin package** (`services/api/connectors/providers/<family>/`): plugin class,
   manifest (honest, §32-valid), one adapter per claimed capability, a
   deterministic normalizer, and replay fixtures.
2. **Register** it: `register_provider(plugin)` / `ProviderRegistry.register`
   runs the §32 honesty validation (`assert_plugin_honest`); startup calls
   `provider_registry.load_all()`, which discovers entry-point plugins (group
   `aether.providers`), imports `LOCAL_PLUGIN_MODULES` for local development,
   and installs legacy connectors. Registration rejects a plugin whose
   manifest overclaims or underclaims its adapters, or whose `identity().key`
   disagrees with `manifest().identity_key`.
3. **Certify** it: `certify_provider(plugin, environment=...)` returns a
   `CertificationReport`; a failed check blocks the provider (see
   [PROVIDER-CERTIFICATION](../reference/PROVIDER-CERTIFICATION.md)).
4. **Enable** it: turn on the environment / readiness it honestly earned
   (certification never upgrades readiness — the operator does).
5. **Ship**: the provider is reachable only where its manifest says it is.

## Observability

- **Health engine** produces `ProviderHealthReport` per plugin
  (`shared/integration_contracts/health.py`): reachability, last-success
  timestamps, staleness per adapter, rate-limit and retry state.
- Every `AdapterResult` carries `latency_ms`, `provider_request_id`,
  `correlation_id`, and `rate_limit` — observability without extra probes.
- Certification runs are recorded; a provider's earned readiness is auditable.
- Tenants and their agents read connection state and the health report through
  the governed reads (`GET /v1/governed-reads/sources[/{connection_id}]`), which
  never return the credential reference or configuration values.

While the Reconciled Control Plane is on (off by default),
`connectors/provider_runtime/control_plane.py` registers each connection with it,
reports the connection's state on every pass, and tests a `failed` connection again
for an approved ChangeSet. This runtime keeps the credentials and every state move.

`GET /v1/provider-connections/{connection_id}/raw-records` returns only the records
that connection delivered, as a governed read on that connection's own sources.

## Limits & follow-on

**Universal connector foundation in this branch:** manifests can declare
independently addressable streams, raw v2 records preserve account/realm/object
revisions,
and a pure length-prefixed helper encodes the proposed 160-bit logical event
ID. The helper does not verify account evidence or publish facts. Opaque
object IDs, tenant routes and the connector graph writer had no caller and are
deleted; their tables remain, and no connector writes to the graph through a route.
Shopify's GraphQL orders adapter is opt-in. Its `graphql_app` profile takes
the app's `client_id` and `client_secret` and mints short-lived Admin API
tokens with Shopify's client-credentials grant, cached in memory until a minute
before expiry and never stored. Orders are protected customer data: Shopify
refuses the Order object itself (not only customer fields) until the app has
protected customer data access, so trimming fields does not help. With that
access, a live run of the `graphql_app` profile over a recent window passed, so
`shopify.admin.orders_read` is sandbox-validated and available through staging.
`read_orders` covers the last 60 days; an unbounded backfill or an older lower
bound needs `read_all_orders` and is refused without it. The REST profiles have
no live record of their own.
Order billing and shipping addresses need the higher protected customer data
tier (address fields). The orders query asks for them, at country / province /
city only, when the connection config sets `protected_customer_data_approved:
true`; otherwise they are never requested ([LOCATION-FACTS.md](LOCATION-FACTS.md)).
These primitives do not make cutover or commerce graph projection live: both
legacy and native writers must use the route fence, provider facts need
authority/reconciliation and projection consumers, and provider replay and
external sandbox evidence must pass their own gates. The
[implementation blueprint](blueprints/universal-connector-runtime/README.md)
tracks the complete target and remaining acceptance evidence.

The tenant sync route accepts an optional `stream_ids` list (maximum 32 unique,
nonblank IDs, each at most 128 characters) in addition to `since`. It rejects
the complete selection before provider work unless every requested stream is
declared, pullable, and active; empty or omitted selection runs every active
pull stream. The API does not yet provide a durable long-backfill job request.

**Update (follow-on program, shipped):** the UPR follow-on program landed as
PR-A (shared seams + legacy SSRF hardening) → PR-B (six native provider
plugins, scheduled-worker cron, config/secret migration projections) → PR-C
(web SDK detection engine + commerce bridges) → PR-D (Kyber manifest-driven UI
+ convergence tracker + final docs). The SDK event-registry convergence merge
remains a dedicated program (tracker-only in the follow-on).

**Build status (shipped):** the six native provider plugins (WS1), the
scheduled-worker cron (WS5), config/secret migration projections (WS6), the
web SDK detection engine + commerce bridges (WS2), and the Kyber
manifest-driven UI (WS3) are all shipped in this follow-on program. SDK
event-registry convergence (WS4) remains tracker-only — its merge stays
deferred to a dedicated convergence program.

**WS8 hardening scope:** the six host-bearing legacy connectors (Shopify, Salesforce, PostHog, Jira, Zendesk, Dune) and the Braze connector now validate tenant-supplied base URLs against provider allowlists (fail-closed). Intentional consequences: self-hosted PostHog on custom domains, Salesforce instances outside `*.salesforce.com` / `*.force.com`, and explicit `:443` in URLs are now denied; Salesforce `*.lightning.force.com` and `*.my.salesforce.com` remain covered. Empty-label and resolver-IP spellings are rejected by the shared seam. WooCommerce is the one native plugin whose host is tenant-supplied (`site_url`, empty allowlist); beyond the structural gate, every live WooCommerce request resolves the host, requires every address to be public, and connects only to a validated address via `shared.security.ssrf.send_public_request`. A non-public answer is a permanent `site_url_not_public`; a host that does not resolve is a retryable `site_url_unresolved`.

- **Not built in this program**: SDK event-registry convergence only — the
  dotted `commerce.*` types stay runtime-domain (mirroring the `comms`
  precedent) until a dedicated convergence program. Every other follow-on item
  (six native plugins, scheduled-worker cron, config/secret migration
  projections, web SDK detection engine + commerce bridges
  ([SDK-COMMERCE-BRIDGES](../reference/SDK-COMMERCE-BRIDGES.md)), Kyber manifest-driven UI)
  is built.
- **Migration**: legacy connectors are exposed via `LegacyConnectorPlugin`
  today and migrate per-provider to native plugins tomorrow — never
  core-first (see [PROVIDER-MIGRATION](../operations/PROVIDER-MIGRATION.md)).

## Related docs

- [ADR-009: Universal Provider Runtime](decisions/ADR-009-universal-provider-runtime.md) — the decision record
- [PROVIDER-PLUGIN-SPEC](PROVIDER-PLUGIN-SPEC.md) — how to write a plugin
- [PROVIDER-MANIFEST-SPEC](PROVIDER-MANIFEST-SPEC.md) — the manifest + honesty invariants
- [PROVIDER-CERTIFICATION](../reference/PROVIDER-CERTIFICATION.md) — the certification harness
- [COMMERCE-EVENT-CONTRACT](../reference/COMMERCE-EVENT-CONTRACT.md) — the canonical commerce vocabulary
- [SDK-COMMERCE-BRIDGES](../reference/SDK-COMMERCE-BRIDGES.md) — the web SDK detection engine + commerce bridges (shipped)
- [PROVIDER-MIGRATION](../operations/PROVIDER-MIGRATION.md) — migrating a legacy connector
