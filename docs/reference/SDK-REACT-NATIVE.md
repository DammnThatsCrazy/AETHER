---
title: Aether React Native SDK — Integration Guide
slug: sdks/react-native
section: reference
visibility: P
audience: [dev-junior, dev-senior]
status: stable
since_version: 0.1.0
source_files: [packages/sdk/react-native/src/bridge.ts, packages/sdk/react-native/src/index.tsx, packages/shared/events.ts, packages/shared/contracts/event-registry.json, packages/shared/consent.ts]
canonical_owner: sdk@aether
estimated_read_minutes: 9
toc_depth: 3
source_hashes:
  "packages/sdk/react-native/src/bridge.ts": "sha256:2b077a639ee11fbe9663c1e56950568be57eef7d5b3e320ef92cfde0f2169ac6"
  "packages/sdk/react-native/src/index.tsx": "sha256:e194497e0710fba511874a35c6b055bfbd4bc1bf22a8f2586e564a574a8a02a3"
  "packages/shared/consent.ts": "sha256:2fe8548fdcebf03d9285e4d1418319a542dba204819186bc884d154d17bc1b40"
  "packages/shared/contracts/event-registry.json": "sha256:9fa841db8d56027d14890aed133fc65f42368a9819845fc7550cb89c9a4cf3c1"
  "packages/shared/events.ts": "sha256:6ba388acbb0a41bd135bce874e2b5692b55b15096e4561bfaf94b0c80dc670ec"
---

# Aether React Native SDK v0.1.0-alpha.0 — Integration Guide

## Installation

```bash
npm install @olympuslabs/aether-react-native
# or
yarn add @olympuslabs/aether-react-native
```

### iOS Setup

```bash
cd ios && pod install
```

### Android Setup

No additional setup required — the native module auto-links.

## Quick Start

```tsx
import { AetherProvider } from '@olympuslabs/aether-react-native';

export default function App() {
  return (
    <AetherProvider config={{
      apiKey: 'pk_live_...',   // publishable key from onboarding
      siteId: 'site_...',      // the site the key is bound to
      environment: 'production',
    }}>
      <NavigationContainer>
        <AppNavigator />
      </NavigationContainer>
    </AetherProvider>
  );
}
```

Onboarding issues the publishable key and site id together, binding the site to
the bundle ID and application ID of both builds. The key ships inside the app
and can be read out of it, so the backend accepts it only on requests that
declare its site: the native SDKs and the JS heartbeat send `siteId` as
`X-Aether-Site`. Canonical consent receipts (`consent.recordReceipt`) are
accepted with the same publishable key and also send `X-Aether-Site`; identity
resolution needs a secret key, so send that from your backend. Events travel
through the native iOS and Android SDKs, which stamp the canonical envelope
fields (`sequence`, `schemaVersion`, `surface`) ingestion requires.

## Core API

### Event Tracking

```typescript
import Aether from '@olympuslabs/aether-react-native';

// Custom event
Aether.track('button_tapped', { buttonId: 'cta-hero', screen: 'home' });

// Canonical low-level observation — emits a first-class registry event type
// through the native pipeline (unknown types are a production-safe no-op)
Aether.observe('order_completed', { orderId: 'ord_1' });

// Current native queue depth
const depth = await Aether.queueDepth();

// Screen view
Aether.screenView('PricingScreen', { source: 'tab_bar' });

// Conversion
Aether.conversion('purchase_completed', 29.99, { plan: 'pro' });
```

RN events ship through the **native** pipeline: native `track()`/`observe()`
own session IDs, event IDs, batching, and context stamping — the JS layer is a
thin bridge.

### Identity

```typescript
// Identify user
Aether.hydrateIdentity({
  userId: 'user-123',
  traits: {
    email: 'user@example.com',
    plan: 'enterprise',
  },
});

// Get identity
const identity = await Aether.getIdentity();

// Reset on logout
Aether.reset();
```

### Device Fingerprint

