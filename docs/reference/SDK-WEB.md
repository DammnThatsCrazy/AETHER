---
title: Aether Web SDK — Integration Guide
slug: sdks/web
section: reference
visibility: P
audience: [dev-junior, dev-senior]
status: stable
since_version: 0.1.0
source_files: [packages/sdk/web/src/index.ts, packages/sdk/web/src/tracking/traffic-source-tracker.ts, packages/shared/acquisition-evidence.ts, packages/shared/events.ts, packages/shared/consent.ts, packages/shared/contracts/event-registry.json]
canonical_owner: sdk@aether
estimated_read_minutes: 12
toc_depth: 3
source_hashes:
  "packages/sdk/web/src/index.ts": "sha256:88096d627823e1eda1d1af3d29df3cf826d3a1e1a4f3bce6c728a7648db1af5f"
  "packages/sdk/web/src/tracking/traffic-source-tracker.ts": "sha256:63ac4068f0cbde135b4e2556aa238090f4f96a2f7f286990393216930556abed"
  "packages/shared/acquisition-evidence.ts": "sha256:e4e871496633b6b1712a313a0c6e99f29e61d50f6ba2c162579ca957f0468d4b"
  "packages/shared/consent.ts": "sha256:2fe8548fdcebf03d9285e4d1418319a542dba204819186bc884d154d17bc1b40"
  "packages/shared/contracts/event-registry.json": "sha256:9fa841db8d56027d14890aed133fc65f42368a9819845fc7550cb89c9a4cf3c1"
  "packages/shared/events.ts": "sha256:6ba388acbb0a41bd135bce874e2b5692b55b15096e4561bfaf94b0c80dc670ec"
---

# Aether Web SDK v0.1.0-alpha.0 — Integration Guide

## Installation

The recommended install is one tag. Register a site and mint a publishable key
for it (**Settings → SDK Sites**), then paste the snippet the platform renders:

```html
<script src="https://cdn.olympuslabsml.com/v1.js"
        data-key="pk_your_publishable_key"
        data-site="site_your_site_id"
        async></script>
```

That tag is the whole install. The loader is a standalone script at a stable
URL, so it reads the attributes and brings up the SDK itself — there is no
follow-up `init()` call to forget, because an install that half-happened still
looks like traffic that stopped. Use a **publishable** key (`pk_…`) here and
nowhere else: it travels in page HTML, and the site is the only thing confining
it to one property. A secret key works in that tag right up until someone reads
it out of View Source, which is why the loader warns when one is pasted.

The tag itself carries no `integrity` attribute, deliberately. `v1.js` is the
one URL in the install that must not move when the SDK does — pinning a hash to
it would break every customer page on the next release. The loader verifies
instead at the step that matters: it resolves the SDK bundle through the signed
release manifest and checks the fetched bytes against the manifest's
`sha256` before evaluating them, refusing a bundle that does not match.

To confirm the tag came up rather than assuming it did, read back the install
verifier for the site — `GET /v1/sdk/sites/{site_id}/heartbeat` reports the
loader's own milestones and reaches `live` only when the SDK accepted its
config. A publishing pipeline that would rather not hand-edit HTML can install
from npm instead:

```bash
npm install @olympuslabs/aether-web
```

## Quick Start

Once installed, the SDK is initialised for you by the tag. To configure it from
JavaScript instead — an npm install, or attributes you would rather compute —
call `init()` yourself:

```typescript
import aether from '@olympuslabs/aether-web';

aether.init({
  apiKey: 'pk_your_publishable_key',
  siteId: 'site_your_site_id',
  environment: 'production',
  modules: {
    walletTracking: true,
    autoDiscovery: true,
    ecommerce: true,
    featureFlags: true,
    heatmaps: true,
    funnels: true,
    formAnalytics: true,
  },
  privacy: {
    anonymizeIP: true,
    gdprMode: true,
  },
});
```

## Core API

### Event Tracking

`track()` is for **custom application events** — it always ships as top-level
type `track` with the custom name in `properties.event`. To emit a **canonical
backend event type** directly, use `observe()`. Official helpers (ecommerce,
etc.) emit canonical types through `observe()`; they never route canonical
events through `track()`.

```typescript
// Custom event (top-level type 'track', name in properties.event)
aether.track('button_clicked', { buttonId: 'cta-hero', variant: 'blue' });

// Canonical low-level observation — emits the first-class registry event type.
// Unknown types are a production-safe no-op (debug warning), never mislabeled.
// Payloads asserting `execution_by_aether: true` are rejected — Aether observes,
// it never executes.
aether.observe('order_completed', { orderId: 'ord_1', total: 42.0, currency: 'USD' });

// Page view (auto-tracked on SPA navigation)
aether.pageView('/pricing', { referrer: '/home' });

// Conversion
aether.conversion('signup_completed', 0, { plan: 'pro' });

// Error event (extracts message, name, stack from Error instances)
aether.error('Payment failed', new Error('Network timeout'), { paymentId: 'pay_1' });
```

