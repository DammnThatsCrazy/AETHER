---
title: Campaign Registry Architecture
slug: campaign/campaign-registry-architecture
section: architecture
visibility: I
audience: [dev-senior, architect]
status: experimental
since_version: 0.1.0
source_files: [services/api/journeys/campaign/registry.py, services/api/journeys/campaign/repository.py, services/api/alembic/versions/20260627_campaign_registry.py]
source_hashes:
  "services/api/alembic/versions/20260627_campaign_registry.py": "sha256:0e241e5ddb71cf5843ae307ee6c3cb5f5bc2d6d10d0a0f268c5e9c9df36af7d1"
  "services/api/journeys/campaign/registry.py": "sha256:265c863bbc9752efb8874c4a34a2c651dbb18d275c29510bb2d52dbeaad908b0"
  "services/api/journeys/campaign/repository.py": "sha256:e690198d7d7fd08ed94e8b4b85d55d76ed0569d2fc5939b938378a46e9be283c"
---

# Campaign Registry Architecture

## Database schema

### `campaigns`

Primary registry of all known campaigns. One row per canonical campaign regardless of how many external platforms reference it.

Tenant-created campaigns (`POST /v1/campaigns`) are written here as Custom
Campaigns (`origin = custom`, UTM parameters under `properties.utm_params`), so
Campaign 360, Value 360, Signals 360 and attribution resolve them like provider
campaigns. Deleting one archives the row (`archived_at`) instead of removing it.

| Column | Type | Notes |
|---|---|---|
| `campaign_id` | UUID PK | Canonical Aether identifier — never a provider ID |
| `tenant_id` | TEXT | Tenant owner |
| `name` | TEXT | Display name (may change; UUID is stable) |
| `status` | TEXT | active / paused / archived |
| `channel` | TEXT | email / paid_search / paid_social / etc. |
| `origin` | TEXT | external / custom / discovered |
| `primary_platform` | TEXT | Canonical platform name |
| `source_connector_id` | TEXT | Originating connector |
| `sync_status` | TEXT | not_synced / synced / stale |
| `properties` | JSONB | Provider-specific metadata |

### `campaign_external_refs`

One row per (tenant, platform, account, external_campaign_id) tuple. The `UNIQUE` constraint guarantees idempotent upserts.

| Column | Type | Notes |
|---|---|---|
| `external_ref_id` | UUID PK | |
| `campaign_id` | UUID FK → campaigns | Canonical UUID |
| `platform` | TEXT | Normalized platform name |
| `external_account_id` | TEXT | Provider account/customer ID |
| `external_campaign_id` | TEXT | Provider campaign ID (never used as campaign_id) |
| `external_campaign_name` | TEXT | Name from provider API |
| `raw_metadata` | JSONB | Full provider campaign object snapshot |

### `campaign_aliases`

Maps lookup keys to canonical campaign UUIDs. Powers resolver priority steps 3–5.

| Column | Type | Notes |
|---|---|---|
| `alias_id` | UUID PK | |
| `campaign_id` | UUID FK → campaigns | |
| `alias_type` | TEXT | utm_id / utm_campaign / composite |
| `alias_value_normalized` | TEXT | Lowercased, URL-decoded |
| `valid_until` | TIMESTAMPTZ | NULL = active |

Unique constraint: `(tenant_id, alias_type, alias_value_normalized)` WHERE `valid_until IS NULL`. Ensures one active alias per value per type per tenant.

### `campaign_resolution_reviews`

Queue of unresolved/ambiguous evidence awaiting human mapping.

| Column | Type | Notes |
|---|---|---|
| `review_id` | UUID PK | |
| `status` | TEXT | open / resolved / ignored |
| `evidence` | JSONB | Raw resolution input |
| `evidence_hash` | TEXT | SHA-256 for deduplication |
| `observed_count` | INTEGER | Incremented on each recurrence |
| `resolved_campaign_id` | UUID FK → campaigns | Set when resolved |
| `resolved_by` | TEXT | Operator identity |

Unique constraint: `(tenant_id, evidence_hash, status='open')` prevents duplicate open reviews.

### Fact table additions

| Table | New columns |
|---|---|
| `spend_records` | `external_campaign_id`, `external_account_id`, `campaign_resolution_status`, `campaign_resolution_method`, `campaign_resolution_version` |
| `silver_campaign_touchpoint_facts` | Same + `campaign_resolution_confidence` (NUMERIC 5,4) |
| `attribution_credits` | `external_campaign_id`, `campaign_resolution_method` |

## Invariants

1. `campaign_id` in any resolved measurement fact is always a valid Aether UUID owned by the authenticated tenant.
2. `external_campaign_id` always stores the provider's text identifier separately.
3. The resolver never fuzzy-matches campaign names.
4. The resolver never resolves across tenants.
5. A canonical UUID from an external source is always validated against tenant ownership before use.
6. Production never uses in-memory fallback stores for registry or resolver. This is enforced in code, not convention: `_require_pool` in `services/api/journeys/campaign/repository.py` raises when no pool is available outside the pool-optional environments (`local`/`dev`/`test`), so a misconfigured production process fails at the read/write rather than silently minting transient campaign identity in memory. The check lives in the shared `_acquire_pool` path, so no repository method can reach a local store without passing it.
7. Raw evidence is never discarded after resolution failure.
8. Every manual mapping mutation is permission-gated and audited.
9. External campaign rename retains the Aether UUID.
10. External archive retains all historical measurement data.
11. Campaign listing pages on the stable key `(created_at, campaign_id)` with status and channel filters applied in the query, in both the PostgreSQL and local stores, so equal timestamps neither skip nor repeat a campaign.

## Legacy campaign store

Tenant-created campaigns are canonical registry rows; the campaign routes no
longer read the legacy JSONB `CampaignRepository` store. Run
`cd services/api && python -m journeys.campaign.legacy_migration [--tenant T]`
to copy legacy rows into the registry (origin `custom`, `utm_params` kept, a
UUID legacy id kept as the canonical id, any other id recorded as
`properties.legacy_campaign_id`). It is idempotent, never deletes legacy rows,
and reports `verified: true` only when every legacy row is present afterwards.
On a database whose `campaigns` table is already the columnar registry (no
`data` column), there is no legacy store left: it reports nothing to migrate
instead of reading the registry as JSONB.
The deploy-time migration task runs it after `alembic upgrade head` and fails
unless the run is verified. Every former reader of the legacy store (campaign
routes, command center, Noesis, semantic subject resolution, analytics, mobile
projections, demo seed) now reads the registry through
`journeys.campaign.registry_reader`: `registry_campaign_view` presents a
registry row in the campaign API's shape, and `CampaignRegistryReader` keeps the
small repository contract those readers used. It hides archived campaigns, and
its `delete` archives rather than removes, so touchpoints, conversions and
attribution keep resolving the campaign. Re-inserting an archived campaign's id
for the same tenant (the demo seed's seed → reset → seed) restores the row
(`CampaignRegistryRepository.restore` clears `archived_at`) instead of inserting
over its primary key; another tenant's id is refused. A lookup by id without a tenant reports
the owning tenant so the caller enforces scope.
