// =============================================================================
// Aether SDK — React Native Bridge (non-JSX core)
// All public API, types, and hooks live here so they can be imported and
// tested without triggering JSX parsing.  AetherProvider (JSX) stays in
// index.tsx and re-exports from this file.
// =============================================================================

import { NativeModules, NativeEventEmitter, Platform } from 'react-native';
import { useState, useEffect, useCallback, createContext, useContext } from 'react';
import { semanticContext } from './context/SemanticContext';
import type { SemanticContextEnvelope } from './context/SemanticContext';
import { RNEcommerce } from './modules/Ecommerce';
import { RNFeatureFlags } from './modules/FeatureFlags';
import { RNFeedback } from './modules/Feedback';
import type { ConsentState, ConsentPurpose } from '@olympuslabs/aether-shared/consent';
import type { AcquisitionEvidence } from '@olympuslabs/aether-shared/acquisition-evidence';
import {
  buildCanonicalConsentReceipt,
  type CanonicalConsentReceiptInput,
} from '@olympuslabs/aether-shared/consent-receipt';

export type { AcquisitionEvidence };

/**
 * Purposes `consent.grantAll()` grants: the canonical set
 * (packages/shared/consent.ts CONSENT_PURPOSES) minus EXPLICIT_OPT_IN_PURPOSES.
 * Pinned to the shared registry by __tests__/ConsentPurposes.test.ts.
 */
export const GRANT_ALL_PURPOSES: readonly ConsentPurpose[] = [
  'analytics', 'marketing', 'personalization', 'web3', 'agent', 'commerce',
];

/**
 * Native attribution methods resolve with a JSON string (or null) so both
 * platforms can serialize the shared AcquisitionEvidence shape without a
 * per-field bridge marshalling contract. Objects are passed through as-is
 * for forward compatibility. Anything unparseable is null, never a throw.
 */
function parseNativeEvidence(raw: unknown): AcquisitionEvidence | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === 'object') return raw as AcquisitionEvidence;
  if (typeof raw === 'string') {
    if (raw.length === 0) return null;
    try {
      const parsed: unknown = JSON.parse(raw);
      return parsed && typeof parsed === 'object' ? (parsed as AcquisitionEvidence) : null;
    } catch {
      return null;
    }
  }
  return null;
}

export const { AetherNative } = NativeModules;
export const emitter = AetherNative ? new NativeEventEmitter(AetherNative) : null;
let activeConfig: AetherRNConfig | null = null;

// =============================================================================
// TYPES
// =============================================================================

/** Single-use, short-lived token another device redeems to continue a journey. */
export interface JourneyHandoffToken {
  token: string;
  handoffId: string;
  expiresAt: string;
}

/**
 * Server-verified link between two sessions. `linkBasis` is always `explicit_handoff`; the link
 * never merges identities (`identityMerge` is `not_performed`).
 */
export interface JourneyHandoffLink {
  handoffId: string;
  journeyId: string;
  linkBasis: 'explicit_handoff';
  identityMerge: 'not_performed';
  fromSessionId: string;
  fromPlatform: string;
  toSessionId: string;
  toPlatform: string;
  redeemedAt: string;
}

export interface ResolvedIdentity {
  userId?: string;
  anonymousId?: string;
  traits?: Record<string, unknown>;
}

export interface AetherRNConfig {
  apiKey: string;
  /**
   * The site a publishable (`pk_`) key is bound to, sent as `X-Aether-Site` by
   * the native SDKs and the JS heartbeat. Onboarding issues it with the key:
   * the key ships inside the app bundle and can be read out of it, so the
   * backend accepts it only for this site and refuses requests that declare
   * none. Leave it unset only with a secret key used outside an app.
   */
  siteId?: string;
  environment?: 'production' | 'staging' | 'development';
  /** Host app version, reported in SDK fleet heartbeats. */
  appVersion?: string;
  debug?: boolean;
  endpoint?: string;
  modules?: {
    screenTracking?: boolean;
    deepLinkAttribution?: boolean;
    pushTracking?: boolean;
    walletTracking?: boolean;
    experiments?: boolean;
    performance?: boolean;
  };
  privacy?: {
    gdprMode?: boolean;
    anonymizeIP?: boolean;
  };
  /**
   * Base64url SPKI P-256 public key for verifying signed remote-config manifests
   * (`python scripts/sdk_manifest_public_key.py`). Forwarded to the native SDKs,
   * which verify the manifest they fetch, and used by the JS manifest path via
   * {@link Aether.verifyManifest}. When set, an unsigned or invalid manifest is
   * rejected and the last known-good config is kept (fail closed). When unset,
   * manifests are applied without verification.
   */
  manifestPublicKey?: string;
  autoResumeJourney?: boolean;
  onJourneyResumed?: (identity: ResolvedIdentity) => void;
  /**
   * Device-integrity evidence (default off): Apple App Attest on iOS, Google
   * Play Integrity on Android. Forwarded to the native SDKs, which attest once
   * per token lifetime and attach the server-issued token to every event.
   * iOS needs the App Attest capability; Android needs the host app to depend
   * on `com.google.android.play:integrity`.
   */
  deviceIntegrity?: boolean;
  /** Google Cloud project number for Play Integrity outside Play distribution. */
  playIntegrityCloudProjectNumber?: number;
}

