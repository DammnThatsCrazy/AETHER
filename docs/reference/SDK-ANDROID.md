---
title: Aether Android SDK — Integration Guide
slug: sdks/android
section: reference
visibility: P
audience: [dev-junior, dev-senior]
status: stable
since_version: 0.1.0
source_files: [packages/sdk/android/src/main/java/com/aether/sdk/Aether.kt, packages/shared/events.ts, packages/shared/consent.ts, packages/shared/contracts/event-registry.json]
canonical_owner: sdk@aether
estimated_read_minutes: 10
toc_depth: 3
reviewed_source_commits:
  - commit: "181af52f4"
    reason: "Reviewed the Android sender's shared batch-envelope builder and fixture-backed contract check. Both legacy and durable-ack send modes retain the same POST /v1/batch payload; the fixture is local contract evidence, not device proof."
  - {'commit': '101c57aa', 'reason': 'Default API and CDN hosts moved from the unowned aether.network to api.olympuslabsml.com and cdn.olympuslabsml.com, and the Access Kit package to @olympuslabs/aether-access-kit; any old host in this doc was updated in the same change, behavior otherwise unchanged.'}
source_hashes:
  "packages/sdk/android/src/main/java/com/aether/sdk/Aether.kt": "sha256:8d5f66128d36be6a1a4c533133c799fad47296cdfab0f4e8c58e2bfb5f0b4dc7"
  "packages/shared/consent.ts": "sha256:2fe8548fdcebf03d9285e4d1418319a542dba204819186bc884d154d17bc1b40"
  "packages/shared/contracts/event-registry.json": "sha256:9fa841db8d56027d14890aed133fc65f42368a9819845fc7550cb89c9a4cf3c1"
  "packages/shared/events.ts": "sha256:6ba388acbb0a41bd135bce874e2b5692b55b15096e4561bfaf94b0c80dc670ec"
---

# Aether Android SDK v0.1.0-alpha.0 — Integration Guide

## Installation

### Gradle (Kotlin DSL)

```kotlin
// build.gradle.kts
dependencies {
    implementation("com.olympuslabsml:aether-android:0.1.0-alpha.0")
}
```

### Gradle (Groovy)

```groovy
// build.gradle
implementation 'com.olympuslabsml:aether-android:0.1.0-alpha.0'
```

## Quick Start

```kotlin
import com.aether.sdk.Aether
import com.aether.sdk.AetherConfig

// In Application.onCreate()
class MyApp : Application() {
    override fun onCreate() {
        super.onCreate()
        Aether.initialize(
            this,
            AetherConfig(
                apiKey = "pk_live_...",   // publishable key from onboarding
                siteId = "site_..."       // the site the key is bound to
            )
        )
    }
}
```

Onboarding issues the publishable key and site id together, binding the site to
your application ID. The key ships inside the APK and can be read out of it, so
the backend accepts it only on requests that declare its site (`X-Aether-Site`,
sent on every request when `siteId` is set). A publishable key reaches
`/v1/batch`, the SDK manifest, the health heartbeat, Play Integrity device
integrity, and the deferred-attribution resolve. Canonical consent receipts and identity resolution
(`autoResumeJourney`) need a secret key, so send those from your backend.

## Core API

### Event Tracking

`track()` is for **custom application events** — it ships as top-level type
`track` with the name in `properties.event`. To emit a **canonical backend
event type** directly, use `observe()` (unknown types are a production-safe
no-op; payloads asserting `execution_by_aether == true` are rejected — Aether
observes, it never executes).

```kotlin
// Custom event
Aether.track("button_clicked", mapOf(
    "buttonId" to "cta-hero",
    "screen" to "home"
))

// Canonical low-level observation (registry event types only)
Aether.observe("order_completed", mapOf("orderId" to "ord_1", "total" to 42.0))

// Current local queue depth
val depth = Aether.queueDepth()

// Screen view (auto-tracked if activityTracking enabled)
Aether.screenView("PricingActivity", mapOf(
    "source" to "navigation"
))

// Conversion
Aether.conversion("purchase_completed", 29.99, mapOf(
    "plan" to "pro",
    "currency" to "USD"
))
```

### Identity

```kotlin
// Identify user
Aether.hydrateIdentity(IdentityData(
    userId = "user-123",
    traits = mapOf(
        "email" to "user@example.com",
        "plan" to "enterprise"
    )
))

// Get anonymous ID
val anonId = Aether.getAnonymousId()

// Reset on logout
Aether.reset()
```

