---
title: Campaign 360 API Reference
slug: api/campaign-360
section: reference
visibility: I
audience: [dev-senior, dev-junior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 15
toc_depth: 3
source_files: [services/api/journeys/campaign/routes.py, services/api/journeys/campaign/campaign_population_links.py, services/api/journeys/campaign/exploration.py, services/api/journeys/measurement/repositories/touchpoint_repo.py, services/api/journeys/campaign/attribution_proof.py]
source_hashes:
  "services/api/journeys/campaign/attribution_proof.py": "sha256:d76c27152b955515ae4428a982f7c017f560ce14ca2c6d899c30481e3bba821f"
  "services/api/journeys/campaign/campaign_population_links.py": "sha256:7ea76b412c7aa767d4f874828083c563e35a258773889cfbda179b097f4d0456"
  "services/api/journeys/campaign/exploration.py": "sha256:d4002144cf1d138e10ca0f7e1b9118b89373e02e8d33f5ced3046ea6cc710136"
  "services/api/journeys/campaign/routes.py": "sha256:7a97ac29ecd73b138ac0311e7e5e448f0e5f56eb4d5aee33b131605db9b683ff"
  "services/api/journeys/measurement/repositories/touchpoint_repo.py": "sha256:ad080bd0f646d169da04727da3f0c29ea6f3f79f6e7d3d31be2843d350255939"
---

# Campaign 360 API Reference

> Read endpoints require a valid tenant session with `campaign:read` permission.
> Base path: `/v1/campaigns/{campaign_id}/`

---

## Authentication and permissions

| Permission | Required for |
|------------|-------------|
| `campaign:read` | All Campaign 360 endpoints including `POST /{campaign_id}/graph` |
| `campaign:manage` | `POST /{campaign_id}/population-links` |

Requests without a valid session return `401 Unauthorized`.
Requests for campaigns belonging to another tenant return `404 Not Found`
(existence is not disclosed across tenant boundaries).

---

## Rate limits

| Endpoint group | Limit |
|----------------|-------|
| `GET /{campaign_id}/graph` | 10 req/min per tenant |
| `GET /{campaign_id}/overview` | 60 req/min per tenant |
| All other Campaign 360 endpoints | 120 req/min per tenant |

Exceeded limits return `429 Too Many Requests` with a `Retry-After` header.

---

## Pagination

All list endpoints support keyset cursor pagination:

- `limit` — number of items per page (default: 50, max: 500)
- `cursor` — opaque string returned as `next_cursor` in the previous response
- Response shape: `{ data: { items: [...], pagination: { limit, next_cursor, has_more } }, status, timestamp }`

`GET /v1/campaigns` needs only `read` (members, viewers and standard keys use it,
like `GET /v1/campaigns/{campaign_id}`), and pages on the stable key `(created_at, campaign_id)`, so
campaigns created in the same instant are neither skipped nor repeated, and
filters are applied in the query rather than after it. Its `next_cursor` is
bound to the tenant and the `status` / `channel` filters it was issued for;
reusing it with different filters returns `400` (`invalid_cursor`). A legacy
timestamp-only cursor is still accepted and may repeat one row once.

> **Envelope note:** All responses are wrapped in the standard API envelope. The `data` key
> contains the payload shown in the examples below. The `status` field is `"ok"` on success
> and `timestamp` is an ISO 8601 UTC string. For brevity, the examples below show only the
> `data.items` array and `data.pagination` (or `data.next_cursor`) fields.

---

## Endpoints

### POST `/{campaign_id}/population-links`

Records an explicit link or unlink assertion for an existing same-tenant
campaign and population. Requires `campaign:manage`. The body includes
`population_id`, `event_type` (`linked` or `unlinked`),
`source_record_id`, `source_revision_id`, `source_event_id`,
`source_observed_at`, and `effective_at`. Both timestamps require
timezones. Tenant and actor come from the authenticated request; neither can
be supplied in the body. The response returns the accepted event ID and
association identifiers. A conflicting replay returns a conflict error.

### GET `/{campaign_id}/overview`

Returns reconciled campaign metrics, population funnel counts, attribution
economics, and data quality indicators.

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `time_start` | ISO 8601 datetime | — | Start of measurement window |
| `time_end` | ISO 8601 datetime | — | End of measurement window |
| `tz` | IANA timezone string | UTC | Timezone for time bucketing |
| `attribution_model` | string | `last_touch` | Attribution model to use for revenue totals |
| `attribution_run_id` | UUID | — | Pin to a specific attribution run |

**Response shape:**

```json
{
  "campaign_id": "string",
  "spend_usd": "number | null",
  "spend_state": "available | partial | unavailable",
  "unconverted_spend_records": "integer | null",
  "impressions": 0,
  "clicks": 0,
  "ctr": null,
  "cpc": null,
  "observed_count": 0,
  "resolved_count": 0,
  "engaged_count": 0,
  "converted_count": 0,
  "attributed_count": 0,
  "touchpoint_count": 0,
  "fractional_attributed_conversions": 0.0,
  "gross_attributed_revenue": 0.0,
  "net_attributed_revenue": 0.0,
  "roas": null,
  "identity_resolution_rate": null,
  "attribution_model": "last_touch",
  "attribution_run_id": null,
  "credit_state": "available | unavailable | no_matching_run",
  "credit_count": "number | null",
  "weight_reconciliation": "run counts, tolerance and state | null",
  "measurement_context": "tenant, campaign, window, timezone, model, requested_run_id, attribution_run_ids and hash",
  "total_credit_weight": "number | null",
  "data_quality": {
    "read_consistency": "repeatable_read | local",
    "connector_freshness": "unknown",
    "attribution_run_freshness": "fresh | missing | unavailable",
    "projection_lag_hours": "number (hours since newest touchpoint watermark) | null",
    "reconciliation_status": "unknown | inconsistent",
    "completeness_pct": "number 0–100 | null"
  }
}
```

The optional `web3` report supplies `sessions`, `connected_wallets`, `active_wallets`, `converting_wallets`, activation and conversion rates, costs, action counts, `volume_usd` as a decimal string, price coverage, unpriced native amounts, exclusions, network/app breakdown and reconciled routes. Its state is `available`, `partial`, `empty`, `unsupported_scope`, `window_too_large` or `unavailable`. Pinned runs and models other than last touch return `unsupported_scope`. Missing spend leaves both wallet cost fields null. The exclusion `outside_reporting_window` counts submissions whose source block falls outside the requested interval. See [Web3 campaign reporting](WEB3_CAMPAIGN_REPORTING.md) for metric definitions, source requirements and refresh instructions.

`GET /{campaign_id}/web3` returns the same report alone. `GET /{campaign_id}/web3/finance` adds what those wallets did afterwards in financial reports. The approved actions are workspace-wide and live at `/v1/campaigns/web3-policy`.

The overview uses one PostgreSQL snapshot for spend, touchpoints, credited conversions, credits and wallet activity. The in-memory adapter reports `local`. The attribution summary at `GET /{campaign_id}/attribution` accepts `start_date`, `end_date`, `tz`, `model` and `attribution_run_id` under the same rules. Date-only end bounds include the whole local day. The context distinguishes the requested run from the contributing runs. The hash identifies scope and does not freeze results across requests.

> **Spend.** A period ending at the start of the window is excluded. A point record at the start counts. When the window cuts through a spend period, spend, impressions and clicks are unavailable. No prorating is assumed. `spend_usd` sums only spend stated in the normalized currency (same currency, or a priced FX conversion). Foreign rows without a recorded rate are counted in `unconverted_spend_records` (`spend_state: partial`). Any missing USD price or failed read leaves `spend_usd`, `roas`, `cpm` and `cpc` null.

> The overview counts distinct credited conversions separately from credit rows. A run pin with no matching active credit yields `no_matching_run`. Revenue requires USD pricing. A run can split weight across several campaigns. The weight check includes all of them and uses an absolute tolerance of 0.001. Population requests accept the same `attribution_model`, `attribution_run_id` and `tz` filters. Converted population reads with a model or run filter require a matching credit.
>
> **Credits.** Attribution credits are read for the same `time_start`/`time_end` window as spend and touchpoints. When the credit read fails, `credit_state` is `unavailable`, `attributed_count` and `total_credit_weight` are `null` (never `0`) and `attribution_run_freshness` is `unavailable`.

> **`data_quality` computed fields.** `projection_lag_hours` is `now − max(touchpoint.occurred_at)` in hours (the pipeline-freshness watermark); `completeness_pct` is `observed distinct entities ÷ connector-reported reach × 100`, capped at 100. Both are `null` — never a fabricated `0` — when their inputs are absent (no touchpoints, or no connector-reported reach), and `reconciliation_status` stays `unknown` until a reconciliation signal exists.

**Errors:**
- `404` — campaign not found or belongs to another tenant
- `400` — invalid time zone or reporting interval

---

### GET `/{campaign_id}/population`

Paginated population list. Entities are classified into the requested
population tier and returned with attribution economics.

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `population` | enum | `observed` | One of: `observed`, `resolved`, `engaged`, `converted`, `attributed` |
| `group_by` | enum | — | `cluster` — group entities into cluster rows |
| `channel` | string | — | Filter to entities that had touchpoints on this channel |
| `time_start` | ISO 8601 | — | Filter touchpoints/conversions after this time |
| `time_end` | ISO 8601 | — | Filter touchpoints/conversions before this time |
| `limit` | integer | 50 | Items per page (max 500) |
| `cursor` | string | — | Pagination cursor |

**Response shape:**

```json
{
  "items": [
    {
      "entity_id": "string",
      "entity_type": "profile | cluster | anonymous",
      "cluster_id": "string | null",
      "touchpoint_count": 0,
      "conversion_count": 0,
      "attributed_revenue": 0.0,
      "attribution_credit": 0.0,
      "identity_confidence": null,
      "last_activity_at": "ISO 8601 | null",
      "channels": ["email", "paid_search"]
    }
  ],
  "pagination": { "limit": 50, "next_cursor": "string | null", "has_more": false }
}
```

---

### GET `/{campaign_id}/touchpoints`

Paginated touchpoint list for the campaign.

The backend also exposes an internal exact source-event read to Signals360:
`TouchpointRepository.list_by_source_event(tenant_id, source_event_id)` queries
the tenant-owned `silver_campaign_touchpoint_facts` rows by both keys. A
resulting campaign link is emitted only when the canonical campaign repository
resolves that ID in the same tenant. This is a projection dependency, not a
public Campaign 360 route, and it does not infer links from names or source
labels.

`TouchpointRepository.ai_referrals(tenant_id, since=, limit=)` is a second
internal read, used by `GET /v1/ai-visibility/referrals`: touchpoints already
classified `source_class='ai_referral'`, grouped by engine and landing page;
overall visitors and converters count each person once across engines.
`TouchpointRepository.ai_referred_visitors` lists each referred person with
their first AI arrival, so the AI visibility read can take conversions and
revenue from `canonical_conversions` recorded after that arrival. It adds no
Campaign 360 route.

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `channel` | string | — | Filter by channel |
| `touchpoint_type` | string | — | Filter by type (click, impression, email_open, etc.) |
| `after` | ISO 8601 | — | Touchpoints occurred after this time |
| `before` | ISO 8601 | — | Touchpoints occurred before this time |
| `limit` | integer | 50 | Items per page (max 500) |
| `cursor` | string | — | Pagination cursor |

**Response shape:**

```json
{
  "items": [
    {
      "touchpoint_id": "string",
      "touchpoint_type": "string",
      "channel": "string",
      "profile_id": "string | null",
      "cluster_id": "string | null",
      "anonymous_id": "string | null",
      "source_class": "string | null",
      "traffic_origin": "string | null",
      "economic_class": "string | null",
      "channel_family": "string | null",
      "entry_method": "string | null",
      "proof_level": "string | null",
      "evidence_conflicts": ["string"],
      "referral_mediation_type": "string | null",
      "ai_provider": "string | null",
      "ai_product": "string | null",
      "verification_level": "string | null",
      "evidence_confidence": 0.0,
      "source_classifier_version": "string | null",
      "attribution_eligible": true,
      "occurred_at": "ISO 8601"
    }
  ],
  "pagination": { "limit": 50, "next_cursor": "string | null", "has_more": false }
}
```

---

### GET `/{campaign_id}/entities`

Paginated entity list grouped by canonical entity type.

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `entity_type` | string | — | Filter by type (`profile`, `cluster`, `account`) |
| `time_start` | ISO 8601 | — | Activity window start |
| `time_end` | ISO 8601 | — | Activity window end |
| `limit` | integer | 50 | Items per page (max 500) |
| `cursor` | string | — | Pagination cursor |

**Response shape:**

```json
{
  "items": [
    {
      "entity_id": "string",
      "entity_type": "string",
      "touchpoint_count": 0,
      "conversion_count": 0,
      "attributed_revenue": 0.0,
      "channels": ["string"],
      "last_activity_at": "ISO 8601 | null"
    }
  ],
  "pagination": { "limit": 50, "next_cursor": "string | null", "has_more": false }
}
```

---

### GET `/{campaign_id}/clusters`

Cluster rollup with attribution economics for the campaign.

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `attribution_run_id` | UUID | — | Pin to a specific attribution run |
| `time_start` | ISO 8601 | — | Activity window start |
| `time_end` | ISO 8601 | — | Activity window end |
| `limit` | integer | 50 | Items per page (max 500) |
| `cursor` | string | — | Pagination cursor |

**Response shape:**

```json
{
  "items": [
    {
      "cluster_id": "string",
      "member_count": 0,
      "touchpoint_count": 0,
      "conversion_count": 0,
      "attributed_gross_revenue": 0.0,
      "attributed_net_revenue": 0.0,
      "top_channels": ["string"],
      "identity_confidence": null
    }
  ],
  "pagination": { "limit": 50, "next_cursor": "string | null", "has_more": false }
}
```

---

### GET `/{campaign_id}/journeys`

Journey versions where this campaign appears as a touchpoint source.

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `after` | ISO 8601 | — | Journeys compiled after this time |
| `before` | ISO 8601 | — | Journeys compiled before this time |
| `limit` | integer | 50 | Items per page (max 500) |
| `cursor` | string | — | Pagination cursor |

**Response shape:**

```json
{
  "items": [
    {
      "journey_id": "string",
      "journey_version": 0,
      "entity_id": "string",
      "entity_type": "string",
      "step_count": 0,
      "campaign_role": "string",
      "compiled_at": "ISO 8601"
    }
  ],
  "pagination": { "limit": 50, "next_cursor": "string | null", "has_more": false }
}
```

---

### GET `/{campaign_id}/conversions`

Conversions linked to this campaign. Returns attributed conversions by default;
pass `include_unattributed=true` to include all campaign-associated conversions:
actively credited ones, conversions whose profile or cluster touched the
campaign, and conversions owned by a canonical entity that one of the
campaign's SDK touchpoint users resolves to (the crosswalk is skipped, not
partially applied, when more than 500 distinct touchpoint users touched it).

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `cluster_id` | UUID | — | Filter to a specific cluster |
| `channel` | string | — | Filter to conversions from this channel |
| `attribution_run_id` | UUID | — | Filter to a specific attribution run |
| `creative_id` | string | — | Filter to a specific creative |
| `status` | string | — | Conversion status filter |
| `include_unattributed` | boolean | `false` | Include conversions without active credits |
| `after` | ISO 8601 | — | Conversions occurred after this time |
| `before` | ISO 8601 | — | Conversions occurred before this time |
| `limit` | integer | 50 | Items per page (max 500) |
| `cursor` | string | — | Pagination cursor |

