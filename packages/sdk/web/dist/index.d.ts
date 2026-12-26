import type { AetherConfig, AetherSDKInterface, AetherPlugin, IdentityData, Identity, ResolvedIdentity, JourneyHandoffToken, JourneyHandoffLink, WalletInterface, ConsentInterface, CommerceInterface, AgentInterface, X402Interface, CurrentJourney, JourneyPayload } from './types';
import type { Diagnostics } from './health';
import { EcommerceModule } from './modules/ecommerce';
import { FormAnalyticsModule } from './modules/form-analytics';
import { FeatureFlagModule } from './modules/feature-flags';
import { HeatmapModule } from './modules/heatmaps';
import { FunnelModule } from './modules/funnels';
import { SDKHealthAgent } from './health/sdk-health-agent';
declare class AetherSDK implements AetherSDKInterface {
    private config;
    private eventQueue;
    private sessionManager;
    private identityManager;
    private autoDiscovery;
    private captureActive;
    private commerceDetection;
    private consentModule;
    private web3Module;
    private semanticContext;
    private trafficTracker;
    private rewardClient;
    private ecommerceModule;
    private formAnalytics;
    private featureFlags;
    private heatmapModule;
    private funnelDefinitions;
    private funnelModule;
    private performanceModule;
    private fingerprintCollector;
    private plugins;
    private initialized;
    /** Removes the SPA route hooks installed by setupSPATracking(). */
    private spaTrackingTeardown;
    /**
     * Bumped by destroy(). Work started under one init (route hooks, config and
     * identity requests, manifest callbacks) captures the generation and does
     * nothing once it changes, so a destroy()/init() cycle (the React provider
     * restarting for a new key or site) cannot have the previous install's late
     * responses or retained hooks act on the replacement instance.
     */
    private initGeneration;
    private debug;
    private _lastEmailHash;
    private healthAgent;
    private healthAgentConsentUnsub;
    private sdkInstanceId;
    /** Remote-config feature switches from the active manifest (empty = all on). */
    private remoteFeatures;
    /** Monotonic per-instance event index, stamped into context.sequence.event
     *  so the backend can detect gaps/reordering in this client's stream. */
    private eventSequence;
    private currentJourney;
    private journeyResumeListeners;
    private lastJourneyPauseAt;
    private journeyVisibilityHandler;
    private lastRouteCheckpointPath;
    private walletChangeListeners;
    init(config: AetherConfig): void;
    track(event: string, properties?: Record<string, unknown>): void;
    /**
     * Canonical low-level observation API. Emits a first-class backend event
     * `type` directly (unlike `track`, which is reserved for custom application
     * events and always ships as top-level type `track` with the name in
     * `properties.event`).
     *
     * - `type` must be a canonical registry event type; unknown types are a
     *   production-safe no-op (with a debug warning), never a silent mislabel.
     * - Payloads asserting `execution_by_aether: true` are rejected — Aether
     *   observes, it never executes.
     * - Consent gating, sensitive-field scrubbing, and remote-disable all run on
     *   the shared enqueue path.
     */
    observe(type: string, properties?: Record<string, unknown>): void;
    /**
     * Emit a canonical 'error' event (gated on analytics consent).
     * Automatically extracts message, name, and stack from an Error instance.
     *
     * @param message  Human-readable error description
     * @param error    Optional Error instance (stack/name auto-captured)
     * @param properties  Additional key/value context to attach
     */
    error(message: string, error?: Error | unknown, properties?: Record<string, unknown>): void;
    pageView(page?: string, properties?: Record<string, unknown>): void;
    conversion(event: string, value?: number, properties?: Record<string, unknown>): void;
    startJourney(nameOrType: string, properties?: JourneyPayload): CurrentJourney | null;
    pauseJourney(reason?: string, properties?: JourneyPayload): void;
    resumeJourney(reason?: string, properties?: JourneyPayload): void;
    continueJourney(stepIdOrName: string, properties?: JourneyPayload): void;
    /**
     * Ask the backend for a single-use handoff token for the current journey so another
     * device (for example the web app after a mobile session) can continue it. Returns
     * null when there is no active journey/session or the server refuses (consent,
     * flag off, unauthorised app). The token is shown once; hand it over out of band
     * (link, QR code, deep link) as `aether_handoff=<token>`.
     */
    /**
     * Headers for the handoff calls. They use the same site-bound key as
     * ingestion, and the backend refuses a publishable key that declares no site,
     * so X-Aether-Site must travel here exactly as it does on event batches.
     */
    private handoffHeaders;
    createJourneyHandoff(opts?: {
        ttlSeconds?: number;
    }): Promise<JourneyHandoffToken | null>;
    /**
     * Redeem a handoff token on this device. On success the source journey continues here
     * (`journey_resumed` with `linkBasis: 'explicit_handoff'`) and the verified link is
     * returned. Any failure (unknown, expired, already used, wrong app/tenant, no consent)
     * returns null; the server deliberately does not say which.
     */
    redeemJourneyHandoff(token: string): Promise<JourneyHandoffLink | null>;
    /**
     * Convenience for landing pages: if the URL carries `aether_handoff=<token>`, remove it
     * from the address bar (so it is not copied or bookmarked) and redeem it.
     */
    redeemJourneyHandoffFromUrl(): Promise<JourneyHandoffLink | null>;
    completeJourney(reason?: string, properties?: JourneyPayload): void;
    abandonJourney(reason?: string, properties?: JourneyPayload): void;
    checkpointJourney(stepIdOrName: string, properties?: JourneyPayload): void;
    getCurrentJourney(): CurrentJourney | null;
    onJourneyResumed(callback: (identity: ResolvedIdentity) => void): () => void;
    hydrateIdentity(data: IdentityData): void;
    getIdentity(): Identity | null;
    reset(): void;
    flush(): Promise<void>;
    /** Return current dropped-event diagnostics (blueprint §3.5). */
    getDiagnostics(): Diagnostics | null;
    /** Return the current event queue depth. */
    getQueueDepth(): number;
    /** Return the last flush result status. */
    getLastFlushStatus(): SDKHealthAgent['lastFlushStatus'] | null;
    destroy(): void;
    wallet: WalletInterface;
    commerce: CommerceInterface;
    agent: AgentInterface;
    x402: X402Interface;
    consent: ConsentInterface;
    rewards: {
        checkEligibility: (userId: string, rewardId: string) => Promise<Record<string, unknown>>;
        getClaimPayload: (userId: string, rewardId: string) => Promise<Record<string, unknown>>;
        submitClaim: (txHash: string, rewardId: string) => Promise<Record<string, unknown>>;
    };
    ecommerce: EcommerceModule;
    featureFlag: FeatureFlagModule;
    heatmap: HeatmapModule;
    funnel: FunnelModule;
    forms: FormAnalyticsModule;
    use(plugin: AetherPlugin): void;
    /** Stable per-install SDK instance id, persisted across reloads. */
    private getSdkInstanceId;
    /**
     * Start the SDK health agent (fleet heartbeats + remote-config manifest).
     *
     * Honors privacy settings: skips entirely under DNT, and for opt-in
     * deployments (GDPR mode / opt-in cookie consent) waits until analytics
     * consent is granted before reporting any identity or metadata.
     */
    private startHealthAgent;
    /** Instantiate and start the health agent (idempotent). */
    private launchHealthAgent;
    /** Apply a remote-config manifest received from the backend to live modules. */
    private applyRemoteManifest;
    /**
     * Built-in feature category an event belongs to, for remote-config gating.
     * Returns null for events not governed by a manifest feature switch.
     */
    private static featureForEvent;
    /** Whether an event type is explicitly disabled by the active remote manifest. */
    private isRemotelyDisabled;
    /** Fetch configuration from backend (feature flags, funnel definitions, etc.) */
    private fetchConfig;
    private consentScope;
    private initCore;
    private initWeb3;
    private updateCapture;
    private stopCapture;
    private initWeb2;
    private initAnalytics;
    /**
     * Fingerprinting is permitted only under `personalization` consent and never
     * under an honored Do-Not-Track signal.
     */
    private canFingerprint;
    /**
     * Bridge a raw SDKCommerceSignal into the canonical event plane.
     *
     * The SDK event plane speaks the registry EventType union (product_viewed /
     * order_completed — WS4-deferred convergence); the dotted `commerce.*`
     * runtime types live in the runtime domain and are never fabricated here.
     * The schema-versioned signal (with its sanitized `source_url`) and its
     * projection confirmation metadata travel inside the payload so the backend
     * can reconcile it against server-side OrderSnapshots via the
     * `confirm_interaction` mirror — the SDK observes, it never self-confirms.
     */
    private emitCommerceSignal;
    private enqueueEvent;
    /**
     * Snapshot of the active journey for an event's context. Carries only the
     * canonical journey identity fields (id/name/type/status) — the backend owns
     * step reconstruction. Returns undefined when no journey is active.
     */
    private journeySnapshot;
    private updateJourney;
    private emitJourneyEvent;
    private setupJourneyLifecycleTracking;
    private resolveIdentity;
    private _hashEmail;
    private setupSPATracking;
    private log;
}
declare const aether: AetherSDK;
export default aether;
export { AetherSDK };
export type { AetherConfig, AetherSDKInterface, ResolvedIdentity, JourneyPayload, CurrentJourney, JourneyStatus, JourneyLifecycleEventType, AcquisitionEvidence, CampaignContext } from './types';
export { SDKHealthAgent } from './health';
export type { SDKHealthAgentConfig, SDKHeartbeatPayload, SDKManifest, ManifestUpdateCallback, Diagnostics, DroppedEventCounts, DroppedEventReason } from './health';
