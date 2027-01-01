---
title: "Runbook: Campaign Source Staleness SLO Violation"
slug: campaign/runbooks/source-stale
section: operations
visibility: I
audience: [ops]
status: experimental
since_version: 0.1.0
---

# Runbook: Campaign Source Staleness SLO Violation

**Trigger:** a tenant reports old spend data, or a source's `last_sync_at` is older than its threshold below. No alert covers this.

> The `campaign_source_sync` worker runs these syncs on the `measurement-worker` role. It is off unless `AETHER_CAMPAIGN_SOURCE_SYNC_ENABLED=true`, on in staging and off in production. While it is off, `POST /v1/campaign-sources/<source_id>/sync` only records the request.

## Symptoms

- `last_sync_at` on `GET /v1/campaign-sources/<source_id>/health` is older than the threshold.
- `campaign_source_sync_total{status="success"}` has not incremented since the last successful sync.
- Tenant reports spend data is out of date in Campaign 360.

## SLO Definition

| Platform | Expected sync frequency | Stale threshold |
|---|---|---|
| Google Ads | Every 6 hours | 25 hours |
| Meta Ads | Every 6 hours | 25 hours |
| TikTok Ads | Every 6 hours | 25 hours |
| LinkedIn Ads | Every 12 hours | 36 hours |
| X Ads | Every 12 hours | 36 hours |
| Reddit Ads | Every 12 hours | 36 hours |
| Microsoft Ads | Every 12 hours | 36 hours |

## Diagnosis

1. **Check source health**

   ```
   GET /v1/campaign-sources/<source_id>/health
   ```

   Inspect `last_sync_at`, `status` and `health_message`. The message holds the platform's own error, with stored credentials removed.

   - `error` — the last sync brought in nothing. `degraded` — it wrote some spend and failed on the rest.
   - `unknown` with no `last_sync_at` — no sync has finished yet: go to step 3.

2. **Check the worker logs**

   Each sync logs one line: `campaign source sync: connector=<source_id> platform=<X> outcome=<Y> spend_records=<N>`. The outcome `superseded` means a newer request or new credentials arrived during the run; the source syncs again as soon as that run ends.

3. **Check that the worker runs**

   If several sources are stale at once, confirm that `AETHER_CAMPAIGN_SOURCE_SYNC_ENABLED` is `true` on the process that runs the `measurement-worker` role (`lean-worker` in consolidated deployments) and that its readiness report lists `campaign_source_sync` as running. `campaign_source_sync_pass_errors_total` rises when the worker cannot read its queue.

## Resolution

**For temporary errors (rate limit, timeout, platform maintenance):**

A failed source is tried again after one hour, from the same starting date, so no days are skipped. To sync sooner:
```
POST /v1/campaign-sources/<source_id>/sync
```
The worker picks the request up within about a minute of finishing its current syncs.

**For expired or revoked credentials:**

Follow the [Connector Credential Rotation runbook](connector-credential-rotation.md). Reconnecting a source syncs it at once.

**For a stopped worker:**

Restart the process that runs the `measurement-worker` role. A sync that was cut off is picked up again within 15 minutes.

**For persistent platform API errors:**

Check the ad platform's status page. If the platform API is down, record the outage in the incident log. The source catches up by itself once the platform recovers, 31 days at a time.

## Verification

- `last_sync_at` is recent again.
- `campaign_source_sync_total{status="success"}` increments for the affected platform.
- `GET /v1/campaign-sources/<source_id>/health` returns `"status": "healthy"`.