**Response shape:**

```json
{
  "items": [
    {
      "conversion_id": "string",
      "conversion_type": "string",
      "gross_value": 0.0,
      "net_value": 0.0,
      "credit_weight": null,
      "cluster_id": "string | null",
      "channel": "string | null",
      "occurred_at": "ISO 8601"
    }
  ],
  "pagination": { "limit": 50, "next_cursor": "string | null", "has_more": false }
}
```

---

### GET `/{campaign_id}/attribution`

Returns tenant-scoped active credit totals plus dimension rollups for channel,
source class, referral mediation, AI provider/product, actor type, and journey
role. Credit rows retain verification, evidence-confidence, classifier-version,
classification-ID, and verified-referral-link provenance. The route accepts
`model`, `attribution_run_id`, `start_date` and `end_date`. A date-only `end_date` is inclusive by
normalizing it to an exclusive next-day UTC boundary. Datetimes without an
offset are interpreted as UTC.
The backend 360 read uses the exact tenant, touchpoint, and classification ID
to verify an immutable source-classification revision before projecting that
revision as a source fact. This adds no public endpoint or new attribution
credit field.

---

### POST `/{campaign_id}/graph`

Edges that only tie the campaign anchor to its population are returned with
`layer: null`, `structural: true` and no weight, and are omitted when the
request names `relationship_layers`.