`hydrateIdentity()` queues an `identify` event for `POST /v1/batch`. Its
`properties.idempotency_key` matches the event's top-level `id`, and both are
retained together when the SDK retries the queued event. The backend's V1
canonical resolution guard is tenant-scoped Redis event-ID dedupe with a
24-hour TTL; V2 uses durable event uniqueness and an at-least-once outbox.
This protects ordinary retries, but V1 does not persist a resolver work receipt
or guarantee exactly-once resolution. See [SDK/API Contracts](SDK-API-CONTRACTS.md)
for the delivery limitations and the separate direct identify endpoint.

> **Native identity → subject-hints convergence (WS-C / Invariant #4, default OFF).**
> In legacy mode the SDK re-stamps the resolved canonical user id into its
> persisted identity after `/sdk/identity/resolve` and emits `journey_resumed`
> with the resolved tuple. Set `subjectHintsOnly = true` on `AetherConfig` to
> stop that client-side canonical re-stamp — the backend then resolves identity
> from the source-asserted subject hints the event carries, and the resolved id
> is still reported inside the `journey_resumed` observation for server use.

### Device Fingerprint

The SDK automatically generates a SHA-256 device fingerprint on initialization from: `ANDROID_ID`, `Build.MODEL`, `Build.MANUFACTURER`, OS version, display metrics (width, height, density), locale, timezone, and available processors (via `MessageDigest`).

The fingerprint is stamped as `context.fingerprint.id` — but stamping is
**consent-gated in GDPR mode**: until `analytics` consent is granted, the
fingerprint is omitted from event context (and from identity-resolve calls).
Only the composite hash is sent — raw device signals are never transmitted.

### Automation Evidence

Every event's `device.automation` carries two booleans for agent / automation
detection: `testHarness` (the monkey, the user test harness on API 29+, or an
instrumentation framework such as Espresso, UiAutomator or Appium's
UiAutomator2 server loaded in the app process) and `emulator`. Aether
classifies `testHarness: true` as automation; `emulator` is evidence only.
Accessibility services are never inspected. See
[Agent Detection Reliability](../architecture/AGENT-DETECTION-RELIABILITY.md).

### Device Integrity (Play Integrity)

Opt in with `AetherConfig(deviceIntegrity = true)` and add
`com.google.android.play:integrity` to the app (the SDK links it `compileOnly`;
set `playIntegrityCloudProjectNumber` outside Play distribution). The SDK
requests an integrity token with a single-use Aether challenge as its nonce once
per token lifetime and attaches the server-issued token to every event as
`device.integrity.token`. See
[Agent Detection Reliability](../architecture/AGENT-DETECTION-RELIABILITY.md) §4.7.

## Wallet Tracking

```kotlin
// Wallet connected
Aether.walletConnected(
    address = "7xKXtg2CW87d97TXJSDpbD5jBkheT3hZ4GZ6gYgk6P3",
    walletType = "samsung_wallet",
    chainId = "solana:mainnet",
    vm = "svm",
    provider = "samsung_wallet"
)

// Wallet disconnected
Aether.walletDisconnected(address = "7xKXtg2CW87d97TXJSDpbD5jBkheT3hZ4GZ6gYgk6P3")

// Transaction sent
Aether.walletTransaction(
    txHash = "0xabc123...",
    chainId = "eip155:1",
    vm = "evm",
    value = "1.5",
    properties = mapOf("token" to "ETH")
)
```

Call this only from a host-app callback or another authorized source. The SDK
does not inspect Samsung Wallet or other apps. `vm` keeps address
normalization and is recorded with the wallet observation. The backend uses
wallet metadata when processing accepted source-authorized events; its legacy
`/sdk/identity/resolve` endpoint ignores unverified wallet claims.
When a connected wallet is present, `walletTransaction` includes its address
as source context. The backend records this as `source_observed`; chain
verification is required before the transaction can represent execution,
payment, or finality in the graph.

## Consent Management

The native queue checks every required purpose for all events before enqueue
and again before each send, including restored batches and retries. For
example, `content_impression` needs both `analytics` and `personalization`
even when GDPR mode is off. The enqueue check and `context.consent` use the
same snapshot. Changes to grants take effect on the next queue check without
altering any snapshot already in use.

The platform's canonical consent registry
(`packages/shared/contracts/consent-registry.json`) defines the purposes:
base purposes `analytics`, `marketing`, `personalization`, `web3`, `agent`,
`commerce`, plus explicit opt-in purposes `financial_activity`, `credit`,
`location`, `economic_observability`, `cross_chain_observability`, and
`fraud_prevention`, which always require separate opt-in and are never granted
by an accept-all path. Present each explicit opt-in purpose as a separate
consent choice in your UI.

The Android runtime exposes every registry purpose as `canonicalConsentPurposes`, each stamped
into per-event `context.consent`, and the explicit opt-in purposes as
`explicitOptInPurposes`. `grantAll()` grants the canonical purposes minus the explicit opt-in ones.
`validate_sdk_parity` fails if either list drifts from `packages/shared/consent.ts`.

```kotlin
// Grant specific purposes
Aether.grantConsent(listOf("analytics", "marketing"))

// Grant every base purpose (never an explicit opt-in purpose)
Aether.grantAll()

// Explicitly grant credit after showing separate consent UI
Aether.grantConsent(listOf("credit"))

// Revoke consent
Aether.revokeConsent(listOf("marketing"))

// Check current state
val state = Aether.getConsentState() // ["analytics", ...]

// Runtime canonical purposes
val purposes = Aether.canonicalConsentPurposes
// ["analytics", "marketing", "personalization", "web3", "agent", "commerce",
//  "financial_activity", "credit", "location", "economic_observability",
//  "cross_chain_observability", "fraud_prevention"]
```

### Consent receipts

After initialization, `grantConsent` and `revokeConsent` automatically send
anonymous choices to `POST /v1/consent/records`. The SDK saves pending decisions
per endpoint, key and site, then retries in order before sending new batches.
Saved grants also require the same anonymous device ID. Withdrawal purges
affected events from the live and persisted queues. A retry that spans
withdrawal and regrant cannot send the original event.
Legacy unscoped preferences do not supply new grants. Ask for a fresh choice
when the installation has none. Use the manual API below for canonical evidence.

```kotlin
// Build a deterministic canonical receipt locally
val receipt = Aether.buildCanonicalConsentReceipt(input)

// Build AND persist it to the backend (POST /v1/consent/records); suspend fun
val recorded = Aether.recordConsentReceipt(input)
```

`tenantId` is required and must match the tenant resolved from the configured
API key; `subjectId` or `anonymousId` and at least one purpose are required.
The install's site-bound publishable key may record receipts: the request
carries `X-Aether-Site` like event batches, and the backend refuses a
site-bound key without it.

## Ecommerce

```kotlin
// Product view
Aether.trackProductView(mapOf(
    "id" to "sku-001",
    "name" to "Widget Pro",
    "price" to 29.99,
    "category" to "tools"
))

// Add to cart
Aether.trackAddToCart(mapOf(
    "productId" to "sku-001",
    "quantity" to 2,
    "price" to 29.99
))

// Purchase
Aether.trackPurchase(
    orderId = "order-456",
    total = 29.99,
    currency = "USD",
    items = listOf(
        mapOf("productId" to "sku-001", "quantity" to 1, "price" to 29.99)
    )
)
```

The commerce helpers emit the canonical registry types with flat properties,
the same as the Web SDK: `trackProductView` sends `product_viewed`,
`trackAddToCart` sends `cart_item_added`, `trackRemoveFromCart` sends
`cart_item_removed`, `trackBeginCheckout` sends `checkout_started`,
`trackApplyCoupon` sends `coupon_applied` and `trackPurchase` sends
`order_completed` (`orderId`, `total`, `currency`, `items`). `id` is accepted
and sent as `productId`. So a product view reaches the Commerce 360 catalog and
a purchase becomes a revenue fact. Earlier versions sent `track`/`conversion`
events with the product nested, which the server could not use. All mobile
SDKs are certified against one shared script,
`packages/shared/contracts/sdk-certification-v1.json`.

## Feature Flags

Feature flags are fetched from the server on initialization and cached locally.

```kotlin
// Boolean check
if (Aether.isFeatureEnabled("dark-mode")) {
    enableDarkMode()
}

// Get value with default
val limit = Aether.getFeatureValue("upload-limit", default = 10)
```

## Deep Link Attribution

The SDK captures **12 ad platform click IDs** and all UTM parameters from deep links, storing them as campaign context that is included in every subsequent event via `buildContext()`.

**Supported click IDs:** `gclid`, `msclkid`, `fbclid`, `ttclid`, `twclid`, `li_fat_id`, `rdt_cid`, `scid`, `dclid`, `epik`, `irclickid`, `aff_id`

**Campaign context fields:** `source`, `medium`, `campaign`, `content`, `term`, `clickIds` (JSONObject), `referrerDomain`

**Email click tokens:** a signed per-recipient click token in the `ae`
parameter (`v<ver>.<payload>.<sig>`) is captured as
`acquisitionEvidence.clickToken` and stripped from every transmitted URL. An
`ae` value without that shape is the app's own parameter and is left alone. The
backend verifies the token and decides whether the visit belongs to the email
recipient (see `docs/product/comms/COMMS_GENERIC_WEBHOOK.md`).

Every attribution entry point is routed through the **canonical
acquisition-evidence parser** (shared `AcquisitionEvidence` schema v3): the URL
is sanitized, `entryMethod` and `destinationDomain` are set, and first-touch +
latest-touch evidence records are persisted. The active (unexpired)
latest-touch evidence rides on every event as `context.acquisitionEvidence`.
A deep link's host is the **destination** domain and is never written to
`referrerDomain` — `referrerDomain` is only populated from a real external
referrer (`Intent.EXTRA_REFERRER`).

All classification (organic, paid, social, email, direct) happens server-side via the backend `SourceClassifier` — the SDK ships raw signals only.

```kotlin
// In Activity.onCreate() — https links are recorded as verified-capable
// Android App Links ("android_app_link"); custom schemes as
// "manual_sdk_evidence"
override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    intent?.data?.let { uri ->
        Aether.handleDeepLink(uri.toString())
    }
}

// Warm-start deep links (singleTop / singleTask activities)
override fun onNewIntent(intent: Intent?) {
    super.onNewIntent(intent)
    Aether.onNewIntent(intent)
}

// QR codes the host app has already decoded (SDK never touches the camera).
// Parsed with entry method "qr_code"; emits qr_code_scanned.
Aether.handleQrScanResult(decodedUrl)

// NFC tag URIs the host app has already read (SDK never drives the radio).
// Parsed with entry method "nfc"; emits nfc_tag_read.
Aether.handleNfcUri(decodedUri)

// Stored evidence accessors (shared schema v3), null when absent/expired
val first = Aether.getFirstTouchAttribution()
val latest = Aether.getLatestTouchAttribution()
```

**Install referrer:** on first launch the SDK connects to the Play Install
Referrer API (when eligible) and routes the install referrer string through the
same canonical evidence parser, so install-time attribution and deep-link
attribution share one pipeline.

## Push Notification Tracking

```kotlin
// In FirebaseMessagingService or notification click handler
override fun onMessageReceived(message: RemoteMessage) {
    Aether.trackPushOpened(message.data)
}
```

## Configuration Reference

```kotlin
data class AetherConfig(
    val apiKey: String,
    val environment: Environment = Environment.PRODUCTION,
    val debug: Boolean = false,
    val endpoint: String = "https://api.olympuslabsml.com",
    val batchSize: Int = 10,
    val flushIntervalMs: Long = 5000L,
    val modules: ModuleConfig = ModuleConfig(),
    val privacy: PrivacyConfig = PrivacyConfig(),
    val manifestPublicKey: String? = null,   // base64url P-256 public key; when set,
                                             // unsigned/invalid remote manifests
                                             // are rejected (last-known-good kept)
    val autoResumeJourney: Boolean = true,   // Call /sdk/identity/resolve on init
    val onJourneyResumed:                    // Fires once when a prior session is matched
        ((resolvedAnonymousId: String, resolvedUserId: String?) -> Unit)? = null,
    val subjectHintsOnly: Boolean = false,   // Subject-hints identity (default OFF = legacy client-side canonical re-stamp)
    val encryptedDurableQueue: Boolean = false, // AES-GCM durable queue + server ack (default OFF = plaintext delete-before-ack)
    val siteId: String? = null               // Site a publishable key is bound to; sent as X-Aether-Site
) {
    enum class Environment { PRODUCTION, STAGING, DEVELOPMENT }
}

data class ModuleConfig(
    val activityTracking: Boolean = true,      // Auto-track Activity changes
    val deepLinkAttribution: Boolean = true,
    val pushTracking: Boolean = true,
    val walletTracking: Boolean = false,       // Wallet event tracking
    val purchaseTracking: Boolean = true,
    val errorTracking: Boolean = true,
    val experiments: Boolean = false,           // Removed in v7.0 — use feature flags
    val attributionEvidenceTtlDays: Int = 30    // First/latest-touch evidence TTL
)

data class PrivacyConfig(
    val gdprMode: Boolean = false,             // Require consent before tracking
    val anonymizeIP: Boolean = true             // Hash IP addresses
)
```

## Architecture

```
Activity Lifecycle / User Interactions
        │
    Raw Events (screen views, taps, wallet connects)
        │
    Device Fingerprint (SHA-256 via MessageDigest)
        │
    ConcurrentLinkedQueue (thread-safe event buffer)
        │
    Coroutine-based batch flush (every 5 seconds)
        │
    POST /v1/batch → Aether Backend
```

Every batch uses the `{ "batch": [...], "sentAt": "..." }` wire envelope.
Both the legacy sender and durable-ack sender use the same native envelope
builder. The shared fixture-backed test checks this client contract; it does
not establish Android device or customer-tenant graph behavior.

### What the SDK sends (event context):
- Event type, name, and raw properties (sensitive fields scrubbed recursively,
  including nested maps/lists)
- `os` `{name: "Android", version, sdkInt}` and `device` `{manufacturer, model, automation: {testHarness, emulator}}`
- `locale`, `timezone`, plus temporal provenance captured at the event's
  occurrence instant: `utcOffsetMinutes` (zone-at-instant, DST-correct),
  `timeZoneSource: "device"`, `clockSource: "device"`
- `network.type`, `library` `{name: "aether-android", version}`
- Device fingerprint hash (consent-gated in GDPR mode)
- Campaign context `{source, medium, campaign, content, term, clickIds, referrerDomain}` and active `acquisitionEvidence` (schema v3)
- Active journey snapshot (`journeyId`/`journeyName`/`journeyType`) on every event
- Per-purpose `consent` booleans and a monotonic per-session
  `sequence.event` counter (reset on session rotation) for gap/reorder
  detection at ingest
- Session ID, anonymous ID, user ID
- Optional source-native correlation context `context.correlation`
  (`{correlationId, causationId, traceId, spanId, parentObservationId}`),
  stamped on every outgoing event once the host app calls
  `Aether.setCorrelationContext(CorrelationContext(...))` (pass `null` to
  clear). The backend correlation block is additive — source-native values are
  never overwritten during normalization, and `parentObservationId` is carried
  end-to-end into `parent_observation_id`.

- The canonical envelope fields ingestion requires (`ENVELOPE_REQUIRED_FIELDS`):
  `sequence`, `schemaVersion: "1.0.0"` and `surface: "android"`. With envelope
  enforcement on (staging), an event missing any of them is rejected
  (`envelope_missing:<field>`); `tests/unit/test_sdk_envelope_fields.py` fails
  when an SDK stops stamping one.

### What the backend derives:
- IP geolocation (MaxMind GeoLite2)
- Identity resolution (cross-device matching)
- Traffic source classification (via `SourceClassifier` — 40+ social, 17+ search, 14 email domain tables)
- ML predictions (intent, bot detection)

## Auto Activity Tracking

When `activityTracking` is enabled, the SDK registers an `Application.ActivityLifecycleCallbacks` to automatically track Activity changes via `onActivityResumed()`. The activity's class simple name is used as the screen name.

## Lifecycle Integration

The SDK integrates with `ProcessLifecycleOwner` to:
- Emit `app_foreground` / `app_background` events
- Start new sessions on foreground
- Flush events on background

## Error Tracking

When `errorTracking` is enabled, the SDK installs a global `Thread.UncaughtExceptionHandler` that:
- Captures the stack trace (truncated to 2000 chars)
- Enqueues an error event
- Forwards to the default handler

## Thread Safety

- Event queue uses `ConcurrentLinkedQueue` (lock-free, thread-safe)
- Network operations run on `Dispatchers.IO` coroutine scope
- SharedPreferences access is atomic

## Data Persistence

- **Anonymous ID** and **User ID** persisted in `SharedPreferences` under `com.aether.sdk`
- **Device fingerprint** is generated on each init (deterministic — same result for same device)
- **Event queue** is persisted to `filesDir/aether_queue.json` (file-based, capped at 1000 events; flushed on foreground)
- **Encrypted durable queue (WS-C row 12, default OFF):** set
  `encryptedDurableQueue = true` on `AetherConfig` to encrypt the persisted
  queue file with AES-GCM (256-bit key held in the Android Keystore — never
  leaves secure hardware-backed storage; API 23+, below which it falls back to
  the legacy path) and switch to server-ack removal — events leave the queue
  only after the batch POST returns 2xx (legacy is delete-before-ack),
  preserving order and idempotency across kills. Ciphertext is self-describing
  (magic prefix `AETHERQ1`), so the legacy plaintext format is still read as
  the upgrade path when the flag is first enabled.
- **Server config** cached in memory (refreshed on each app launch)

## Health Agent

The health agent starts automatically after `initialize()`. It:
- POSTs a signed heartbeat to `/v1/diagnostics/sdk/heartbeat` every 60 seconds
- Fetches the remote manifest from `/v1/config/sdk/manifest` every 5 minutes
- Both are fire-and-forget; gated on analytics consent in GDPR mode (it starts
  when `analytics` is granted post-init)
- Applies the verified manifest natively: `rollout_percentage` gates event
  sampling and `features` merge into feature-flag resolution (previously the
  manifest was fetched and verified but never applied)

## Granular Agent Lifecycle Emitters

```kotlin
Aether.agentRegistered(agentId, properties)
Aether.agentTaskCreated(taskId, actorId, properties)
Aether.agentTaskCompleted(taskId, properties)
Aether.agentTaskFailed(taskId, reason, properties)
Aether.agentEscalatedToHuman(taskId, reason, properties)
Aether.agentOutcomeRecorded(taskId, outcome, properties)
// ... 13 more — see AetherHealthAgent for full list
```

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

## x402 Lifecycle Emitters

```kotlin
Aether.x402ResourceRequested(resourceId, properties)
Aether.x402PaymentRequired(resourceId, amount, currency, properties)
Aether.x402PaymentSettled(paymentId, properties)
Aether.x402AccessGranted(resourceId, properties)
// ... 10 more
```

## Rewards Emitters

```kotlin
Aether.rewardActionQueued(campaignId, ruleId, properties)
Aether.rewardProofGenerated(campaignId, proofId, properties)
Aether.rewardDelivered(campaignId, rewardId, properties)
Aether.rewardClaimSubmitted(campaignId, claimId, properties)
```

## Ecommerce Additions (8.9.0)

```kotlin
Aether.trackRemoveFromCart(mapOf("productId" to "sku-001", "quantity" to 1))
Aether.trackApplyCoupon(couponCode, properties)
Aether.trackBeginCheckout(cartValue, currency = "USD", properties)
```

## Payments & WalletConnect helpers

```kotlin
// status: "initiated" | "completed" | "failed" → payment_* canonical events
Aether.trackGooglePayPayment(status = "completed", amount = 29.99, currency = "USD")

// After a WalletConnect v2 session is established or resumed
Aether.trackWalletConnectSession(topic, address, chainId)
```

## UI Interaction Instrumentation

Native UI interaction capture (spec §12) emits the canonical
`ui_interaction_observed` event (`analytics` consent) through the shared
`observe()` path via the `AetherInteraction` / `AetherInteractionCompose`
helpers (View and Jetpack Compose). Interactions without a stable control ID
are dropped rather than emitted unlabeled. Related canonical event types
`qr_code_scanned`, `nfc_tag_read`, and `app_clip_invoked` are registered under
`analytics` consent.

## Journeys

Journey lifecycle parity with the web SDK: `startJourney`, `pauseJourney`,
`resumeJourney`, `continueJourney`, `checkpointJourney`, `completeJourney`,
`abandonJourney`, `getCurrentJourney`. The active journey snapshot is stamped
on every event's context.

`createJourneyHandoff(ttlSeconds?)` (suspend) returns a single-use `JourneyHandoffToken` for the
current journey, to be handed to another device as `aether_handoff=<token>`;
`redeemJourneyHandoff(token)` continues a journey from one. Both return `null` on any failure
and a redemption is an `explicit_handoff` link that never merges identities. Requires the
backend flag `JOURNEY_HANDOFF_ENABLED` and identity-link consent.

## Reward Event Types (A6)

Four reward lifecycle events are supported via `Aether.track()`:

| Event type | When to emit |
|---|---|
| `reward_action_queued` | When a reward action has been queued for the user |
| `reward_proof_generated` | When an on-chain claim proof is ready for wallet submission |
| `reward_delivered` | When the tenant system confirms reward delivery |
| `reward_claim_submitted` | When the user submits a claim (on-chain or off-chain) |

Emit using `Aether.track()` with `campaignId`, `ruleId`, and `rewardIdempotencyKey` in properties. These events flow through `POST /v1/batch` and are processed by the reward eligibility pipeline on the backend. The SDK does not evaluate eligibility — that is handled server-side by the Aether reward policy engine.
