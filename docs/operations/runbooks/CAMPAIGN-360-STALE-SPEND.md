---
title: Runbook — Stale Spend Warning (Campaign 360)
slug: runbooks/campaign-360-stale-spend
section: operations
visibility: I
audience: [ops, dev-senior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 5
toc_depth: 2
source_files: [services/api/journeys/campaign/exploration.py, services/api/journeys/campaign/routes.py]
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR campaign routes diff: the additive population-link write endpoint does not change connector freshness or spend reads diagnosed by this runbook."
  - commit: "4535d1e"
    reason: "Reviewed Workstream D: the overview now reads credits for its own window and reports credit_state, and the additive attribution reader routes and graph view read credits only; connector freshness and spend reads diagnosed by this runbook are unchanged."
source_hashes:
  "services/api/journeys/campaign/exploration.py": "sha256:d4002144cf1d138e10ca0f7e1b9118b89373e02e8d33f5ced3046ea6cc710136"
  "services/api/journeys/campaign/routes.py": "sha256:7a97ac29ecd73b138ac0311e7e5e448f0e5f56eb4d5aee33b131605db9b683ff"
---

# Runbook — Stale Spend Warning (Campaign 360)

## Alert condition

A connector sync is overdue or a spend report is missing recent periods.
The overview reports `connector_freshness` as `unknown`. Its touchpoint
watermark measures touchpoint capture only.

## What it means

A delayed sync can leave spend, impressions and clicks hours or days behind.
Compare the last successful sync with the most recent ledger period.

## Diagnosis steps

1. **Check the connector log** for the affected tenant:
   ```bash
   # In the Kyber operator Quality tab, check "Connector freshness" row.
   # Or via API:
   curl -H "Authorization: Bearer $TOKEN" \
     "$API_BASE/v1/campaigns/$CAMPAIGN_ID/overview" | jq '.data | {spend_state, unconverted_spend_records, data_quality}'
   ```

2. **Identify the connector source**:
   ```bash
   curl "$API_BASE/v1/spend?campaign_id=$CAMPAIGN_ID&limit=1" | jq .items[0].imported_at
   ```
   Note the `imported_at` timestamp of the most recent spend record.

3. **Check the spend import job**:
   Look for failed jobs in the background task queue:
   ```bash
   # In the Aether ops dashboard → Background jobs → Filter: spend_import
   # Or query the job store directly:
   curl "$API_BASE/v1/ops/jobs?type=spend_import&status=failed" | jq .
   ```

4. **Check connector credentials**:
   If the import job shows `auth_error`, the platform API credentials for the
   ad platform (Google Ads, Meta, etc.) have expired or been revoked.

## Remediation

| Root cause | Fix |
|------------|-----|
| Connector credential expired | Re-authorize in tenant settings → Integrations |
| Import job crashed | Trigger a manual backfill via `POST /v1/spend/imports` |
| Unavailable spend with a custom window | Check whether the bounds split a provider period. Retry with complete billing periods before diagnosing sync failure. |
| No spend in window (campaign paused) | Verify the pause with the tenant. Wallet acquisition costs remain null until there is a priced spend record. |
| Platform API rate-limited | Wait for rate limit reset; job will auto-retry |
| Sync errors say `rows skipped, provider reported no billing currency` | Neither the provider rows, the connector config nor the provider's account lookup returned a currency, so those rows are rejected rather than written as USD and the sync cursor stays put. Check the connector's account-read permission, or set the account currency in the connector config (`currency`), and re-run the sync; the same window is retried. |
| Spend shows `spend_state: partial` or `unavailable` (not stale) | Foreign-currency rows with no known FX rate are stored unconverted (`exchange_rate` NULL) and make `spend_usd` unknown. Inspect `unconverted_spend_records`. Add a rate source for that currency; never backfill `1.0`. |

### Campaign Sources self-service surface (additive)

When the stale source is an ad platform the tenant manages from the Campaign
Sources page (`/campaign-intelligence/sources`), three additive endpoints
clarify the diagnosis and fix before escalation:

- `POST /v1/campaign-sources/{connector_id}/test` runs a **live credential
  probe** through the connector's own `validate_credentials`/`health_check` and
  reports `{valid, status_message}` — it never persists a sync or health fact,
  so a stale source can be probed safely. An invalid result here matches the
  "Connector credential expired" row above.
- `POST /v1/campaign-sources/{connector_id}/disable` marks the source disabled,
  so it is no longer the tenant's active connection for that platform. Spend
  from a deliberately disabled source is expected to go stale by design;
  re-authorize by disabling the old source and connecting anew, or use the
  account endpoint to rotate to the correct account.
- `POST /v1/campaign-sources/{connector_id}/reconnect` re-credentials a
  degraded/revoked source **in place** — it replaces the stored credential set
  on the same row and resets health/error state to the never-synced baseline
  (`404` unknown connector, `409` while the row is active and healthy). A swap
  is not evidence of a healthy sync: the source stays stale until the next sync
  exercises the new credential.

## Escalation

If freshness does not recover within 2 hours of connector reauthorization,
escalate to the data infrastructure team with the connector type, tenant ID,
and the most recent import job ID.
