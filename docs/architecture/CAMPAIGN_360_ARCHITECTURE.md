---
title: Campaign 360 Architecture
slug: architecture/campaign-360
section: architecture
visibility: I
audience: [architect, dev-senior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 20
toc_depth: 4
source_files: [services/api/journeys/campaign/exploration.py, services/api/journeys/campaign/routes.py, services/api/journeys/campaign/campaign_population_links.py, services/api/journeys/measurement/repositories/touchpoint_repo.py, services/api/journeys/measurement/repositories/conversion_repo.py, services/api/journeys/measurement/repositories/attribution_run_repo.py, services/api/journeys/traffic/repair.py, services/api/journeys/measurement/repositories/report_snapshot.py, services/api/journeys/measurement/repositories/spend_repo.py, services/api/journeys/campaign/attribution_proof.py]
source_hashes:
  "services/api/journeys/campaign/attribution_proof.py": "sha256:d76c27152b955515ae4428a982f7c017f560ce14ca2c6d899c30481e3bba821f"
  "services/api/journeys/campaign/campaign_population_links.py": "sha256:7ea76b412c7aa767d4f874828083c563e35a258773889cfbda179b097f4d0456"
  "services/api/journeys/campaign/exploration.py": "sha256:d4002144cf1d138e10ca0f7e1b9118b89373e02e8d33f5ced3046ea6cc710136"
  "services/api/journeys/campaign/routes.py": "sha256:8a84029361c05762ceec85530e29e0dd91cc7bcedd20adb88dbdc196b09fff73"
  "services/api/journeys/measurement/repositories/attribution_run_repo.py": "sha256:856889f8cc038721346fab50a8d20c0d18c4e43c51a1461ed8e4342767376fc9"
  "services/api/journeys/measurement/repositories/conversion_repo.py": "sha256:62f9113cc39a48067e76a7b4fb7f47f1181b212c1162921c54164e1690296f3b"
  "services/api/journeys/measurement/repositories/report_snapshot.py": "sha256:5162db730f8c09b7c9ca6c65a5331d8be65ca15a34ad878b2c99ccd94d5ede7c"
  "services/api/journeys/measurement/repositories/spend_repo.py": "sha256:5d557a8e1cfcd45b0d2507bd950d76766fafec34d297ee525d443457a4e773a3"
  "services/api/journeys/measurement/repositories/touchpoint_repo.py": "sha256:ad080bd0f646d169da04727da3f0c29ea6f3f79f6e7d3d31be2843d350255939"
  "services/api/journeys/traffic/repair.py": "sha256:309a31315d07945083aa693341cff37b4fe5cefbc71592925c38ad818acfab68"
---

# Campaign 360 Architecture

> Single-page architecture reference for the Campaign 360 exploration surface:
> a drill-down path from any campaign through macro performance → population →
> clusters → entities → journeys → conversions → attribution → graph.

---

## 1. Overview

Campaign 360 is the canonical operator and tenant surface for inspecting a
campaign across every measurement dimension. It is served by a dedicated
`CampaignPopulationExplorer` service that orchestrates reads across the five
existing measurement repositories without performing any attribution
calculations itself.

```
Campaign 360 page
    │
    ├── Overview tab      ← CampaignPopulationExplorer.get_overview()
    ├── Population tab    ← CampaignPopulationExplorer.get_population()
    ├── Clusters tab      ← AttributionRunRepository.campaign_cluster_rollup()
    ├── Entities tab      ← CampaignPopulationExplorer.get_entities()
    ├── Journeys tab      ← CampaignPopulationExplorer.get_journeys()
    ├── Conversions tab   ← ConversionRepository.list_by_campaign()
    ├── Attribution tab   ← AttributionRunRepository.campaign_credit_summary()
    │                        (source/referral dimensions + evidence provenance)
    ├── Graph tab         ← CampaignPopulationExplorer.get_graph_anchor()
    └── Quality tab       ← CampaignPopulationExplorer.get_overview() (data_quality field)
```

---

## 2. Population Semantics

The Campaign 360 population model defines five cumulative stages of the
identity funnel. An entity may appear in each stage it reaches; the API returns
the selected stage's population rather than assigning each entity to only one
stage.

| Population | Definition | Data source |
|------------|------------|-------------|
| `observed` | Any entity that generated at least one campaign touchpoint | `silver_campaign_touchpoint_facts` |
| `resolved` | Observed entities with a non-null `profile_id` or `cluster_id` | `silver_campaign_touchpoint_facts` (identity join) |
| `engaged` | Resolved entities with at least one interaction touchpoint (click, open, reply, visit — not impression-only). Email engagement touchpoints (`email_open`, `email_click`, `email_reply`) are created only for human-qualified activity: suspected machine events and automated replies never become engagement touchpoints (ADR-C8) | `silver_campaign_touchpoint_facts` WHERE touchpoint_type NOT IN ('impression', 'viewable_impression', 'ad_exposure', 'email_delivery', 'push_presentation') |
| `converted` | Entities with at least one canonical conversion linked to this campaign | `canonical_conversions` (reverse lookup via touchpoint profile match; touchpoints carry the SDK user id, so a canonical conversion also links when that SDK user id resolves to its canonical entity) |
| `attributed` | Entities with at least one active attribution credit for this campaign | `attribution_credits` JOIN `attribution_runs` WHERE is_active=TRUE |

The touchpoint-based populations above are complemented by the comms-specific
recipient population (`GET /{campaign_id}/comms-population`): alias-keyed
recipients with the highest reached communication stage
(attempted → delivered → engaged → replied) and delivery flags, derived from
`silver_comms_facts` — machine-classified engagement never advances a stage.

Communication funnel rates are computed through the shared measurement registry,
not as ad hoc divisions. Every rate carries a versioned metric name, value state,
sample sufficiency, Wilson uncertainty (when observed), and source lineage. The
legacy scalar rate mirrors the governed value and is nullable; insufficient or
missing samples are therefore withheld rather than presented as zero. The Aether
tenant surface renders the state and does not reveal a numeric rate until the
registry minimum is met.

### Reconciliation invariants

Touchpoint counts follow `engaged ≤ resolved ≤ observed`. A clamp reports
`inconsistent`. The lower funnel counts distinct conversion events linked
by the selected active credits, so one person can contribute several
conversions. The overview derives its breakdown, gross, net and fractional
conversion totals from one credit read. An empty run selection is explicit.

The reporting context includes the tenant, campaign, timezone, half-open UTC
interval, attribution model, requested run and contributing run IDs. PostgreSQL
holds one read-only repeatable-read transaction across spend, population and
credit queries. Savepoints isolate recoverable query failures. The touchpoint
aggregate also reads the latest non-deleted campaign observation across all
dates for the freshness indicator. Local memory has no database transaction.
Separate HTTP requests can see different revisions. Spend and exposures describe
the campaign interval. The run filter applies to credited events. The
`weight_reconciliation` result checks each selected run's total across
campaigns to within 0.001 of one. Missing weights leave the check unknown.
This checks allocation and does not attest provider reconciliation.

---

## 3. Data Source Strategy

| Data type | Primary store | Fallback (local/test) |
|-----------|---------------|-----------------------|
| Touchpoints | PostgreSQL `silver_campaign_touchpoint_facts` | `_local_store` dict in `touchpoint_repo.py` |
| Conversions | PostgreSQL `canonical_conversions` | `_local_store` dict in `conversion_repo.py` |
| Attribution credits | PostgreSQL `attribution_credits` + `attribution_runs` (tenant-qualified active-run joins, immutable config snapshots, source/referral dimensions) | `_local_credits` list in `attribution_run_repo.py` |
| Spend | PostgreSQL `spend_records` | `_local_spend` dict in `spend_repo.py` |
| Journeys | PostgreSQL `journey_versions` | `_local_journeys` dict in `journey_repo.py` |

Explicit campaign-to-population associations are recorded separately as
append-only `campaign_population_link_events`, after exact same-tenant
campaign and population validation. Current reads choose the latest event per
population whose effective time has arrived; future-effective links do not
hide the current association. These links do not establish cluster membership
or syndicate topology. Journey attribution credit reads join a completed,
active run by exact tenant, journey ID, and journey version and remain bounded.

The explorer never reads directly from ClickHouse gold tables. Those are used
by the Journey Explorer and Attribution Studio pages separately for aggregate
analytics. Campaign 360 reads from the PostgreSQL canonical layer for
entity-level drill-down.

`ConversionRepository` also provides exact tenant/account and tenant/agent
reads for the Account360 and Agent360 projections. These are separate subject
lookups: they do not infer a campaign association, replace the campaign
touchpoint join, or change the campaign-scoped `list_by_campaign()` path.

Signals360 uses a separate event-to-campaign read through
`TouchpointRepository.list_by_source_event(tenant_id, source_event_id)`. The
query requires both exact keys. A touchpoint's campaign ID is exposed only
after `CampaignRegistryRepository.get_by_id()` resolves that exact ID for the same
tenant. This projection read does not infer links from campaign names, source
labels, or external IDs; malformed, unresolved, cross-tenant, and truncated
results keep the slot partial or degraded. It does not add a public Campaign
360 endpoint.

AI visibility (WO-16) reads AI-referred traffic through
`TouchpointRepository.ai_referrals(tenant_id, since=, limit=)`: the tenant's
touchpoints already classified `source_class='ai_referral'`, grouped by engine
and landing page with visitor, converter, conversion and revenue totals (the
overall visitor and converter totals count each person once across engines).
`TouchpointRepository.ai_referred_visitors(tenant_id, since=, limit=)` returns
one row per referred person (profile and cluster ids, first AI arrival, and
touchpoint-flagged conversions). Conversions and revenue are then read from
`canonical_conversions` for that person after their first AI arrival and
credited to that arrival's engine; touchpoint flags count only for people with
no canonical conversion. It reads the existing classification only and adds no
Campaign 360 endpoint.

Source classification is evidence carried through the canonical touchpoint,
journey step, attribution credit, and Campaign 360 read models. Campaign 360
does not reclassify traffic. It groups persisted credits by source class,
mediation type, AI provider/product, actor type, and journey role, and retains
the classifier version and verification provenance used by the run. A repair
creates a new classification revision and recomputed attribution run linked to
the prior run; it does not mutate historical credit evidence in place.
The backend Campaign360 projection now checks an exact tenant, touchpoint, and
classification ID against the immutable revision store before treating that
revision as a source fact. It compares the current pointer's class, classifier
version, and time, and keeps campaign registry source provenance unresolved.

**Automatic attribution and generic conversions.** Writing a canonical
conversion queues `attribution.conversion_run` on the durable jobs plane
(idempotent per conversion deduplication key and source event; kill switch
`ATTRIBUTION_AUTO_ON_CONVERSION_ENABLED`), so credits no longer wait for
`POST /v1/attribution/runs`. The generic SDK `conversion` event projects into
`canonical_conversions` at client-observed authority (50), below commerce
webhooks such as `order_completed` (90).

**Money in credit rollups.** `canonical_conversions` keeps the native amount
and currency; `exchange_rate` is a real recorded rate (with
`provenance.fx_conversion`), exactly `1.0` for same-currency rows, or **NULL**
when no rate is known (unconverted). Attribution credits and runs carry revenue
in the conversion's normalized currency (USD): `native × exchange_rate`, and
NULL for an unconverted conversion. Campaign revenue totals, the cluster
rollup, and referral rollups therefore sum a single currency; unconverted
credits are counted in `unconverted_credit_count` and the overview withholds incomplete revenue (the summary's
`data_quality` becomes `partial`). The canonical row for a dedup key is owned
by the greatest `(authority_rank, occurred_at, source_event_id)` source record,
so it does not depend on arrival order (Silver conversions are written through
`ConversionRepository`, not the generic first-write-wins insert). The winner
also carries ownership: when it names a `profile_id` (a provider-confirmed order
resolves the canonical buyer), that replaces the profile an earlier client
report carried; a winner with no profile keeps the existing one. When the
order ledger later stops confirming a purchase it confirmed (for example an
order revision puts it in `amount_conflict`), the commerce conversion producer
marks its own row `unconfirmed` (`ConversionRepository.mark_unconfirmed`,
attribution-ineligible), deactivates the conversion's active attribution runs
(campaign credit summaries read only active runs), and marks the outcome-truth
rows it wrote `superseded`; readers count only `confirmed`/`adjusted`. A later
confirming pass restores the row: `attribution_eligible` follows the winning
source in the merge (never for a `privacy_tombstoned` row), and attribution is
queued again. A client or webhook report the ledger did not write is never withdrawn.
A privacy tombstone is terminal: a replayed winning record never restores the
status, eligibility or erased identity fields. Each pass also supersedes the
conversion's campaign-scoped outcome rows for campaigns that no longer justify
one (the order names none, or more than one, canonical campaign).

**Money in spend totals.** `spend_records` follows the same rule as
conversions: `exchange_rate` is a recorded rate with `provenance.fx_conversion`,
exactly `1.0` for same-currency rows, or **NULL** when no rate is known
(migration `20261201` drops the old `1.0` default). Campaign spend sums only
rows it can state in the normalized currency (`normalized_spend_amount`: same
currency, or a priced conversion whose rate matches). The overview reports
`spend_state` (`available`, `partial` with `unconverted_spend_records`, or
`unavailable`); `spend_usd` is `null` when spend cannot be read or no row
converts, and `roas`, `cpm` and `cpc` are then `null`, never computed from 0.

**Identity confidence in credits.** Attribution excludes a touchpoint only when a
server-derived identity score is known and below the configured minimum. A
client-sent `identityConfidence` never admits or excludes (that score is used only
when `AETHER_SUBJECT_HINTS_ONLY_ENABLED` is on, where the client sends hints, not
scores). A touchpoint with unknown identity is kept and its credit carries
`identity_confidence: null`. Campaign summaries report
`identity_verified_conversions` and `identity_unverified_conversions` separately; they
add up to `total_attributed_conversions`.

### Ad-platform source connect (WS-2, additive)

The Campaign Sources page's advertising connect flow is additive to this
architecture and does not change the explorer's read repos. It is orchestrated
by `services/api/journeys/campaign/ad_source_links.py` over the canonical
`measurement_connectors` store — the same rows the measurement ad connectors
read at sync time. Connect is idempotent (one *active* source per
tenant/family) and requires a complete credential set at store time — first
connect never overwrites a stored config. Account selection remains an explicit
rotation (archive + fresh active row carrying the credentials forward). A
degraded/failed/stale, disabled, or secret-missing source instead has a separate
in-place re-credential path, `POST /v1/campaign-sources/{connector_id}/reconnect`,
which replaces the stored credential set on the SAME row and resets its
health/error state to the never-synced baseline (refused with `409` while the
row is active and healthy; a credential swap is not evidence of a healthy sync).
Read models are redacted: `config` is never returned. The endpoints hang off the same
`/v1/campaign-sources` router used by the registry API; ambiguous campaign
resolution (mapping an external provider campaign to a canonical Aether
campaign) stays in the `/v1/mapping-review` surface, which is unchanged.

---

### Wallet measurement

The overview reads [wallet measures](../reference/api/WEB3_CAMPAIGN_REPORTING.md)
from canonical activity, eligible clicks and stored receipt evidence. The
receipt job reads provider data separately. Aether shows the network and app
breakdown, matched transfers, acquisition costs and missing prices. Kyber
shows price coverage and excluded actions. Neither surface adds transfer
principal to revenue. The async Silver dispatcher awaits the Web3
activity write so a failed insert leaves the event eligible for replay.
A missing spend record leaves the wallet acquisition costs undefined.

## 4. Query Budget Policy

Graph queries are the most expensive operation in Campaign 360. The explorer
enforces hard limits at the service layer (not just the route layer):

| Parameter | Default | Maximum | Enforcement |
|-----------|---------|---------|-------------|
| `depth` | 2 | 3 | `ValueError` if exceeded |
| `max_nodes` | 100 | 500 | Capped by explorer, not rejected |
| `max_edges` | 300 | 1500 | Capped by explorer, not rejected |
| Timeout | — | 10s | `asyncio.wait_for` in `get_graph_anchor()` |

When `max_nodes` or `max_edges` is hit, the response includes:
- `truncated: true`
- `truncation_reason: "node_limit"` or `"edge_limit"`
- `continuation_token` (opaque cursor for the next page)

Rate limits are enforced at the route layer (not the explorer):
- Graph endpoint: 10 req/min per tenant
- Overview endpoint: 60 req/min per tenant

---

## 5. Graph Architecture

### Vertex types used as anchors

Campaign 360 uses two existing vertex types from `shared/graph/graph.py`:

| Vertex type | When used |
|-------------|-----------|
| `VertexType.CAMPAIGN` ("Campaign") | Primary anchor for all campaign graph queries |
| `VertexType.AD_CAMPAIGN` ("AdCampaign") | Paid-media hierarchy variant (when campaign type is "paid") |

No new vertex types were added. The graph is built at query time by expanding
from the campaign anchor through existing relationship edges in the graph store.

### Edge traversal strategy

The graph expands outward from the campaign anchor using BFS up to the
configured `depth`. At each hop, the explorer loads related vertices from the
following relationship layers (in priority order):

1. `CAMPAIGN → ENTITY` (direct touchpoint relationships)
2. `CAMPAIGN → IDENTITY_CLUSTER` (cluster-level attribution)
3. `ENTITY → IDENTITY_CLUSTER` (cluster membership)
4. `IDENTITY_CLUSTER → IDENTITY_CLUSTER` (cross-cluster resolution)

Only edges that exist in the local or PostgreSQL graph store are returned.
Phantom edges (edges implied by touchpoint data but not yet persisted to the
graph) are not synthesized.

Structural edges that tie the campaign anchor to its population carry
`"layer": null` and `"structural": true` with no weight: they are not an
observed relationship layer (no human-to-human or other relationship is
implied). When a request names `relationship_layers` (top level or under
`filters`), structural edges are omitted so only edges of the requested layers
are returned.

### Attribution reader and the `attribution_v1` view

One reader (`journeys/campaign/attribution_reader.py`) answers "why did this
campaign get credit for this conversion" for every surface: the Influence tab
drill-down, the graph page's campaign overlay, the
`/{campaign_id}/attribution/...` routes, MCP and the CLI. It reads the active
attribution run and its credits, and takes spend and ROAS from the Campaign 360
performance projection, so coverage uses the same spend-completeness and
currency rules as the Campaign 360 page. A failed read is `unavailable`, never
zero, and timestamps are printed in one UTC form.

On a restatement, the winning source supplies the canonical order, payment
and external conversion IDs together with its provenance. The canonical
conversion ID survives. For direct records the conversion source identifies
the provider. For commerce-ledger records the provider comes from provenance,
and the Shopify order ID is the external conversion ID. A payment reference
requires a Stripe payment intent or charge. A Shopify order reference accepts
a numeric ID or an Order GraphQL ID. Other Stripe objects and Shopify object
types cannot establish a payment or order.

Agent proof (`attribution_proof.py`) maps a conversion's Stripe payment or
Shopify order to the correlation engine's verified system-of-record binding
and walks its merged chain. A conversion is `proven` only when that chain
reaches an agent-runtime or tool-bridge observation; time-window candidates
are shown and never counted, and a task's principal is declared, not proof.

`attribution_focus.py` filters the walked links and explains one event of the view
(its order, its ways from the conversion, its other possible sources and where the
view stops) from the same snapshot, so no filter or selection changes a count of
the run or an amount.

The opt-in `attribution_v1` graph view (`attribution_graph.py`) seeds from the
conversion, its credited touchpoints and the proof chain's action records,
walks up to three hops through tenant-visible edges, and classifies each edge
into the H2H, H2A, A2H or A2A layer. Credits are virtual
`ATTRIBUTION_CREDIT` edges with `counted: false`. A credited touchpoint is a
Silver ledger row, not a vertex: the view reads it back through
`TouchpointRepository.get`, shows it as a virtual `Touchpoint` node, and seeds
the walk from the person and session the row was projected onto (uncounted
`TOUCHPOINT_SUBJECT` edges). The walk is done whole under
a 5000-edge ceiling and paged in a stable order; list and graph cursors are
bound to tenant, rights, filters and a data snapshot (`attribution_cursor.py`),
so a cursor replayed under other filters is refused (403) and one whose data
changed, including the walked edges, is stale (409).

The overview reads credits for its own time window, the same window as spend
and touchpoints, and reports `credit_state`. Campaign credit summaries carry
the conversion's `occurred_at` (`conversion_occurred_at`), so the reader
orders and windows conversions without a per-conversion lookup; list amounts
follow the same normalized-currency rule as explain. One window rule
(`attribution_boundary`: a date-only end includes that day) serves the legacy
attribution route, the overview's credit read, the reader routes and the graph view, and a graph or credit
store failure in the view is `unavailable`, never a partial graph.

---

## 6. Security and Tenant Isolation

Every method on `CampaignPopulationExplorer` accepts `tenant_id` as the first
argument and propagates it to every repository call. The explorer never accepts
a raw campaign ID without also passing the tenant ID to the underlying repo —
there is no method signature that takes only a campaign ID.

At the route layer, every endpoint verifies:
```python
campaign.tenant_id == request.tenant.tenant_id
```
before delegating to the explorer. Cross-tenant access returns HTTP 404
(not 403) to avoid leaking the existence of campaigns in other tenants.

Audit events are emitted for:
- Graph queries (`POST /{campaign_id}/graph`)
- Large population requests (> 1000 rows)

---

## 7. Frontend Surface

### Kyber (operator)

- Page: `apps/kyber-web/src/pages/measurement/campaign-360-page.tsx`
- Route: `/measurement/campaigns/:campaignId`
- Hooks: `apps/kyber-web/src/features/measurement/use-campaign-360.ts`
- Tab components: `apps/kyber-web/src/features/measurement/campaign360/`
- URL state: `?tab=overview&population=observed&start=&end=&attribution_model=`
- Operator-only tabs: Quality, Attribution diagnostics

### Aether (tenant)

- Page: `apps/aether-web/src/pages/campaigns/campaign-360-page.tsx`
- Route: `/campaigns/:id`
- Hooks: `apps/aether-web/src/features/campaigns/use-campaign-360.ts`
- Same tab structure as Kyber, minus operator diagnostics
- With the `attribution_graph_v1` flag on, the Influence (attribution) tab adds
  a conversion drill-down (`features/campaigns/attribution-drilldown.tsx`):
  the conversion list, every credit on the run with this campaign's rows
  marked, the unattributed share, the agent proof and gaps. The selected
  conversion is kept in `?conversion=`, so Access Kit deep links open it
  directly. The graph page's campaign overlay renders the `attribution_v1`
  view (`attribution-graph-panel.tsx`): a drawing, a table and a timeline of one
  answer, filters, two links side by side, and one event explained. All of it is
  in the page address, with the names that Access Kit links use.

### Cross-feature integration

| Integration point | What was added |
|-------------------|----------------|
| Campaign Intelligence page | "Open Campaign 360 →" link per campaign row |
| Attribution Studio | `?campaign_id=` URL param pre-filters runs; "Compare in Campaign 360 →" link |
| Journey Explorer | `campaign_id` filter input |
| Conversion Explorer | `campaign_id`, `cluster_id`, `attribution_run_id`, `channel` filter inputs |

---

## 8. Testing Strategy

| Layer | File | Coverage |
|-------|------|----------|
| Unit | `tests/unit/test_campaign_population_explorer.py` | Explorer methods, reconciliation, graph budget |
| Integration | `tests/integration/test_campaign_360_api.py` | API routes, pagination, 404 cross-tenant |
| Security | `tests/security/test_campaign_360_tenant_isolation.py` | Cross-tenant isolation |
| E2E (flow) | `tests/e2e/test_campaign_360_flow.py` | Full A/B/C scenarios |
| E2E (paid media) | `tests/e2e/test_paid_media_ecommerce_flow.py` | Full paid-media journey with Campaign 360 verification |

## Monetary consistency

Spend and conversion writers round positive FX rates to the eight decimal
places stored in PostgreSQL. Cross-currency reads require matching finite,
positive rate evidence. When present, quote and base identify the native and
reporting currency respectively. A missing price leaves the normalized value
unavailable. Native totals stay separate by currency.