Canonical event types and their required consent purposes are registry-derived
(`packages/shared/contracts/event-registry.json`); the web SDK's runtime map is
generated into `packages/sdk/web/src/core/generated-consent-map.ts`, never
hand-maintained.

### Canonical envelope context

Every emitted event carries the canonical envelope v1 context in addition to
page/device/campaign context:

- `context.surface` — the origin plane, always `'web'` for this SDK
- `context.schemaVersion` — the envelope contract version the emitter conforms to
- `context.sequence` — `{ event: n }`, a monotonic per-instance counter for
  gap/reorder detection at ingest
- `context.operatingSystem` — `{ name, version }` in the canonical envelope
  shape (`device.os` / `device.osVersion` remain for backward compatibility)
- `context.application` — the emitting product identity, when declared via
  `config.application`
- `context.journey` — snapshot of the active journey (id/name/type/status) on
  every event, not just `journey_*` lifecycle events
- Temporal provenance captured at event occurrence: `timezone`,
  `utcOffsetMinutes`, `timeZoneSource: 'device'`, `clockSource: 'device'`

Staging/production ingestion **enforces** `sequence`, `schemaVersion`, and
`surface` for release-critical event families (`core`, `journey`, `identity`,
`consent`): events missing any of them are rejected with reason
`envelope_missing:<field>`. Keep the SDK current so these fields are always
stamped.

### Identity

```typescript
// Identify a user with cross-device resolution signals
aether.hydrateIdentity({
  userId: 'user-123',
  traits: {
    email: 'user@example.com',
    plan: 'enterprise',
    createdAt: '2024-01-15',
  },
  // Identity resolution signals (optional)
  email: 'user@example.com',       // Deterministic cross-device link
  phone: '+14155551234',            // Deterministic cross-device link
  oauthProvider: 'google',          // OAuth-based linking
  oauthSubject: 'google-uid-xyz',   // OAuth subject ID
});

// Get current identity
const identity = aether.getIdentity();
// { anonymousId, userId, wallets[], traits, firstSeen, lastSeen, sessionCount }

// Reset identity (logout)
aether.reset();
```

`hydrateIdentity()` queues an `identify` event for `POST /v1/batch`. Its
`properties.idempotency_key` matches the event's top-level `id`, and both are
retained together when the SDK retries the queued event. The backend's V1
canonical resolution guard is tenant-scoped Redis event-ID dedupe with a
24-hour TTL; V2 uses durable event uniqueness and an at-least-once outbox.
This protects ordinary retries, but V1 does not persist a resolver work receipt
or guarantee exactly-once resolution. See [SDK/API Contracts](SDK-API-CONTRACTS.md)
for the delivery limitations and the separate direct identify endpoint.

### Cross-device journey resumption

When a user returns on a new device but presents a wallet the backend has
seen before, the SDK can resume their prior session. On `init()` the SDK
posts the current fingerprint + any cached wallets to
`POST /sdk/identity/resolve`, and it re-resolves on every subsequent wallet
connect; if the backend matches, it returns a `ResolvedIdentity` and the SDK
silently merges the anonymous IDs.

```typescript
import type { ResolvedIdentity } from '@olympuslabs/aether-web';

aether.init({
  apiKey: '...',
  autoResumeJourney: true,    // default true
  onJourneyResumed: (resolved: ResolvedIdentity) => {
    // resolved = { anonymousId, userId, wallets, matchSignals, ... }
    // Restore session state, greet returning user, etc.
    restoreSession(resolved.userId);
  },
});
```

### Continuing a journey from another device (handoff)

A mobile app (or another web session) can hand its current journey to this page with a
server-issued, single-use token. On the source device call `createJourneyHandoff()` and pass the
token along as `?aether_handoff=<token>` (link, QR code or deep link). On the destination:

```typescript
// On a landing page: reads and removes ?aether_handoff=…, then redeems it.
const link = await aether.redeemJourneyHandoffFromUrl();
// or explicitly: await aether.redeemJourneyHandoff(token);

if (link) {
  // link.linkBasis === 'explicit_handoff', link.identityMerge === 'not_performed'
  // The source journey continues here (journey_resumed carries the handoff id).
}
```

`createJourneyHandoff({ ttlSeconds? })` resolves `{ token, handoffId, expiresAt }` or `null`;
redeem resolves a `JourneyHandoffLink` or `null`. Both return `null` on every failure (no active
journey, flag off, no identity-link consent at either end, unknown/expired/used token) and the
server does not say which. A handoff proves the same party held both sessions; it never merges
identities. Requires backend `JOURNEY_HANDOFF_ENABLED`. Both calls send the configured `siteId` as
`X-Aether-Site`, as event batches do; the backend refuses a site-bound publishable key without it.

