---
title: "Runbook: Campaign Source Sync Failure"
slug: campaign/runbooks/source-sync-failure
section: operations
visibility: I
audience: [ops]
status: experimental
since_version: 0.1.0
---

# Runbook: Campaign Source Sync Failure

**Alert:** `CampaignSourceSyncFailed`  
**Severity:** Warning

> Syncs run in the `campaign_source_sync` worker, which is off unless `AETHER_CAMPAIGN_SOURCE_SYNC_ENABLED=true`. While it is off, this alert stays quiet.

## Symptoms

- `campaign_source_sync_total{status="error"}` rate > 0 for 15+ minutes
- `last_sync_at` on the source is past its [stale threshold](source-stale.md)
- Tenant reports missing spend data in Campaign 360

## Triage

1. Read `GET /v1/kyber/measurement/campaign/tenant/{tenant_id}` for the affected tenant.
2. Identify which platform is failing (`campaign_source_sync_total{platform=<X>}`).
3. Read `health_message` on `GET /v1/campaign-sources/<source_id>/health`, or the worker logs: `grep "campaign source sync" | grep "platform=<X>"`.

## Common causes and fixes

**Expired OAuth token**  
Tenant must re-authorize the connector in Campaign Intelligence → Campaign Sources → Reconnect.

**Platform API rate limit**  
The worker tries a failed source again after one hour. If it keeps failing, reduce the platform's sync frequency (`CADENCE` in `journeys/measurement/source_sync.py`).

**Platform API outage**  
Check the platform's status page. No action required until outage resolves.

**Connector credential scope reduced**  
Tenant must revoke and re-grant the connector with full campaign read scope.

## Recovery verification

After fix, confirm:
- `campaign_source_sync_total{status="success"}` rate is above 0
- `last_sync_at` on `GET /v1/campaign-sources/<source_id>/health` is recent
