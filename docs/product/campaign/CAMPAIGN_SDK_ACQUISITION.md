---
title: Campaign SDK Acquisition Evidence
slug: campaign/campaign-sdk-acquisition
section: reference
visibility: I
audience: [dev-junior, dev-senior]
status: experimental
since_version: 0.1.0
source_files: [packages/shared/acquisition-evidence.ts, packages/sdk/web/src/types.ts, packages/sdk/web/src/index.ts, packages/sdk/web/src/tracking/traffic-source-tracker.ts]
source_hashes:
  "packages/sdk/web/src/index.ts": "sha256:88096d627823e1eda1d1af3d29df3cf826d3a1e1a4f3bce6c728a7648db1af5f"
  "packages/sdk/web/src/tracking/traffic-source-tracker.ts": "sha256:63ac4068f0cbde135b4e2556aa238090f4f96a2f7f286990393216930556abed"
  "packages/sdk/web/src/types.ts": "sha256:e786593b2639fab6ff33a1561b88d3b2c511616d3a8e96365fa5f16bda60fbef"
  "packages/shared/acquisition-evidence.ts": "sha256:e4e871496633b6b1712a313a0c6e99f29e61d50f6ba2c162579ca957f0468d4b"
---

# Campaign SDK Acquisition Evidence

`AcquisitionEvidence` is the shared contract for raw campaign and referral evidence captured at landing. The web SDK's emitted wire field is `context.trafficSource`, produced by `TrafficSourceTracker`. Both structures contain observations only: the SDK does not classify a channel, provider, product, actor, or campaign from them.

## Interface

```typescript
interface AcquisitionEvidence {
  // UTM parameters
  utmSource?: string;
  utmMedium?: string;
  utmCampaign?: string;       // utm_campaign value (not the campaign display name)
  utmContent?: string;
  utmTerm?: string;
  utmId?: string;             // utm_id — highest-confidence UTM signal

  // Platform identity
  platform?: string;
  externalAccountId?: string;
  externalCampaignId?: string;
  canonicalCampaignId?: string;  // Aether UUID (validated server-side before use)

  // Click IDs (preserved as evidence; not used for auto-resolution)
  clickIds?: {
    gclid?: string;
    gbraid?: string;            // Google iOS app-campaign click (no gclid)
    wbraid?: string;            // Google iOS web-to-app click (no gclid)
    fbclid?: string;
    msclkid?: string;
    ttclid?: string;
    liEFatId?: string;
    rdtCid?: string;
    [key: string]: string | undefined;
  };

  // Landing context
  referrer?: string;
  referrerDomain?: string;
  landingPage?: string;
  referralToken?: string;     // opaque aether_ref value; verified server-side
  clickToken?: string;        // opaque signed `ae` email click token; verified server-side
  entryMethod?: string;       // how the entry evidence was physically observed (web_referrer, android_install_referrer, ios_universal_link, ...)
  destinationDomain?: string; // host of the destination the user LANDED on (deep/universal link host); never the referrer
  destinationPathHash?: string; // one-way hash of the destination path when path privacy is configured
  firstTouch?: boolean;       // true when this is the persisted first touch (vs latest touch)

  // Session metadata
  firstCapturedAt?: string;   // ISO 8601
  lastObservedAt?: string;
  evidenceExpiresAt?: string; // ISO 8601 — when this evidence stops attaching to new events
  sessionId?: string;
  schemaVersion: number;      // Currently 3

  /** @deprecated Use utmCampaign instead */
  name?: string;
  /** @deprecated Use externalCampaignId instead */
  campaignId?: string;
}
```

`ACQUISITION_EVIDENCE_SCHEMA_VERSION` is `3`. Version 2 added only the optional `referralToken`; version 3 adds the optional `entryMethod`, `destinationDomain`, `destinationPathHash`, `firstTouch`, and `evidenceExpiresAt` fields. Older version payloads remain valid inputs.

## Web event context

The web SDK automatically emits the following raw first-touch shape as `context.trafficSource`:

```typescript
interface TrafficSourceData {
  referrer: string;
  referrerDomain: string;
  utmSource?: string | null;
  utmMedium?: string | null;
  utmCampaign?: string | null;
  utmTerm?: string | null;
  utmContent?: string | null;
  referralToken?: string | null;
  clickToken?: string | null;
  clickIds: Record<string, string>;
  landingPage: string;
}
```

The tracker reads `referralToken` directly from the `aether_ref` query parameter and forwards it unchanged. It reads `clickToken` from the `ae` query parameter only when the value has the signed `v<ver>.<payload>.<sig>` shape, so a tenant's own unrelated `ae` parameter is ignored. Both typed fields are the only carriers: the token is stripped from the transmitted landing page and page URLs. `TrafficSourceData` intentionally has no classified channel, provider, product, or actor fields.

## Shared helper

```typescript
import { evidenceFromSearchParams, ACQUISITION_EVIDENCE_SCHEMA_VERSION } from '@olympuslabs/aether-shared';

// For integrations that need the shared schema-versioned representation:
const evidence = evidenceFromSearchParams(new URLSearchParams(window.location.search));
```

The standard web SDK does not emit a separate `context.acquisitionEvidence` field. It emits `context.trafficSource` automatically through its normal event queue.

## Deprecated fields

`name` and `campaignId` remain deprecated compatibility fields on the shared
`AcquisitionEvidence` type. Use `utmCampaign` and `externalCampaignId` in new
integrations. The standard web SDK's `context.trafficSource` payload does not
emit these deprecated fields.

## SPA navigation

Capture `AcquisitionEvidence` on first landing only. Do not re-capture on client-side navigation — the first landing URL is the attribution source.

The web SDK applies the same rule to `context.trafficSource`: it captures `aether_ref` as `referralToken` on the first landing and retains that exact token across SPA navigation for the remainder of the browser session.

## Security notes

- `canonicalCampaignId` is validated server-side against tenant ownership; a forged UUID is rejected.
- Click IDs are stored as evidence but do not trigger auto-resolution without a registered alias.
- `referralToken` is opaque to the SDK. Its presence does not assert a campaign, AI provider, product, referring actor, or verification level. The server must verify the token before deriving any of those dimensions.
- `clickToken` is opaque to the SDK. The iOS and Android SDKs (and React Native, which delegates to them) capture it from deep and universal links the same way. The server verifies tenant, signature and expiry at ingestion, persists only a seal bound to that event, and attributes the visit to the email recipient only with identity-stitching consent, on the first device that opens the link, and never when the visitor and the recipient are both known and are different people (forwarded link).
- Never log `referralToken`, `clickToken`, `externalCampaignId`, or `canonicalCampaignId` values in client-side error reporters.