export interface Identity {
  anonymousId: string;
  userId?: string;
  traits: Record<string, unknown>;
}

/**
 * Per-batch ingestion health counters (Truth Kernel §2.8), delivered from the
 * native layer via the `AetherBatchResult` event. `accepted` / `duplicate` /
 * `rejected` come from the backend BatchResponse; `dropped_by_consent` and
 * `queue_depth` are native SDK-side truths.
 */
export interface BatchHealth {
  accepted: number;
  duplicate: number;
  rejected: number;
  dropped_by_consent: number;
  queue_depth: number;
}

export interface IdentityData {
  userId?: string;
  walletAddress?: string;
  walletType?: string;
  chainId?: number;
  traits?: Record<string, unknown>;
}

// =============================================================================
// CORE API
// =============================================================================

const Aether = {
  init(config: AetherRNConfig): void {
    if (!AetherNative) {
      console.warn('[Aether RN] Native module not linked. Run `npx pod-install` (iOS) or rebuild (Android).');
      return;
    }
    activeConfig = config;
    AetherNative.initialize(config);
  },

  /**
   * Verify a remote-config manifest (the parsed object, `signature` included)
   * against `publicKey` using the native ES256 verifier shared with the iOS and
   * Android SDKs (docs/reference/sdks/manifest-signing.md). Hermes has no
   * WebCrypto, so verification is delegated to native code. Fails closed: a
   * missing native module/method, a bad key or any error resolves `false`.
   */
  async verifyManifest(manifest: unknown, publicKey: string): Promise<boolean> {
    try {
      if (!AetherNative?.verifyManifest) return false;
      return (await AetherNative.verifyManifest(JSON.stringify(manifest), publicKey)) === true;
    } catch {
      return false;
    }
  },

  track(event: string, properties?: Record<string, unknown>): void {
    AetherNative?.track(event, properties ?? {});
  },

  /**
   * Canonical low-level observation API (Truth Kernel §2.6). Emits a first-class
   * backend event `type` directly through the native pipeline, which applies the
   * same consent gating, batching, and queue-depth limits as `track`. Unknown
   * (non-canonical) types are a native-side no-op, never a mislabeled event.
   */
  observe(type: string, properties?: Record<string, unknown>): void {
    AetherNative?.observe?.(type, properties ?? {});
  },

  /** Current native event-queue depth (Truth Kernel §2.6 queue-depth awareness). */
  async queueDepth(): Promise<number> {
    try {
      return (await AetherNative?.getQueueDepth?.()) ?? 0;
    } catch {
      return 0;
    }
  },

  /**
   * Subscribe to per-batch ingestion health (Truth Kernel §2.8) emitted by the
   * native layer after each delivered batch. Returns an unsubscribe function.
   */
  onBatchResult(callback: (health: BatchHealth) => void): () => void {
    const sub = emitter?.addListener('AetherBatchResult', callback);
    return () => sub?.remove();
  },

  screenView(screenName: string, properties?: Record<string, unknown>): void {
    semanticContext.recordScreen(screenName);
    AetherNative?.screenView(screenName, properties ?? {});
  },

  /**
   * Build the JS-side Tier 1 semantic envelope (device, viewport, temporal
   * provenance, JS screen trail) around ids the caller already holds.
   *
   * RN events ship through the NATIVE pipeline: native `track()`/`observe()`
   * accept only `(type, properties)`, stamp the canonical sessionId/eventId
   * natively, and build their own event context — and the native module
   * exposes no session getter to JS. The envelope therefore cannot be
   * attached in-band without inventing a native method or smuggling context
   * into user properties (no such reserved key exists in the native SDKs).
   * Instead it is exposed here for consumers that hold the canonical ids —
   * the host app or the native layer — e.g. side-channel transports that
   * want the JS screen trail alongside a natively-identified event.
   *
   * The collector never mints ids (parity with the web SDK's
   * SemanticContextCollector.collect(sessionId, eventId)), so the returned
   * envelope always agrees with the ids passed in.
   */
  collectSemanticContext(sessionId: string, eventId: string): SemanticContextEnvelope {
    return semanticContext.collect(sessionId, eventId);
  },

  conversion(event: string, value?: number, properties?: Record<string, unknown>): void {
    AetherNative?.conversion(event, value ?? 0, properties ?? {});
  },

  hydrateIdentity(data: IdentityData): void {
    AetherNative?.hydrateIdentity(data);
  },

  /**
   * Identify through the native SDK's durable event queue. Native owns the
   * anonymous ID and stamps the identify event's ID as its idempotency key;
   * retries of that queued event therefore retain the same key. The JS layer
   * never supplies consent as link authority.
   */
  identify(data: IdentityData): void {
    AetherNative?.hydrateIdentity(data);
  },

  /**
   * Backward-compatible alias spelling. The previous ID must be the current
   * native anonymous ID; otherwise the call is rejected instead of rewriting
   * native identity history. The actual identity observation still travels
   * through the native queue and retains its anonymous context.
   */
  async alias(previousId: string, userId: string): Promise<void> {
    if (!previousId.trim() || !userId.trim()) {
      throw new Error('alias requires non-empty previousId and userId');
    }
    if (!AetherNative?.alias) {
      throw new Error('Native alias support is unavailable; rebuild the React Native SDK');
    }
    await AetherNative.alias(previousId, userId);
  },

  startJourney(nameOrType: string, properties?: Record<string, unknown>): void {
    AetherNative?.startJourney(nameOrType, properties ?? {});
  },

  pauseJourney(reason?: string, properties?: Record<string, unknown>): void {
    AetherNative?.pauseJourney(reason ?? '', properties ?? {});
  },

  resumeJourney(reason?: string, properties?: Record<string, unknown>): void {
    AetherNative?.resumeJourney(reason ?? '', properties ?? {});
  },

  continueJourney(stepIdOrName: string, properties?: Record<string, unknown>): void {
    AetherNative?.continueJourney(stepIdOrName, properties ?? {});
  },

  completeJourney(reason?: string, properties?: Record<string, unknown>): void {
    AetherNative?.completeJourney(reason ?? '', properties ?? {});
  },

  abandonJourney(reason?: string, properties?: Record<string, unknown>): void {
    AetherNative?.abandonJourney(reason ?? '', properties ?? {});
  },

  checkpointJourney(stepIdOrName: string, properties?: Record<string, unknown>): void {
    AetherNative?.checkpointJourney(stepIdOrName, properties ?? {});
  },

  /**
   * Ask the backend for a single-use handoff token for the current journey so another device
   * (for example the web app) can continue it. Resolves null when there is no active journey or the
   * server refuses (consent, flag off, unauthorised app, offline). Hand the token over out of band
   * (link, QR code, deep link) as `aether_handoff=<token>`; it is shown once.
   */
  async createJourneyHandoff(opts?: { ttlSeconds?: number }): Promise<JourneyHandoffToken | null> {
    try {
      const r = (await AetherNative?.createJourneyHandoff?.(opts?.ttlSeconds ?? 0)) as
        Partial<JourneyHandoffToken> | null | undefined;
      if (!r?.token || !r.handoffId) return null;
      return { token: r.token, handoffId: r.handoffId, expiresAt: r.expiresAt ?? '' };
    } catch {
      return null;
    }
  },

  /**
   * Redeem a handoff token on this device. On success the source journey continues here and the
   * verified link is returned. Every failure (unknown, expired, already used, wrong app/tenant, no
   * consent) resolves null; the server deliberately does not say which.
   */
  async redeemJourneyHandoff(token: string): Promise<JourneyHandoffLink | null> {
    if (!token) return null;
    try {
      const r = (await AetherNative?.redeemJourneyHandoff?.(token)) as
        Partial<JourneyHandoffLink> | null | undefined;
      if (!r || r.linkBasis !== 'explicit_handoff' || !r.journeyId) return null;
      return {
        handoffId: r.handoffId ?? '',
        journeyId: r.journeyId,
        linkBasis: 'explicit_handoff',
        identityMerge: 'not_performed',
        fromSessionId: r.fromSessionId ?? '',
        fromPlatform: r.fromPlatform ?? '',
        toSessionId: r.toSessionId ?? '',
        toPlatform: r.toPlatform ?? '',
        redeemedAt: r.redeemedAt ?? '',
      };
    } catch {
      return null;
    }
  },

  async getCurrentJourney(): Promise<Record<string, unknown> | null> {
    return AetherNative?.getCurrentJourney?.() ?? null;
  },

  async getIdentity(): Promise<Identity> {
    return AetherNative?.getIdentity() ?? { anonymousId: '', traits: {} };
  },

  reset(): void {
    AetherNative?.reset();
    // Native reset() re-mints the native session id. Clear the JS screen
    // trail at the same boundary so the next semantic envelope never carries
    // a trail from the previous session.
    semanticContext.resetSession();
  },

  flush(): void {
    AetherNative?.flush();
  },

  async getFingerprint(): Promise<string> {
    try {
      return await NativeModules.AetherNative.getFingerprint();
    } catch {
      return '';
    }
  },

  handleDeepLink(url: string): void {
    AetherNative?.handleDeepLink(url);
  },

  /**
   * Acquisition attribution (canonical traffic-source model).
   *
   * The SDK observes evidence; the backend classifier owns the resulting
   * source classification. Unmatched installs stay "Direct / Unknown" —
   * deferred attribution is deterministic only (explicit server handoff
   * identifier), never a probabilistic fingerprint match.
   *
   * Native method names (getFirstTouchAttribution / getLatestTouchAttribution
   * / handleURL / resolveDeferredHandoff) are the cross-platform contract
   * implemented by both AetherNativeModule.swift and AetherNativeModule.kt.
   */
  attribution: {
    /** Persisted first-touch evidence, or null when absent/expired. */
    async getFirstTouch(): Promise<AcquisitionEvidence | null> {
      try {
        return parseNativeEvidence(await AetherNative?.getFirstTouchAttribution?.());
      } catch {
        return null;
      }
    },

    /** Latest-touch evidence, or null when absent/expired. */
    async getLatestTouch(): Promise<AcquisitionEvidence | null> {
      try {
        return parseNativeEvidence(await AetherNative?.getLatestTouchAttribution?.());
      } catch {
        return null;
      }
    },

    /**
     * Route an incoming link (Linking URL, custom scheme, or https app/universal
     * link) through the native canonical evidence parser. Deduped natively, so
     * wiring both cold-start (Linking.getInitialURL) and warm-start
     * (Linking 'url' listener) is safe.
     */
    handleURL(url: string): void {
      AetherNative?.handleURL?.(url);
    },

    /**
     * Attribute a QR code the host app has ALREADY decoded. The SDK never
     * touches the camera — the host app owns the scan and passes the decoded
     * URL string. Routed natively through the same canonical acquisition
     * evidence parser as deep links (entry method `qr_code`), then emitted as
     * `qr_code_scanned`.
     */
    handleQrScanResult(url: string): void {
      AetherNative?.handleQrScanResult?.(url);
    },

    /**
     * Attribute an NFC tag URI the host app has ALREADY read. The SDK never
     * drives the NFC radio — the host app owns the tag read and passes the
     * decoded URI string. Routed natively through the canonical evidence
     * parser (entry method `nfc`), then emitted as `nfc_tag_read`.
     */
    handleNfcUri(uri: string): void {
      AetherNative?.handleNfcUri?.(uri);
    },

    /**
     * Resolve a deterministic deferred-attribution handoff by explicit
     * identifier. Resolves with the stored first-touch evidence on a server
     * match; null when unmatched or expired (no event, no stored evidence —
     * the install stays Direct / Unknown).
     */
    async resolveDeferredHandoff(identifier: string): Promise<AcquisitionEvidence | null> {
      try {
        return parseNativeEvidence(await AetherNative?.resolveDeferredHandoff?.(identifier));
      } catch {
        return null;
      }
    },

    /**
     * iOS only: resolve Apple Ads (Apple Search Ads) install attribution from
     * the AdServices token. The backend verifies the token with Apple and
     * records the attribution server-side; resolves with the stored first-touch
     * evidence when recorded, null otherwise (and always null on Android).
     * Requires backend flag AETHER_APPLE_ADS_ATTRIBUTION_ENABLED.
     */
    async resolveAppleAdsAttribution(): Promise<AcquisitionEvidence | null> {
      try {
        return parseNativeEvidence(await AetherNative?.resolveAppleAdsAttribution?.());
      } catch {
        return null;
      }
    },
  },

  trackPushOpened(data: Record<string, string>): void {
    AetherNative?.trackPushOpened(data);
  },

  // Wallet
  wallet: {
    connect(address: string, options?: { type?: string; chainId?: number | string; vm?: string; provider?: string }): void {
      AetherNative?.walletConnect(address, options ?? {});
    },
    disconnect(address: string): void {
      AetherNative?.walletDisconnect(address);
    },
    transaction(txHash: string, options?: Record<string, unknown>): void {
      AetherNative?.walletTransaction(txHash, options ?? {});
    },
    contractAction(contract: string, action: string, options?: Record<string, unknown>): void {
      AetherNative?.contractAction?.(contract, action, options ?? {});
    },
    walletConnectSession(topic: string, options?: { address?: string; chainId?: string; [k: string]: unknown }): void {
      AetherNative?.trackWalletConnectSession?.(topic, options ?? {});
    },
    async getCapabilities(): Promise<Record<string, unknown>> {
      return (await AetherNative?.getWalletCapabilities?.()) ?? { connected: false, addresses: [], supportedVMs: [] };
    },
  },

  commerce: {
    paymentInitiated(paymentId: string, amount: number, currency: string, properties?: Record<string, unknown>): void { AetherNative?.paymentInitiated?.(paymentId, amount, currency, properties ?? {}); },
    paymentCompleted(paymentId: string, amount: number, currency: string, properties?: Record<string, unknown>): void { AetherNative?.paymentCompleted?.(paymentId, amount, currency, properties ?? {}); },
    paymentFailed(paymentId: string, reason: string, properties?: Record<string, unknown>): void { AetherNative?.paymentFailed?.(paymentId, reason, properties ?? {}); },
    applePayPayment(status: 'initiated' | 'completed' | 'failed', options?: { amount?: number; currency?: string; [k: string]: unknown }): void {
      if (Platform.OS === 'ios') AetherNative?.trackApplePayPayment?.(status, options ?? {});
    },
    googlePayPayment(status: 'initiated' | 'completed' | 'failed', options?: { amount?: number; currency?: string; [k: string]: unknown }): void {
      if (Platform.OS === 'android') AetherNative?.trackGooglePayPayment?.(status, options ?? {});
    },
    approvalRequested(approvalId: string, scope: string, properties?: Record<string, unknown>): void { AetherNative?.approvalRequested?.(approvalId, scope, properties ?? {}); },
    approvalResolved(approvalId: string, approved: boolean, properties?: Record<string, unknown>): void { AetherNative?.approvalResolved?.(approvalId, approved, properties ?? {}); },
    entitlementGranted(entitlementId: string, properties?: Record<string, unknown>): void { AetherNative?.entitlementGranted?.(entitlementId, properties ?? {}); },
    entitlementRevoked(entitlementId: string, properties?: Record<string, unknown>): void { AetherNative?.entitlementRevoked?.(entitlementId, properties ?? {}); },
    accessGranted(resource: string, properties?: Record<string, unknown>): void { AetherNative?.accessGranted?.(resource, properties ?? {}); },
    accessDenied(resource: string, reason: string, properties?: Record<string, unknown>): void { AetherNative?.accessDenied?.(resource, reason, properties ?? {}); },
    removeFromCart(productId: string, quantity: number, properties?: Record<string, unknown>): void { AetherNative?.trackRemoveFromCart?.(productId, quantity, properties ?? {}); },
    applyCoupon(couponCode: string, properties?: Record<string, unknown>): void { AetherNative?.trackApplyCoupon?.(couponCode, properties ?? {}); },
    beginCheckout(cartValue: number, currency: string, properties?: Record<string, unknown>): void { AetherNative?.trackBeginCheckout?.(cartValue, currency, properties ?? {}); },
  },

  agent: {
    task(taskId: string, actorId: string, properties?: Record<string, unknown>): void { AetherNative?.agentTask?.(taskId, actorId, properties ?? {}); },
    decision(decisionId: string, actorId: string, properties?: Record<string, unknown>): void { AetherNative?.agentDecision?.(decisionId, actorId, properties ?? {}); },
    a2hInteraction(interactionId: string, actorId: string, properties?: Record<string, unknown>): void { AetherNative?.a2hInteraction?.(interactionId, actorId, properties ?? {}); },
    registered(agentId: string, properties?: Record<string, unknown>): void { AetherNative?.agentRegistered?.(agentId, properties ?? {}); },
    updated(agentId: string, properties?: Record<string, unknown>): void { AetherNative?.agentUpdated?.(agentId, properties ?? {}); },
    authorized(agentId: string, delegationId?: string, properties?: Record<string, unknown>): void { AetherNative?.agentAuthorized?.(agentId, delegationId ?? '', properties ?? {}); },
    deauthorized(agentId: string, properties?: Record<string, unknown>): void { AetherNative?.agentDeauthorized?.(agentId, properties ?? {}); },
    capabilityGranted(agentId: string, capability: string, properties?: Record<string, unknown>): void { AetherNative?.agentCapabilityGranted?.(agentId, capability, properties ?? {}); },
    capabilityRevoked(agentId: string, capability: string, properties?: Record<string, unknown>): void { AetherNative?.agentCapabilityRevoked?.(agentId, capability, properties ?? {}); },
    taskCreated(taskId: string, actorId: string, properties?: Record<string, unknown>): void { AetherNative?.agentTaskCreated?.(taskId, actorId, properties ?? {}); },
    taskDecomposed(taskId: string, properties?: Record<string, unknown>): void { AetherNative?.agentTaskDecomposed?.(taskId, properties ?? {}); },
    taskStarted(taskId: string, properties?: Record<string, unknown>): void { AetherNative?.agentTaskStarted?.(taskId, properties ?? {}); },
    taskCompleted(taskId: string, properties?: Record<string, unknown>): void { AetherNative?.agentTaskCompleted?.(taskId, properties ?? {}); },
    taskFailed(taskId: string, reason?: string, properties?: Record<string, unknown>): void { AetherNative?.agentTaskFailed?.(taskId, reason ?? '', properties ?? {}); },
    toolCalled(taskId: string, tool: string, properties?: Record<string, unknown>): void { AetherNative?.agentToolCalled?.(taskId, tool, properties ?? {}); },
    resourceRequested(resourceId: string, properties?: Record<string, unknown>): void { AetherNative?.agentResourceRequested?.(resourceId, properties ?? {}); },
    delegatedTask(taskId: string, toAgentId: string, properties?: Record<string, unknown>): void { AetherNative?.agentDelegatedTask?.(taskId, toAgentId, properties ?? {}); },
    subagentSpawned(parentId: string, childId: string, properties?: Record<string, unknown>): void { AetherNative?.agentSubagentSpawned?.(parentId, childId, properties ?? {}); },
    policyEvaluated(policyId: string, outcome: string, properties?: Record<string, unknown>): void { AetherNative?.agentPolicyEvaluated?.(policyId, outcome, properties ?? {}); },
    handoff(fromId: string, toId: string, properties?: Record<string, unknown>): void { AetherNative?.agentHandoff?.(fromId, toId, properties ?? {}); },
    escalatedToHuman(taskId: string, reason?: string, properties?: Record<string, unknown>): void { AetherNative?.agentEscalatedToHuman?.(taskId, reason ?? '', properties ?? {}); },
    outcomeRecorded(taskId: string, outcome: string, properties?: Record<string, unknown>): void { AetherNative?.agentOutcomeRecorded?.(taskId, outcome, properties ?? {}); },
  },

  x402: {
    payment(paymentId: string, amount: string, currency: string, network: string, properties?: Record<string, unknown>): void {
      AetherNative?.x402Payment?.(paymentId, amount, currency, network, properties ?? {});
    },
    resourceRequested(resourceId: string, properties?: Record<string, unknown>): void { AetherNative?.x402ResourceRequested?.(resourceId, properties ?? {}); },
    paymentRequired(resourceId: string, amount: number, currency: string, properties?: Record<string, unknown>): void { AetherNative?.x402PaymentRequired?.(resourceId, amount, currency, properties ?? {}); },
    quoteReceived(quoteId: string, properties?: Record<string, unknown>): void { AetherNative?.x402QuoteReceived?.(quoteId, properties ?? {}); },
    authorizationRequested(paymentId: string, properties?: Record<string, unknown>): void { AetherNative?.x402AuthorizationRequested?.(paymentId, properties ?? {}); },
    authorizationResolved(paymentId: string, authorized: boolean, properties?: Record<string, unknown>): void { AetherNative?.x402AuthorizationResolved?.(paymentId, authorized, properties ?? {}); },
    paymentIntentCreated(intentId: string, properties?: Record<string, unknown>): void { AetherNative?.x402PaymentIntentCreated?.(intentId, properties ?? {}); },
    paymentSubmitted(paymentId: string, properties?: Record<string, unknown>): void { AetherNative?.x402PaymentSubmitted?.(paymentId, properties ?? {}); },
    paymentSettled(paymentId: string, properties?: Record<string, unknown>): void { AetherNative?.x402PaymentSettled?.(paymentId, properties ?? {}); },
    paymentFailed(paymentId: string, reason?: string, properties?: Record<string, unknown>): void { AetherNative?.x402PaymentFailed?.(paymentId, reason ?? '', properties ?? {}); },
    paymentTimeout(paymentId: string, properties?: Record<string, unknown>): void { AetherNative?.x402PaymentTimeout?.(paymentId, properties ?? {}); },
    receiptVerified(receiptId: string, properties?: Record<string, unknown>): void { AetherNative?.x402ReceiptVerified?.(receiptId, properties ?? {}); },
    accessGranted(resourceId: string, properties?: Record<string, unknown>): void { AetherNative?.x402AccessGranted?.(resourceId, properties ?? {}); },
    accessDenied(resourceId: string, reason?: string, properties?: Record<string, unknown>): void { AetherNative?.x402AccessDenied?.(resourceId, reason ?? '', properties ?? {}); },
    refundOrReversal(paymentId: string, properties?: Record<string, unknown>): void { AetherNative?.x402RefundOrReversal?.(paymentId, properties ?? {}); },
  },

  rewards: {
    actionQueued(campaignId: string, ruleId: string, properties?: Record<string, unknown>): void { AetherNative?.rewardActionQueued?.(campaignId, ruleId, properties ?? {}); },
    proofGenerated(campaignId: string, proofId: string, properties?: Record<string, unknown>): void { AetherNative?.rewardProofGenerated?.(campaignId, proofId, properties ?? {}); },
    delivered(campaignId: string, rewardId: string, properties?: Record<string, unknown>): void { AetherNative?.rewardDelivered?.(campaignId, rewardId, properties ?? {}); },
    claimSubmitted(campaignId: string, claimId: string, properties?: Record<string, unknown>): void { AetherNative?.rewardClaimSubmitted?.(campaignId, claimId, properties ?? {}); },
  },

  capabilities: {
    automaticWalletDetection: false,
    manualMultiVmWalletEmitters: true,
    nativeOfflinePersistence: true,
    remoteManifest: true,
    healthHeartbeat: true,
    // Canonical observe() bridged to native (Truth Kernel §2.6).
    observe: true,
    // Per-batch ingestion health via the AetherBatchResult native event (§2.8).
    batchHealth: true,
    // Manifest signature verification (§2.9): ES256, performed by the native
    // iOS/Android SDKs. manifestPublicKey is forwarded to them at init, and the
    // JS manifest path calls verifyManifest(). Fail-closed when a key is set.
    manifestSignatureVerification: true,
  },

  // Experiments
  experiments: {
    async run(id: string, variants: string[]): Promise<string> {
      return AetherNative?.runExperiment(id, variants) ?? variants[0];
    },
    async getAssignment(id: string): Promise<string | null> {
      return AetherNative?.getExperimentAssignment(id) ?? null;
    },
  },

  // Consent — the canonical purposes of packages/shared/consent.ts
  consent: {
    async getState(): Promise<ConsentState> {
      return AetherNative?.getConsentState() ?? {
        analytics: false,
        marketing: false,
        personalization: false,
        web3: false,
        agent: false,
        commerce: false,
        financial_activity: false,
        credit: false,
        location: false,
        economic_observability: false,
        cross_chain_observability: false,
        fraud_prevention: false,
        updatedAt: '',
        policyVersion: '',
      };
    },
    grant(purposes: ConsentPurpose[]): void {
      AetherNative?.grantConsent(purposes);
    },
    /**
     * Grant every purpose that does not require explicit opt-in. Never grants
     * the explicit-opt-in purposes (financial_activity, credit, location,
     * economic_observability, cross_chain_observability, fraud_prevention):
     * grant those individually after showing their own consent UI.
     */
    grantAll(): void {
      AetherNative?.grantConsent([...GRANT_ALL_PURPOSES]);
    },
    revoke(purposes: ConsentPurpose[]): void {
      AetherNative?.revokeConsent(purposes);
    },
    onUpdate(callback: (state: ConsentState) => void): () => void {
      const sub = emitter?.addListener('AetherConsentChanged', callback);
      return () => sub?.remove();
    },
    async recordReceipt(input: CanonicalConsentReceiptInput) {
      if (!activeConfig) throw new Error('Aether SDK is not initialized');
      const receipt = await buildCanonicalConsentReceipt(input);
      const endpoint = activeConfig.endpoint ?? 'https://api.olympuslabsml.com';
      const response = await fetch(`${endpoint}/v1/consent/records`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${activeConfig.apiKey}`,
          'Content-Type': 'application/json',
          // A publishable key must declare its site, as on event batches.
          ...(activeConfig.siteId ? { 'X-Aether-Site': activeConfig.siteId } : {}),
        },
        body: JSON.stringify({
          user_id: receipt.subject_id,
          subject_id: receipt.subject_id,
          anonymous_id: receipt.anonymous_id,
          purposes: receipt.purposes,
          granted: receipt.state === 'granted',
          source: receipt.source,
          mode: receipt.mode,
          jurisdiction: receipt.jurisdiction_context,
          gpc_observed: receipt.gpc_observed,
          dnt_observed: receipt.dnt_observed,
          idempotency_key: receipt.idempotency_key,
          canonical_receipt: receipt,
        }),
      });
      if (!response.ok) {
        throw new Error(`Consent receipt request failed (${response.status})`);
      }
      return receipt;
    },
  },

  // E-commerce
  ecommerce: RNEcommerce,

  // Feature Flags
  featureFlag: RNFeatureFlags,

  // Feedback Surveys
  feedback: RNFeedback,
};

// =============================================================================
// REACT HOOKS
// =============================================================================

/* v8 ignore start — React hooks require a rendering context; tested via integration */
export function useAether() {
  return Aether;
}

export function useIdentity() {
  const [identity, setIdentity] = useState<Identity | null>(null);

  useEffect(() => {
    Aether.getIdentity().then(setIdentity);
    const sub = emitter?.addListener('AetherIdentityChanged', setIdentity);
    return () => sub?.remove();
  }, []);

  const hydrate = useCallback((data: IdentityData) => {
    Aether.hydrateIdentity(data);
    Aether.getIdentity().then(setIdentity);
  }, []);

  const identify = useCallback((data: IdentityData) => {
    Aether.identify(data);
    Aether.getIdentity().then(setIdentity);
  }, []);

  const alias = useCallback(async (previousId: string, userId: string) => {
    await Aether.alias(previousId, userId);
    setIdentity(await Aether.getIdentity());
  }, []);

  return { identity, hydrate, identify, alias, reset: Aether.reset };
}

export function useExperiment(id: string, variants: string[]) {
  const [variant, setVariant] = useState<string | null>(null);

  useEffect(() => {
    Aether.experiments.run(id, variants).then(setVariant);
  }, [id]);

  return variant;
}

export function useScreenTracking(screenName: string) {
  useEffect(() => {
    Aether.screenView(screenName);
  }, [screenName]);
}

export function useConsentState() {
  const [consent, setConsent] = useState<ConsentState | null>(null);

  useEffect(() => {
    Aether.consent.getState().then(setConsent);
    return Aether.consent.onUpdate(setConsent);
  }, []);

  return {
    consent,
    grant: Aether.consent.grant,
    revoke: Aether.consent.revoke,
  };
}

export function useJourneyResumed(): ResolvedIdentity | null {
  const [resumedIdentity, setResumedIdentity] = useState<ResolvedIdentity | null>(null);

  useEffect(() => {
    const sub = emitter?.addListener('AetherJourneyResumed', (identity: ResolvedIdentity) => {
      setResumedIdentity(identity);
    });
    return () => sub?.remove();
  }, []);

  return resumedIdentity;
}
/* v8 ignore stop */

// =============================================================================
// CONTEXT (value type + hook — provider JSX lives in index.tsx)
// =============================================================================

export interface AetherContextValue {
  aether: typeof Aether;
  isInitialized: boolean;
}

export const AetherContext = createContext<AetherContextValue>({
  aether: Aether,
  isInitialized: false,
});

/* v8 ignore next 3 */
export function useAetherContext() {
  return useContext(AetherContext);
}

export default Aether;