Build a bounded campaign-centered graph query. Returns nodes, edges, and
truncation status when limits are hit.

**Required permission:** `campaign:read`

**Request body:**

```json
{
  "population": "observed",
  "depth": 2,
  "max_nodes": 100,
  "max_edges": 300,
  "time_range": {
    "start": "ISO 8601",
    "end": "ISO 8601"
  },
  "continuation_token": null
}
```

| Field | Type | Default | Max | Description |
|-------|------|---------|-----|-------------|
| `population` | enum | `observed` | — | Population tier to include as vertices |
| `depth` | integer | 2 | **3** | Graph traversal depth |
| `max_nodes` | integer | 100 | **500** | Hard cap on returned nodes |
| `max_edges` | integer | 300 | **1500** | Hard cap on returned edges |
| `time_range` | object | — | — | Optional time window for touchpoint/conversion edges |
| `continuation_token` | string | — | — | Resume a truncated query |

**Response shape:**

```json
{
  "nodes": [
    {
      "id": "string",
      "label": "string",
      "type": "Campaign | Entity | IdentityCluster | User"
    }
  ],
  "edges": [
    {
      "id": "string",
      "source": "string",
      "target": "string",
      "type": "string"
    }
  ],
  "node_count": 0,
  "edge_count": 0,
  "truncated": false,
  "truncation_reason": null,
  "continuation_token": null
}
```