The same `ResolvedIdentity` shape is re-exported from the Aether SDK so
React Native and the Web SDK can share types.

### Device Fingerprint

Device fingerprinting is **personalization-gated**. The SDK generates a SHA-256
device fingerprint from browser signals (canvas, WebGL, audio, fonts, screen,
timezone, language, platform, hardware) **only after `personalization` consent
is granted** (and never under an honored Do-Not-Track signal). It is included in
`context.fingerprint.id` only on events emitted while personalization consent is
active. Revoking `personalization` clears both the cached fingerprint and the
in-memory collector, so no further events are stamped until consent is granted
again.

- Only the composite hash is sent to the backend — raw signals never leave the browser
- Fingerprinting requires `personalization` consent. Revoking `personalization` deletes the cached fingerprint.
- Cached in localStorage with a 7-day TTL

### Consent Management (GDPR/CCPA)

The one-tag loader defaults to `data-autocapture="safe"` and
`data-consent="deferred"`. Deferred and callback modes wait for analytics
consent before starting page and interaction capture. Required mode also
shows the banner. None skips the prompt and still applies event purpose checks.
Off and custom disable automatic page and interaction capture. Manual events
still go through the consent gate.

Banner choices and `grant` or `revoke` automatically submit anonymous device
receipts. Use `await aether.consent.sync()` to retry and check confirmation.
The SDK holds batches until receipts are acknowledged. Pending choices survive
a reload when storage is available. The SDK scopes grants and banner choices by installation and anonymous ID.
When tabs open before the first choice, each tab checks the saved device ID
before recording a decision. A withdrawal in a second tab then applies to
the same device after a reload. Tabs also refresh shared decisions before
sending, including page-hide requests.
A withdrawal invalidates matching retries even after a new grant. Receipt
requests use the same custom headers as batch delivery. Manual wallet calls
remain available with automatic capture off. Funnel definitions remain available across capture pauses and resumes.
An upgrade from unscoped preferences or an identity reset requires fresh choices.

Consent purposes are **registry-derived** — the canonical set of 12 purposes
lives in `packages/shared/contracts/consent-registry.json` (the web SDK consumes
the generated `@olympuslabs/aether-shared` consent contract, never a hand copy). Base
purposes (`analytics`, `marketing`, `personalization`, `web3`, `agent`,
`commerce`) can be granted together; explicit opt-in purposes
(`financial_activity`, `credit`, `location`, `economic_observability`,
`cross_chain_observability`, `fraud_prevention`) **always require separate
opt-in** and are never granted by the banner's accept-all path. Present each
explicit opt-in purpose as a separate choice in your consent UI.

`personalization` gates device fingerprinting: revoking it automatically deletes the cached fingerprint.

```typescript
// Grant consent for specific purposes
aether.consent.grant(['analytics', 'marketing', 'web3']);

// Grant an explicit opt-in purpose after showing its separate opt-in UI
aether.consent.grant(['credit']);
aether.consent.grant(['fraud_prevention']);

// Revoke consent (revoking personalization also deletes cached fingerprint)
aether.consent.revoke(['marketing']);

// Check consent state (one boolean per registry purpose — 12 fields)
const state = aether.consent.getState();
// { analytics: true, marketing: false, personalization: false, web3: true,
//   agent: false, commerce: false, financial_activity: false, credit: false,
//   location: false, economic_observability: false,
//   cross_chain_observability: false, fraud_prevention: false,
//   updatedAt: '...', policyVersion: '...' }

// Show consent banner (auto-shown in gdprMode if no prior consent).
// Accept-all covers the banner's configured non-sensitive purposes.
aether.consent.showBanner({ position: 'bottom', theme: 'dark' });

// Listen for consent changes
const unsub = aether.consent.onUpdate((state) => {
  console.log('Consent updated:', state);
});

// Persist an authoritative, deterministic consent receipt to the backend
// (POST /v1/consent/records). Returns the canonical receipt.
const receipt = await aether.consent.recordReceipt({
  tenant_id: 'tenant-1',
  subject_id: 'user-123',
  purposes: ['analytics', 'marketing'],
  state: 'granted',
  source: 'banner',
  policy_version: '2026-06',
});
```

`recordReceipt` sends the configured `siteId` as `X-Aether-Site`, so the
install's site-bound publishable key may record the visitor's receipt; the
backend refuses a site-bound key without it.

The public consent facade exposes `getState`, `grant`, `revoke`, `showBanner`,
`hideBanner`, `onUpdate`, and `recordReceipt`. There is no public `grantAll()`
method — accept-all is a banner action, and it never grants explicit opt-in
purposes.

## Web3 Wallet Tracking

The SDK detects wallets across 16 VM families:

