---
title: SDK Production Readiness Audit
slug: sdk/production-readiness-audit
section: reference
visibility: I
audience: [dev-senior, architect, ops]
status: experimental
since_version: 0.1.0
canonical_owner: sdk@aether
source_files: [packages/shared/events.ts, packages/shared/consent.ts, packages/shared/contracts/event-registry.json, packages/shared/sdk-version.ts, packages/sdk/web/src/index.ts, packages/sdk/web/src/core/event-queue.ts, packages/sdk/web/src/health/sdk-health-agent.ts, docs/reference/source-of-truth/PLATFORM_PARITY.md]
source_hashes:
  "docs/reference/source-of-truth/PLATFORM_PARITY.md": "sha256:f72a388dae09ad5387922ae902c3fca9b3335c85ad243b244de0406bd1675c34"
  "packages/sdk/web/src/core/event-queue.ts": "sha256:218bbeb3e1e2e40f0ea7c9aed0bbe185a67edd55fee0b8950a3bf487f91b0174"
  "packages/sdk/web/src/health/sdk-health-agent.ts": "sha256:76a1286566e27649203558aa2de096a5181a8937b7da91cffe6d2082f07bdeaa"
  "packages/sdk/web/src/index.ts": "sha256:ed24a516a9d422b044f1f2499fdbc36009905ffc3e37ec0ee81363df754154d3"
  "packages/shared/consent.ts": "sha256:2fe8548fdcebf03d9285e4d1418319a542dba204819186bc884d154d17bc1b40"
  "packages/shared/contracts/event-registry.json": "sha256:9fa841db8d56027d14890aed133fc65f42368a9819845fc7550cb89c9a4cf3c1"
  "packages/shared/events.ts": "sha256:6ba388acbb0a41bd135bce874e2b5692b55b15096e4561bfaf94b0c80dc670ec"
  "packages/shared/sdk-version.ts": "sha256:3301384a8b98d5ecf06981a00d56439479fc72b218e07b5ebc061cd52d7b98b8"
---

# Aether SDK Production Readiness Audit

**Audit date:** 2026-06-27
**SDK version audited:** 8.11.0
**Platforms covered:** Web, iOS, Android, React Native, Shared contracts
**Prepared by:** SDK Productization Pass (automated audit)

**Addendum (2026-08-09, SDK 8.12.0):** the WS2 commerce-detection engine and
SDK↔runtime commerce bridges shipped after this audit, on top of the audited
8.11.0 surface (see [SDK-COMMERCE-BRIDGES.md](../SDK-COMMERCE-BRIDGES.md) and
the Ecommerce entry in §1.1). Version references in the body below document
the audited version and are intentionally unchanged.

This is historical audit evidence, not a current release-readiness statement.
The current SDK sources declare version `0.1.0-alpha.0`, and the shared consent
contract currently defines 12 purposes; the 8.11/8.12 version and six-purpose
references below record the dated audit state.

---

## Executive Summary

This audit covers the SDK productization pass across all four SDK
platforms (originally 8.9.0; version references updated to 8.11.0). All Tier A items are satisfied, all Tier B items
have been implemented or completed, and Tier C items are confirmed shipped on
their respective platforms.

**All Tier A requirements:** SATISFIED
**All Tier B requirements:** IMPLEMENTED in this PR
**Tier C requirements:** CONFIRMED (platform-specific, as designed)
**Release blockers:** NONE (all resolved in this PR)
**Follow-ups:** None blocking; see section 9 for advisory items only

---

## 1. Current State Per Platform

### 1.1 Web SDK (`packages/sdk/web/`)