The SDK generates a device fingerprint via the native bridge (`NativeModules.AetherNative.getFingerprint()`), which delegates to the platform-specific implementation (CryptoKit on iOS, MessageDigest on Android). The fingerprint is cached and included in every event context.

```typescript
// Get fingerprint (async, cached after first call)
const fingerprintId = await Aether.getFingerprint();
```

## React Hooks

### useAetherContext

```tsx
import { useAetherContext } from '@olympuslabs/aether-react-native';

function MyComponent() {
  const { aether, isInitialized } = useAetherContext();

  const handlePress = () => {
    aether.track('item_selected', { itemId: '123' });
  };

  return <Button onPress={handlePress} title="Select" />;
}
```

### useIdentity

```tsx
import { useIdentity } from '@olympuslabs/aether-react-native';

function ProfileScreen() {
  const { identity, hydrate, reset } = useIdentity();

  useEffect(() => {
    if (user) {
      hydrate({ userId: user.id, traits: { name: user.name } });
    }
  }, [user]);

  return <Text>ID: {identity?.anonymousId}</Text>;
}
```

### useScreenTracking

```tsx
import { useScreenTracking } from '@olympuslabs/aether-react-native';

function SettingsScreen() {
  useScreenTracking('SettingsScreen');
  // Automatically tracks screen view on mount

  return <View>...</View>;
}
```

### useConsentState

Subscribes to the SDK's consent state and re-renders when it changes — useful for
rendering consent UI without manually wiring `onUpdate` callbacks.

```tsx
import { useConsentState } from '@olympuslabs/aether-react-native';

function PrivacyBanner() {
  const { consent } = useConsentState();
  if (consent?.analytics) return null;
  return <ConsentPrompt />;
}
```

### useJourneyResumed

Returns the latest `ResolvedIdentity` emitted by the native
`AetherJourneyResumed` event, or `null` before the first event. The value stays
set until another event replaces it or the component unmounts. Use it to greet
a returning user or restore session state without polling.

```tsx
import { useJourneyResumed, type ResolvedIdentity } from '@olympuslabs/aether-react-native';

function HomeScreen() {
  const resumed: ResolvedIdentity | null = useJourneyResumed();
  if (resumed) {
    // wallet identity matched a prior session — restore state
    restoreSession(resumed.userId);
  }
  return <View>...</View>;
}
```

`ResolvedIdentity` carries `{ anonymousId, userId, wallets, matchSignals, ... }` —
the same shape the backend returns from `POST /sdk/identity/resolve`.

## Wallet Tracking

```typescript
// Wallet connected
Aether.wallet.connect('7xKXtg2CW87d97TXJSDpbD5jBkheT3hZ4GZ6gYgk6P3', {
  type: 'samsung_wallet',
  chainId: 'solana:mainnet',
  vm: 'svm',
  provider: 'samsung_wallet',
});

// Wallet disconnected
Aether.wallet.disconnect('7xKXtg2CW87d97TXJSDpbD5jBkheT3hZ4GZ6gYgk6P3');

// Transaction
Aether.wallet.transaction('5JdWJ6S4fYEKpo4SxJHpyTmZpHQhHw4DrmSwQxU7F6Kv', {
  chainId: 'solana:mainnet',
  vm: 'svm',
  value: '1.5',
  token: 'USDC',
});
```

Call `wallet.connect` from a host-app callback or another authorized source.
The SDK does not inspect Samsung Wallet or other apps. `vm` controls
chain-specific address normalization and is included with the wallet
observation. The backend uses wallet metadata when processing accepted
source-authorized events; its legacy `/sdk/identity/resolve` endpoint ignores
unverified wallet claims. A wallet connection does not prove custody,
ownership, or transaction settlement.
When a connected wallet is present, `wallet.transaction` includes its address
as source context. The backend records this as `source_observed`; chain
verification is required before the transaction can represent execution,
payment, or finality in the graph.

## Consent Management

