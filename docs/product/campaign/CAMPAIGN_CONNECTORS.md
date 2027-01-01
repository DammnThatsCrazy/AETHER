---
title: Campaign Source Connectors
slug: campaign/campaign-connectors
section: reference
visibility: I
audience: [dev-senior, ops]
status: experimental
since_version: 0.1.0
source_files: [services/api/journeys/measurement/connectors/google_ads.py, services/api/journeys/measurement/connectors/meta_ads.py, services/api/journeys/measurement/connectors/tiktok_ads.py, services/api/journeys/measurement/connectors/linkedin_ads.py, services/api/journeys/measurement/connectors/x_ads.py, services/api/journeys/measurement/connectors/reddit_ads.py, services/api/journeys/measurement/connectors/microsoft_ads.py]
source_hashes:
  "services/api/journeys/measurement/connectors/google_ads.py": "sha256:a1654059da309ff5ff21d3dc850fe60116f7da9aa2de8f8cd0e52fe234516e2b"
  "services/api/journeys/measurement/connectors/linkedin_ads.py": "sha256:7f7944e5eba8286cbbf0b02ff2a36fcab168c5db598d11f27cde63d8ac673086"
  "services/api/journeys/measurement/connectors/meta_ads.py": "sha256:a0d1a668ae6460edae12323e4895d0fd2a1997a566caedcb259dfe9acfb5c949"
  "services/api/journeys/measurement/connectors/microsoft_ads.py": "sha256:523810792edba79d02e096421ba9135e706a48eca01cbfd275902a53a8b23b34"
  "services/api/journeys/measurement/connectors/reddit_ads.py": "sha256:165b8c28b6d69b56496c1fef36663d64d05eef7ac22f9b1283d1ee0230e5c052"
  "services/api/journeys/measurement/connectors/tiktok_ads.py": "sha256:2d8617466f163b2b09d3ed1f7ceba9c4c6ee067558651591f37b334547d7bb04"
  "services/api/journeys/measurement/connectors/x_ads.py": "sha256:bdf0ab3450fc7e69765121a4afe639b087b43b93dd11b26f74cb3021ea348091"
---

# Campaign Source Connectors

All connectors follow a shared contract: they call `CampaignMeasurementWriter.write_metrics()` which calls `CampaignRegistryService.upsert_external_campaign()` before writing spend facts. This guarantees:

- `spend_records.campaign_id` is always a canonical Aether UUID.
- `spend_records.external_campaign_id` always stores the provider's text ID.
- Provider campaign renames do not change the canonical UUID.

Connector execution is fail-closed in every deployment profile. Missing
credentials, an unavailable provider SDK, or a provider API failure produces an
explicit unavailable/error result; local development does not substitute mock
campaigns, spend, health, or successful synchronization.

## Supported providers

| Provider | Platform key | Auth mechanism | Metrics available |
|---|---|---|---|
| Google Ads | `google_ads` | OAuth2 / Service Account | Impressions, clicks, spend, conversions |
| Meta (Facebook) Ads | `meta_ads` | OAuth2 | Impressions, clicks, spend, reach |
| TikTok Ads | `tiktok_ads` | OAuth2 | Impressions, clicks, spend, video views |
| LinkedIn Ads | `linkedin_ads` | OAuth2 | Impressions, clicks, spend, engagement |
| X (Twitter) Ads | `x_ads` | OAuth1a | Impressions, clicks, spend |
| Reddit Ads | `reddit_ads` | OAuth2 | Impressions, clicks, spend |
| Microsoft Advertising | `microsoft_ads` | OAuth2 | Impressions, clicks, spend, conversions |

## ExternalCampaignMetric fields

Each connector produces `ExternalCampaignMetric` rows:

```python
@dataclass
class ExternalCampaignMetric:
    platform: str
    external_account_id: str
    external_campaign_id: str       # Provider's campaign ID — NEVER written to campaign_id
    external_campaign_name: str
    period_start: datetime
    period_end: datetime
    source_timezone: str            # Account/report timezone (default "UTC")
    impressions: int
    clicks: int
    spend: Decimal
    currency: str                   # Provider/account billing currency
    ad_group_id: str | None         # Optional finer grain
    ad_set_id: str | None
    ad_id: str | None
    placement: str | None
    keyword: str | None
    raw_dimensions: dict
```

## Sync behavior

- **Billing currency is never assumed.** Each row takes the currency the
  provider reports (Google `customer.currency_code`, Meta `account_currency`,
  report columns elsewhere), then the account currency in connector config,
  then the account's own billing currency fetched once per sync (LinkedIn
  `adAccounts`, X funding instruments, Reddit account, TikTok
  `advertiser/info`). A row with none of these is skipped rather than written
  as USD, and the sync reports one error for all such rows.
  `SpendRepository` converts billing currency to the USD reporting currency
  with recorded FX provenance.
- **Exact money.** Google `cost_micros` converts with `Decimal`, not `float`.
- **History is kept.** Google reads every campaign status, so paused and removed
  campaigns keep their historical spend.
- **Meta Graph API version** defaults to `v26.0` and can be set per connector
  with config `api_version`.
- **Cursors commit only on success.** A sync that records any error returns its
  incoming cursor unchanged, so the next run retries the same window.
- **Bounded windows.** An incremental sync spans at most 31 days. A held cursor
  therefore costs the same each run, and a backlog drains in 31-day chunks
  once syncs succeed.
- **Idempotency grain.** A campaign-day row keeps its existing key. Rows that
  carry ad group, ad set, ad, placement or keyword extend the key with those
  dimensions so finer rows do not overwrite each other. The source timezone is
  stored on the row but never keyed, so existing rows are not re-keyed.

## Tracking templates

For UTM-based resolution of SDK touchpoints, apply the following tracking template to your campaign creative in each platform. Replace `{lpurl}` with your landing page.

**Google Ads:** `{lpurl}?utm_source=google&utm_medium=cpc&utm_campaign={campaignid}&utm_id={creative}&gclid={gclid}`

**Meta Ads:** Use Facebook's URL parameter builder with `utm_source=facebook&utm_medium=paid_social&utm_campaign={{campaign.name}}&utm_id={{ad.id}}&fbclid={{fbclid}}`

**TikTok Ads:** `{lpurl}?utm_source=tiktok&utm_medium=paid_social&utm_campaign=__CAMPAIGN_NAME__&utm_id=__CID__&ttclid=__CLICKID__`

**LinkedIn Ads:** `{lpurl}?utm_source=linkedin&utm_medium=paid_social&utm_campaign={campaignid}&liEFatId={liEFatId}`

## Known limits

- Every provider requires its real credential and account configuration before
  synchronization or credential health can succeed.
- Google Ads additionally requires the provider SDK (the `ads` extra, which the
  backend image installs); if it is absent, the connector reports the
  dependency as unavailable.
- Connector credentials must be re-authorized when platform tokens expire. No alert covers a stale source; check `last_sync_at` on its health endpoint.
- Syncs run in the `campaign_source_sync` worker, off unless `AETHER_CAMPAIGN_SOURCE_SYNC_ENABLED=true` (on in staging, off in production): every 6 hours for Google, Meta and TikTok, every 12 for the others, and on request.
- Provider APIs impose rate limits. A sync that fails for any reason is tried again after one hour, from the same starting date.
- Historical data import is bounded by each platform's retention window (typically 36 months).