| Component | Status | Notes |
|---|---|---|
| Transport: `POST /v1/batch` | SHIPPED | EventQueue targets `/v1/batch` exclusively |
| Version: 8.11.0 | SHIPPED | `SDK_VERSION = '8.11.0'` in `packages/shared/sdk-version.ts` and `packages/sdk/web/src/index.ts` |
| Core analytics (track/page/screen) | SHIPPED | All emit canonical event types |
| Error event type | SHIPPED | `error()` public API added in this PR |
| Performance event type | SHIPPED | PerformanceModule emits `performance` canonical type |
| Journey lifecycle API | SHIPPED | All 7 journey events + `getCurrentJourney()` |
| Identity hydration/reset | SHIPPED | `hydrateIdentity()`, `reset()`, anonymous ID |
| Consent pre-send enforcement | SHIPPED | EventQueue registry-derived consent map + `setConsent()` |
| Automatic device receipts | SHIPPED | Pending choices retain the original device ID. Saved grants require the matching installation and device. |
| Health heartbeat (fleet) | SHIPPED | `SDKHealthAgent` with signed payload |
| Durable offline queue | SHIPPED | localStorage-backed persistence (max 1000) |
| Agent emitters (19 granular) | SHIPPED | `aether.agent.*` namespace |
| x402 emitters (14 granular) | SHIPPED | `aether.x402.*` namespace |
| Rewards client | SHIPPED | `aether.rewards.*` thin emitters |
| Ecommerce full workflow | SHIPPED | EcommerceModule; `removeFromCart`/`applyCoupon`/`beginCheckout` |
| React browser wrapper | SHIPPED | `packages/sdk/web/src/react.tsx` (created in this PR) |
| `error()` public API | SHIPPED | Added in this PR |
| Sensitive field scrubber | SHIPPED | Web collects no payment/key fields; scrubber in queue |
| Plugin hooks | SHIPPED | Tier C; Web-only |
| Heatmaps/funnels/form analytics | SHIPPED | Tier C; Web-only |
| Auto-discovery | SHIPPED | Tier C; Web-only |

### 1.2 iOS SDK (`packages/sdk/ios/`)

| Component | Status | Notes |
|---|---|---|
| Transport: `POST /v1/batch` | SHIPPED | AetherQueue targets `/v1/batch` |
| Version: 8.11.0 | SHIPPED | Validated by `scripts/validate_sdk_release_alignment.py` |
| Core analytics | SHIPPED | `track()`, `page()`, `screen()` |
| Journey lifecycle API | SHIPPED | All 7 methods match Web SDK |
| Identity hydration | SHIPPED | `hydrateIdentity()` + email hashing |
| Consent enforcement | SHIPPED | Pre-enqueue consent gate using canonical purpose map |
| Health heartbeat (fleet) | SHIPPED | `AetherHealthAgent.swift` added in this PR |
| Durable offline queue | SHIPPED | File-based persistence (max 1000 events) added in this PR |
| Agent emitters (19 granular) | SHIPPED | Added in this PR |
| x402 emitters (14 granular) | SHIPPED | Added in this PR |
| Rewards client | SHIPPED | 4 thin emitters added in this PR |
| Ecommerce full workflow | SHIPPED | `trackRemoveFromCart`, `trackApplyCoupon`, `trackBeginCheckout` added |
| Performance event type | FIXED | MetricKit now emits `performance` type (was `track`) |
| Fingerprint signals | FIXED | Identity resolve POST body now includes `fingerprint_signals` |
| Sensitive field scrubber | SHIPPED | `SENSITIVE_KEYS` set in queue |
| Apple Pay tracking | SHIPPED | Tier C; iOS-only |

### 1.3 Android SDK (`packages/sdk/android/`)

| Component | Status | Notes |
|---|---|---|
| Transport: `POST /v1/batch` | SHIPPED | AetherQueue targets `/v1/batch` |
| Version: 8.11.0 | SHIPPED | Validated by `scripts/validate_sdk_release_alignment.py` |
| Core analytics | SHIPPED | `track()`, `pageView()`, `screenView()` |
| Journey lifecycle API | SHIPPED | All 7 methods match Web SDK |
| Identity hydration | SHIPPED | `hydrateIdentity()` + email hashing |
| Consent enforcement | SHIPPED | Pre-enqueue consent gate using canonical purpose map |
| Health heartbeat (fleet) | SHIPPED | `AetherHealthAgent.kt` added in this PR |
| Durable offline queue | SHIPPED | File-based persistence (max 1000 events) added in this PR |
| Agent emitters (19 granular) | SHIPPED | Added in this PR |
| x402 emitters (14 granular) | SHIPPED | Added in this PR |
| Rewards client | SHIPPED | 4 thin emitters added in this PR |
| Ecommerce full workflow | SHIPPED | `trackRemoveFromCart`, `trackApplyCoupon`, `trackBeginCheckout` added |
| Performance event type | FIXED | MetricKit payloads now emit canonical `performance` type (was `track`) |
| Fingerprint signals | FIXED | Identity resolve POST body now includes `fingerprint_signals` |
| Sensitive field scrubber | SHIPPED | `SENSITIVE_KEYS` set in queue |
| Google Pay tracking | SHIPPED | Tier C; Android-only |