| VM | Wallets Detected |
|---|---|
| **EVM** | MetaMask, Coinbase, Rainbow, WalletConnect, Rabby, Brave, Trust |
| **Solana (SVM)** | Phantom, Solflare, Backpack, Glow |
| **Bitcoin** | Unisat, Xverse, Leather |
| **Move (SUI)** | Sui Wallet, Ethos, Martian, Surf |
| **Aptos** (also Move) | Petra, Martian, Pontem |
| **NEAR** | NEAR Wallet, MyNearWallet, Meteor |
| **TRON (TVM)** | TronLink |
| **Cosmos** | Keplr, Leap |
| **TON** | Tonkeeper, OpenMask |
| **Starknet** | Argent X, Braavos |
| **Cardano** | Nami, Eternl, Flint |
| **Algorand** | Pera, MyAlgo |
| **Hedera** | HashPack, Blade |
| **Stellar** | Freighter, Albedo |
| **Substrate** (Polkadot/Kusama) | Polkadot{.js}, Talisman |
| **ICP** (Internet Computer) | Plug, Stoic |

`aether.wallet.connect<VM>(...)` exists for every family
(`connectAptos`, `connectTON`, `connectStarknet`, `connectCardano`,
`connectAlgorand`, `connectHedera`, `connectStellar`,
`connectSubstrate`, `connectICP` joined the original seven).

### Wallet Events

`onWalletChange` reports all connected EVM accounts. For providers that support
one active account, switching accounts replaces the previous entry in the
notification. Disconnecting removes the active account.

```typescript
// EVM wallet
aether.wallet.connect(address, { chainId: 1, type: 'metamask' });
aether.wallet.disconnect(address);
aether.wallet.transaction(txHash, { chainId: 1, value: '1.5' });

// Multi-VM wallets
aether.wallet.connectSVM(address, { type: 'phantom' });
aether.wallet.connectBTC(address, { type: 'unisat' });
aether.wallet.connectSUI(address, { type: 'sui-wallet' });
aether.wallet.connectNEAR(accountId, { type: 'near-wallet' });
aether.wallet.connectTRON(address, { type: 'tronlink' });
aether.wallet.connectCosmos(address, { type: 'keplr' });

// Get all connected wallets
const wallets = aether.wallet.getWallets();
const evmWallets = aether.wallet.getWalletsByVM('evm');

// Listen for wallet changes
const unsub = aether.wallet.onWalletChange((wallets) => {
  console.log('Wallets changed:', wallets);
});
```

### Transaction Enrichment

Raw transaction data is shipped to the backend where it gets classified:
- DeFi protocol identification (Uniswap, Aave, Compound, etc.)
- Transaction type (swap, stake, lend, bridge, NFT mint, etc.)
- Gas analytics and whale detection
- Portfolio aggregation across all connected wallets

## Ecommerce

Ecommerce helpers emit **canonical top-level event types** via `observe()`
(`commerce` consent). `trackAddToCart` emits `cart_item_added`,
`trackRemoveFromCart` emits `cart_item_removed`, `trackProductView` emits
`product_viewed`, `trackCheckout` emits `checkout_started`, and `trackPurchase`
emits `order_completed`. The retired legacy names `product_added` /
`product_removed` are no longer emitted; the deprecated `productAdded()` /
`productRemoved()` aliases now emit the canonical payloads.

Alongside the manual helpers, an opt-out **commerce auto-detection engine**
(`modules.commerceDetection`, default on) watches the DOM for product views,
cart changes, checkout starts and confirmations, and emits raw
`SDKCommerceSignal`s that are bridged into the canonical event plane (see
[SDK-COMMERCE-BRIDGES.md](SDK-COMMERCE-BRIDGES.md)). Confirmation is
server-owned; the SDK plane never re-emits runtime-domain `commerce.*` types.

```typescript
// Product view — emits canonical product_viewed
aether.ecommerce.trackProductView({
  id: 'sku-001', name: 'Widget Pro', price: 29.99, category: 'tools'
});

// Add to cart
aether.ecommerce.trackAddToCart({
  productId: 'sku-001', quantity: 2, price: 29.99
});

// Remove from cart
aether.ecommerce.trackRemoveFromCart({
  productId: 'sku-001', quantity: 1
});

// Checkout
aether.ecommerce.trackCheckout([
  { productId: 'sku-001', quantity: 1, price: 29.99 }
], 1); // step number

// Purchase
aether.ecommerce.trackPurchase({
  orderId: 'order-456', total: 29.99, currency: 'USD',
  items: [{ productId: 'sku-001', quantity: 1, price: 29.99 }]
});
```

## Feature Flags

With `modules.featureFlags` enabled, the SDK fetches flags on `init()` and caches
them per installation. Reads, default values and refresh remain available
while analytics consent is deferred, after withdrawal and with automatic
capture set to `off` or `custom`.