The native queue checks every grant for multi-purpose events before enqueue
and again before each send, including restored batches and retries. For
example, `content_impression` needs both `analytics` and `personalization`
even when GDPR mode is off.

Consent purposes are **registry-derived** — the canonical set of purposes
lives in `packages/shared/contracts/consent-registry.json`. Base purposes
(`analytics`, `marketing`, `personalization`, `web3`, `agent`, `commerce`) can
be granted together; explicit opt-in purposes (`financial_activity`, `credit`,
`location`, `economic_observability`, `cross_chain_observability`,
`fraud_prevention`) **always require separate opt-in** and are never granted by
`grantAll()` (which grants exactly the base purposes, `GRANT_ALL_PURPOSES`). Present each
explicit opt-in purpose as a separate consent choice in your UI.

```typescript
// Grant specific purposes
Aether.consent.grant(['analytics', 'marketing']);

// Grant all base purposes (excludes every explicit opt-in purpose)
Aether.consent.grantAll();

// Explicitly grant an explicit opt-in purpose after showing separate consent UI
Aether.consent.grant(['credit']);

// Revoke consent
Aether.consent.revoke(['marketing']);

// Get state (all registry purposes with boolean values)
const state = await Aether.consent.getState();
// { analytics: true, marketing: false, personalization: false, web3: false,
//   agent: false, commerce: false, credit: false, location: false, ... }

// Subscribe to consent changes (native AetherConsentChanged events)
const unsub = Aether.consent.onUpdate((state) => console.log(state));

// Build + persist an authoritative canonical consent receipt
// (POST /v1/consent/records); returns the canonical receipt
const receipt = await Aether.consent.recordReceipt({
  tenant_id: 'tenant-1',
  subject_id: 'user-123',
  purposes: ['analytics'],
  state: 'granted',
  source: 'settings_screen',
  policy_version: '2026-06',
});
```

## Ecommerce

```typescript
// Product view
Aether.ecommerce.trackProductView({
  id: 'sku-001', name: 'Widget Pro', price: 29.99
});

// Add to cart
Aether.ecommerce.trackAddToCart({
  productId: 'sku-001', quantity: 2, price: 29.99
});

// Purchase
Aether.ecommerce.trackPurchase({
  orderId: 'order-456', total: 29.99, currency: 'USD',
  items: [{ productId: 'sku-001', quantity: 1, price: 29.99 }]
});
```


`Aether.ecommerce` forwards to the native SDK through `NativeModules.AetherNative`:
`trackProductView` / `productViewed` send `product_viewed`, `trackAddToCart` /
`addToCart` send `cart_item_added`, `trackPurchase` / `orderCompleted` send
`order_completed`, with flat properties (`id` is sent as `productId`), the same
as the Web and native SDKs. Earlier versions called a native `AetherEcommerce`
module that no bridge registers, so these calls were silently dropped. Certified
against `packages/shared/contracts/sdk-certification-v1.json`.

## Feature Flags

```typescript
// Check flag
const enabled = await Aether.featureFlag.isEnabled('dark-mode');

// Get value
const flag = await Aether.featureFlag.getFlag('upload-limit');

// Force refresh
await Aether.featureFlag.refresh();
```

## Feedback / Surveys

Survey definitions come from the backend. The SDK provides methods to register and display them.

```typescript
// Register a survey (definitions come from backend)
Aether.feedback.registerSurvey(surveyConfig, { event: 'purchase_completed' });

// Submit response
Aether.feedback.submitResponse('survey-123', {
  answers: { q1: 9, q2: 'Great experience!' }
});
```

## Journey handoff

`Aether.createJourneyHandoff({ ttlSeconds? })` resolves `{ token, handoffId, expiresAt }` for the current
journey (or `null`); pass the token to another device as `aether_handoff=<token>`.
`Aether.redeemJourneyHandoff(token)` continues a journey from one and resolves a `JourneyHandoffLink`
(or `null`). The HTTP call is made by the native module. Every failure resolves `null` without saying
why; a redemption is an `explicit_handoff` link and never merges identities. Requires backend
`JOURNEY_HANDOFF_ENABLED` and identity-link consent at both ends.