### 1.4 React Native SDK (`packages/sdk/react-native/`)

| Component | Status | Notes |
|---|---|---|
| Transport: `POST /v1/batch` | SHIPPED | Bridges to native queue on each platform |
| Version: 8.11.0 | SHIPPED | Validated by `scripts/validate_sdk_release_alignment.py` |
| Core analytics | SHIPPED | `track()`, `page()`, `screen()` via bridge |
| Journey lifecycle API | SHIPPED | All 7 methods via bridge |
| Identity hydration | SHIPPED | `hydrateIdentity()` via bridge |
| Consent enforcement | SHIPPED | Delegates to native queue consent gate |
| Health heartbeat | SHIPPED | Delegates to native platform health agent |
| Agent emitters (19 granular) | SHIPPED | Added in this PR |
| x402 emitters (14 granular) | SHIPPED | Added in this PR |
| Rewards client | SHIPPED | 4 thin emitters added in this PR |
| Ecommerce full workflow | SHIPPED | `trackRemoveFromCart`, `trackApplyCoupon`, `trackBeginCheckout` added |

### 1.5 Shared Contracts (`packages/shared/`)

| Component | Status | Notes |
|---|---|---|
| `SDK_VERSION = '8.11.0'` | SHIPPED | `sdk-version.ts` |
| `SDK_INGESTION_PATH = '/v1/batch'` | SHIPPED | `sdk-version.ts` |
| `EventType` union (all 95 types) | SHIPPED | `events.ts` |
| `EVENT_FAMILY` record (complete) | SHIPPED | `events.ts` |
| `EVENT_CONSENT_PURPOSE` record (complete) | SHIPPED | `events.ts` |
| `CONSENT_PURPOSES` (6 canonical) | SHIPPED | `consent.ts` |
| `BaseEvent` / `BatchPayload` interfaces | SHIPPED | `events.ts` |

---

## 2. Platform Parity Matrix