```typescript
// Boolean check
if (aether.featureFlag.isEnabled('dark-mode')) {
  enableDarkMode();
}

// Get typed value
const limit = aether.featureFlag.getValue('upload-limit', 10);

// Force refresh from server
await aether.featureFlag.refresh();
```

## Heatmaps

Heatmap data is collected automatically when `modules.heatmaps: true`. The SDK captures:

- **Click coordinates** — `{x, y, selector, timestamp}`
- **Mouse movement** — throttled to 100ms intervals
- **Scroll depth** — percentage-based scroll tracking

All coordinates are shipped raw to the backend, which builds the grid visualization.

## Form Analytics

When `modules.formAnalytics: true`, the SDK captures:

- Field focus/blur events with timestamps
- Field change events (values are NOT captured, only field names)
- Form submission events

```typescript
// Events are auto-captured. No manual API needed.
// The backend analyzes:
// - Time spent per field
// - Field abandonment patterns
// - Form completion rates
```

## Funnels

Funnel definitions come from the server via `/v1/config`. The SDK tags events with funnel metadata when they match server-defined funnel steps.

```typescript
// Funnels are configured in the Aether dashboard, not in code.
// The SDK receives funnel definitions at init and tags matching events.
```

## Traffic Source Attribution

The SDK automatically captures on init:
- `document.referrer` — full referrer URL
- `referrerDomain` — parsed hostname with `www.` stripped (e.g. `google.com`, `t.co`)
- All UTM parameters (`utm_source`, `utm_medium`, `utm_campaign`, `utm_term`, `utm_content`)
- 14 click IDs (`gclid`, `msclkid`, `fbclid`, `ttclid`, `twclid`, `li_fat_id`, `rdt_cid`, `scid`, `dclid`, `epik`, `irclickid`, `aff_id`, and Google's iOS app-campaign `gbraid` / `wbraid`)
- The opaque `aether_ref` value as `referralToken`
- A signed per-recipient email click token (`ae=v<ver>.<payload>.<sig>`) as
  `clickToken`. Values without that shape are ignored and left in the URL.
- Landing page URL

**SPA persistence:** Traffic source data is cached in `sessionStorage` on first detection. Subsequent SPA navigations return the original source data instead of losing it when `document.referrer` clears.

**Wire shape:** The standard web SDK attaches its first-touch observations to
events as `context.trafficSource`; it does not emit a separate
`context.acquisitionEvidence` field. `referralToken` is forwarded unchanged in
that raw context and is interpreted only after server-side verification — the
typed field is its ONLY carrier: the captured landing page URL is sanitized
(fragments and sensitive query params such as `aether_ref`, signed `ae` click
tokens and click IDs stripped) so the token never travels inside a URL.
`clickToken` is verified server-side, where it attributes the visit to the email
recipient unless the visitor and the recipient are both known and are different people. The schema-versioned
`AcquisitionEvidence` helper from `@olympuslabs/aether-shared` (schema v3, including
`entryMethod`, `destinationDomain`, and first-touch fields) remains available
to custom integrations through
`evidenceFromSearchParams(new URLSearchParams(window.location.search))`.

Classification (including AI provider/product, actor, mediation, verification,
and attribution eligibility) happens server-side using the canonical
`SourceClassifier`; the SDK ships raw signals only.

## Rewards (A6 — Attribution-Verified Eligibility)

The SDK emits reward lifecycle events as part of the no-custody reward enablement system.
Aether verifies eligibility and produces reward action payloads; tenants execute rewards
through their own configured rails.

The shared `EventContext` carries the reward correlation fields
(`rewardCampaignId`, `rewardIdempotencyKey`, `rewardWalletAddress`,
`attributionResultId`); eligibility decisions and action payloads are produced
backend-side. The SDK also exposes a thin claim-only client:

```typescript
// Thin claim-only reward API — no custody, no execution
await aether.rewards.checkEligibility('user-123', 'reward-1');
await aether.rewards.getClaimPayload('user-123', 'reward-1');
await aether.rewards.submitClaim('0xTxHash...', 'reward-1');
```

Reward lifecycle event types emitted by the platform:
- `reward_action_queued` — eligibility decision produced, action payload queued
- `reward_proof_generated` — on-chain claim proof generated for `onchain_claim` rail
- `reward_delivered` — tenant delivery confirmed (webhook receipt, approval, etc.)
- `reward_claim_submitted` — tenant submitted on-chain claim tx

## Configuration Reference

```typescript
interface AetherConfig {
  apiKey: string;                          // Required
  siteId?: string;                         // Site this install is bound to
  environment?: 'production' | 'staging' | 'development';
  appVersion?: string;                     // Host app version (fleet heartbeats)
  application?: {                          // Canonical envelope: emitting product
    name?: string; version?: string;       // identity, stamped as
    build?: string; environment?: string;  // context.application on every event
    namespace?: string;
  };
  endpoint?: string;                       // Default: 'https://api.olympuslabsml.com'
  wsEndpoint?: string;                     // WebSocket endpoint override
  debug?: boolean;                         // Enable console logging
  autoResumeJourney?: boolean;             // Cross-device resolve (default: true)
  onJourneyResumed?: (identity: ResolvedIdentity) => void;
  journeyTimeoutMs?: number;               // Inactivity window before abandonment
  onBatchResult?: (health: BatchHealth) => void; // Per-batch ingestion health
  modules?: {
    // Web2 Analytics
    autoDiscovery?: boolean;               // Auto-track clicks (default: true)
    navigationCorrelation?: boolean;       // navigation_intent/arrival events (default: true, requires autoDiscovery)
    ecommerce?: boolean;                   // Ecommerce tracking (default: true)
    commerceDetection?: boolean;           // DOM commerce auto-detection → SDK signals (default: true)
    featureFlags?: boolean;                // Feature flags (default: false)
    heatmaps?: boolean;                    // Heatmap collection (default: false)
    funnels?: boolean;                     // Funnel tagging (default: false)
    formAnalytics?: boolean;               // Form field tracking (default: true)
    performance?: boolean | { sampleRate?: number }; // Web Vitals / Navigation Timing / Long Tasks / Memory (default: true)
    // Web3 (enable per VM family — one flag per supported family)
    walletTracking?: boolean;              // EVM wallets
    svmTracking?: boolean;                 // Solana wallets
    bitcoinTracking?: boolean;             // Bitcoin wallets
    moveTracking?: boolean;                // SUI/Move wallets
    nearTracking?: boolean;                // NEAR wallets
    tronTracking?: boolean;                // TRON wallets
    cosmosTracking?: boolean;              // Cosmos wallets
    aptosTracking?: boolean;               // Aptos wallets
    tonTracking?: boolean;                 // TON wallets
    starknetTracking?: boolean;            // Starknet wallets
    cardanoTracking?: boolean;             // Cardano wallets
    substrateTracking?: boolean;           // Polkadot/Kusama wallets
    algorandTracking?: boolean;            // Algorand wallets
    hederaTracking?: boolean;              // Hedera wallets
    stellarTracking?: boolean;             // Stellar wallets
    icpTracking?: boolean;                 // Internet Computer wallets
    cosmosChains?: string[];               // Cosmos chain IDs (default: sei-pacific-1)
    // Connect-time enrichment (optional, adds latency)
    approvalScan?: boolean;
    domainResolution?: boolean;
    networkContext?: boolean;
  };
  privacy?: {
    anonymizeIP?: boolean;                 // Hash IP addresses (default: true)
    gdprMode?: boolean;                    // Require consent before tracking
    ccpaMode?: boolean;                    // CCPA compliance
    respectDNT?: boolean;                  // Honor Do Not Track header
    maskSensitiveFields?: boolean;         // Mask passwords/CC fields
    cookieConsent?: 'none' | 'notice' | 'opt-in' | 'opt-out';
    piiPatterns?: RegExp[];                // Custom PII field patterns to mask
    sanitizeUrls?: boolean;                // Strip fragments + sensitive query params from URLs (default: true)
  };
  advanced?: {
    heartbeatInterval?: number;            // Session heartbeat in ms (default: 30000)
    batchSize?: number;                    // Events per batch (default: 10)
    flushInterval?: number;                // Flush interval in ms (default: 5000)
    maxQueueSize?: number;                 // Hard cap on queued events (default: 100); see Delivery below
    retry?: { maxRetries?: number; baseDelay?: number; maxDelay?: number };
    customHeaders?: Record<string, string>;
    manifestPublicKey?: string;            // base64url P-256 key; verifies signed remote-config manifests
                                           // (unsigned/invalid manifests are rejected, last-known-good kept)
  };
}
```

## Delivery and failure handling

- **Queue bound.** `maxQueueSize` is a hard cap. When the queue is full (for
  example while offline) the oldest events are evicted first, except `consent`
  and `identify` events, which are kept. Every eviction is counted as
  `queue_full` in `getDiagnostics().droppedEvents`.
- **Retries.** `5xx`, `429` and network failures retry with backoff, then the
  batch returns to the queue for the next flush. Each event keeps its `id`, so a
  resend is de-duplicated by the backend.
- **Rejected key (`401` / `403`).** The events are valid; the key is not. The
  SDK holds them (within the queue cap), pauses sending for 1 minute, doubling up
  to 15 minutes per consecutive rejection, and resumes on its own once a send
  succeeds. `onError` fires once per incident, and `getDiagnostics().authPaused`
  is `true` while paused. Unload beacons are skipped while paused; the queue is
  already persisted for the next page load.
- **Other `4xx`** (malformed or rejected batch) are terminal: the batch is
  dropped and reported through `onError`, so it cannot block later events.
- **Persistence is per install.** The queue saved to `localStorage` on unload
  is keyed by endpoint, key and site, so initializing with a different key or
  site (for example the React provider restarting) never picks up and sends
  another install's backlog.

## Plugins

Extend SDK functionality with plugins:

```typescript
const myPlugin: AetherPlugin = {
  name: 'my-plugin',
  version: '1.0.0',
  init(sdk) { /* called on SDK init */ },
  destroy() { /* cleanup */ },
};

aether.use(myPlugin);
```

## Architecture

The Web SDK follows a **"Sense and Ship"** architecture:

```
Browser DOM / Wallets
        │
    Raw Events (clicks, scrolls, wallet connects, purchases)
        │
    Device Fingerprint (SHA-256 from 17 browser signals)
        │
    Consent Gate (GDPR/CCPA check)
        │
    Event Queue (localStorage persistence, batch flush)
        │
    POST /v1/batch → Aether Backend
        │
    Backend Processing:
    ├── Identity resolution (cross-device matching)
    ├── ML inference (9 models: intent, bot, session, identity, journey, churn, LTV, anomaly, attribution)
    ├── DeFi transaction classification
    ├── Traffic source classification
    ├── Funnel matching & analysis
    ├── Heatmap grid generation
    └── Portfolio aggregation
```

### What the SDK does NOT do (v7.0+):
- No client-side ML inference
- No DeFi protocol classification
- No wallet risk scoring
- No portfolio aggregation
- No survey rendering
- No A/B experiment assignment
- No OTA data module updates
- No traffic source classification
- No heatmap grid building

(Web Vitals / Navigation Timing / Long Tasks / Memory *are* collected
client-side by the performance module — raw metrics only; analysis is
backend-side.)

All of the above are handled by the Aether backend.

## Intelligence Graph Event Types

The SDK ships granular lifecycle emitters for agent activity and x402 payment flows, plus legacy aliases kept for backward compatibility.

### Agent lifecycle events (`agent` consent)

| Emitter | Event type | Description |
|---|---|---|
| `aether.agent.registered(props)` | `agent_registered` | Agent registered with the platform |
| `aether.agent.updated(props)` | `agent_updated` | Agent config/capabilities updated |
| `aether.agent.authorized(props)` | `agent_authorized` | Delegation granted to agent |
| `aether.agent.deauthorized(props)` | `agent_deauthorized` | Delegation revoked |
| `aether.agent.capabilityGranted(props)` | `agent_capability_granted` | Specific capability granted |
| `aether.agent.capabilityRevoked(props)` | `agent_capability_revoked` | Specific capability revoked |
| `aether.agent.taskCreated(props)` | `agent_task_created` | New task created for agent |
| `aether.agent.taskDecomposed(props)` | `agent_task_decomposed` | Task split into subtasks |
| `aether.agent.taskStarted(props)` | `agent_task_started` | Task execution began |
| `aether.agent.taskCompleted(props)` | `agent_task_completed` | Task finished successfully |
| `aether.agent.taskFailed(props)` | `agent_task_failed` | Task finished with error |
| `aether.agent.toolCalled(props)` | `agent_tool_called` | Agent invoked an external tool |
| `aether.agent.resourceRequested(props)` | `agent_resource_requested` | Agent requested a resource |
| `aether.agent.delegatedTask(props)` | `agent_delegated_task` | Task delegated to another agent |
| `aether.agent.subagentSpawned(props)` | `agent_subagent_spawned` | Child agent created |
| `aether.agent.policyEvaluated(props)` | `agent_policy_evaluated` | Policy check executed |
| `aether.agent.handoff(props)` | `agent_handoff` | Control handed to another agent/session |
| `aether.agent.escalatedToHuman(props)` | `agent_escalated_to_human` | Agent escalated to human review |
| `aether.agent.outcomeRecorded(props)` | `agent_outcome_recorded` | Final agent outcome captured |

Legacy aliases (backward compatible): `aether.agent.task()` → `agent_task`, `aether.agent.decision()` → `agent_decision`, `aether.agent.interaction()` → `a2h_interaction`.

**Public SDK acceptance boundary:** wrappers, `EventType` entries, consent-map
entries, and native emitter methods describe SDK surface area; they do not by
themselves authorize an event type for public SDK ingestion. The canonical
`packages/shared/contracts/event-registry.json` currently marks exactly these
seven agent events `sdkEmitable`: `agent_task_started`,
`agent_task_completed`, `agent_task_failed`, `agent_delegated_task`,
`agent_policy_evaluated`, `agent_outcome_recorded`, and
`agent_tool_invocation_observed`. Their properties are source-asserted; IDs
such as `paymentIntentId`, `settlementEventId`, `delegationId`,
`delegatedToAgentId`, `delegatedToNamespace`, and `context.agentDeployment` are
source references, not verified facts. A delegated target must carry its
explicit source namespace; missing or invalid namespace remains unresolved and
does not inherit the actor's namespace. Consent and
active tenant deployment validation still apply. Other wrapper/type-exposed
events are not publicly SDK-emittable under the current registry contract.

Separately, the 37 agent behavior taxonomy types added for agent behavioral intelligence (objectives, decisions, candidates, authorization, tool retry/switch, execution, quotes and transactions, information and memory references) are `sdkEmitable` for the server agent SDK. Ingestion accepts them, and `agent_subagent_spawned`, only with a validated deployment context; see the [external agent telemetry plane](source-of-truth/EXTERNAL_AGENT_TELEMETRY_PLANE.md).

One further event is `sdkEmitable` for client apps: `ai_invocation_client_observed`, a client app's report of one model call (requested and served model, where it ran, status, tokens and an estimated cost, with no prompt or completion content). It is stored apart from server model-call facts, in `ai_client_observations`, is always graded `declared`, and never becomes a server fact; a report whose server fact arrives later is linked to it, not merged. See the [execution explain API](api/EXECUTION_EXPLAIN_API.md).

### x402 payment lifecycle events (`commerce` consent)

| Emitter | Event type | Description |
|---|---|---|
| `aether.x402.resourceRequested(props)` | `x402_resource_requested` | Resource behind x402 paywall requested |
| `aether.x402.paymentRequired(props)` | `x402_payment_required` | Server returned HTTP 402 |
| `aether.x402.quoteReceived(props)` | `x402_quote_received` | Payment quote received from facilitator |
| `aether.x402.authorizationRequested(props)` | `x402_authorization_requested` | Authorization from owner requested |
| `aether.x402.authorizationResolved(props)` | `x402_authorization_resolved` | Authorization approved or denied |
| `aether.x402.paymentIntentCreated(props)` | `x402_payment_intent_created` | Payment intent record created |
| `aether.x402.paymentSubmitted(props)` | `x402_payment_submitted` | Payment submitted on-chain or via rail |
| `aether.x402.paymentSettled(props)` | `x402_payment_settled` | Payment confirmed settled (terminal) |
| `aether.x402.paymentFailed(props)` | `x402_payment_failed` | Payment failed (terminal) |
| `aether.x402.paymentTimeout(props)` | `x402_payment_timeout` | Payment timed out (terminal) |
| `aether.x402.receiptVerified(props)` | `x402_receipt_verified` | Receipt verified by service |
| `aether.x402.accessGranted(props)` | `x402_access_granted` | Access to resource granted |
| `aether.x402.accessDenied(props)` | `x402_access_denied` | Access to resource denied |
| `aether.x402.refundOrReversal(props)` | `x402_refund_or_reversal` | Refund or on-chain reversal processed |

Legacy alias: `aether.x402.payment()` → `x402_payment`.

### Consent mapping

The queue checks current grants before each send, including retries and
page unload. For a multi-purpose event, every required purpose must also be
granted in the event's capture snapshot when present. A later grant cannot
authorize a `seat_assigned` event captured with only `analytics` consent.
It needs both `analytics` and `commerce`.

The queue counts events dropped for consent in `dropped_by_consent`. If all
events lose consent during backoff, the queue skips the retry and records
the preceding HTTP attempt as failed.

Other event requirements include the following.
- Agent lifecycle events → `agent` consent required
- x402 lifecycle events → `commerce` consent required
- `contract_action` → `web3` consent required

## React Browser Wrapper (`@olympuslabs/aether-web/react`)

Install: `npm install @olympuslabs/aether-web react`

```tsx
import { AetherProvider, useAether, useConsentState, useIdentity, useScreenOrPageTracking, useJourneyResumed } from '@olympuslabs/aether-web/react';

function App() {
  return (
    <AetherProvider config={{ apiKey: 'YOUR_KEY' }}>
      <MyComponent />
    </AetherProvider>
  );
}

function MyComponent() {
  const aether = useAether();          // SDK singleton
  const consent = useConsentState();   // live consent state
  const identity = useIdentity();      // live identity

  // Auto-track page view on mount / name change
  useScreenOrPageTracking('Home');

  // Register journey resumed callback
  useJourneyResumed((resolved) => console.log('Resumed:', resolved.userId));

  return <button onClick={() => aether.track('cta_click')}>Click</button>;
}
```

The provider loads the SDK only in the browser (nothing runs during server
rendering) and renders its children once the SDK is ready. It restarts the SDK
(destroy, then init) only when `apiKey`, `siteId`, `endpoint` or `environment`
changes, so an inline `config={{ ... }}` object does not restart it on every
render. Other options are applied once at init; in development the provider
warns if one changes later. It is safe under React Strict Mode (one init per
mount) and cleans up on unmount. After a restart, late responses and route
hooks from the previous key or site are ignored, so they cannot change the new
install's configuration, identity or page views.

The provider is SSR-safe: `AetherProvider` is a no-op when `typeof window === 'undefined'`.
