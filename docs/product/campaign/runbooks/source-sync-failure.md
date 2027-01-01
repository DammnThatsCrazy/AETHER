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

> Nothing runs scheduled or queued campaign syncs yet. `POST /v1/campaign-sources/<source_id>/sync` only records the request, so this alert stays quiet until a sync worker exists.

## Symptoms

- `campaign_source_sync_total{status="error"}` rate > 0 for 15+ minutes
- `last_sync_at` on the source is past its [stale threshold](source-stale.md)
- Tenant reports missing spend data in Campaign 360

## Triage

1. Read `GET /v1/kyber/measurement/campaign/tenant/{tenant_id}` for the affected tenant.
2. Identify which platform is failing (`campaign_source_sync_total{platform=<X>}`).
3. Check connector logs: `grep "sync_error" | grep "platform=<X>"`.

## Common causes and fixes

**Expired OAuth token**  
Tenant must re-authorize the connector in Campaign Intelligence → Campaign Sources → Reconnect.

**Platform API rate limit**  
Connector automatically retries with exponential backoff. Monitor for self-resolution within 2 hours. If persistent, reduce sync frequency.

**Platform API outage**  
Check the platform's status page. No action required until outage resolves.

**Connector credential scope reduced**  
Tenant must revoke and re-grant the connector with full campaign read scope.

## Recovery verification

After fix, confirm:
- `campaign_source_sync_total{status="success"}` rate is above 0
- `last_sync_at` on `GET /v1/campaign-sources/<source_id>/health` is recent