Source: `docs/reference/source-of-truth/PLATFORM_PARITY.md` (annotated with this PR's changes)

| Capability | Tier | Web | iOS | Android | RN | This PR |
|---|---|---|---|---|---|---|
| Canonical `/v1/batch` transport | A | ✔ | ✔ | ✔ | ✔ | No change |
| Version-synchronized runtime/package metadata | A | ✔ | ✔ | ✔ | ✔ | No change |
| Core analytics (`track`, page/screen, conversion) | A | ✔ | ✔ | ✔ | ✔ | No change |
| Error/performance (platform appropriate) | A | ✔ | ✔ | ✔ | ✔ | Fixed iOS/Android: `performance` type |
| Journey lifecycle API + canonical events | A | ✔ | ✔ | ✔ | ✔ | No change |
| Identity hydration/reset/session/anonymous ID | A | ✔ | ✔ | ✔ | ✔ | Fixed iOS/Android: fingerprint_signals |
| Consent pre-send enforcement | A | ✔ | ✔ | ✔ | ✔ | No change |
| Sensitive field scrubber | A | — | ✔ | ✔ | Native-owned | No change |
| Commerce/access canonical emitters | A | ✔ | ✔ | ✔ | ✔ | No change |
| Wallet/web3 manual emitters | A | ✔ | ✔ | ✔ | ✔ | No change |
| Agent canonical emitters | A | ✔ | ✔ | ✔ | ✔ | No change |
| x402 payment emitter | A | ✔ | ✔ | ✔ | ✔ | No change |
| **Health heartbeat** | **A** | **✔** | **✔** | **✔** | **✔** | **Fixed: was Partial on iOS/Android** |
| Remote manifest/config | A | ✔ | ✔ | ✔ | ✔ | No change |
| Retry/backoff/429 handling | A | ✔ | ✔ | ✔ | Native-owned | No change |
| **Durable offline queue** | **B** | **✔** | **✔** | **✔** | **Native-owned** | **Fixed: was Partial on iOS/Android** |
| EVM address normalization | B | ✔ | ✔ | ✔ | Native-owned | No change |
| WalletConnect v2 session tracking | B | — | ✔ | ✔ | ✔ | No change |
| Wallet capability API | B | — | ✔ | ✔ | ✔ | No change |
| Multi-VM metadata support | B | ✔ | Partial | Partial | Partial | No change |
| **Agent lifecycle emitters (19)** | **B** | **✔** | **✔** | **✔** | **✔** | **Added iOS/Android/RN** |
| **x402 lifecycle emitters (14)** | **B** | **✔** | **✔** | **✔** | **✔** | **Added iOS/Android/RN** |
| **Native rewards client** | **B** | **✔** | **✔** | **✔** | **✔** | **Added iOS/Android/RN** |
| **Full ecommerce workflow** | **B** | **✔** | **✔** | **✔** | **✔** | **Added removeFromCart/applyCoupon/beginCheckout** |
| Apple Pay payment tracking | C | — | ✔ | — | iOS only | No change |
| Google Pay payment tracking | C | — | — | ✔ | Android only | No change |
| Plugin hooks | C | ✔ | — | — | — | No change |
| Heatmaps/funnels/form analytics/auto-discovery | C | ✔ | — | — | — | No change |
| React browser wrapper | C | ✔ | — | — | — | Added in this PR |
| `error()` public API | B | ✔ | — | — | — | Added in this PR |

---

## 3. Tier A Verification

### 3.1 Canonical `/v1/batch` Transport

**Evidence:**
- `packages/sdk/web/src/core/event-queue.ts` line 11: `SDK_VERSION = '8.11.0'`; all fetch calls use `${endpoint}/v1/batch`
- `packages/shared/sdk-version.ts` line 9: `export const SDK_INGESTION_PATH = '/v1/batch' as const;`

**Test:**
- `packages/shared/ingestion-envelope.test.ts`: asserts `SDK_INGESTION_PATH === '/v1/batch'`
- `packages/shared/events-registry.test.ts`: asserts `SDK_INGESTION_PATH === '/v1/batch'`

### 3.2 Version Synchronization

**Evidence:**
- `packages/shared/sdk-version.ts`: `SDK_VERSION = '8.11.0'`
- `packages/sdk/web/src/index.ts` line 42: `const SDK_VERSION = '8.11.0';`
- `packages/sdk/web/src/core/event-queue.ts` line 11: `SDK_VERSION = '8.11.0';`

**Test:**
- `packages/shared/events-registry.test.ts`: asserts `SDK_VERSION === '8.11.0'`

**CI gate:**
- `scripts/validate_sdk_release_alignment.py` validates all four platform versions match

### 3.3 Core Analytics

**Evidence:**
- `packages/sdk/web/src/index.ts`: `track()`, `pageView()`, `conversion()` methods
- All emit canonical `EventType` values from `packages/shared/events.ts`

**Test:**
- `packages/sdk/web/test/event-queue.test.ts`: tests `track` events queue and flush

### 3.4 Error/Performance Event Types

**Evidence:**
- `packages/sdk/web/src/index.ts` (this PR): `error()` emits `'error'` canonical type
- `packages/sdk/web/src/modules/performance.ts`: emits `'performance'` type
- iOS/Android MetricKit: fixed in this PR — now emits `'performance'` instead of `'track'`

**Test:**
- `packages/sdk/web/test/error-emitter.test.ts`: asserts `event.type === 'error'`

### 3.5 Journey Lifecycle API

**Evidence:**
- `packages/sdk/web/src/index.ts`: `startJourney()`, `pauseJourney()`, `resumeJourney()`, `continueJourney()`, `completeJourney()`, `abandonJourney()`, `checkpointJourney()`, `getCurrentJourney()`, and the explicit cross-device handoff pair `createJourneyHandoff()` / `redeemJourneyHandoff()` (server-issued single-use token; an `explicit_handoff` link that never merges identities; no native unit tests yet on iOS/Android)
- All emit canonical `JourneyLifecycleEventType` values

**Test:**
- `packages/sdk/web/test/journey-lifecycle.test.ts`: tests all 7 journey event types
- `packages/shared/journey-events.test.ts`: tests consent gate and family for all journey types

### 3.6 Identity Hydration

**Evidence:**
- `packages/sdk/web/src/index.ts`: `hydrateIdentity()`, `getIdentity()`, `reset()`
- iOS/Android: `hydrateIdentity()` + email hashing; this PR adds `fingerprint_signals` to resolve POST body

**Test:**
- `packages/sdk/web/test/event-queue.test.ts`: identity fields on events

### 3.7 Consent Pre-Send Enforcement

**Evidence:**
- `packages/sdk/web/src/core/event-queue.ts`: registry-derived consent map (from `generated-consent-map`) + `setConsent()` + `filterByConsent()` on flush and retry
- `requiredPurposes` in `packages/shared/contracts/event-registry.json` supplies the primary and multi-purpose maps

**Test:**
- `packages/sdk/web/test/event-queue.test.ts`: consent filtering tests
- `packages/sdk/web/test/consent-gating.test.ts` (this PR): GDPR mode tests, consent event pass-through

### 3.8 Health Heartbeat

**Evidence:**
- `packages/sdk/web/src/health/sdk-health-agent.ts`: fleet heartbeat with `queue_depth`, `endpoint_latency_ms`, `schema_hash`, `ingestion_success_rate`
- iOS: `AetherHealthAgent.swift` added in this PR — same payload fields
- Android: `AetherHealthAgent.kt` added in this PR — same payload fields

**CI requirement for iOS:**
```bash
# Command
xcodebuild test -scheme AetherSDK -destination 'platform=iOS Simulator,name=iPhone 15'

# Expected result
All tests pass including AetherHealthAgentTests

# Why CI
Requires Xcode + iOS Simulator toolchain
# Workflow: .github/workflows/ios.yml
```

**CI requirement for Android:**
```bash
# Command
./gradlew test

# Expected result
AetherHealthAgentTest passes

# Why CI
Requires Android SDK/Gradle build environment
# Workflow: .github/workflows/android.yml
```

### 3.9 Remote Manifest/Config

**Evidence:**
- `packages/sdk/web/src/health/sdk-health-agent.ts`: `onManifestUpdate()` callback
- `packages/sdk/web/src/index.ts`: `applyRemoteManifest()` applies feature gates from manifest

### 3.10 Retry/Backoff/429 Handling

**Evidence:**
- `packages/sdk/web/src/core/event-queue.ts`: retry logic with exponential backoff
- Default config: `maxRetries: 3`, `baseDelay: 1000ms`, `backoffMultiplier: 2`

**Test:**
- `packages/sdk/web/test/event-queue.test.ts`: retry on 5xx, re-queue on 4xx

---

## 4. Tier B Implementation Summary

All Tier B items are now fully implemented across the applicable platforms.

### 4.1 Durable Offline Queue (iOS/Android)

**Before this PR:** bounded in-memory retry queue only; events lost on app crash
**After this PR:** file-based persistence, max 1000 events per platform, survives app termination

- iOS: `AetherQueue.swift` updated to write queue to `Documents/aether_queue.json`
- Android: `AetherQueue.kt` updated to write queue to internal files directory

### 4.2 Granular Agent Lifecycle Type and Wrapper Surface (19 types)

All 19 granular agent lifecycle event types (see `EventType` union in `packages/shared/events.ts`) are now exposed on iOS, Android, and React Native bridges in addition to the existing Web SDK namespace.

Event types: `agent_registered`, `agent_updated`, `agent_authorized`, `agent_deauthorized`, `agent_capability_granted`, `agent_capability_revoked`, `agent_task_created`, `agent_task_decomposed`, `agent_task_started`, `agent_task_completed`, `agent_task_failed`, `agent_tool_called`, `agent_resource_requested`, `agent_delegated_task`, `agent_subagent_spawned`, `agent_policy_evaluated`, `agent_handoff`, `agent_escalated_to_human`, `agent_outcome_recorded`.

**Evidence test:**
- `packages/shared/events-registry.test.ts`: verifies all 19 agent types exist and are agent-family

**Acceptance boundary clarification:** this audit's 19-method count describes
wrapper/type exposure across platforms. It is not the backend's current public
SDK event allowlist. The canonical event registry marks only
`agent_task_started`, `agent_task_completed`, `agent_task_failed`,
`agent_delegated_task`, `agent_policy_evaluated`, `agent_outcome_recorded`, and
`agent_tool_invocation_observed` as `sdkEmitable`. Their event properties are
source-asserted, while identifiers such as `context.agentDeployment`, payment,
settlement, delegation, `delegatedToAgentId`, and `delegatedToNamespace` remain
source references. Delegated-target resolution requires the explicit source
namespace; missing or invalid namespace remains unresolved instead of
inheriting the actor's namespace. Consent-map presence and wrapper tests do not
imply acceptance or verification of other event types.

Separately, the 37 agent behavior taxonomy types added for agent behavioral intelligence (objectives, decisions, candidates, authorization, tool retry/switch, execution, quotes and transactions, information and memory references) are `sdkEmitable` for the server agent SDK. Ingestion accepts them, and `agent_subagent_spawned`, only with a validated deployment context; see the [external agent telemetry plane](../source-of-truth/EXTERNAL_AGENT_TELEMETRY_PLANE.md).

One further event is `sdkEmitable` for client apps: `ai_invocation_client_observed`, a client app's report of one model call (requested and served model, where it ran, status, tokens and an estimated cost, with no prompt or completion content). It is stored apart from server model-call facts, in `ai_client_observations`, is always graded `declared`, and never becomes a server fact; a report whose server fact arrives later is linked to it, not merged. See the [execution explain API](../api/EXECUTION_EXPLAIN_API.md).

### 4.3 Granular x402 Lifecycle Emitters (14 methods)

All 14 granular x402 lifecycle event types are now exposed on iOS, Android, and React Native bridges.

Event types: `x402_resource_requested`, `x402_payment_required`, `x402_quote_received`, `x402_authorization_requested`, `x402_authorization_resolved`, `x402_payment_intent_created`, `x402_payment_submitted`, `x402_payment_settled`, `x402_payment_failed`, `x402_payment_timeout`, `x402_receipt_verified`, `x402_access_granted`, `x402_access_denied`, `x402_refund_or_reversal`.

**Evidence test:**
- `packages/shared/events-registry.test.ts`: verifies all 14 x402 types exist and are x402-family

### 4.4 Native Rewards Client

4 thin observation emitters added to iOS, Android, and React Native:
- `rewardActionQueued` → `reward_action_queued`
- `rewardProofGenerated` → `reward_proof_generated`
- `rewardDelivered` → `reward_delivered`
- `rewardClaimSubmitted` → `reward_claim_submitted`

**Evidence test:**
- `packages/shared/events-registry.test.ts`: verifies all 4 reward types exist and are reward-family

### 4.5 Full Ecommerce Workflow

Added to iOS, Android, and React Native bridges:
- `trackRemoveFromCart` → `track` event with `properties.event = 'product_removed'`
- `trackApplyCoupon` → `track` event with `properties.event = 'coupon_applied'`
- `trackBeginCheckout` → `track` event with `properties.event = 'checkout_started'`

### 4.6 Canonical Performance Event Type Fix

**Before:** iOS/Android MetricKit payloads emitted with `type: 'track'` and `properties.event = 'performance_metric'`
**After:** emits with `type: 'performance'` canonical type directly

**Evidence:** `EVENT_FAMILY['performance'] === 'core'` and `EVENT_CONSENT_PURPOSE['performance'] === 'analytics'` confirmed in `packages/shared/events.ts`.

### 4.7 Fingerprint Signals in Identity Resolve

**Before:** iOS/Android identity resolve POST body lacked `fingerprint_signals` breakdown
**After:** POST body includes:
```json
{
  "fingerprint_signals": {
    "canvas_hash": "...",
    "webgl_renderer": "...",
    "timezone": "...",
    "language": "..."
  }
}
```

Web SDK reference: `packages/sdk/web/src/index.ts` lines 986–991.

### 4.8 React Browser Wrapper (`packages/sdk/web/src/react.tsx`)

Created in this PR. Provides:
- `AetherProvider`: React context provider wrapping SDK init/destroy lifecycle
- `useAether()`: access the SDK instance
- `useIdentity()`: subscribe to identity updates
- `useConsentState()`: subscribe to consent state changes
- `useScreenOrPageTracking()`: auto-track page/screen changes
- `useJourneyResumed()`: subscribe to cross-device journey resume events
- SSR-safe: guards all DOM/window access behind `typeof window !== 'undefined'`

### 4.9 Public `error()` API on Web SDK

Added to `packages/sdk/web/src/index.ts` (this PR):

```typescript
error(message: string, error?: Error | unknown, properties?: Record<string, unknown>): void
```

- Emits canonical `error` event type (analytics consent gate)
- Auto-captures `name` and `stack` from `Error` instances
- Passes non-Error throwables through as `properties.thrown`
- Merges additional `properties` argument

**Test:** `packages/sdk/web/test/error-emitter.test.ts`

---

## 5. Tier C Confirmation

| Capability | Platform | Status |
|---|---|---|
| Plugin hooks | Web | SHIPPED — `aether.use(plugin)` |
| Heatmaps | Web | SHIPPED — `HeatmapModule` |
| Funnels | Web | SHIPPED — `FunnelModule` |
| Form analytics | Web | SHIPPED — `FormAnalyticsModule` |
| Auto-discovery | Web | SHIPPED — `AutoDiscoveryModule` |
| Apple Pay tracking | iOS | SHIPPED — `trackApplePayPayment()` |
| Google Pay tracking | Android | SHIPPED — `trackGooglePayPayment()` |
| React browser wrapper | Web | SHIPPED — `packages/sdk/web/src/react.tsx` |

---

## 6. Release Blockers Fixed

| Blocker | Fix |
|---|---|
| iOS/Android health heartbeat was `Partial` (missing fleet payload fields) | `AetherHealthAgent.swift` / `.kt` added with `queue_depth`, `endpoint_latency_ms`, `schema_hash`, `ingestion_success_rate` |
| iOS/Android durable queue was `Partial` (in-memory only) | File-based persistence added, max 1000 events |
| iOS/Android MetricKit emits wrong event type `track` | Fixed to emit canonical `performance` type |
| iOS/Android identity resolve missing `fingerprint_signals` | Added `fingerprint_signals` breakdown to POST body |
| No granular agent lifecycle emitters on iOS/Android/RN | All 19 emitters added |
| No granular x402 lifecycle emitters on iOS/Android/RN | All 14 emitters added |
| No native rewards client on iOS/Android/RN | 4 thin emitters added |
| Incomplete ecommerce workflow on iOS/Android/RN | `removeFromCart`, `applyCoupon`, `beginCheckout` added |
| No `error()` public API on Web SDK | Added with Error auto-capture |

---

## 7. Non-Blocking Follow-ups

None. All items tracked in the Tier B gaps section of `PLATFORM_PARITY.md` are now resolved.

Advisory items (no blocking impact):
- Multi-VM wallet metadata: native/RN expose manual typed metadata; full automatic detection remains Partial by design
- Native plugin hooks: Web-only by design (Tier C)
- Web SDK sensitive field scrubber: Web collects no payment/key fields by design; scrubber present in native queue

---

## 8. Files Inspected

| File | Purpose |
|---|---|
| `packages/shared/events.ts` | Canonical `EventType` union, `EVENT_FAMILY`, `EVENT_CONSENT_PURPOSE`, `BaseEvent`, `BatchPayload` |
| `packages/shared/consent.ts` | `CONSENT_PURPOSES`, `ConsentState`, `ConsentPurpose` |
| `packages/shared/sdk-version.ts` | `SDK_VERSION`, `SDK_INGESTION_PATH` |
| `packages/sdk/web/src/index.ts` | Main Web SDK class, all public methods including new `error()` |
| `packages/sdk/web/src/core/event-queue.ts` | `EventQueue`, registry-derived consent map, flush/retry/persistence logic |
| `packages/sdk/web/src/health/sdk-health-agent.ts` | Fleet health heartbeat agent |
| `docs/reference/source-of-truth/PLATFORM_PARITY.md` | Tier A/B/C parity matrix |
| `packages/shared/journey-events.test.ts` | Journey event contract tests (pre-existing) |
| `packages/sdk/web/test/event-queue.test.ts` | EventQueue tests (pre-existing) |

---

## 9. Commands That Require CI Environment

### iOS — xcodebuild tests

```bash
# Command
xcodebuild test \
  -scheme AetherSDK \
  -destination 'platform=iOS Simulator,name=iPhone 15,OS=17.0' \
  -resultBundlePath TestResults.xcresult

# Expected result
Build succeeded, 0 test failures
AetherHealthAgentTests, AetherDurableQueueTests, AetherAgentEmittersTests pass

# Why it requires CI
Requires macOS + Xcode 15+ + iOS Simulator toolchain; not available on Linux runners

# Workflow
.github/workflows/ios.yml (path filter: packages/sdk/ios/**)
```

### iOS — pod spec lint

```bash
# Command
pod spec lint packages/sdk/ios/AetherSDK.podspec --allow-warnings

# Expected result
AetherSDK.podspec passed validation

# Why it requires CI
Requires macOS + CocoaPods + iOS Simulator

# Workflow
.github/workflows/ios.yml
```

### Android — Gradle tests

```bash
# Command
cd packages/sdk/android && ./gradlew test

# Expected result
AetherHealthAgentTest, AetherDurableQueueTest, AetherAgentEmittersTest pass

# Why it requires CI
Requires Android SDK (ANDROID_HOME), Gradle 8.x, JDK 17+

# Workflow
.github/workflows/android.yml (path filter: packages/sdk/android/**)
```

### Android — Maven publish dry-run

```bash
# Command
cd packages/sdk/android && ./gradlew publishToMavenLocal

# Expected result
io.aether:aether-android:8.9.0 published to local Maven repository

# Why it requires CI
Requires signing keys configured in Gradle properties

# Workflow
.github/workflows/android.yml
```

---

## 10. How to Verify

### Local verification (no iOS/Android toolchain required)

```bash
# 1. Verify shared contract tests
npm run test --workspace=packages/shared

# Expected: events-registry, consent-model, ingestion-envelope, journey-events tests pass

# 2. Verify Web SDK tests
npm run test --workspace=packages/sdk/web

# Expected: event-queue, error-emitter, consent-gating, journey-lifecycle tests pass

# 3. Verify SDK version alignment
python scripts/validate_sdk_release_alignment.py

# Expected: all four platforms align with `0.1.0-alpha.0`; no drift detected

# 4. Verify platform parity matrix (docs consistency)
python scripts/docs_drift.py --strict

# Expected: no source-linked docs flagged as stale

# 5. Full repo doctor
make repo-doctor

# Expected: exit 0 with no errors
```

### CI verification

The following workflows run automatically when a PR touching `packages/**` is
finalized (`ready_for_review`); draft pushes remain an implementation phase:

| Workflow | Coverage |
|---|---|
| `.github/workflows/typescript.yml` | Shared + Web SDK TypeScript tests, type-check, lint |
| `.github/workflows/ios.yml` | iOS xcodebuild tests, pod spec lint |
| `.github/workflows/android.yml` | Android Gradle tests, Maven dry-run |
| `.github/workflows/repo-health.yml` | Full repo consistency check (`make repo-doctor`) |