## Deep Links & Acquisition Attribution

Incoming links are routed through the **native canonical acquisition-evidence
parser** (shared `AcquisitionEvidence` schema v3): the URL is sanitized,
`entryMethod` and `destinationDomain` are set, and first/latest-touch evidence
is persisted natively. The SDK observes evidence; the backend classifier owns
classification. Deferred attribution is **deterministic only** (explicit server
handoff identifier) — never a probabilistic fingerprint match; unmatched
installs stay "Direct / Unknown".

```typescript
import { Linking } from 'react-native';

// Route any incoming link (custom scheme or https app/universal link).
// Deduped natively, so wiring both cold-start and warm-start is safe.
Linking.addEventListener('url', ({ url }) => {
  Aether.attribution.handleURL(url);
});
const initialUrl = await Linking.getInitialURL();
if (initialUrl) Aether.attribution.handleURL(initialUrl);

// Legacy entry point (still supported)
Aether.handleDeepLink(url);

// QR codes the host app already decoded (SDK never touches the camera).
// Entry method "qr_code"; emits qr_code_scanned.
Aether.attribution.handleQrScanResult(decodedUrl);

// NFC tag URIs the host app already read (SDK never drives the radio).
// Entry method "nfc"; emits nfc_tag_read.
Aether.attribution.handleNfcUri(decodedUri);

// Stored evidence (null when absent/expired)
const first = await Aether.attribution.getFirstTouch();
const latest = await Aether.attribution.getLatestTouch();

// Deterministic deferred-attribution handoff by explicit identifier;
// resolves with stored first-touch evidence on a server match, else null
const evidence = await Aether.attribution.resolveDeferredHandoff(identifier);

// iOS only: Apple Ads install attribution from the AdServices token, verified
// and recorded by the backend; resolves with the stored first touch, else null
// (always null on Android). Needs AETHER_APPLE_ADS_ATTRIBUTION_ENABLED.
const appleAds = await Aether.attribution.resolveAppleAdsAttribution();
```

## Push Notifications

```typescript
// When notification is opened
Aether.trackPushOpened({
  campaignId: notification.data.campaign_id,
  messageId: notification.data.message_id,
});
```

## Configuration Reference

```typescript
interface AetherRNConfig {
  apiKey: string;
  siteId?: string;             // Site a publishable key is bound to; sent as X-Aether-Site
  environment?: 'production' | 'staging' | 'development';
  endpoint?: string;           // Default: 'https://api.olympuslabsml.com'
  debug?: boolean;
  modules?: {
    screenTracking?: boolean;  // Auto screen tracking
    deepLinkAttribution?: boolean;
    pushTracking?: boolean;
    walletTracking?: boolean;
    experiments?: boolean;     // Removed in v7.0 — use feature flags
  };
  privacy?: {
    gdprMode?: boolean;
    anonymizeIP?: boolean;
  };
  manifestPublicKey?: string;  // base64url P-256 key; verifies signed remote-config manifests
                               // (unsigned/invalid manifests rejected, last-known-good kept)
  deviceIntegrity?: boolean;   // App Attest (iOS) / Play Integrity (Android) device-integrity
                               // evidence, forwarded to the native SDKs (default off)
  playIntegrityCloudProjectNumber?: number;  // Play Integrity outside Play distribution
}
```

## Architecture

```
React Components / Hooks
        │
    AetherProvider (init + cleanup)
        │
    ├── Aether singleton (JS)
    │       │
    │   NativeModules.AetherNative (bridge to iOS/Android)
    │       │
    │   Native Event Queue + Batch Flush + Device Fingerprint
    │       │
    │   POST /v1/batch → Aether Backend
    │
    ├── Semantic Context (Tier 1 only)
    │       │
    │   {device, viewport, locale, timezone, sessionId}
    │
    └── Module Bridges (pure delegation)
        ├── Ecommerce → RNEcommerce
        ├── FeatureFlags → RNFeatureFlags
        └── Feedback → RNFeedback
```