**Errors:**
- `400` — `depth` exceeds 3
- `404` — campaign not found
- `429` — rate limit exceeded (10 req/min)
- `504` — graph query timed out (10s budget)

#### Attribution view (`view: "attribution_v1"`, opt-in)

Sending `"view": "attribution_v1"` returns the attribution graph instead of
the population graph above; requests without `view` get the unchanged legacy
response. The view walks out from one conversion (or, with no
`conversion_id`, from the campaign's credited touchpoints) and returns edges
in four directed layers: `H2H`, `H2A`, `A2H`, `A2A`.

| Field | Type | Default | Max | Description |
|-------|------|---------|-----|-------------|
| `view` | `"attribution_v1"` | — | — | Opt in to the attribution view |
| `conversion_id` | string | — | — | Explain this conversion; without it the view seeds from credited touchpoints and reports the gap `proof_chains_need_conversion` |
| `model` | string | active run | — | Attribution model |
| `depth` | integer | 3 | **3** | Hops from each seed |
| `max_nodes` / `max_edges` | integer | 200 / 600 | **500 / 1500** | Page size |
| `relationship_layers` | array | all four | — | Subset of `H2H`, `H2A`, `A2H`, `A2A` |
| `time_range` | object | — | — | Keeps edges whose `valid_from` is inside the window; a date-only `end` includes that day, as on the list and coverage routes; an unparseable value is `400` |
| `actor_roles` | array | both | — | `human`, `agent`: a link with an actor of another kind is left out |
| `channels` / `payment_states` | array | any | 20 | Keeps links that state one of these values |
| `min_confidence` | number | any | 1 | Keeps links at least this sure. Credits and subject links are ledger records and always stay |
| `focus` | string | — | — | Explain one event (a node ID), one link (`e_…`) or `campaign:{id}` |
| `continuation_token` | string | — | — | Next page; bound to tenant, rights, filters, data snapshot and the links the filters let through, not to `focus` |

The response carries `view`, `state`, `nodes`, `edges`, `credits` (the same
credit rows as the explain route), `gaps`, `layer_counts`, `actor_counts`
(`human`, `agent`), `as_of`, `snapshot`, `truncated`, `truncation_reason` and
`continuation_token`. A graph store or credit read failure returns `state:
"unavailable"` with `reason` `graph_read_failed` or `attribution_read_failed`
(never a partial count). Each credit appears as a virtual `ATTRIBUTION_CREDIT`
edge from `conversion:{id}` to its touchpoint with `counted: false`. A
credited touchpoint is a ledger row, not a graph vertex: it is shown as a
virtual `Touchpoint` node, and the person and session it was recorded against
seed the walk, linked by uncounted `TOUCHPOINT_SUBJECT` edges; a touchpoint
with neither a ledger row nor a vertex is reported as the gap
`touchpoint_unresolved`. Edges
correlated only by time window are shown with `counted: false` and never
enter a count. Since `counting: "contact_v2"` only contact between two people
or agents is counted, in the layer its two ends say (`shared/graph/edge_meaning.py`):
a device used, a page viewed, a likeness or a grant is shown with `counted: false`,
so counts are lower than before this value appeared. Actors are counted by kind: `Entity` vertices are people when
they carry `entity_type: human` or `identity_resolved`. A campaign-level
graph walks at most 200 credited touchpoints; beyond that it reports the gap
`seed_limit` and `truncation_reason: "seed_limit"` (no continuation; explain
one conversion for its full graph). The whole neighbourhood is walked under a 5000-edge ceiling
(beyond it the gap `walk_ceiling` is reported) and paged in `(type, id)`
order, so a resumed page never skips or repeats an edge. The snapshot covers
the walked edges too, so a graph that changes between pages makes the token
stale. Every page carries at least one edge, even when that edge needs more
nodes than `max_nodes`. A token minted for
different filters or rights is `403 ATTRIBUTION_CURSOR_DENIED`; a token whose
data changed underneath it is `409 ATTRIBUTION_CURSOR_STALE`.

Every link states its `channel`, `payment_state` and `confidence`, or `null` when
it does not say. A link that does not say what a filter asks for is left out and
counted in the gap `filter_not_stated`. `conversion` carries the conversion's
state and its money after refunds. Filters and `focus` choose what is shown; they
never change the `snapshot`, the credits or the money.

`focus` in the response has `kind` (`node`, `edge`, `campaign` or `missing`), the
links it mentions (`edges`), its own links in time order (`timeline`, undated
last), every shortest way from the conversion (`paths`, at most 25, then
`more_paths`), every link that points to it (`parents`, with `on_path`), its
`evidence`, the 360 that owns it (`owner`) and `stops`: where the view ends and
why (`depth`, `walk_ceiling` or `no_record`). A node that was reached but not
followed carries the same reason in `stopped`; what lies beyond it is not known
to be nothing.

---

### Attribution reader (`/{campaign_id}/attribution/...`)

One reader serves Campaign 360, the graph view, MCP and the CLI, so every
surface shows the same credit IDs, amounts, gaps, timestamps and snapshot.
All three routes require `campaign:read`, are tenant-scoped, return `404` for
an unknown campaign, and are not offered to delegated MCP sessions. A failed
read is reported as `state: "unavailable"` with a `reason`, never as zero.
Timestamps are UTC with a `Z` suffix.

#### GET `/{campaign_id}/attribution/conversions`

Conversions credited to the campaign, ordered by `(occurred_at,
conversion_id)`.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `model` | string | — | Only credits from this model |
| `start_date` / `end_date` | ISO 8601 date or datetime | — | Conversion window (`end_date` date-only is inclusive) |
| `limit` | integer | 50 | 1–200 |
| `cursor` | string | — | From `next_cursor`; bound to the campaign, model, window and snapshot |

Each row has `conversion_id`, `occurred_at`, `attribution_run_id`,
`model_type`, `campaign_weight`, `attributed_gross`, `attributed_net`,
`currency` and `monetary_state`. Amounts follow the explain rule: they are
`null` (with `currency: null`) unless the conversion has a normalized
currency, and `monetary_state` says why (`unknown`, `unpriced`, or
`unavailable` when the conversion could not be read). The
body also carries `state` (`available | empty | no_run_for_model |
unavailable`), `next_cursor` and `snapshot`. Cursor errors are `403
ATTRIBUTION_CURSOR_DENIED` and `409 ATTRIBUTION_CURSOR_STALE`.

#### GET `/{campaign_id}/attribution/conversions/{conversion_id}`

Explains one conversion from its active attribution run. Optional `model`.

```json
{
  "state": "available | unavailable",
  "reason": "null | attribution_read_failed | no_run_for_model | run_incomplete | conversion_row_missing",
  "conversion": {"conversion_id": "conv-1", "occurred_at": "2026-10-01T00:00:00Z", "state": "confirmed",
    "money": {"gross": "120.00", "net": "100.00", "refund": "20.00", "chargeback": "0.00",
              "currency": "USD", "monetary_state": "normalized"}},
  "run": {"attribution_run_id": "run-1", "model_type": "linear", "model_version": "v1",
          "completed_at": "2026-10-06T10:05:00Z"},
  "credits": [{"credit_id": "cr-1", "campaign_id": "camp-1", "channel": "email",
               "touchpoint_id": "tp-1", "touchpoint_at": "2026-10-04T09:00:00Z", "weight": "0.600000",
               "gross": "72.00", "net": "60.00", "currency": "USD", "this_campaign": true}],
  "campaign_share": {"weight": "0.600000", "gross": "72.00", "net": "60.00", "currency": "USD"},
  "unattributed_weight": "0.400000",
  "proof": {"state": "proven | not_proven | unavailable", "reason": null,
            "references": [], "chain": {}, "gaps": []},
  "gaps": [{"code": "weights_exceed_one | run_stale_to_conversion", "detail": "string"}],
  "snapshot": "string"
}
```

Conversion amounts are in the labelled `currency`: a priced foreign-currency
conversion is converted at its stored, evidenced rate (EUR 100 at 1.2 is USD
120.00), and amounts are `null` with `currency: null` when the conversion is
not normalized (`monetary_state` `unknown` or `unpriced`). Only a completed
active run (`status: complete`) is explained; any other status is
`run_incomplete`. A credited conversion whose own row is gone is
`conversion_row_missing`, not a 404: its credit still counts in the list, without
money. The run and its credits are read as one pair: if a rerun
becomes active between the two reads they are read again, so credits are
never shown under another run's model. `touchpoint_at` is the credited
touchpoint's `occurred_at` from the touchpoint ledger (UTC, `Z`), or `null`
when the ledger has no row for it.

Proof accepts a provider-identified Stripe payment intent or charge, or a
Shopify order identified by its numeric ID or Order GraphQL ID. Direct rows
use `conversion_source`. Ledger rows use the recorded payment and order
providers. A Stripe payment takes precedence over an eligible Shopify order.
An ID with an unknown provider or unsupported object type cannot establish
agent activity. The explanation retains the credited amounts and reports
`not_proven` with an `unknown_reference_type` gap when no reference qualifies.

`credits` lists every campaign's credit on the run (highest weight first),
with `this_campaign` marking this campaign's rows. `proof` is `proven` only
when a verified agent-runtime or tool-bridge link ties the payment or order to
an agent run; time-window candidates are shown as unproven
(`unproven_candidates_only`) and a task's principal is reported with
`basis: "declared"`, never as proof. `404` with `details.reason:
not_attributed_to_campaign` when the conversion has no credit for this
campaign.

#### GET `/{campaign_id}/attribution/coverage`

Spend, ROAS, conversion and proof coverage for the campaign over
`start_date`/`end_date`, with optional `model`. Spend and ROAS come from the
Campaign 360 performance projection, so the numbers match the Campaign 360
page. `roas` is withheld (`null` with a `reason`) when spend coverage is
incomplete (`spend_coverage_incomplete`), when no run exists for the model
(`no_run_for_model`) or when active credits use another model
(`active_runs_use_other_models`). `proof` counts `proven`, `not_proven` and
`unavailable` over at most 200 conversions, with a `complete` flag.

---

### Communications surfaces (v8.11.0+)

Email-aware Campaign 360 endpoints backed by `silver_comms_facts` and the
`campaign_messages` dimension (see
[Communications Intelligence Overview](../../product/comms/COMMUNICATIONS_INTELLIGENCE_OVERVIEW.md)):

| Endpoint | Returns |
|---|---|
| GET `/{campaign_id}/messages` | Per-message rollup: delivered, human-qualified clicks, replies, bounces, machine events; merged with synced message dimension rows |
| GET `/{campaign_id}/messages/{external_message_id}` | Message detail: dimension record, engagement stats, link rollup |
| GET `/{campaign_id}/links` | Link performance: human-qualified clicks and unique clickers per link |
| GET `/{campaign_id}/comms-population` | Recipient population with communication stages (attempted → delivered → engaged → replied) and composable flag filters (`bounced`, `complained`, `unsubscribed`, `suppressed`, `human_qualified`); alias-keyed rows with Profile360 links |
| GET `/{campaign_id}/comms-funnel` | Email funnel in two modes — `provider_reported` (every provider event) and `human_qualified` (suspected machine activity and automated replies excluded) — plus delivery detail (bounces, complaints, unsubscribes, suppressions), quality (machine-event rate), and governed `*_rate_result` objects |

Each communication rate is registry-governed. The legacy scalar fields
(`open_rate`, `click_rate`, `reply_rate`, and `machine_event_rate`) are
nullable and mirror the corresponding result's `value`. Each
`*_rate_result` and entry in `measurement_integrity` has this shape:

```json
{
  "metric_name": "email_open_rate",
  "metric_version": "1",
  "value": null,
  "value_state": "observed | insufficient_sample | missing",
  "unit": "ratio",
  "sufficiency": {
    "sufficient": false,
    "observations": 4,
    "minimum_observations": 20
  },
  "uncertainty": null,
  "lineage": {
    "source": "comms_facts",
    "tenant_id": "string",
    "campaign_id": "string",
    "denominator": "delivered"
  }
}
```

When the governed minimum sample is not met, `value` and the matching legacy
scalar are `null`; consumers must use `value_state` and `sufficiency`
instead of interpreting the absence as zero. Sufficient rates include a Wilson
interval in `uncertainty`.

---

## Error contract

All errors use this envelope:

```json
{
  "error": {
    "code": "string",
    "message": "string",
    "detail": {}
  }
}
```

| HTTP status | `error.code` | When |
|-------------|--------------|------|
| 400 | `invalid_request` | Bad parameters (depth > 3, invalid enum, etc.) |
| 401 | `unauthenticated` | Missing or expired session |
| 403 | `forbidden` | Insufficient permission |
| 404 | `not_found` | Campaign not found or cross-tenant |
| 422 | `validation_error` | Request body fails schema validation |
| 429 | `rate_limited` | Too many requests |
| 504 | `timeout` | Graph query exceeded 10s budget |


---

## Campaign Registry API (v8.11.0+)

The Campaign Registry API is a separate API surface introduced in v8.11.0 for managing canonical campaign identities, external references, aliases, campaign sources, and mapping review. It lives at `/v1/campaigns` (list/create), `/v1/campaign-sources`, `/v1/mapping-review`, and `/v1/campaign-quality`. These endpoints use the same permission model (`campaign:read` for queries, `campaign:manage` for mutations) and error envelope as the Campaign 360 API above.

See `docs/product/campaign/CAMPAIGN_INTELLIGENCE_OVERVIEW.md` and `docs/product/campaign/CAMPAIGN_REGISTRY_ARCHITECTURE.md` for the full contract.

### Advertising connect flow (WS-2, additive)

The ad-platform connect surface is served from the same `/v1/campaign-sources`
router, additive to the legacy `POST /v1/campaign-sources` create. Orchestration
lives in `services/api/journeys/campaign/ad_source_links.py`; ambiguous campaign resolution
after a source is anchored stays in the `/v1/mapping-review` surface.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | `/v1/campaign-sources/overview` | `campaign:read` | Redacted read model of every connected source — never returns `config`; projects account id, `secret_configured`, health/sync state |
| GET | `/v1/campaign-sources/ad-options` | `campaign:read` | Connectable ad platforms with catalog credential-field shape + already-connected state |
| POST | `/v1/campaign-sources/connect` | `campaign:manage` | Idempotent connect (one active source per tenant/family); rejects incomplete credential sets and unbacked platforms |
| POST | `/v1/campaign-sources/{connector_id}/test` | `campaign:manage` | Live credential probe via the connector's own `validate_credentials`/`health_check` — never persisted |
| POST | `/v1/campaign-sources/{connector_id}/account` | `campaign:manage` | Explicit single-account selection; rotates the source to the new account (archive + fresh active row carrying credentials) |
| POST | `/v1/campaign-sources/{connector_id}/disable` | `campaign:manage` | Disable a source (stops scheduling; row stays as history) |
| POST | `/v1/campaign-sources/{connector_id}/enable` | `campaign:manage` | Re-enable a source; refused when another active row exists for the same ad family |
| POST | `/v1/campaign-sources/{connector_id}/reconnect` | `campaign:manage` | In-place re-credential of a degraded/failed/stale, disabled, or secret-missing source — replaces the stored single-account credential set on the SAME row and resets health/error state to the never-synced baseline (connector id + sync history preserved). `404` unknown connector; `409` while the row is active and healthy; `400` partial credential set or non-ad source |

`connect` accepts `{platform, name?, config}` where `platform` may be a brand or
alias (e.g. `twitter` → `x_ads`) and `config` must be a complete credential set
for the family (secrets + the single account identifier). Errors use the same
error envelope as the rest of the registry API.

`reconnect` accepts `{secret_config}` — the same complete single-account
credential set `connect` requires — and replaces it **in place** on the named
source's existing row, so a degraded/disabled source can be re-credentialed
without archiving it. A swap resets health/error state to the never-synced
baseline and is not evidence of a healthy sync; the next sync exercises the new
credential. Errors map `400` (partial set / non-ad source), `404` (unknown
connector), and `409` (row active and healthy).