## Tracked UI Interactions

`AetherPressable` (and the underlying `tracked-press` helpers) emit the
canonical `ui_interaction_observed` event through `Aether.observe()`, sharing
the native SDKs' payload shape (`TrackedInteractionPayload`:
`controlId` / `controlType` / `action`). Privacy: only the developer-assigned
stable `controlId` is captured — never rendered control text; anything else
must be passed explicitly via `properties`.

```tsx
import { AetherPressable } from '@olympuslabs/aether-react-native';

<AetherPressable aetherId="cta-checkout" onPress={goToCheckout}>
  <Text>Checkout</Text>
</AetherPressable>
```

### What changed in v7.0:
- **Removed**: OTA Update Manager (361 lines) — backend serves config via `GET /v1/config`
- **Removed**: Semantic Context Tiers 2 & 3 — backend handles enrichment
- **Added**: Device fingerprint via native bridge (`getFingerprint()`)
- **Added**: Server config fetch on init
- **Kept**: All NativeModules bridges (zero JS processing)
- **Kept**: React hooks (useIdentity, useScreenTracking)

### v7.0 Size:
- **Before**: 1,064 LOC across 6 files
- **After**: 497 LOC across 5 files (53% reduction)

## Agent Lifecycle Emitters (22 methods)

```typescript
// Legacy (kept for backward compatibility)
Aether.agent.task(taskId, actorId, properties?);
Aether.agent.decision(decisionId, actorId, properties?);
Aether.agent.a2hInteraction(interactionId, actorId, properties?);

// Granular agent lifecycle (19 new methods)
Aether.agent.registered(agentId, properties?);
Aether.agent.updated(agentId, properties?);
Aether.agent.authorized(agentId, delegationId?, properties?);
Aether.agent.deauthorized(agentId, properties?);
Aether.agent.capabilityGranted(agentId, capability, properties?);
Aether.agent.capabilityRevoked(agentId, capability, properties?);
Aether.agent.taskCreated(taskId, actorId, properties?);
Aether.agent.taskDecomposed(taskId, properties?);
Aether.agent.taskStarted(taskId, properties?);
Aether.agent.taskCompleted(taskId, properties?);
Aether.agent.taskFailed(taskId, reason?, properties?);
Aether.agent.toolCalled(taskId, tool, properties?);
Aether.agent.resourceRequested(resourceId, properties?);
Aether.agent.delegatedTask(taskId, toAgentId, properties?);
Aether.agent.subagentSpawned(parentId, childId, properties?);
Aether.agent.policyEvaluated(policyId, outcome, properties?);
Aether.agent.handoff(fromId, toId, properties?);
Aether.agent.escalatedToHuman(taskId, reason?, properties?);
Aether.agent.outcomeRecorded(taskId, outcome, properties?);
```

These methods describe the React Native wrapper surface, not the public
ingestion allowlist. The canonical event registry currently marks seven agent
events `sdkEmitable`: `agent_task_started`, `agent_task_completed`,
`agent_task_failed`, `agent_delegated_task`, `agent_policy_evaluated`,
`agent_outcome_recorded`, and `agent_tool_invocation_observed`. Wrapper/type or
consent-map exposure alone does not make another event eligible for public
`/v1/batch` ingestion.

Separately, the 37 agent behavior taxonomy types added for agent behavioral intelligence (objectives, decisions, candidates, authorization, tool retry/switch, execution, quotes and transactions, information and memory references) are `sdkEmitable` for the server agent SDK. Ingestion accepts them, and `agent_subagent_spawned`, only with a validated deployment context; see the [external agent telemetry plane](source-of-truth/EXTERNAL_AGENT_TELEMETRY_PLANE.md).

One further event is `sdkEmitable` for client apps: `ai_invocation_client_observed`, a client app's report of one model call (requested and served model, where it ran, status, tokens and an estimated cost, with no prompt or completion content). It is stored apart from server model-call facts, in `ai_client_observations`, is always graded `declared`, and never becomes a server fact; a report whose server fact arrives later is linked to it, not merged. See the [execution explain API](api/EXECUTION_EXPLAIN_API.md).

Agent event properties remain source-asserted. `context.agentDeployment`,
`paymentIntentId`, `settlementEventId`, `delegationId`, `delegatedToAgentId`,
and `delegatedToNamespace` are source references that the backend resolves
against tenant-owned records. Canonical party identity requires an explicit
tenant-admin binding. Delegation targets use the source-declared
`delegatedToNamespace`; missing or invalid namespace remains unresolved and
does not fall back to the actor namespace. A canonical event-time grant-scope
result is not proof that the external action occurred; without a server-owned
execution receipt, occurrence remains source-reported and unverified.

Payment, settlement, and delegation IDs are caller-reported source references.
Backend resolution requires exact tenant-scoped records; economic values come
from server-authoritative x402 records. A raw delegation reference alone does
not establish canonical party identity or authorization. The separate backend
binding and event-time grant evaluation described above make those decisions
from tenant-owned records.

## x402 Lifecycle Emitters (15 methods)

```typescript
// Legacy (kept for backward compatibility)
Aether.x402.payment(paymentId, amount, currency, network, properties?);

// Granular x402 lifecycle (14 new methods)
Aether.x402.resourceRequested(resourceId, properties?);
Aether.x402.paymentRequired(resourceId, amount, currency, properties?);
Aether.x402.quoteReceived(quoteId, properties?);
Aether.x402.authorizationRequested(paymentId, properties?);
Aether.x402.authorizationResolved(paymentId, authorized, properties?);
Aether.x402.paymentIntentCreated(intentId, properties?);
Aether.x402.paymentSubmitted(paymentId, properties?);
Aether.x402.paymentSettled(paymentId, properties?);
Aether.x402.paymentFailed(paymentId, reason?, properties?);
Aether.x402.paymentTimeout(paymentId, properties?);
Aether.x402.receiptVerified(receiptId, properties?);
Aether.x402.accessGranted(resourceId, properties?);
Aether.x402.accessDenied(resourceId, reason?, properties?);
Aether.x402.refundOrReversal(paymentId, properties?);
```

## Rewards Emitters

Thin observation only — backend owns eligibility and delivery logic.

```typescript
Aether.rewards.actionQueued(campaignId, ruleId, properties?);
Aether.rewards.proofGenerated(campaignId, proofId, properties?);
Aether.rewards.delivered(campaignId, rewardId, properties?);
Aether.rewards.claimSubmitted(campaignId, claimId, properties?);
```

Reward events carry `campaignId`, `ruleId`, and `rewardIdempotencyKey` in
properties, flow through `POST /v1/batch`, and are processed by the reward
eligibility pipeline on the backend. The SDK does not evaluate eligibility —
that is handled server-side by the Aether reward policy engine.

## Ecommerce (Full Workflow)

```typescript
// Product view
Aether.ecommerce.trackProductView({
  id: 'sku-001', name: 'Widget Pro', price: 29.99
});

// Add to cart
Aether.ecommerce.trackAddToCart({
  productId: 'sku-001', quantity: 2, price: 29.99
});

// Remove from cart (new in 8.9.0)
Aether.commerce.removeFromCart('sku-001', 1);

// Apply coupon (new in 8.9.0)
Aether.commerce.applyCoupon('SAVE20');

// Begin checkout (new in 8.9.0)
Aether.commerce.beginCheckout(59.99, 'USD');

// Purchase
Aether.ecommerce.trackPurchase({
  orderId: 'order-456', total: 29.99, currency: 'USD',
  items: [{ productId: 'sku-001', quantity: 1, price: 29.99 }]
});
```
