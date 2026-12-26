// =============================================================================
// Aether SDK — Android (Kotlin)
// Core analytics, identity, session, consent, lifecycle tracking
// =============================================================================

package com.aether.sdk

import android.app.ActivityManager
import android.app.Application
import android.content.Context
import android.content.SharedPreferences
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import android.os.SystemClock
import android.provider.Settings
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Log
import androidx.lifecycle.*
import kotlinx.coroutines.*
import kotlin.jvm.Volatile
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.security.KeyStore
import java.text.SimpleDateFormat
import java.util.*
import java.util.concurrent.ConcurrentLinkedQueue
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal const val SDK_BATCH_PATH = "/v1/batch"

// =============================================================================
// CONFIGURATION
// =============================================================================

data class AetherConfig(
    val apiKey: String,
    val environment: Environment = Environment.PRODUCTION,
    val debug: Boolean = false,
    val endpoint: String = "https://api.olympuslabsml.com",
    val batchSize: Int = 10,
    val flushIntervalMs: Long = 5000L,
    val modules: ModuleConfig = ModuleConfig(),
    val privacy: PrivacyConfig = PrivacyConfig(),
    /**
     * Optional base64url SPKI P-256 public key to verify the remote SDK manifest
     * signature before applying it (Truth Kernel §2.9; print it with
     * `python scripts/sdk_manifest_public_key.py`). When set, unsigned/invalid
     * manifests are rejected and the last-known-good config is kept. When unset,
     * manifests are applied without verification.
     */
    val manifestPublicKey: String? = null,
    val autoResumeJourney: Boolean = true,
    val onJourneyResumed: ((resolvedAnonymousId: String, resolvedUserId: String?) -> Unit)? = null,
    // Native identity -> subject-hints convergence (WS-C / Invariant #4).
    // Default OFF = legacy behavior: after /sdk/identity/resolve the SDK
    // re-stamps the resolved canonical user id into its persisted identity.
    // When ON the SDK no longer re-stamps a canonical user id client-side (the
    // backend resolves identity from the source-asserted subject hints it
    // carries); the resolved id is still reported inside journey_resumed.
    val subjectHintsOnly: Boolean = false,
    // Durable encrypted queue with ack semantics (WS-C row 12). Default OFF =
    // legacy delete-before-ack queue persisted as a plaintext JSON file. When
    // ON the persisted queue file is AES-GCM encrypted with a key held in the
    // Android Keystore, and events are only removed after the server
    // acknowledges the batch (2xx), preserving order and idempotency.
    val encryptedDurableQueue: Boolean = false,
    /**
     * Google Play Integrity device-integrity evidence (default OFF). Requires the
     * host app to depend on `com.google.android.play:integrity`. When ON the SDK
     * attests once per token lifetime and attaches the server-issued integrity
     * token to every event as `context.device.integrity`.
     */
    val deviceIntegrity: Boolean = false,
    /** Google Cloud project number for Play Integrity (needed outside Play distribution). */
    val playIntegrityCloudProjectNumber: Long? = null,
    /**
     * The site a publishable (`pk_`) key is bound to, sent as `X-Aether-Site`
     * on every request. Onboarding issues it with the key: a native app's key
     * ships inside the APK and can be read out of it, so the backend only
     * accepts it for the site it was issued for and refuses requests that
     * declare none. Leave it null only with a secret key used outside an app.
     */
    val siteId: String? = null
) {
    enum class Environment { PRODUCTION, STAGING, DEVELOPMENT }
}

/**
 * Declare the site a publishable key is bound to (`X-Aether-Site`). The backend
 * refuses a publishable key on a request that declares no site or another
 * site, so every request that carries the key carries this too.
 */
internal fun java.net.HttpURLConnection.setAetherSite(siteId: String?) {
    if (!siteId.isNullOrEmpty()) setRequestProperty("X-Aether-Site", siteId)
}

/**
 * Source-native correlation context (WS-C / Invariant #12). Mirrors the A-side
 * CorrelationContext tuple in packages/shared/events.ts (camelCase). The
 * backend Envelope-B correlation block is additive: source-native values are
 * never overwritten during normalization, and the optional parentObservationId
 * is carried end-to-end into parent_observation_id.
 */
data class CorrelationContext(
    val correlationId: String? = null,
    val causationId: String? = null,
    val traceId: String? = null,
    val spanId: String? = null,
    val parentObservationId: String? = null,
) {
    fun toJson(): JSONObject = JSONObject().apply {
        correlationId?.let { put("correlationId", it) }
        causationId?.let { put("causationId", it) }
        traceId?.let { put("traceId", it) }
        spanId?.let { put("spanId", it) }
        parentObservationId?.let { put("parentObservationId", it) }
    }
}

data class ModuleConfig(
    val activityTracking: Boolean = true,
    val deepLinkAttribution: Boolean = true,
    val pushTracking: Boolean = true,
    val walletTracking: Boolean = false,
    val purchaseTracking: Boolean = true,
    val errorTracking: Boolean = true,
    val experiments: Boolean = false,
    /**
     * How long persisted acquisition evidence (first / latest touch) remains
     * attachable to outgoing events before it expires. Default 30 days.
     */
    val attributionEvidenceTtlDays: Int = 30
)

data class PrivacyConfig(
    val gdprMode: Boolean = false,
    val anonymizeIP: Boolean = true
)

data class CanonicalConsentReceiptInput(
    val tenantId: String,
    val subjectId: String? = null,
    val anonymousId: String? = null,
    val purposes: List<String>,
    val state: String,
    val source: String,
    val policyVersion: String,
    val provider: String? = null,
    val jurisdictionContext: String? = null,
    val mode: String? = null,
    val lawfulBasis: String? = null,
    val grantedAt: String? = null,
    val deniedAt: String? = null,
    val revokedAt: String? = null,
    val expiresAt: String? = null,
    val gpcObserved: Boolean? = null,
    val dntObserved: Boolean? = null,
    val providerConsentId: String? = null,
    val metadata: Map<String, Any?> = emptyMap(),
)

data class CanonicalConsentReceipt(
    val receiptId: String,
    val integrityHash: String,
    val idempotencyKey: String,
    val input: CanonicalConsentReceiptInput,
)

// =============================================================================
// IDENTITY
// =============================================================================

/** Single-use, short-lived token another device redeems to continue a journey. */
data class JourneyHandoffToken(
    val token: String,
    val handoffId: String,
    val expiresAt: String,
)

/**
 * Server-verified link between two sessions. [linkBasis] is always `explicit_handoff` and
 * the link never merges identities ([identityMerge] is `not_performed`).
 */
data class JourneyHandoffLink(
    val handoffId: String,
    val journeyId: String,
    val linkBasis: String,
    val identityMerge: String,
    val fromSessionId: String,
    val fromPlatform: String,
    val toSessionId: String,
    val toPlatform: String,
    val redeemedAt: String,
)

data class WalletEntry(
    val address: String,
    val vm: String = "evm",       // evm | svm | bitcoin | movevm | near | tvm | cosmos
    val walletType: String = "unknown",
    val chainId: String = "unknown",
)

data class IdentityData(
    val userId: String? = null,
    val email: String? = null,
    val walletAddress: String? = null,
    val walletType: String? = null,
    val chainId: Int? = null,
    val traits: Map<String, Any?> = emptyMap(),
    val wallets: List<WalletEntry> = emptyList(),
)

// =============================================================================
// BATCH HEALTH (Truth Kernel §2.8)
// =============================================================================

/**
 * Per-batch ingestion health counters. `accepted` / `duplicate` / `rejected`
 * are parsed from the backend BatchResponse (packages/shared/ingestion-contract.ts).
 * `droppedByConsent` and `queueDepth` are SDK-side truths: consent gating removes
 * events before they leave the device, and queueDepth reflects the local backlog
 * after send.
 */
data class BatchHealth(
    val accepted: Int,
    val duplicate: Int,
    val rejected: Int,
    val droppedByConsent: Int,
    val queueDepth: Int,
)

// =============================================================================
// MAIN SDK
// =============================================================================

object Aether : DefaultLifecycleObserver {
    private const val TAG = "AetherSDK"
    private const val VERSION = "0.1.0-alpha.0"
    private const val PREFS_NAME = "com.aether.sdk"

    private var config: AetherConfig? = null
    private var context: Context? = null
    private var prefs: SharedPreferences? = null

    private val eventQueue = ConcurrentLinkedQueue<JSONObject>()
    private var flushJob: Job? = null
    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())

    // Source-native correlation stamped on every outgoing event's
    // context.correlation (WS-C / Invariant #12). Thread-safety: guarded by the
    // Dispatchers.IO scope writes and reads on the same IO dispatcher.
    @Volatile
    private var sourceCorrelation: CorrelationContext? = null

    private const val MAX_QUEUE_SIZE = 1000
    private const val QUEUE_FORMAT_VERSION = 1
    private const val QUEUE_CIPHER_MAGIC = "AETHERQ1"
    private const val QUEUE_KEY_ALIAS = "com.aether.sdk.queue.aes-gcm-v1"
    private const val SESSION_TIMEOUT_MS = 30 * 60 * 1000L // 30 min

    private var healthAgent: AetherHealthAgent? = null

    /**
     * Sampling rate in [0,1] derived from the remote manifest's
     * rollout_percentage (Truth Kernel remote config). 1.0 (no gate) until a
     * manifest has been fetched, verified, and applied via onManifestUpdate.
     * See enqueueEvent(type, properties).
     */
    var samplingRate: Double = 1.0

    /**
     * Manifest-provided feature-flag overrides (SDKManifest.features),
     * applied on top of serverConfig["featureFlags"] in isFeatureEnabled().
     * Empty until a manifest is applied.
     */
    var manifestFeatureOverrides: Map<String, Boolean> = emptyMap()

    /** Invoked after each processed batch with per-batch ingestion health (§2.8). */
    var onBatchResult: ((BatchHealth) -> Unit)? = null

    /** Consent-dropped events accumulated since the last batch send (§2.8). */
    private val pendingConsentDrops = java.util.concurrent.atomic.AtomicInteger(0)

    private var sessionId: String = UUID.randomUUID().toString()
    private var anonymousId: String = ""
    private var deviceIntegrity: DeviceIntegrityManager? = null
    private var userId: String? = null
    private var email: String? = null
    private var walletAddress: String? = null
    private var walletVm: String = "evm"
    private var walletChainId: String = "unknown"
    private var walletType: String = "unknown"
    private var traits: MutableMap<String, Any?> = mutableMapOf()
    private var screenCount = 0
    private var eventCount = 0
    // Monotonic per-session ordering index stamped as context.sequence.event
    // (web SDK wire parity); resets whenever sessionId rotates.
    private var eventSequence = 0
    private var isInitialized = false
    private var serverConfig: JSONObject = JSONObject()
    private var consentInstall = "consentState"
    private val consentKey get() = "$consentInstall:$anonymousId"
    private var decisions: DeviceDecisions? = null
    private val consentState = ConsentGrants { grants ->
        // SharedPreferences removes the key when passed null on reset.
        prefs?.edit()?.putStringSet(consentKey, grants)?.apply()
    }
    private var fingerprintId: String = ""
    private var campaignContext: JSONObject? = null
    // Initialize the monotonic clock only when the Android runtime is available.
    // Loading the SDK object must remain safe in plain JVM unit tests.
    private var appStartTimeMs: Long = 0L
    private var foregroundStartMs: Long = 0L
    private var lastActivityMs: Long = 0L
    private var currentJourneyId: String? = null
    private var currentJourneyName: String? = null

    // --- Acquisition evidence (deep links + install referrer) -----------------
    // Click-id vocabulary lives in AetherUtils.kt (CLICK_ID_PARAMS) so the
    // canonical evidence parser and this object share one definition.
    private const val PREF_ACQ_FIRST_TOUCH = "aether_acq_first_touch_v1"
    private const val PREF_ACQ_LATEST_TOUCH = "aether_acq_latest_touch_v1"
    private const val PREF_RECENT_DEEP_LINKS = "aether_deeplink_recent_v1"
    private const val EXTRA_DEEP_LINK_PROCESSED = "com.aether.sdk.deep_link_processed"
    private const val RECENT_DEEP_LINK_LIMIT = 25
    private const val DEEP_LINK_DEDUP_WINDOW_MS = 10 * 60 * 1000L
    private const val DEFAULT_ATTRIBUTION_TTL_DAYS = 30
    private var activeAcquisitionEvidence: JSONObject? = null
    private val recentDeepLinks = java.util.concurrent.ConcurrentHashMap<String, Long>()
    private val EVENT_CONSENT_PURPOSE = mapOf(
// @generated-start aether-consent-purposes/android-map
// @generated — DO NOT EDIT. Source: packages/shared/contracts/event-registry.json
// Contract version: 0.1.0-alpha.0 — Run: python scripts/generate_contracts.py
        // core
        "track" to "analytics",
        "page" to "analytics",
        "screen" to "analytics",
        "heartbeat" to "analytics",
        "error" to "analytics",
        "performance" to "analytics",
        "experiment" to "marketing",
        "sdk_loaded" to "analytics",
        "sdk_initialized" to "analytics",
        "sdk_init_failed" to "analytics",
        "sdk_config_loaded" to "analytics",
        "sdk_config_failed" to "analytics",
        "sdk_batch_sent" to "analytics",
        "sdk_batch_accepted" to "analytics",
        "sdk_batch_rejected" to "analytics",
        "sdk_version_deprecated" to "analytics",
        "sdk_version_unsupported" to "analytics",
        "session_started" to "analytics",
        // journey
        "journey_started" to "analytics",
        "journey_paused" to "analytics",
        "journey_resumed" to "analytics",
        "journey_continued" to "analytics",
        "journey_completed" to "analytics",
        "journey_abandoned" to "analytics",
        "journey_checkpoint" to "analytics",
        "navigation_intent" to "analytics",
        "navigation_arrival" to "analytics",
        "deep_link_opened" to "analytics",
        "app_install_attributed" to "analytics",
        "deferred_attribution_resolved" to "analytics",
        "qr_code_scanned" to "analytics",
        "nfc_tag_read" to "analytics",
        "app_clip_invoked" to "analytics",
        // identity
        "identify" to "analytics",
        // consent
        "consent" to "analytics",
        // commerce
        "conversion" to "marketing",
        "payment_initiated" to "commerce",
        "payment_completed" to "commerce",
        "payment_failed" to "commerce",
        "approval_requested" to "commerce",
        "approval_resolved" to "commerce",
        "entitlement_granted" to "commerce",
        "entitlement_revoked" to "commerce",
        "access_granted" to "commerce",
        "access_denied" to "commerce",
        // wallet
        "wallet" to "web3",
        "transaction" to "web3",
        "contract_action" to "web3",
        // agent
        "agent_task" to "agent",
        "agent_decision" to "agent",
        "a2h_interaction" to "agent",
        "agent_registered" to "agent",
        "agent_updated" to "agent",
        "agent_authorized" to "agent",
        "agent_deauthorized" to "agent",
        "agent_capability_granted" to "agent",
        "agent_capability_revoked" to "agent",
        "agent_task_created" to "agent",
        "agent_task_decomposed" to "agent",
        "agent_task_started" to "agent",
        "agent_task_completed" to "agent",
        "agent_task_failed" to "agent",
        "agent_tool_called" to "agent",
        "agent_resource_requested" to "agent",
        "agent_delegated_task" to "agent",
        "agent_subagent_spawned" to "agent",
        "agent_policy_evaluated" to "agent",
        "agent_handoff" to "agent",
        "agent_escalated_to_human" to "agent",
        "agent_outcome_recorded" to "agent",
        "agentic_account_observed" to "agent",
        "agentic_account_connected_observed" to "agent",
        "agentic_account_disconnected_observed" to "agent",
        "agent_budget_observed" to "agent",
        "agent_budget_changed_observed" to "agent",
        "agent_permission_observed" to "agent",
        "agent_mcp_connection_observed" to "agent",
        "agent_tool_observed" to "agent",
        "agent_tool_invocation_observed" to "agent",
        "agent_activity_observed" to "agent",
        "agent_risk_signal_observed" to "agent",
        "agent_notification_observed" to "agent",
        "agent_strategy_observed" to "agent",
        "agent_trade_intent_observed" to "agent",
        "agent_trade_order_observed" to "financial_activity",
        "agent_trade_fill_observed" to "financial_activity",
        "agent_trade_rejection_observed" to "agent",
        "agent_position_observed" to "financial_activity",
        "agent_portfolio_snapshot_observed" to "financial_activity",
        "agent_performance_snapshot_observed" to "financial_activity",
        "agent_disconnect_observed" to "agent",
        "agent_inbox_observed" to "agent",
        "agent_email_address_observed" to "agent",
        "agent_thread_observed" to "agent",
        "agent_message_received_observed" to "agent",
        "agent_message_sent_observed" to "agent",
        "agent_reply_observed" to "agent",
        "agent_attachment_observed" to "agent",
        "agent_attachment_parsed_observed" to "agent",
        "agent_otp_detected_observed" to "agent",
        "agent_invoice_detected_observed" to "agent",
        "agent_receipt_detected_observed" to "agent",
        "agent_calendar_intent_observed" to "agent",
        "agent_support_route_observed" to "agent",
        "agent_semantic_search_observed" to "agent",
        "agent_data_extraction_observed" to "agent",
        "agent_evaluation_observed" to "agent",
        "agent_cost_observed" to "agent",
        "ai_invocation_observed" to "agent",
        "ai_invocation_client_observed" to "agent",
        "agent_grounding_observed" to "agent",
        "agent_guardrail_observed" to "agent",
        "agent_human_override_observed" to "agent",
        "agent_objective_created" to "agent",
        "agent_objective_started" to "agent",
        "agent_objective_modified" to "agent",
        "agent_objective_completed" to "agent",
        "agent_objective_failed" to "agent",
        "agent_objective_abandoned" to "agent",
        "agent_information_retrieved" to "agent",
        "agent_source_consulted" to "agent",
        "agent_context_received" to "agent",
        "agent_decision_started" to "agent",
        "agent_candidate_considered" to "agent",
        "agent_candidate_rejected" to "agent",
        "agent_action_selected" to "agent",
        "agent_decision_completed" to "agent",
        "agent_authorization_requested" to "agent",
        "agent_authorization_granted" to "agent",
        "agent_authorization_denied" to "agent",
        "agent_tool_retried" to "agent",
        "agent_tool_switched" to "agent",
        "agent_terminated" to "agent",
        "agent_task_returned" to "agent",
        "agent_execution_started" to "agent",
        "agent_execution_succeeded" to "agent",
        "agent_execution_failed" to "agent",
        "agent_execution_aborted" to "agent",
        "agent_quote_received" to "financial_activity",
        "agent_price_evaluated" to "financial_activity",
        "agent_transaction_initiated" to "financial_activity",
        "agent_transaction_authorized" to "financial_activity",
        "agent_transaction_settled" to "financial_activity",
        "agent_transaction_failed" to "financial_activity",
        "agent_message_generated" to "agent",
        "agent_memory_created" to "agent",
        "agent_memory_retrieved" to "agent",
        "agent_memory_updated" to "agent",
        "agent_memory_invalidated" to "agent",
        "agent_memory_expired" to "agent",
        // reward
        "reward_action_queued" to "commerce",
        "reward_proof_generated" to "commerce",
        "reward_delivered" to "commerce",
        "reward_claim_submitted" to "commerce",
        // x402
        "x402_payment" to "commerce",
        "x402_resource_requested" to "commerce",
        "x402_payment_required" to "commerce",
        "x402_quote_received" to "commerce",
        "x402_authorization_requested" to "commerce",
        "x402_authorization_resolved" to "commerce",
        "x402_payment_intent_created" to "commerce",
        "x402_payment_submitted" to "commerce",
        "x402_payment_settled" to "commerce",
        "x402_payment_failed" to "commerce",
        "x402_payment_timeout" to "commerce",
        "x402_receipt_verified" to "commerce",
        "x402_access_granted" to "commerce",
        "x402_access_denied" to "commerce",
        "x402_refund_or_reversal" to "commerce",
        "x402_resource_request_observed" to "commerce",
        "x402_challenge_observed" to "commerce",
        "x402_payment_requirement_observed" to "commerce",
        "x402_signature_observed" to "commerce",
        "x402_verification_observed" to "commerce",
        "x402_settlement_observed" to "commerce",
        "x402_resource_access_observed" to "commerce",
        "x402_resource_access_denied_observed" to "commerce",
        "x402_failure_observed" to "commerce",
        "x402_replay_risk_observed" to "commerce",
        "x402_provider_observed" to "commerce",
        // exposure
        "content_impression" to "analytics",
        "recommendation_exposed" to "analytics",
        "offer_exposed" to "analytics",
        "feature_exposed" to "analytics",
        "search_result_exposed" to "analytics",
        "ad_exposed" to "marketing",
        "notification_presented" to "analytics",
        "decision_observed" to "analytics",
        // outcome
        "outcome_observed" to "analytics",
        "goal_achieved" to "analytics",
        "goal_failed" to "analytics",
        "recommendation_accepted" to "analytics",
        "recommendation_rejected" to "analytics",
        "feedback_submitted" to "analytics",
        "retention_observed" to "analytics",
        "churn_observed" to "analytics",
        "human_override_observed" to "analytics",
        // b2b
        "organization_observed" to "analytics",
        "workspace_created" to "analytics",
        "workspace_updated" to "analytics",
        "member_invited" to "analytics",
        "member_joined" to "analytics",
        "member_removed" to "analytics",
        "role_changed" to "analytics",
        "seat_assigned" to "analytics",
        "seat_released" to "analytics",
        "integration_connected" to "analytics",
        "integration_disconnected" to "analytics",
        "service_account_created" to "analytics",
        "service_account_revoked" to "analytics",
        "api_key_created" to "analytics",
        "api_key_revoked" to "analytics",
        "project_created" to "analytics",
        "project_archived" to "analytics",
        "workflow_started" to "analytics",
        "workflow_completed" to "analytics",
        "workflow_failed" to "analytics",
        // ecommerce
        "product_viewed" to "commerce",
        "cart_item_added" to "commerce",
        "cart_item_removed" to "commerce",
        "cart_updated" to "commerce",
        "coupon_applied" to "commerce",
        "checkout_started" to "commerce",
        "checkout_step_completed" to "commerce",
        "order_completed" to "commerce",
        "order_cancelled" to "commerce",
        "order_refunded" to "commerce",
        "chargeback_observed" to "commerce",
        "subscription_started" to "commerce",
        "trial_started" to "commerce",
        "trial_converted" to "commerce",
        "subscription_renewed" to "commerce",
        "subscription_upgrade_observed" to "commerce",
        "subscription_downgrade_observed" to "commerce",
        "subscription_cancelled" to "commerce",
        "invoice_issued" to "commerce",
        "invoice_paid" to "commerce",
        "invoice_failed" to "commerce",
        "dunning_started" to "commerce",
        "dunning_resolved" to "commerce",
        // friction
        "dead_click_observed" to "analytics",
        "rage_click_observed" to "analytics",
        "scroll_depth_observed" to "analytics",
        "form_started" to "analytics",
        "form_field_interaction" to "analytics",
        "form_validation_failed" to "analytics",
        "form_submitted" to "analytics",
        "form_abandoned" to "analytics",
        "search_reformulated" to "analytics",
        "retry_observed" to "analytics",
        "journey_stalled" to "analytics",
        "backtrack_observed" to "analytics",
        // interaction
        "surface_entered" to "analytics",
        "surface_exited" to "analytics",
        "interaction_observed" to "analytics",
        "ui_interaction_observed" to "analytics",
        "feature_started" to "analytics",
        "feature_completed" to "analytics",
        "feature_abandoned" to "analytics",
        "action_attempted" to "analytics",
        "action_succeeded" to "analytics",
        "action_failed" to "analytics",
        "action_cancelled" to "analytics",
        "active_interval_observed" to "analytics",
        // server
        "api_request_observed" to "analytics",
        "webhook_delivery_observed" to "analytics",
        "connector_sync_started" to "analytics",
        "connector_sync_completed" to "analytics",
        "connector_sync_failed" to "analytics",
        "job_started" to "analytics",
        "job_completed" to "analytics",
        "job_failed" to "analytics",
        "rate_limit_observed" to "analytics",
        "dependency_failure_observed" to "analytics",
        "export_completed" to "analytics",
        "sdk_heartbeat_received" to "analytics",
        "sdk_heartbeat_failed" to "analytics",
        // identity_lc
        "signup_started" to "analytics",
        "signup_completed" to "analytics",
        "login_succeeded" to "analytics",
        "login_failed" to "analytics",
        "logout_observed" to "analytics",
        "sso_observed" to "analytics",
        "mfa_challenge_observed" to "analytics",
        "identity_verified" to "analytics",
        "alias_link_requested" to "analytics",
        "alias_link_confirmed" to "analytics",
        "alias_revoked" to "analytics",
        "account_recovery_started" to "analytics",
        "account_recovery_completed" to "analytics",
        "device_registered" to "analytics",
        "device_revoked" to "analytics",
        // web3_lc
        "transaction_pending_observed" to "web3",
        "transaction_confirmed_observed" to "web3",
        "transaction_reverted_observed" to "web3",
        "transaction_reorged_observed" to "web3",
        "token_approval_observed" to "web3",
        "allowance_changed_observed" to "web3",
        "bridge_transfer_observed" to "web3",
        "settlement_finality_observed" to "web3",
        // comms
        "notification_delivered" to "analytics",
        "notification_opened" to "analytics",
        "notification_clicked" to "analytics",
        "email_delivered" to "marketing",
        "email_opened" to "marketing",
        "email_clicked" to "marketing",
        "email_bounced" to "marketing",
        "email_queued" to "marketing",
        "email_processed" to "marketing",
        "email_sent" to "marketing",
        "email_deferred" to "marketing",
        "email_dropped" to "marketing",
        "email_replied" to "marketing",
        "email_spam_complaint" to "marketing",
        "email_suppressed" to "marketing",
        "message_received_observed" to "analytics",
        "message_sent_observed" to "analytics",
        "message_replied_observed" to "analytics",
        "unsubscribe_observed" to "marketing",
        "support_case_created" to "analytics",
        "support_case_resolved" to "analytics",
        "support_case_escalated" to "analytics",
        "support_sla_breached" to "analytics",
        // credit
        "credit_signal_observed" to "credit",
        "credit_account_observed" to "credit",
        "credit_decision_observed" to "credit",
        // location
        "location_observed" to "location",
        "geofence_transition_observed" to "location",
        // derivatives
        "trading_account_connected" to "financial_activity",
        "trading_account_disconnected" to "financial_activity",
        "trading_account_authorized" to "financial_activity",
        "trading_account_deauthorized" to "financial_activity",
        "trading_agent_enabled" to "financial_activity",
        "trading_agent_disabled" to "financial_activity",
        "trade_intent_created" to "financial_activity",
        "trade_approval_requested" to "financial_activity",
        "trade_approval_resolved" to "financial_activity",
        "risk_policy_updated" to "financial_activity",
        "human_trade_override_recorded" to "financial_activity",
        "derivatives_venue_registered" to "financial_activity",
        "derivatives_venue_deployment_registered" to "financial_activity",
        "derivatives_instrument_registered" to "financial_activity",
        "derivatives_market_registered" to "financial_activity",
        "derivatives_strategy_registered" to "financial_activity",
        "derivatives_strategy_version_registered" to "financial_activity",
        "derivatives_risk_policy_registered" to "financial_activity",
        "derivatives_account_linked" to "financial_activity",
        "derivatives_account_link_revoked" to "financial_activity",
        "derivatives_balance_snapshot_observed" to "financial_activity",
        "derivatives_collateral_change_observed" to "financial_activity",
        "derivatives_margin_snapshot_observed" to "financial_activity",
        "derivatives_order_observed" to "financial_activity",
        "derivatives_order_updated_observed" to "financial_activity",
        "derivatives_order_cancelled_observed" to "financial_activity",
        "derivatives_order_rejected_observed" to "financial_activity",
        "derivatives_order_expired_observed" to "financial_activity",
        "derivatives_fill_observed" to "financial_activity",
        "derivatives_fill_corrected" to "financial_activity",
        "derivatives_position_opened_observed" to "financial_activity",
        "derivatives_position_increased_observed" to "financial_activity",
        "derivatives_position_reduced_observed" to "financial_activity",
        "derivatives_position_closed_observed" to "financial_activity",
        "derivatives_position_liquidated_observed" to "financial_activity",
        "derivatives_position_adl_observed" to "financial_activity",
        "derivatives_position_settled_observed" to "financial_activity",
        "derivatives_position_corrected" to "financial_activity",
        "derivatives_funding_payment_observed" to "financial_activity",
        "derivatives_fee_observed" to "financial_activity",
        "derivatives_pnl_snapshot_materialized" to "financial_activity",
        "derivatives_exposure_snapshot_materialized" to "financial_activity",
        "derivatives_price_observation_recorded" to "financial_activity",
        "derivatives_market_status_changed" to "financial_activity",
        "derivatives_stream_gap_detected" to "financial_activity",
        "derivatives_stream_gap_recovered" to "financial_activity",
        "derivatives_stream_checkpoint_advanced" to "financial_activity",
        "derivatives_adapter_conformance_run" to "financial_activity",
        "derivatives_reconciliation_run_completed" to "financial_activity",
        "derivatives_reconciliation_variance_detected" to "financial_activity",
        "derivatives_reconciliation_variance_resolved" to "financial_activity",
        "derivatives_risk_threshold_breached" to "financial_activity",
        // stablecoin
        "stablecoin_transfer_observed" to "economic_observability",
        "stablecoin_payment_observed" to "economic_observability",
        "stablecoin_mint_observed" to "economic_observability",
        "stablecoin_burn_observed" to "economic_observability",
        "stablecoin_bridge_outbound_observed" to "economic_observability",
        "stablecoin_bridge_inbound_observed" to "economic_observability",
        "stablecoin_swap_observed" to "economic_observability",
        "stablecoin_x402_settlement_observed" to "economic_observability",
        "stablecoin_treasury_movement_observed" to "economic_observability",
        "stablecoin_payout_observed" to "economic_observability",
        "stablecoin_venue_deposit_observed" to "economic_observability",
        "stablecoin_venue_withdrawal_observed" to "economic_observability",
        "stablecoin_balance_snapshot_observed" to "economic_observability",
        "stablecoin_supply_snapshot_observed" to "economic_observability",
        "stablecoin_holder_concentration_observed" to "economic_observability",
        "stablecoin_valuation_observed" to "economic_observability",
        "stablecoin_depeg_detected" to "economic_observability",
        "stablecoin_depeg_resolved" to "economic_observability",
        "stablecoin_finality_confirmed" to "economic_observability",
        "stablecoin_reorg_detected" to "economic_observability",
        "stablecoin_observation_corrected" to "economic_observability",
        "stablecoin_reconciliation_run_completed" to "economic_observability",
        "stablecoin_reconciliation_variance_detected" to "economic_observability",
        "stablecoin_reconciliation_variance_resolved" to "economic_observability",
        "stablecoin_asset_registered" to "economic_observability",
        "stablecoin_deployment_registered" to "economic_observability",
        "stablecoin_support_asserted" to "economic_observability",
        "stablecoin_support_revoked" to "economic_observability",
        "stablecoin_flow_aggregate_materialized" to "economic_observability",
        "stablecoin_checkpoint_advanced" to "economic_observability",
        // interop
        "interop_provider_registered" to "cross_chain_observability",
        "interop_gateway_registered" to "cross_chain_observability",
        "interop_path_registered" to "cross_chain_observability",
        "interop_application_registered" to "cross_chain_observability",
        "interop_verification_actor_registered" to "cross_chain_observability",
        "interop_message_discovered" to "cross_chain_observability",
        "interop_message_sent_observed" to "cross_chain_observability",
        "interop_message_source_confirmed" to "cross_chain_observability",
        "interop_message_verification_observed" to "cross_chain_observability",
        "interop_message_verified" to "cross_chain_observability",
        "interop_message_delivery_attempt_observed" to "cross_chain_observability",
        "interop_message_delivered" to "cross_chain_observability",
        "interop_message_executed_observed" to "cross_chain_observability",
        "interop_message_settled" to "cross_chain_observability",
        "interop_message_failed" to "cross_chain_observability",
        "interop_message_timeout" to "cross_chain_observability",
        "interop_message_expired" to "cross_chain_observability",
        "interop_message_cancelled" to "cross_chain_observability",
        "interop_message_refunded_observed" to "cross_chain_observability",
        "interop_message_recovered" to "cross_chain_observability",
        "interop_message_reorged" to "cross_chain_observability",
        "interop_message_corrected" to "cross_chain_observability",
        "interop_message_correlated" to "cross_chain_observability",
        "interop_intent_observed" to "cross_chain_observability",
        "interop_intent_fulfilled_observed" to "cross_chain_observability",
        "interop_asset_leg_locked_observed" to "cross_chain_observability",
        "interop_asset_leg_burned_observed" to "cross_chain_observability",
        "interop_asset_leg_minted_observed" to "cross_chain_observability",
        "interop_asset_leg_released_observed" to "cross_chain_observability",
        "interop_fee_observed" to "cross_chain_observability",
        "interop_security_policy_snapshot_recorded" to "cross_chain_observability",
        "interop_security_policy_changed" to "cross_chain_observability",
        "interop_verification_quorum_observed" to "cross_chain_observability",
        "interop_provider_checkpoint_advanced" to "cross_chain_observability",
        "interop_stream_gap_detected" to "cross_chain_observability",
        "interop_stream_gap_recovered" to "cross_chain_observability",
        "interop_reconciliation_run_completed" to "cross_chain_observability",
        "interop_reconciliation_variance_detected" to "cross_chain_observability",
        "interop_reconciliation_variance_resolved" to "cross_chain_observability",
        // privacy
        "data_subject_request_received" to "analytics",
        "data_subject_request_queued" to "analytics",
        "data_subject_request_denied" to "analytics",
        "erasure_completed" to "analytics",
        "erasure_failed" to "analytics"
// @generated-end aether-consent-purposes/android-map
    )
    private val MULTI_PURPOSE_EVENTS = mapOf<String, List<String>>(
// @generated-start aether-multi-purpose/android
        "content_impression" to listOf("analytics", "personalization"),
        "recommendation_exposed" to listOf("analytics", "personalization"),
        "offer_exposed" to listOf("analytics", "personalization"),
        "recommendation_accepted" to listOf("analytics", "personalization"),
        "recommendation_rejected" to listOf("analytics", "personalization"),
        "seat_assigned" to listOf("analytics", "commerce"),
        "seat_released" to listOf("analytics", "commerce"),
        "trading_agent_enabled" to listOf("financial_activity", "agent"),
        "trading_agent_disabled" to listOf("financial_activity", "agent"),
// @generated-end aether-multi-purpose/android
    )
    private val CANONICAL_EVENT_TYPES = EVENT_CONSENT_PURPOSE.keys
    private val dateFormat = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", Locale.US).apply {
        timeZone = TimeZone.getTimeZone("UTC")
    }

    // =========================================================================
    // PUBLIC API
    // =========================================================================

    fun initialize(application: Application, config: AetherConfig) {
        if (isInitialized) {
            log("Already initialized")
            return
        }

        appStartTimeMs = SystemClock.elapsedRealtime()

        this.config = config
        this.context = application.applicationContext
        this.prefs = application.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        this.anonymousId = loadOrCreateAnonymousId()
        val appContext = application.applicationContext
        val integrityPrefs = prefs
        if (config.deviceIntegrity && integrityPrefs != null && DeviceIntegrityManager.playIntegrityAvailable()) {
            deviceIntegrity = DeviceIntegrityManager(
                prefs = integrityPrefs,
                post = { path, body -> postDeviceIntegrity(path, body) },
                requestPlayToken = { nonce ->
                    PlayIntegrityClient.requestToken(appContext, nonce, config.playIntegrityCloudProjectNumber)
                },
                packageName = appContext.packageName,
            )
            val install = anonymousId
            scope.launch { deviceIntegrity?.refreshIfNeeded(install) }
        }
        this.userId = prefs?.getString("userId", null)
        this.walletAddress = prefs?.getString("walletAddress", null)
        this.walletVm = prefs?.getString("walletVm", "evm") ?: "evm"
        this.walletChainId = prefs?.getString("walletChainId", "unknown") ?: "unknown"
        this.walletType = prefs?.getString("walletType", "unknown") ?: "unknown"
        val install = JSONArray(listOf(config.endpoint, config.apiKey, config.siteId)).toString()
        val digest = java.security.MessageDigest.getInstance("SHA-256").digest(install.toByteArray())
        consentInstall = "consentState:" + digest.joinToString("") { "%02x".format(it) }
        val queueKey = "$consentInstall:decisions"
        decisions = DeviceDecisions(prefs?.getString(queueKey, null)) { pending ->
            prefs?.edit()?.putString(queueKey, pending)?.apply()
        }
        consentState.restore { prefs?.getStringSet(consentKey, emptySet()) }
        this.sessionId = UUID.randomUUID().toString()
        this.eventSequence = 0

        // Lifecycle tracking
        ProcessLifecycleOwner.get().lifecycle.addObserver(this)

        // Auto Activity tracking
        if (config.modules.activityTracking) {
            application.registerActivityLifecycleCallbacks(ActivityTracker())
        }

        // Automatic deep-link intent attribution (ACTION_VIEW data URLs).
        // Explicit handleDeepLink()/onNewIntent() remain available regardless.
        if (config.modules.deepLinkAttribution) {
            application.registerActivityLifecycleCallbacks(DeepLinkIntentTracker())
        }

        // Uncaught exception handler
        if (config.modules.errorTracking) {
            setupErrorTracking()
        }

        // Start flush timer
        startFlushTimer()

        fingerprintId = DeviceFingerprint.generate(application.applicationContext)

        isInitialized = true
        log("Aether Android SDK initialized (v$VERSION)")

        loadPersistedQueue()

        // Restore persisted acquisition state (latest-touch evidence + intent dedup list).
        activeAcquisitionEvidence = loadStoredEvidence(PREF_ACQ_LATEST_TOUCH)
        loadRecentDeepLinks()

        // Google Play Install Referrer: first-eligible-launch retrieval with a
        // persisted state machine (never duplicates install attribution).
        if (config.modules.deepLinkAttribution) {
            try {
                InstallReferrerHandler(application.applicationContext, prefs!!).connectIfEligible()
            } catch (t: Throwable) {
                log("Install referrer handler unavailable: ${t.javaClass.simpleName}")
            }
        }

        // Health agent: fleet heartbeat + manifest fetch
        val hAgent = AetherHealthAgent(
            endpoint = config.endpoint,
            apiKey = config.apiKey,
            platform = "android",
            appVersion = try { application.packageManager.getPackageInfo(application.packageName, 0).versionName ?: "" } catch (_: Exception) { "" },
            prefs = prefs,
            manifestPublicKey = config.manifestPublicKey,
            siteId = config.siteId
        )
        hAgent.getDynamicState = {
            Triple(
                eventQueue.size,
                "analytics" in consentState.snapshot,
                walletAddress != null
            )
        }
        healthAgent = hAgent
        // Wire the verified remote manifest into the emitter: rollout_percentage
        // drives the sampling gate in enqueueEvent, features feed
        // isFeatureEnabled. Previously fetched+verified+cached and discarded.
        hAgent.onManifestUpdate { manifest ->
            samplingRate = manifest.rollout_percentage.coerceIn(0, 100) / 100.0
            manifestFeatureOverrides = manifest.features
        }
        if (config.privacy.gdprMode) {
            if ("analytics" in consentState.snapshot) hAgent.start()
        } else {
            hAgent.start()
        }

        fetchConfig()
        emitSessionStart(application.applicationContext)

        if (config.autoResumeJourney) {
            scope.launch { resolveIdentity(walletAddress = walletAddress, userId = null, email = null, walletVm = walletVm) }
        }
    }

    fun track(event: String, properties: Map<String, Any?> = emptyMap()) {
        val props = mutableMapOf<String, Any?>("event" to event)
        props.putAll(properties)
        enqueueEvent("track", props)
    }

    /**
     * Canonical low-level observation API (Truth Kernel §2.6). Emits a
     * first-class backend event [type] directly. Semantics mirror the web SDK:
     *
     * - [type] must be a canonical registry event type; unknown types are a
     *   production-safe no-op (with a debug log), never a silent mislabel.
     * - Payloads asserting `execution_by_aether == true` are rejected — Aether
     *   observes, it never executes.
     * - Consent gating, sensitive-field scrubbing, batching, and the max
     *   queue-size bound all run on the shared [enqueueEvent] path.
     */
    fun observe(type: String, properties: Map<String, Any?> = emptyMap()) {
        if (!CANONICAL_EVENT_TYPES.contains(type)) {
            log("observe(): '$type' is not a canonical event type — ignored")
            return
        }
        if (properties["execution_by_aether"] == true) {
            log("observe(): event '$type' dropped — execution_by_aether must never be true")
            return
        }
        enqueueEvent(type, properties)
    }

    /** Current event-queue depth (Truth Kernel §2.6 queue-depth awareness). */
    fun queueDepth(): Int = eventQueue.size

    fun startJourney(nameOrType: String, properties: Map<String, Any?> = emptyMap()) {
        currentJourneyId = (properties["journeyId"] as? String) ?: UUID.randomUUID().toString()
        currentJourneyName = nameOrType
        enqueueEvent("journey_started", properties + mapOf("journeyId" to currentJourneyId, "journeyName" to nameOrType, "journeyType" to nameOrType, "journeyStatus" to "started"))
    }

    fun pauseJourney(reason: String? = null, properties: Map<String, Any?> = emptyMap()) {
        currentJourneyId ?: return
        enqueueEvent("journey_paused", properties + mapOf("journeyId" to currentJourneyId, "pauseReason" to (reason ?: ""), "journeyStatus" to "paused"))
    }

    fun resumeJourney(reason: String? = null, properties: Map<String, Any?> = emptyMap()) {
        if (currentJourneyId == null) currentJourneyId = (properties["journeyId"] as? String) ?: UUID.randomUUID().toString()
        enqueueEvent("journey_resumed", properties + mapOf("journeyId" to currentJourneyId, "resumeReason" to (reason ?: ""), "journeyStatus" to "resumed"))
    }

    fun continueJourney(stepIdOrName: String, properties: Map<String, Any?> = emptyMap()) {
        currentJourneyId ?: return
        enqueueEvent("journey_continued", properties + mapOf("journeyId" to currentJourneyId, "stepId" to stepIdOrName, "stepName" to stepIdOrName, "journeyStatus" to "continued"))
    }

    fun completeJourney(reason: String? = null, properties: Map<String, Any?> = emptyMap()) {
        currentJourneyId ?: return
        enqueueEvent("journey_completed", properties + mapOf("journeyId" to currentJourneyId, "completionReason" to (reason ?: ""), "journeyStatus" to "completed"))
        currentJourneyId = null
    }

    fun abandonJourney(reason: String? = null, properties: Map<String, Any?> = emptyMap()) {
        currentJourneyId ?: return
        enqueueEvent("journey_abandoned", properties + mapOf("journeyId" to currentJourneyId, "abandonmentReason" to (reason ?: ""), "journeyStatus" to "abandoned"))
        currentJourneyId = null
    }

    fun checkpointJourney(stepIdOrName: String, properties: Map<String, Any?> = emptyMap()) {
        currentJourneyId ?: return
        enqueueEvent("journey_checkpoint", properties + mapOf("journeyId" to currentJourneyId, "stepId" to stepIdOrName, "stepName" to stepIdOrName, "journeyStatus" to "checkpoint"))
    }

    fun getCurrentJourney(): Map<String, Any?>? = currentJourneyId?.let { mapOf("journeyId" to it, "journeyName" to currentJourneyName) }

    /**
     * Ask the backend for a single-use handoff token for the current journey so another device
     * (for example the web app) can continue it. Returns null when there is no active journey or
     * the server refuses (consent, flag off, unauthorised app, offline). Hand the token over out of
     * band (link, QR code, deep link) as `aether_handoff=<token>`; it is shown once.
     */
    suspend fun createJourneyHandoff(ttlSeconds: Int? = null): JourneyHandoffToken? {
        val journeyId = currentJourneyId ?: return null
        val body = JSONObject().apply {
            put("journey_id", journeyId)
            put("session_id", sessionId)
            put("anonymous_id", anonymousId)
            put("platform", "android")
            if (ttlSeconds != null) put("ttl_seconds", ttlSeconds)
        }
        val data = postJourneyHandoff("/sdk/journey-handoff", body) ?: return null
        val token = data.optString("token")
        val handoffId = data.optString("handoff_id")
        if (token.isBlank() || handoffId.isBlank()) return null
        return JourneyHandoffToken(token, handoffId, data.optString("expires_at"))
    }

    /**
     * Redeem a handoff token on this device. On success the source journey continues here
     * (`journey_resumed` with `linkBasis = explicit_handoff`) and the verified link is returned. Every
     * failure (unknown, expired, already used, wrong app/tenant, no consent) returns null; the server
     * deliberately does not say which.
     */
    suspend fun redeemJourneyHandoff(token: String): JourneyHandoffLink? {
        if (token.isBlank()) return null
        val body = JSONObject().apply {
            put("token", token)
            put("session_id", sessionId)
            put("anonymous_id", anonymousId)
            put("platform", "android")
        }
        val data = postJourneyHandoff("/sdk/journey-handoff/redeem", body) ?: return null
        if (data.optString("link_basis") != "explicit_handoff") return null
        val journeyId = data.optString("journey_id")
        if (journeyId.isBlank()) return null
        val from = data.optJSONObject("from")
        val to = data.optJSONObject("to")
        val link = JourneyHandoffLink(
            handoffId = data.optString("handoff_id"),
            journeyId = journeyId,
            linkBasis = "explicit_handoff",
            identityMerge = "not_performed",
            fromSessionId = from?.optString("session_id") ?: "",
            fromPlatform = from?.optString("platform") ?: "",
            toSessionId = to?.optString("session_id") ?: "",
            toPlatform = to?.optString("platform") ?: "",
            redeemedAt = data.optString("redeemed_at"),
        )
        currentJourneyId = journeyId
        resumeJourney(
            "handoff",
            mapOf(
                "journeyId" to journeyId,
                "handoffId" to link.handoffId,
                "linkBasis" to link.linkBasis,
                "handoffFromPlatform" to link.fromPlatform,
            ),
        )
        return link
    }

    /** POST to a device-integrity route and return the JSON body, or null on any failure. */
    private suspend fun postDeviceIntegrity(path: String, body: JSONObject): JSONObject? {
        val cfg = config ?: return null
        return withContext(Dispatchers.IO) {
            try {
                val connection = URL("${cfg.endpoint.trimEnd('/')}$path")
                    .openConnection() as HttpURLConnection
                try {
                    connection.requestMethod = "POST"
                    connection.doOutput = true
                    connection.connectTimeout = 15000
                    connection.readTimeout = 15000
                    connection.setRequestProperty("Authorization", "Bearer ${cfg.apiKey}")
                    connection.setAetherSite(cfg.siteId)
                    connection.setRequestProperty("Content-Type", "application/json")
                    connection.setRequestProperty("X-Aether-SDK", "android")
                    connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
                    if (connection.responseCode !in 200..299) return@withContext null
                    JSONObject(connection.inputStream.bufferedReader().use { it.readText() })
                } finally {
                    connection.disconnect()
                }
            } catch (_: Exception) {
                null
            }
        }
    }

    /** POST to a journey-handoff route and return the `data` object, or null on any failure. */
    private suspend fun postJourneyHandoff(path: String, body: JSONObject): JSONObject? {
        val cfg = config ?: return null
        return withContext(Dispatchers.IO) {
            try {
                val connection = URL("${cfg.endpoint.trimEnd('/')}$path")
                    .openConnection() as HttpURLConnection
                try {
                    connection.requestMethod = "POST"
                    connection.doOutput = true
                    connection.connectTimeout = 10000
                    connection.readTimeout = 10000
                    connection.setRequestProperty("Authorization", "Bearer ${cfg.apiKey}")
                    connection.setAetherSite(cfg.siteId)
                    connection.setRequestProperty("Content-Type", "application/json")
                    connection.setRequestProperty("X-Aether-SDK", "android")
                    connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
                    if (connection.responseCode !in 200..299) return@withContext null
                    val text = connection.inputStream.bufferedReader().use { it.readText() }
                    JSONObject(text).optJSONObject("data")
                } finally {
                    connection.disconnect()
                }
            } catch (_: Exception) {
                null
            }
        }
    }

    fun screenView(screenName: String, properties: Map<String, Any?> = emptyMap()) {
        screenCount++
        val props = mutableMapOf<String, Any?>("screen" to screenName)
        props.putAll(properties)
        enqueueEvent("screen", props)
    }

    fun conversion(event: String, value: Double? = null, properties: Map<String, Any?> = emptyMap()) {
        val props = mutableMapOf<String, Any?>("event" to event)
        if (value != null) props["value"] = value
        props.putAll(properties)
        enqueueEvent("conversion", props)
    }

    fun hydrateIdentity(data: IdentityData) = hydrateIdentity(data, identifyEventId = null)

    private fun hydrateIdentity(data: IdentityData, identifyEventId: String?) {
        val priorUserId = userId
        val priorEmail = email
        data.userId?.let { userId = it }
        data.email?.let { email = it }
        traits.putAll(data.traits)
        data.walletAddress?.let {
            walletAddress = it
            prefs?.edit()?.putString("walletAddress", it)?.apply()
        }
        // Multi-wallet: connect each wallet as a proper wallet event
        for (w in data.wallets) {
            walletConnected(w.address, w.walletType, w.chainId, w.vm)
        }

        val walletsJson = JSONArray().apply {
            for (w in data.wallets) {
                put(JSONObject().apply {
                    put("address", w.address); put("vm", w.vm)
                    put("walletType", w.walletType); put("chainId", w.chainId)
                })
            }
        }
        val props = mutableMapOf<String, Any?>(
            "userId" to (userId ?: ""),
            "traits" to traits,
            "walletAddress" to (data.walletAddress ?: ""),
            "walletsCount" to data.wallets.size,
            "wallets" to walletsJson.toString(),
        )
        enqueueEvent("identify", props, eventIdOverride = identifyEventId)
        prefs?.edit()?.putString("userId", userId)?.apply()

        // Cross-device: fire resolve when userId or email just became known
        if (config?.autoResumeJourney == true) {
            val uidChanged = userId != null && userId != priorUserId
            val emailChanged = email != null && email != priorEmail
            if (uidChanged || emailChanged) {
                scope.launch { resolveIdentity(walletAddress = walletAddress, userId = userId, email = email, walletVm = walletVm) }
            }
        }
    }

    /**
     * Backward-compatible alias bind for React Native. Repeated calls for the
     * same anonymous/user pair produce the same identify event ID, so a JS
     * retry is deduplicated by the batch event id after queue replay or restart.
     */
    fun aliasIdentity(previousId: String, userId: String): Boolean {
        if (previousId.isBlank() || userId.isBlank() || previousId != anonymousId) return false
        val secret = prefs?.getString("alias_idempotency_secret_v1", null) ?: UUID.randomUUID().toString().also {
            prefs?.edit()?.putString("alias_idempotency_secret_v1", it)?.apply()
        }
        val eventId = deterministicAliasEventId(secret, previousId, userId)
        hydrateIdentity(IdentityData(userId = userId), identifyEventId = eventId)
        return true
    }

    internal fun deterministicAliasEventId(secret: String, previousId: String, userId: String): String {
        val digest = sha256Canonical("$secret\u0000$previousId\u0000$userId")
        val uuidChars = digest.take(32).toCharArray()
        uuidChars[12] = '5'
        uuidChars[16] = "89ab"[Character.digit(uuidChars[16], 16) and 0x03]
        val hex = String(uuidChars)
        return "${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20, 32)}"
    }

    fun getAnonymousId(): String = anonymousId
    fun getUserId(): String? = userId
    fun getFingerprintId(): String = fingerprintId

    /**
     * Stamp source-native correlation context on every outgoing event's
     * context.correlation (WS-C / Invariant #12). Values are carried verbatim
     * and never overwritten by the backend normalization. Pass null to clear.
     */
    fun setCorrelationContext(correlation: CorrelationContext?) {
        sourceCorrelation = correlation
    }

    fun reset() {
        flush()
        flushJob?.cancel()
        userId = null
        walletAddress = null
        walletVm = "evm"
        walletChainId = "unknown"
        walletType = "unknown"
        email = null
        traits.clear()
        consentState.clear()
        anonymousId = UUID.randomUUID().toString()
        // The integrity token is bound to the install id; a new id re-attests.
        deviceIntegrity?.clear()
        val resetInstall = anonymousId
        scope.launch { deviceIntegrity?.refreshIfNeeded(resetInstall) }
        sessionId = UUID.randomUUID().toString()
        eventSequence = 0
        // Acquisition evidence is identity-scoped: reset()/logout clears both
        // touches. The install-referrer state machine is device/install-scoped
        // and intentionally survives so install attribution never duplicates.
        activeAcquisitionEvidence = null
        campaignContext = null
        recentDeepLinks.clear()
        prefs?.edit()
            ?.remove("userId")
            ?.remove("walletAddress")
            ?.remove("walletVm")
            ?.remove("walletChainId")
            ?.remove("walletType")
            ?.remove(PREF_ACQ_FIRST_TOUCH)
            ?.remove(PREF_ACQ_LATEST_TOUCH)
            ?.remove(PREF_RECENT_DEEP_LINKS)
            ?.putString("anonymousId", anonymousId)
            ?.apply()
        log("SDK reset")
    }

    fun flush() {
        scope.launch { sendBatch() }
    }

    // =========================================================================
    // DURABLE QUEUE PERSISTENCE
    // =========================================================================

    private fun queueFile() = context?.filesDir?.resolve("aether_event_queue.json")

    @Synchronized
    private fun persistQueue() {
        try {
            val file = queueFile() ?: return
            val items = eventQueue.toList().takeLast(MAX_QUEUE_SIZE)
            if (items.isEmpty()) {
                file.delete()
                return
            }
            val events = JSONArray()
            items.forEach { events.put(it) }
            val envelope = JSONObject().apply {
                put("version", QUEUE_FORMAT_VERSION)
                put("savedAt", dateFormat.format(Date()))
                put("events", events)
            }
            val temp = file.resolveSibling(file.name + ".tmp")
            val serialized = envelope.toString().toByteArray(Charsets.UTF_8)
            val out = if (encryptedDurableQueueEnabled()) {
                encryptQueuePayload(serialized) ?: serialized
            } else {
                serialized
            }
            temp.writeBytes(out)
            if (!temp.renameTo(file)) {
                file.writeBytes(out)
                temp.delete()
            }
        } catch (error: Exception) {
            log("Failed to persist durable queue: " + error.javaClass.simpleName)
        }
    }

    private fun loadPersistedQueue() {
        val file = queueFile() ?: return
        if (!file.exists()) return
        try {
            val bytes = file.readBytes()
            val text = if (hasQueueCipherMagic(bytes)) {
                val decrypted = decryptQueuePayload(bytes)
                    ?: throw IllegalStateException("durable queue decryption failed")
                String(decrypted, Charsets.UTF_8)
            } else {
                // Legacy plaintext file (written before the encrypted flag) is
                // accepted as-is — upgrade path when the flag was just enabled.
                String(bytes, Charsets.UTF_8)
            }
            val events = if (text.trimStart().startsWith("[")) {
                JSONArray(text) // v0 compatibility
            } else {
                val envelope = JSONObject(text)
                require(envelope.optInt("version", 0) == QUEUE_FORMAT_VERSION)
                envelope.getJSONArray("events")
            }
            val capacity = maxOf(0, MAX_QUEUE_SIZE - eventQueue.size)
            val count = minOf(events.length(), capacity)
            for (i in 0 until count) {
                val value = events.get(i)
                eventQueue.add(
                    if (value is JSONObject) value else JSONObject(value.toString())
                )
            }
            persistQueue()
            log("Restored $count events from durable queue")
        } catch (error: Exception) {
            val quarantine = file.resolveSibling(
                file.name + ".corrupt." + System.currentTimeMillis()
            )
            file.renameTo(quarantine)
            log("Quarantined corrupt durable queue: " + error.javaClass.simpleName)
        }
    }

    @Synchronized
    private fun requeueBatch(batch: List<JSONObject>, before: Map<String, Int>) {
        val retained = (filterByConsent(batch, false, before) + eventQueue.toList()).take(MAX_QUEUE_SIZE)
        eventQueue.clear()
        retained.forEach { eventQueue.add(it) }
        persistQueue()
    }

    private fun clearPersistedQueue() { queueFile()?.delete() }

    // =========================================================================
    // ENCRYPTED DURABLE QUEUE WITH ACK SEMANTICS (WS-C row 12)
    // Gated on AetherConfig.encryptedDurableQueue (default OFF). When ON the
    // persisted queue file is AES-GCM encrypted with a 256-bit key held in the
    // Android Keystore (never leaves secure hardware-backed storage), and events
    // are removed only after the server acknowledges the batch (2xx) instead of
    // the legacy delete-before-ack. The legacy plaintext format is still read
    // (upgrade path) and ciphertext is self-describing via a magic prefix, so a
    // flag flip in either direction never strands the queue.
    // =========================================================================

    private fun encryptedDurableQueueEnabled() = config?.encryptedDurableQueue == true

    private fun hasQueueCipherMagic(bytes: ByteArray): Boolean {
        if (bytes.size < QUEUE_CIPHER_MAGIC.length) return false
        return String(bytes.copyOfRange(0, QUEUE_CIPHER_MAGIC.length), Charsets.UTF_8) == QUEUE_CIPHER_MAGIC
    }

    @Synchronized
    private fun getOrCreateQueueCipherKey(): SecretKey? {
        // Android Keystore AES-GCM requires API 23+; below that we fall back to
        // the legacy plaintext file (documented in the manifest) rather than
        // weakening the on-device guarantee silently on supported devices.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return null
        return try {
            val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            if (keyStore.containsAlias(QUEUE_KEY_ALIAS)) {
                keyStore.getKey(QUEUE_KEY_ALIAS, null) as? SecretKey
            } else {
                val generator = KeyGenerator.getInstance(
                    KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore"
                )
                generator.init(
                    KeyGenParameterSpec.Builder(
                        QUEUE_KEY_ALIAS,
                        KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
                    )
                        .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                        .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                        .setKeySize(256)
                        .build()
                )
                generator.generateKey()
            }
        } catch (error: Exception) {
            log("Failed to load/create queue cipher key: " + error.javaClass.simpleName)
            null
        }
    }

    private fun encryptQueuePayload(plain: ByteArray): ByteArray? {
        val key = getOrCreateQueueCipherKey() ?: return null
        return try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key)
            val iv = cipher.iv
            val ciphertext = cipher.doFinal(plain)
            QUEUE_CIPHER_MAGIC.toByteArray(Charsets.UTF_8) + iv + ciphertext
        } catch (error: Exception) {
            log("Failed to encrypt durable queue: " + error.javaClass.simpleName)
            null
        }
    }

    private fun decryptQueuePayload(data: ByteArray): ByteArray? {
        val key = getOrCreateQueueCipherKey() ?: return null
        return try {
            val magic = QUEUE_CIPHER_MAGIC.toByteArray(Charsets.UTF_8)
            val iv = data.copyOfRange(magic.size, magic.size + 12)
            val ciphertext = data.copyOfRange(magic.size + 12, data.size)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, iv))
            cipher.doFinal(ciphertext)
        } catch (error: Exception) {
            log("Failed to decrypt durable queue: " + error.javaClass.simpleName)
            null
        }
    }

    /** Remove acknowledged events (by id) from the queue and persist. */
    private fun acknowledge(batch: List<JSONObject>) {
        val acked = batch.mapNotNull { id ->
            id.optString("id").takeIf { s -> s.isNotEmpty() }
        }.toSet()
        if (acked.isEmpty()) return
        eventQueue.removeIf { it.optString("id") in acked }
        persistQueue()
    }

    // =========================================================================
    // DEEP-LINK & INSTALL ATTRIBUTION
    //
    // The SDK observes evidence and names the entry method; the backend
    // classifies. A deep link's host is the DESTINATION domain — it is never
    // written to referrerDomain. referrerDomain is only populated from a real
    // external referrer (Intent.EXTRA_REFERRER).
    // =========================================================================

    /**
     * Explicit deep-link escape hatch. https links are verified-capable Android
     * App Links ("android_app_link"); custom schemes handed to this API are
     * recorded as "manual_sdk_evidence".
     */
    fun handleDeepLink(url: String) {
        val entryMethod =
            if (url.startsWith("https://", ignoreCase = true) || url.startsWith("http://", ignoreCase = true)) {
                "android_app_link"
            } else {
                "manual_sdk_evidence"
            }
        processDeepLink(url, entryMethod, externalReferrer = null)
    }

    /**
     * Attribute a QR code the host app has ALREADY decoded. This SDK does not
     * access the camera or perform image decoding — the host app owns the scan
     * and hands the SDK the decoded URL string. The payload is routed through
     * the SAME canonical acquisition-evidence parser as deep links
     * (entry method "qr_code"): aether_ref / UTM / click IDs are parsed, the
     * URL is sanitized, destinationDomain is set, and first/latest-touch
     * evidence is persisted. Emits qr_code_scanned.
     */
    fun handleQrScanResult(url: String) {
        processDeepLink(url, "qr_code", externalReferrer = null, eventType = "qr_code_scanned")
    }

    /**
     * Attribute an NFC tag URI the host app has ALREADY read. This SDK does not
     * drive the NFC radio — the host app owns the tag read (e.g. via
     * NfcAdapter / NdefMessage) and hands the SDK the decoded URI string. The
     * URI is routed through the canonical evidence parser (entry method "nfc")
     * with the same sanitization and first/latest-touch persistence as deep
     * links. Emits nfc_tag_read.
     */
    fun handleNfcUri(uri: String) {
        processDeepLink(uri, "nfc", externalReferrer = null, eventType = "nfc_tag_read")
    }

    /**
     * Forward `onNewIntent` deliveries (singleTop / singleTask activities) so
     * automatic attribution also covers warm-start deep links.
     */
    fun onNewIntent(intent: android.content.Intent?) {
        handleAttributionIntent(intent)
    }

    /** First-touch acquisition evidence (shared schema v3), or null when absent/expired. */
    fun getFirstTouchAttribution(): JSONObject? =
        loadStoredEvidence(PREF_ACQ_FIRST_TOUCH)?.let { JSONObject(it.toString()) }

    /** Latest-touch acquisition evidence (shared schema v3), or null when absent/expired. */
    fun getLatestTouchAttribution(): JSONObject? =
        loadStoredEvidence(PREF_ACQ_LATEST_TOUCH)?.let { JSONObject(it.toString()) }

    private fun processDeepLink(
        url: String,
        entryMethod: String,
        externalReferrer: String?,
        eventType: String = "deep_link_opened",
    ) {
        val evidence = parseAcquisitionEvidenceFromUrl(url, entryMethod, dateFormat.format(Date()))
        if (evidence == null) {
            log("Failed to parse deep link")
            return
        }

        // referrerDomain must reflect a real external referrer or stay absent.
        val externalReferrerDomain = externalReferrer?.let { ref ->
            if (ref.startsWith("http://", ignoreCase = true) || ref.startsWith("https://", ignoreCase = true)) {
                try { java.net.URI(ref).host } catch (_: Exception) { null }
            } else null
        }
        if (!externalReferrer.isNullOrEmpty()) {
            evidence.put("referrer", sanitizeAttributionUrl(externalReferrer))
            externalReferrerDomain?.let { evidence.put("referrerDomain", it) }
        }

        // Envelope-compat campaign context (context.campaign): UTM fields only.
        // The deep-link host is intentionally NOT set as referrerDomain here.
        campaignContext = JSONObject().apply {
            put("source", evidence.optString("utmSource", ""))
            put("medium", evidence.optString("utmMedium", ""))
            put("campaign", evidence.optString("utmCampaign", ""))
            put("content", evidence.optString("utmContent", ""))
            put("term", evidence.optString("utmTerm", ""))
            put("clickIds", evidence.optJSONObject("clickIds") ?: JSONObject())
            put("referrerDomain", externalReferrerDomain ?: "")
        }

        // Persist as active acquisition evidence BEFORE emitting so the
        // deep_link_opened event itself carries context.acquisitionEvidence.
        storeAcquisitionEvidence(evidence)

        val props = mutableMapOf<String, Any?>(
            // Transmitted URL strings are always sanitized (no aether tokens,
            // no click IDs, no fragment).
            "url" to sanitizeAttributionUrl(url),
            "entryMethod" to entryMethod,
        )
        evidence.optString("destinationDomain").takeIf { it.isNotEmpty() }?.let { props["destinationDomain"] = it }
        evidence.optString("destinationPathHash").takeIf { it.isNotEmpty() }?.let { props["destinationPathHash"] = it }
        externalReferrerDomain?.let { props["referrerDomain"] = it }
        for ((evidenceKey, propKey) in UTM_EVIDENCE_TO_PARAM) {
            evidence.optString(evidenceKey).takeIf { it.isNotEmpty() }?.let { props[propKey] = it }
        }
        track(eventType, props)
    }

    private val UTM_EVIDENCE_TO_PARAM = listOf(
        "utmSource" to "utm_source", "utmMedium" to "utm_medium",
        "utmCampaign" to "utm_campaign", "utmContent" to "utm_content",
        "utmTerm" to "utm_term", "utmId" to "utm_id",
    )

    private fun handleAttributionIntent(intent: android.content.Intent?) {
        if (config?.modules?.deepLinkAttribution != true) return
        if (intent == null || intent.action != android.content.Intent.ACTION_VIEW) return
        val data = intent.dataString ?: return
        // Dedup layer 1: a processed marker travels with the Intent itself, so
        // the same delivered Intent (activity recreation, config changes) is
        // never attributed twice — even across process death, since extras are
        // restored with the intent.
        if (intent.getBooleanExtra(EXTRA_DEEP_LINK_PROCESSED, false)) return
        // Dedup layer 2: a bounded recent list of data-URL hashes with capture
        // timestamps (in-memory + prefs). The Intent carries no creation
        // timestamp, so recency is bounded by a fixed dedup window instead —
        // identical links re-opened later are attributed again by design.
        val dedupHash = sha256Canonical(data).take(24)
        if (!rememberDeepLink(dedupHash)) {
            log("Deep link intent already processed — skipped")
            return
        }
        try { intent.putExtra(EXTRA_DEEP_LINK_PROCESSED, true) } catch (_: Exception) { }

        val scheme = intent.data?.scheme?.lowercase(Locale.US)
        val entryMethod = if (scheme == "http" || scheme == "https") "android_app_link" else "manual_sdk_evidence"
        processDeepLink(data, entryMethod, readExternalReferrer(intent))
    }

    /** Real external referrer, if the launching app supplied one (never the link's own host). */
    private fun readExternalReferrer(intent: android.content.Intent): String? {
        val uriReferrer: android.net.Uri? = try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(android.content.Intent.EXTRA_REFERRER, android.net.Uri::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(android.content.Intent.EXTRA_REFERRER) as? android.net.Uri
            }
        } catch (_: Exception) { null }
        return uriReferrer?.toString() ?: intent.getStringExtra("android.intent.extra.REFERRER_NAME")
    }

    private fun rememberDeepLink(hash: String): Boolean {
        val now = System.currentTimeMillis()
        pruneRecentDeepLinks(now)
        val prior = recentDeepLinks[hash]
        if (prior != null && now - prior < DEEP_LINK_DEDUP_WINDOW_MS) return false
        recentDeepLinks[hash] = now
        persistRecentDeepLinks()
        return true
    }

    private fun pruneRecentDeepLinks(now: Long) {
        val iterator = recentDeepLinks.entries.iterator()
        while (iterator.hasNext()) {
            if (now - iterator.next().value >= DEEP_LINK_DEDUP_WINDOW_MS) iterator.remove()
        }
        while (recentDeepLinks.size > RECENT_DEEP_LINK_LIMIT) {
            val oldest = recentDeepLinks.entries.minByOrNull { it.value } ?: break
            recentDeepLinks.remove(oldest.key)
        }
    }

    private fun persistRecentDeepLinks() {
        try {
            val entries = JSONArray()
            for (entry in recentDeepLinks.entries) {
                entries.put(JSONObject().apply { put("h", entry.key); put("ts", entry.value) })
            }
            prefs?.edit()?.putString(PREF_RECENT_DEEP_LINKS, entries.toString())?.apply()
        } catch (_: Exception) { }
    }

    private fun loadRecentDeepLinks() {
        val raw = prefs?.getString(PREF_RECENT_DEEP_LINKS, null) ?: return
        try {
            val entries = JSONArray(raw)
            val now = System.currentTimeMillis()
            for (i in 0 until entries.length()) {
                val entry = entries.optJSONObject(i) ?: continue
                val hash = entry.optString("h")
                val ts = entry.optLong("ts")
                if (hash.isNotEmpty() && now - ts < DEEP_LINK_DEDUP_WINDOW_MS) {
                    recentDeepLinks[hash] = ts
                }
            }
        } catch (_: Exception) {
            prefs?.edit()?.remove(PREF_RECENT_DEEP_LINKS)?.apply()
        }
    }

    /**
     * Google Play Install Referrer payload, delivered exactly once per install
     * by [InstallReferrerHandler]. Parses the referrer through the SAME
     * canonical evidence parser ("android_install_referrer"), persists it as
     * first-install evidence, and emits app_install_attributed through the
     * consent-gated queue. Never throws (the handler's consumed-state marking
     * must not be derailed by emission errors).
     */
    internal fun handleInstallReferrer(
        referrer: String,
        referrerClickTimestampSeconds: Long,
        installBeginTimestampSeconds: Long,
        installVersion: String?,
        googlePlayInstantParam: Boolean,
    ) {
        try {
            val evidence = parseInstallReferrerEvidence(referrer, dateFormat.format(Date()))
            storeAcquisitionEvidence(evidence)

            val props = mutableMapOf<String, Any?>(
                "entryMethod" to "android_install_referrer",
                "attributionProvider" to "google_play_install_referrer",
                "googlePlayInstant" to googlePlayInstantParam,
            )
            if (referrerClickTimestampSeconds > 0) {
                props["referrerClickTimestamp"] = dateFormat.format(Date(referrerClickTimestampSeconds * 1000L))
            }
            if (installBeginTimestampSeconds > 0) {
                props["installBeginTimestamp"] = dateFormat.format(Date(installBeginTimestampSeconds * 1000L))
            }
            installVersion?.takeIf { it.isNotEmpty() }?.let { props["installVersion"] = it }
            for ((evidenceKey, propKey) in UTM_EVIDENCE_TO_PARAM) {
                evidence.optString(evidenceKey).takeIf { it.isNotEmpty() }?.let { props[propKey] = it }
            }
            evidence.optString("referralToken").takeIf { it.isNotEmpty() }?.let { props["referralToken"] = it }
            evidence.optString("clickToken").takeIf { it.isNotEmpty() }?.let { props["clickToken"] = it }
            evidence.optJSONObject("clickIds")?.let { props["clickIds"] = it }

            enqueueEvent("app_install_attributed", props)
        } catch (e: Exception) {
            log("Install referrer handling failed: ${e.javaClass.simpleName}")
        }
    }

    // --- First-touch / latest-touch evidence persistence ----------------------

    private fun evidenceTtlMs(): Long {
        val days = config?.modules?.attributionEvidenceTtlDays ?: DEFAULT_ATTRIBUTION_TTL_DAYS
        return days.toLong() * 24L * 60L * 60L * 1000L
    }

    private fun isEvidenceExpired(evidence: JSONObject): Boolean {
        val expiresAt = evidence.optString("evidenceExpiresAt", "")
        if (expiresAt.isEmpty()) return false
        return try {
            val parsed = dateFormat.parse(expiresAt) ?: return false
            parsed.time <= System.currentTimeMillis()
        } catch (_: Exception) { false }
    }

    private fun loadStoredEvidence(key: String): JSONObject? {
        val raw = prefs?.getString(key, null) ?: return null
        return try {
            val evidence = JSONObject(raw)
            if (isEvidenceExpired(evidence)) {
                prefs?.edit()?.remove(key)?.apply()
                null
            } else evidence
        } catch (_: Exception) {
            prefs?.edit()?.remove(key)?.apply()
            null
        }
    }

    @Synchronized
    private fun storeAcquisitionEvidence(evidence: JSONObject) {
        try {
            val expiresAtIso = dateFormat.format(Date(System.currentTimeMillis() + evidenceTtlMs()))
            val latest = JSONObject(evidence.toString()).apply {
                put("firstTouch", false)
                put("evidenceExpiresAt", expiresAtIso)
            }
            val editor = prefs?.edit()
            editor?.putString(PREF_ACQ_LATEST_TOUCH, latest.toString())
            // First touch is only set when absent or expired — later evidence
            // never overwrites it.
            if (loadStoredEvidence(PREF_ACQ_FIRST_TOUCH) == null) {
                val first = JSONObject(evidence.toString()).apply {
                    put("firstTouch", true)
                    put("evidenceExpiresAt", expiresAtIso)
                }
                editor?.putString(PREF_ACQ_FIRST_TOUCH, first.toString())
            }
            editor?.apply()
            activeAcquisitionEvidence = latest
        } catch (_: Exception) { }
    }

    fun trackPushOpened(data: Map<String, String>) {
        track("push_notification_opened", mapOf(
            "campaignId" to (data["campaign_id"] ?: ""),
            "messageId" to (data["message_id"] ?: "")
        ))
    }

    // =========================================================================
    // WALLET TRACKING
    // =========================================================================

    fun walletConnected(address: String, walletType: String = "unknown", chainId: String = "unknown", vm: String = "evm", provider: String? = null) {
        val normalized = normalizeWalletAddress(address, vm)
        walletAddress = normalized
        walletVm = vm
        walletChainId = chainId
        this.walletType = walletType
        prefs?.edit()?.putString("walletAddress", normalized)
            ?.putString("walletVm", vm)
            ?.putString("walletChainId", chainId)
            ?.putString("walletType", walletType)
            ?.apply()
        val walletProperties = mutableMapOf<String, Any?>(
            "action" to "connect", "address" to normalized,
            "walletType" to walletType, "chainId" to chainId, "vm" to vm
        )
        provider?.let { walletProperties["provider"] = it }
        enqueueEvent("wallet", walletProperties)
        if (config?.autoResumeJourney == true) {
            scope.launch { resolveIdentity(walletAddress = normalized, walletVm = vm, userId = userId, email = email) }
        }
    }

    fun walletDisconnected(address: String) {
        val normalized = normalizeWalletAddress(address, walletVm)
        enqueueEvent("wallet", mapOf(
            "action" to "disconnect",
            "address" to normalized,
            "chainId" to walletChainId,
            "vm" to walletVm,
            "walletType" to walletType
        ))
        if (walletAddress == normalized) {
            walletAddress = null
            walletVm = "evm"
            walletChainId = "unknown"
            walletType = "unknown"
            prefs?.edit()?.remove("walletAddress")
                ?.remove("walletVm")
                ?.remove("walletChainId")
                ?.remove("walletType")
                ?.apply()
        }
    }

    fun walletTransaction(txHash: String, chainId: String, value: String? = null, properties: Map<String, Any>? = null, vm: String? = null) {
        val props = mutableMapOf<String, Any>(
            "action" to "transaction", "txHash" to txHash, "chainId" to chainId, "vm" to (vm ?: walletVm)
        )
        // This is contextual source evidence only. It does not establish
        // wallet ownership or transaction finality; the backend verifier does.
        walletAddress?.let { props["walletAddress"] = it }
        value?.let { props["value"] = it }
        properties?.let { props.putAll(it) }
        enqueueEvent("transaction", props)
    }

    fun contractAction(contract: String, action: String, vm: String = "evm", properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("contract_action", properties + mapOf("contract" to contract, "action" to action, "vm" to vm))
    }

    // =========================================================================
    // GOOGLE PAY TRACKING
    // Call this from your PaymentsClient result callbacks with the payment status.
    // =========================================================================

    fun trackGooglePayPayment(
        status: String,
        amount: Double? = null,
        currency: String? = null,
        properties: Map<String, Any?> = emptyMap()
    ) {
        val props = mutableMapOf<String, Any?>(
            "action"   to status,
            "provider" to "google_pay"
        )
        amount?.let { props["amount"] = it }
        currency?.let { props["currency"] = it }
        props.putAll(properties)
        val eventType = when (status) {
            "completed" -> "payment_completed"
            "failed"    -> "payment_failed"
            else        -> "payment_initiated"
        }
        enqueueEvent(eventType, props)
    }

    // =========================================================================
    // WALLETCONNECT TRACKING
    // Call this after a WalletConnect v2 session is established or resumed.
    // =========================================================================

    fun trackWalletConnectSession(
        topic: String,
        address: String? = null,
        chainId: String? = null,
        properties: Map<String, Any?> = emptyMap(),
        vm: String = "evm"
    ) {
        val props = mutableMapOf<String, Any?>(
            "action"   to "walletconnect_session",
            "topic"    to topic,
            "provider" to "walletconnect"
        )
        address?.let { props["address"] = normalizeWalletAddress(it, vm) }
        chainId?.let { props["chainId"] = it }
        props["vm"] = vm
        props.putAll(properties)
        if (address != null) {
            walletConnected(address, "walletconnect", chainId ?: "unknown", vm)
        } else {
            enqueueEvent("wallet", props)
        }
    }

    // =========================================================================
    // WALLET CAPABILITY API
    // Returns which wallet/payment capabilities are active for this session.
    // =========================================================================

    fun getWalletCapabilities(): Map<String, Any?> = mapOf(
        "connected"    to (walletAddress != null),
        "addresses"    to listOfNotNull(walletAddress?.let {
            mapOf("address" to it, "vm" to walletVm, "walletType" to walletType, "chainId" to walletChainId)
        }),
        "supportedVMs" to listOf("evm", "svm", "bitcoin", "movevm", "near", "tvm", "cosmos"),
        "googlePay"    to false,
        "applePay"     to false,
    )

    // =========================================================================
    // CONSENT MANAGEMENT
    //
    // Canonical purposes: canonicalConsentPurposes below, mirrored from
    // packages/shared/consent.ts. Callers SHOULD only pass these strings.
    // Backend validator ignores others.
    // =========================================================================

    // Mirrors CONSENT_PURPOSES / EXPLICIT_OPT_IN_PURPOSES in
    // packages/shared/consent.ts (held together by validate_sdk_parity).
    val canonicalConsentPurposes: List<String> = listOf(
        "analytics", "marketing", "personalization", "web3", "agent", "commerce",
        "financial_activity", "credit", "location", "economic_observability",
        "cross_chain_observability", "fraud_prevention",
    )

    /** Purposes that always require explicit opt-in and are never granted by grantAll(). */
    val explicitOptInPurposes: List<String> = listOf(
        "financial_activity", "credit", "location", "economic_observability",
        "cross_chain_observability", "fraud_prevention",
    )

    fun grantConsent(categories: List<String>) {
        val purposes = categories.distinct().filter { it in canonicalConsentPurposes }
        if (purposes.isEmpty()) return
        synchronized(consentState) {
            consentState.grant(purposes)
            decisions?.record(anonymousId, purposes, granted = true)
        }
        flush()
        enqueueEvent("consent", mapOf("action" to "grant", "categories" to purposes))
        // Start health agent when analytics consent is granted in GDPR mode (post-init opt-in flow)
        if (config?.privacy?.gdprMode == true && "analytics" in categories) {
            healthAgent?.start()
        }
    }

    /**
     * Grant all purposes that do not require explicit opt-in. Never grants
     * [explicitOptInPurposes] (financial_activity, credit, location,
     * economic_observability, cross_chain_observability, fraud_prevention):
     * call grantConsent for each after displaying its own consent UI.
     */
    fun grantAll() {
        grantConsent(canonicalConsentPurposes.filter { it !in explicitOptInPurposes })
    }

    fun revokeConsent(categories: List<String>) {
        val purposes = categories.distinct().filter { it in canonicalConsentPurposes }
        if (purposes.isEmpty()) return
        synchronized(consentState) {
            consentState.revoke(purposes)
            decisions?.record(anonymousId, purposes, granted = false)
            filterByConsent(eventQueue.toList(), true, consentState.withdrawals)
        }
        flush()
        enqueueEvent("consent", mapOf("action" to "revoke", "categories" to purposes))
    }

    fun getConsentState(): List<String> = consentState.snapshot.toList()

    /**
     * Build and persist an authoritative consent receipt. The tenant ID must
     * match the tenant resolved from the configured API key.
     */
    fun buildCanonicalConsentReceipt(input: CanonicalConsentReceiptInput): CanonicalConsentReceipt {
        require(input.tenantId.isNotBlank()) { "tenantId is required" }
        require(!input.subjectId.isNullOrBlank() || !input.anonymousId.isNullOrBlank()) {
            "subjectId or anonymousId is required"
        }
        require(input.purposes.isNotEmpty()) { "at least one purpose is required" }
        val normalized = input.copy(purposes = input.purposes.distinct().sorted())
        val digest = sha256Canonical(canonicalConsentReceiptPreimage(normalized))
        return CanonicalConsentReceipt(
            receiptId = "ccr_${digest.take(32)}",
            integrityHash = "sha256:$digest",
            idempotencyKey = "consent-receipt:$digest",
            input = normalized,
        )
    }

    suspend fun recordConsentReceipt(input: CanonicalConsentReceiptInput): CanonicalConsentReceipt {
        val cfg = config ?: throw IllegalStateException("Aether SDK is not initialized")
        val receipt = buildCanonicalConsentReceipt(input)
        withContext(Dispatchers.IO) { postReceipt(cfg, consentReceiptRequestJson(receipt)) }
        return receipt
    }

    private fun postReceipt(cfg: AetherConfig, body: JSONObject): String {
        val connection = URL("${cfg.endpoint.trimEnd('/')}/v1/consent/records")
            .openConnection() as HttpURLConnection
        try {
            connection.requestMethod = "POST"
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 10000
            connection.readTimeout = 10000
            connection.doOutput = true
            connection.setRequestProperty("Authorization", "Bearer ${cfg.apiKey}")
            connection.setAetherSite(cfg.siteId)
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            if (connection.responseCode !in 200..299) {
                throw IllegalStateException("Consent receipt request failed (${connection.responseCode})")
            }
            return connection.inputStream.bufferedReader().use { it.readText() }
        } finally {
            connection.disconnect()
        }
    }

    // =========================================================================
    // ECOMMERCE TRACKING
    // =========================================================================

    // Commerce helpers emit the canonical registry types with flat properties,
    // exactly like the Web SDK (packages/sdk/web/src/modules/ecommerce.ts), so
    // a product view reaches the catalog and a purchase becomes a revenue fact.
    // Certified against packages/shared/contracts/sdk-certification-v1.json.
    fun trackProductView(product: Map<String, Any>) {
        enqueueEvent("product_viewed", withProductId(product))
    }

    fun trackAddToCart(item: Map<String, Any>) {
        enqueueEvent("cart_item_added", withProductId(item))
    }

    /** Accept `id` or `productId`; the canonical key is `productId`. */
    private fun withProductId(product: Map<String, Any?>): Map<String, Any?> {
        if (product.containsKey("productId") || !product.containsKey("id")) return product
        return (product - "id") + ("productId" to product["id"])
    }

    fun trackPurchase(orderId: String, total: Double, currency: String = "USD", items: List<Map<String, Any>>? = null) {
        val props = mutableMapOf<String, Any>(
            "orderId" to orderId, "total" to total, "currency" to currency
        )
        items?.let { props["items"] = it }
        enqueueEvent("order_completed", props)
    }

    fun paymentInitiated(paymentId: String, amount: Double, currency: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("payment_initiated", properties + mapOf("paymentId" to paymentId, "amount" to amount, "currency" to currency))
    }

    fun paymentCompleted(paymentId: String, amount: Double, currency: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("payment_completed", properties + mapOf("paymentId" to paymentId, "amount" to amount, "currency" to currency))
    }

    fun paymentFailed(paymentId: String, reason: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("payment_failed", properties + mapOf("paymentId" to paymentId, "reason" to reason))
    }

    fun approvalRequested(approvalId: String, scope: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("approval_requested", properties + mapOf("approvalId" to approvalId, "scope" to scope))
    }

    fun approvalResolved(approvalId: String, approved: Boolean, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("approval_resolved", properties + mapOf("approvalId" to approvalId, "approved" to approved))
    }

    fun entitlementGranted(entitlementId: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("entitlement_granted", properties + mapOf("entitlementId" to entitlementId))
    }

    fun entitlementRevoked(entitlementId: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("entitlement_revoked", properties + mapOf("entitlementId" to entitlementId))
    }

    fun accessGranted(resource: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("access_granted", properties + mapOf("resource" to resource))
    }

    fun accessDenied(resource: String, reason: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("access_denied", properties + mapOf("resource" to resource, "reason" to reason))
    }

    fun agentTask(taskId: String, actorId: String, actorKind: String = "agent", properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("agent_task", properties + mapOf("taskId" to taskId, "actorId" to actorId, "actorKind" to actorKind))
    }

    fun agentDecision(decisionId: String, actorId: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("agent_decision", properties + mapOf("decisionId" to decisionId, "actorId" to actorId))
    }

    fun a2hInteraction(interactionId: String, actorId: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("a2h_interaction", properties + mapOf("interactionId" to interactionId, "actorId" to actorId))
    }

    fun x402Payment(paymentId: String, amount: String, currency: String, network: String, properties: Map<String, Any?> = emptyMap()) {
        enqueueEvent("x402_payment", properties + mapOf("paymentId" to paymentId, "amount" to amount, "currency" to currency, "network" to network))
    }

    // Agent Lifecycle (Granular)
    fun agentRegistered(agentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_registered", properties + mapOf("agentId" to agentId))
    fun agentUpdated(agentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_updated", properties + mapOf("agentId" to agentId))
    fun agentAuthorized(agentId: String, delegationId: String? = null, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_authorized", properties + mapOf("agentId" to agentId, "delegationId" to delegationId))
    fun agentDeauthorized(agentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_deauthorized", properties + mapOf("agentId" to agentId))
    fun agentCapabilityGranted(agentId: String, capability: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_capability_granted", properties + mapOf("agentId" to agentId, "capability" to capability))
    fun agentCapabilityRevoked(agentId: String, capability: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_capability_revoked", properties + mapOf("agentId" to agentId, "capability" to capability))
    fun agentTaskCreated(taskId: String, actorId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_task_created", properties + mapOf("taskId" to taskId, "actorId" to actorId))
    fun agentTaskDecomposed(taskId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_task_decomposed", properties + mapOf("taskId" to taskId))
    fun agentTaskStarted(taskId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_task_started", properties + mapOf("taskId" to taskId))
    fun agentTaskCompleted(taskId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_task_completed", properties + mapOf("taskId" to taskId))
    fun agentTaskFailed(taskId: String, reason: String? = null, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_task_failed", properties + mapOf("taskId" to taskId, "reason" to reason))
    fun agentToolCalled(taskId: String, tool: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_tool_called", properties + mapOf("taskId" to taskId, "tool" to tool))
    fun agentResourceRequested(resourceId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_resource_requested", properties + mapOf("resourceId" to resourceId))
    fun agentDelegatedTask(taskId: String, toAgentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_delegated_task", properties + mapOf("taskId" to taskId, "toAgentId" to toAgentId))
    fun agentSubagentSpawned(parentId: String, childId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_subagent_spawned", properties + mapOf("parentId" to parentId, "childId" to childId))
    fun agentPolicyEvaluated(policyId: String, outcome: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_policy_evaluated", properties + mapOf("policyId" to policyId, "outcome" to outcome))
    fun agentHandoff(fromId: String, toId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_handoff", properties + mapOf("fromId" to fromId, "toId" to toId))
    fun agentEscalatedToHuman(taskId: String, reason: String? = null, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_escalated_to_human", properties + mapOf("taskId" to taskId, "reason" to reason))
    fun agentOutcomeRecorded(taskId: String, outcome: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("agent_outcome_recorded", properties + mapOf("taskId" to taskId, "outcome" to outcome))

    // x402 Lifecycle (Granular)
    fun x402ResourceRequested(resourceId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_resource_requested", properties + mapOf("resourceId" to resourceId))
    fun x402PaymentRequired(resourceId: String, amount: Double, currency: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_payment_required", properties + mapOf("resourceId" to resourceId, "amount" to amount, "currency" to currency))
    fun x402QuoteReceived(quoteId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_quote_received", properties + mapOf("quoteId" to quoteId))
    fun x402AuthorizationRequested(paymentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_authorization_requested", properties + mapOf("paymentId" to paymentId))
    fun x402AuthorizationResolved(paymentId: String, authorized: Boolean, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_authorization_resolved", properties + mapOf("paymentId" to paymentId, "authorized" to authorized))
    fun x402PaymentIntentCreated(intentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_payment_intent_created", properties + mapOf("intentId" to intentId))
    fun x402PaymentSubmitted(paymentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_payment_submitted", properties + mapOf("paymentId" to paymentId))
    fun x402PaymentSettled(paymentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_payment_settled", properties + mapOf("paymentId" to paymentId))
    fun x402PaymentFailed(paymentId: String, reason: String? = null, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_payment_failed", properties + mapOf("paymentId" to paymentId, "reason" to reason))
    fun x402PaymentTimeout(paymentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_payment_timeout", properties + mapOf("paymentId" to paymentId))
    fun x402ReceiptVerified(receiptId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_receipt_verified", properties + mapOf("receiptId" to receiptId))
    fun x402AccessGranted(resourceId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_access_granted", properties + mapOf("resourceId" to resourceId))
    fun x402AccessDenied(resourceId: String, reason: String? = null, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_access_denied", properties + mapOf("resourceId" to resourceId, "reason" to reason))
    fun x402RefundOrReversal(paymentId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("x402_refund_or_reversal", properties + mapOf("paymentId" to paymentId))

    // Rewards (Thin Observation Emitters)
    fun rewardActionQueued(campaignId: String, ruleId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("reward_action_queued", properties + mapOf("campaignId" to campaignId, "ruleId" to ruleId))
    fun rewardProofGenerated(campaignId: String, proofId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("reward_proof_generated", properties + mapOf("campaignId" to campaignId, "proofId" to proofId))
    fun rewardDelivered(campaignId: String, rewardId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("reward_delivered", properties + mapOf("campaignId" to campaignId, "rewardId" to rewardId))
    fun rewardClaimSubmitted(campaignId: String, claimId: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("reward_claim_submitted", properties + mapOf("campaignId" to campaignId, "claimId" to claimId))

    // Ecommerce Additions
    fun trackRemoveFromCart(item: Map<String, Any?>) = enqueueEvent("cart_item_removed", withProductId(item))
    fun trackApplyCoupon(couponCode: String, properties: Map<String, Any?> = emptyMap()) = enqueueEvent("coupon_applied", properties + mapOf("couponCode" to couponCode))
    fun trackBeginCheckout(cartValue: Double, currency: String = "USD", properties: Map<String, Any?> = emptyMap()) = enqueueEvent("checkout_started", properties + mapOf("cartValue" to cartValue, "currency" to currency))

    // =========================================================================
    // FEATURE FLAGS
    // =========================================================================

    fun isFeatureEnabled(key: String, default: Boolean = false): Boolean {
        // Manifest overrides win over server config flags — this mirrors the
        // JS RemoteManifest module (packages/sdk/react-native/src/modules/RemoteManifest.ts),
        // which pushes manifest flags/features into RNFeatureFlags via
        // setOverride(): an override that supersedes the underlying value.
        manifestFeatureOverrides[key]?.let { return it }
        return try {
            serverConfig.optJSONObject("featureFlags")?.optBoolean(key, default) ?: default
        } catch (_: Exception) { default }
    }

    /**
     * Sampling decision for the manifest-driven rollout gate (Truth Kernel
     * remote config). Pure/stateless so it can be tested deterministically —
     * [roll] is injectable and defaults to the platform RNG in production
     * call sites. Mirrors the JS RemoteManifest sampling convention
     * (packages/sdk/react-native/src/modules/RemoteManifest.ts): keep the event
     * when roll < rate.
     */
    fun shouldSample(rate: Double, roll: Double = Math.random()): Boolean = roll < rate

    fun getFeatureValue(key: String, default: Any? = null): Any? {
        return try {
            serverConfig.optJSONObject("featureFlags")?.opt(key) ?: default
        } catch (_: Exception) { default }
    }

    // =========================================================================
    // LIFECYCLE
    // =========================================================================

    override fun onStart(owner: LifecycleOwner) {
        val now = SystemClock.elapsedRealtime()
        if (lastActivityMs == 0L || (now - lastActivityMs) > SESSION_TIMEOUT_MS) {
            sessionId = UUID.randomUUID().toString()
            eventSequence = 0
        }
        foregroundStartMs = now
        lastActivityMs = now
        track("app_foreground", mapOf("networkType" to getNetworkType()))
        continueJourney("app_foreground", mapOf("resumeReason" to "process_start"))
    }

    override fun onStop(owner: LifecycleOwner) {
        persistQueue()
        val now = SystemClock.elapsedRealtime()
        lastActivityMs = now
        val sessionDurationMs = if (foregroundStartMs > 0) now - foregroundStartMs else 0L
        track("app_background", mapOf("sessionDurationMs" to sessionDurationMs))
        pauseJourney("process_stop", mapOf("sessionDurationMs" to sessionDurationMs))
        flush()
    }

    // =========================================================================
    // PRIVATE
    // =========================================================================

    /**
     * Certification seam (packages/shared/contracts/sdk-certification-v1.json):
     * observes the canonical (type, properties) a public call hands to the
     * queue, before initialization, consent and sampling gates. Null in
     * production; set only by unit tests, which cannot initialize the SDK
     * without an Android Context.
     */
    @Volatile
    internal var certificationSink: ((String, Map<String, Any?>) -> Unit)? = null

    private fun enqueueEvent(type: String, properties: Map<String, Any?>, eventIdOverride: String? = null) {
        certificationSink?.invoke(type, properties)
        if (!isInitialized) return
        if (!CANONICAL_EVENT_TYPES.contains(type)) {
            log("Dropping non-canonical event type: $type. Use track(eventName, properties) for custom events.")
            return
        }
        val purpose = EVENT_CONSENT_PURPOSE.getValue(type)
        val multiple = MULTI_PURPOSE_EVENTS[type]
        val grants = consentState.snapshot
        val missing = (multiple ?: listOf(purpose)).firstOrNull { it !in grants }
        if (type != "consent" && missing != null) {
            log("Dropping $type before enqueue because $missing consent is not granted")
            // Consent gating is intentional, not a delivery failure — it is
            // surfaced as the BatchHealth.droppedByConsent counter (§2.8).
            pendingConsentDrops.incrementAndGet()
            healthAgent?.recordDroppedEvents(1)
            return
        }

        // Manifest-driven rollout sampling gate (Truth Kernel remote config).
        // Consent gating above is unchanged; this only applies once a
        // manifest with rollout_percentage < 100 has been fetched, verified,
        // and applied via onManifestUpdate.
        val rate = samplingRate
        if (rate < 1.0 && !shouldSample(rate)) {
            log("Dropping $type — sampled out by remote rollout gate (rate=$rate)")
            return
        }

        val scrubbed = scrubSensitiveFields(properties)
        // Single occurrence instant shared by the timestamp and the temporal
        // provenance so zone/offset evidence matches the stamped clock reading.
        val eventDate = Date()
        val eventId = eventIdOverride?.takeIf { it.isNotBlank() } ?: UUID.randomUUID().toString()
        val eventProperties = withIdentifyIdempotencyKey(type, eventId, scrubbed)
        val event = JSONObject().apply {
            put("id", eventId)
            put("type", type)
            put("timestamp", dateFormat.format(eventDate))
            put("sessionId", sessionId)
            put("anonymousId", anonymousId)
            put("userId", userId ?: JSONObject.NULL)
            put("properties", JSONObject(eventProperties.mapValues { it.value ?: JSONObject.NULL }))
            put("context", buildContext(eventDate, grants))
        }

        // Alias retries may arrive while the original identify is still
        // queued. Keep one copy locally; backend event-ID uniqueness covers a
        // retry after the first copy has already been acknowledged.
        if (eventIdOverride != null && eventQueue.any { it.optString("id") == eventId }) return

        // Enforce max queue size to prevent OOM under prolonged offline
        while (eventQueue.size >= MAX_QUEUE_SIZE) { eventQueue.poll() }
        eventQueue.add(event)
        eventCount++
        eventSequence++
        persistQueue()

        if (eventQueue.size >= (config?.batchSize ?: 10)) {
            scope.launch { sendBatch() }
        }
    }

    // Internal for contract tests. The event ID and key are persisted together,
    // so batch retries and durable queue replay preserve the same value.
    internal fun withIdentifyIdempotencyKey(
        type: String,
        eventId: String,
        properties: Map<String, Any?>,
    ): Map<String, Any?> {
        if (type != "identify") return properties
        return properties + ("idempotency_key" to eventId)
    }

    // Recheck restored events and retries after a consent change.
    internal fun allowedByConsent(
        event: JSONObject, device: String, grants: Set<String>,
        before: Map<String, Int>, current: Map<String, Int>,
    ): Boolean {
        val type = event.optString("type")
        if (type == "consent") return true
        if (event.optString("anonymousId") != device) return false
        val purpose = EVENT_CONSENT_PURPOSE[type] ?: return false
        val captured = event.optJSONObject("context")?.optJSONObject("consent") ?: return false
        return (MULTI_PURPOSE_EVENTS[type] ?: listOf(purpose)).all {
            it in grants && captured.opt(it) == true && before[it] == current[it]
        }
    }

    private fun filterByConsent(
        events: List<JSONObject>, durable: Boolean, before: Map<String, Int>,
    ): List<JSONObject> {
        val grants = consentState.snapshot
        val current = consentState.withdrawals
        val (allowed, denied) = events.partition {
            allowedByConsent(it, anonymousId, grants, before, current)
        }
        if (denied.isNotEmpty()) {
            if (durable) acknowledge(denied)
            pendingConsentDrops.addAndGet(denied.size)
            healthAgent?.recordDroppedEvents(denied.size)
        }
        return allowed
    }

    private suspend fun sendBatch() = withContext(Dispatchers.IO) {
        val cfg = config ?: return@withContext
        try {
            if (decisions?.sync { JSONObject(postReceipt(cfg, it)) } == false) return@withContext
        } catch (error: CancellationException) {
            throw error
        } catch (_: Exception) {
            log("Consent receipt pending, retrying on next flush")
            return@withContext
        }
        if (eventQueue.isEmpty()) return@withContext
        val before = consentState.withdrawals

        if (encryptedDurableQueueEnabled()) {
            // Durable ack mode (WS-C row 12): events stay queued until the
            // server acknowledges the batch (2xx) — never delete-before-ack.
            val durableBatch = eventQueue.toList().take(minOf(cfg.batchSize, eventQueue.size))
            if (durableBatch.isEmpty()) return@withContext
            sendBatchDurableAck(durableBatch, cfg, retryCount = 0, before = before)
            return@withContext
        }

        val batch = mutableListOf<JSONObject>()
        repeat(minOf(cfg.batchSize, eventQueue.size)) {
            eventQueue.poll()?.let { batch.add(it) }
        }
        if (batch.isEmpty()) return@withContext
        persistQueue()

        sendBatchWithRetry(batch, cfg, retryCount = 0, before = before)
    }

    /** Build the stable /v1/batch wire envelope used by both queue send modes. */
    internal fun batchPayload(batch: List<JSONObject>, sentAt: String): JSONObject = JSONObject().apply {
        put("batch", JSONArray(batch))
        put("sentAt", sentAt)
    }

    /**
     * Durable ack-mode batch sender. Unlike the legacy delete-before-ack path,
     * the batch is NOT removed from the queue before the request completes. A
     * 2xx response acknowledges the batch (events removed by id, preserving
     * order); transient/network failures retain the events for the next flush;
     * terminal client errors (>= 400) are acknowledged-removed as permanently
     * rejected (the server will not accept them on retry). Because the request
     * is idempotent server-side (per-event id), overlapping flushes/retries
     * cannot create duplicate durable facts.
     */
    private suspend fun sendBatchDurableAck(
        events: List<JSONObject>,
        cfg: AetherConfig,
        retryCount: Int,
        before: Map<String, Int>,
    ): Unit = withContext(Dispatchers.IO) {
        val batch = filterByConsent(events, true, before)
        if (batch.isEmpty()) return@withContext
        val maxRetries = 3
        try {
            val url = URL("${cfg.endpoint}$SDK_BATCH_PATH")
            val connection = url.openConnection() as HttpURLConnection
            connection.requestMethod = "POST"
            connection.setRequestProperty("Content-Type", "application/json")
            connection.setRequestProperty("Authorization", "Bearer ${cfg.apiKey}")
            connection.setAetherSite(cfg.siteId)
            connection.setRequestProperty("X-Aether-SDK", "android")
            connection.doOutput = true
            connection.connectTimeout = 10000
            connection.readTimeout = 10000

            val payload = batchPayload(batch, dateFormat.format(Date()))

            val sendStart = System.currentTimeMillis()
            connection.outputStream.use { it.write(payload.toString().toByteArray()) }
            val responseCode = connection.responseCode
            val latencyMs = (System.currentTimeMillis() - sendStart).toDouble()
            val responseBody = if (responseCode in 200..299) {
                try { connection.inputStream.bufferedReader().readText() } catch (_: Exception) { "" }
            } else ""
            connection.disconnect()

            when {
                responseCode in 200..299 -> {
                    healthAgent?.recordBatchAttempt(true, latencyMs)
                    acknowledge(batch)
                    emitBatchHealth(batch.size, responseBody)
                }
                responseCode == 429 -> {
                    val retryAfterSec = connection.getHeaderField("Retry-After")?.toLongOrNull() ?: 5L
                    if (retryCount < maxRetries) {
                        healthAgent?.recordRetry()
                        delay(retryAfterSec * 1000)
                        sendBatchDurableAck(batch, cfg, retryCount + 1, before)
                    } else {
                        healthAgent?.recordBatchAttempt(false, latencyMs)
                        log("Durable batch retained after $maxRetries retries (rate limited)")
                    }
                }
                responseCode == 408 || responseCode == 425 || responseCode >= 500 -> {
                    if (retryCount < maxRetries) {
                        healthAgent?.recordRetry()
                        val backoff = minOf(1000L * (1L shl retryCount), 30000L)
                        delay(backoff)
                        sendBatchDurableAck(batch, cfg, retryCount + 1, before)
                    } else {
                        healthAgent?.recordBatchAttempt(false, latencyMs)
                        log("Durable batch retained after $maxRetries retries (retryable error $responseCode)")
                    }
                }
                responseCode >= 400 -> {
                    healthAgent?.recordBatchAttempt(false, latencyMs)
                    healthAgent?.recordDroppedEvents(batch.size)
                    acknowledge(batch)
                    log("Durable batch rejected (client error $responseCode) — not retrying")
                }
            }
        } catch (e: Exception) {
            log("Durable batch send failed: ${e.message}")
            if (retryCount < maxRetries) {
                healthAgent?.recordRetry()
                val backoff = minOf(1000L * (1L shl retryCount), 30000L)
                delay(backoff)
                sendBatchDurableAck(batch, cfg, retryCount + 1, before)
            } else {
                healthAgent?.recordBatchAttempt(false, 0.0)
                // Retained (never removed) for a later flush cycle.
                log("Durable batch retained after $maxRetries retries (transport failure)")
            }
        }
    }

    private suspend fun sendBatchWithRetry(
        events: List<JSONObject>,
        cfg: AetherConfig,
        retryCount: Int,
        before: Map<String, Int>,
    ): Unit = withContext(Dispatchers.IO) {
        val batch = filterByConsent(events, false, before)
        if (batch.isEmpty()) return@withContext
        val maxRetries = 3
        try {
            val url = URL("${cfg.endpoint}$SDK_BATCH_PATH")
            val connection = url.openConnection() as HttpURLConnection
            connection.requestMethod = "POST"
            connection.setRequestProperty("Content-Type", "application/json")
            connection.setRequestProperty("Authorization", "Bearer ${cfg.apiKey}")
            connection.setAetherSite(cfg.siteId)
            connection.setRequestProperty("X-Aether-SDK", "android")
            connection.doOutput = true
            connection.connectTimeout = 10000
            connection.readTimeout = 10000

            val payload = batchPayload(batch, dateFormat.format(Date()))

            val sendStart = System.currentTimeMillis()
            connection.outputStream.use { it.write(payload.toString().toByteArray()) }
            val responseCode = connection.responseCode
            val latencyMs = (System.currentTimeMillis() - sendStart).toDouble()
            // Read the body on success (before disconnect) so per-batch health
            // counters can be parsed from the BatchResponse (§2.8).
            val responseBody = if (responseCode in 200..299) {
                try { connection.inputStream.bufferedReader().readText() } catch (_: Exception) { "" }
            } else ""
            connection.disconnect()

            when {
                responseCode in 200..299 -> {
                    healthAgent?.recordBatchAttempt(true, latencyMs)
                    persistQueue()
                    emitBatchHealth(batch.size, responseBody)
                }
                responseCode == 429 -> {
                    val retryAfterSec = connection.getHeaderField("Retry-After")?.toLongOrNull() ?: 5L
                    if (retryCount < maxRetries) {
                        healthAgent?.recordRetry()
                        delay(retryAfterSec * 1000)
                        sendBatchWithRetry(batch, cfg, retryCount + 1, before)
                    } else {
                        healthAgent?.recordBatchAttempt(false, latencyMs)
                        requeueBatch(batch, before)
                        log("Batch retained after $maxRetries retries (rate limited)")
                    }
                }
                // 408 / 425 are transient like 5xx — the request can be safely re-sent.
                responseCode == 408 || responseCode == 425 || responseCode >= 500 -> {
                    if (retryCount < maxRetries) {
                        healthAgent?.recordRetry()
                        val backoff = minOf(1000L * (1L shl retryCount), 30000L)
                        delay(backoff)
                        sendBatchWithRetry(batch, cfg, retryCount + 1, before)
                    } else {
                        healthAgent?.recordBatchAttempt(false, latencyMs)
                        requeueBatch(batch, before)
                        log("Batch retained after $maxRetries retries (retryable error $responseCode)")
                    }
                }
                responseCode >= 400 -> {
                    healthAgent?.recordBatchAttempt(false, latencyMs)
                    healthAgent?.recordDroppedEvents(batch.size)
                    persistQueue()
                    log("Batch rejected (client error $responseCode) — not retrying")
                }
            }
        } catch (e: Exception) {
            log("Batch send failed: ${e.message}")
            if (retryCount < maxRetries) {
                healthAgent?.recordRetry()
                val backoff = minOf(1000L * (1L shl retryCount), 30000L)
                delay(backoff)
                sendBatchWithRetry(batch, cfg, retryCount + 1, before)
            } else {
                healthAgent?.recordBatchAttempt(false, 0.0)
                healthAgent?.recordDroppedEvents(batch.size)
                // Permanent transport failure — retain for a later flush cycle.
                requeueBatch(batch, before)
            }
        }
    }

    /**
     * Parse per-batch acceptance counters from the /v1/batch response body and
     * surface a [BatchHealth] via [onBatchResult] (Truth Kernel §2.8). The backend
     * BatchResponse uses `accepted` / `duplicates` / `rejected`; the singular
     * `duplicate` is also accepted. Falls back to treating the whole batch as
     * accepted when the body is absent or unparseable.
     */
    private fun emitBatchHealth(sentCount: Int, responseBody: String) {
        val cb = onBatchResult ?: return
        var accepted = sentCount
        var duplicate = 0
        var rejected = 0
        if (responseBody.isNotEmpty()) {
            try {
                val json = JSONObject(responseBody)
                if (json.has("accepted")) accepted = json.optInt("accepted", sentCount)
                duplicate = when {
                    json.has("duplicate") -> json.optInt("duplicate", 0)
                    json.has("duplicates") -> json.optInt("duplicates", 0)
                    else -> 0
                }
                rejected = json.optInt("rejected", 0)
            } catch (_: Exception) { /* keep optimistic defaults */ }
        }
        val health = BatchHealth(
            accepted = accepted,
            duplicate = duplicate,
            rejected = rejected,
            droppedByConsent = pendingConsentDrops.getAndSet(0),
            queueDepth = eventQueue.size,
        )
        cb(health)
    }

    private fun fetchConfig() {
        val endpoint = config?.endpoint ?: return
        scope.launch(Dispatchers.IO) {
            try {
                val url = URL("$endpoint/v1/config/sdk/manifest")
                val conn = url.openConnection() as HttpURLConnection
                conn.setRequestProperty("Authorization", "Bearer ${config?.apiKey ?: ""}")
                conn.setAetherSite(config?.siteId)
                conn.connectTimeout = 5000
                conn.readTimeout = 5000
                val response = conn.inputStream.bufferedReader().readText()
                serverConfig = JSONObject(response)
                if (config?.debug == true) log("Config loaded")
                conn.disconnect()
            } catch (_: Exception) { }
        }
    }

    /** Computed once per process: test harness / emulator state does not change. */
    private val automationSignals: JSONObject by lazy { AutomationSignals.collect() }

    private fun buildContext(eventDate: Date, grants: Set<String>): JSONObject = JSONObject().apply {
        put("os", JSONObject().apply {
            put("name", "Android")
            put("version", Build.VERSION.RELEASE)
            put("sdkInt", Build.VERSION.SDK_INT)
        })
        put("device", JSONObject().apply {
            put("manufacturer", Build.MANUFACTURER)
            put("model", Build.MODEL)
            // Presence-only automation evidence (never accessibility state).
            put("automation", automationSignals)
            // Server-issued Play Integrity token for this install, when attested.
            deviceIntegrity?.let { manager ->
                manager.currentToken(anonymousId)?.let { put("integrity", JSONObject().put("token", it)) }
                if (manager.needsRefresh(anonymousId)) {
                    val install = anonymousId
                    scope.launch { manager.refreshIfNeeded(install) }
                }
            }
        })
        put("locale", Locale.getDefault().toLanguageTag())
        put("timezone", TimeZone.getDefault().id)
        // Temporal provenance at the event's occurrence instant (offset is
        // zone-at-instant, so DST transitions are captured correctly).
        put("utcOffsetMinutes", TimeZone.getDefault().getOffset(eventDate.time) / 60000)
        put("timeZoneSource", "device")
        put("clockSource", "device")
        put("network", JSONObject().apply {
            put("type", getNetworkType())
        })
        put("library", JSONObject().apply {
            put("name", "aether-android")
            put("version", VERSION)
        })
        // fingerprint omitted in GDPR mode until analytics consent is granted
        if (config?.privacy?.gdprMode != true || "analytics" in grants) {
            put("fingerprint", JSONObject().apply {
                put("id", fingerprintId)
            })
        }
        campaignContext?.let { put("campaign", it) }
        // Active acquisition evidence (latest touch) rides on every event until
        // it expires — mirrors the campaign context merge above.
        activeAcquisitionEvidence?.let { evidence ->
            if (isEvidenceExpired(evidence)) {
                activeAcquisitionEvidence = null
            } else {
                put("acquisitionEvidence", evidence)
            }
        }
        // Active journey snapshot on every event (web SDK context.journey parity);
        // journeyName doubles as journeyType, exactly as startJourney stamps them.
        currentJourneyId?.let { journeyId ->
            put("journey", JSONObject().apply {
                put("journeyId", journeyId)
                currentJourneyName?.let { put("journeyName", it); put("journeyType", it) }
            })
        }
        put("consent", JSONObject().apply {
            canonicalConsentPurposes.forEach { put(it, it in grants) }
        })
        // Monotonic ordering counter for gap/reorder detection at ingest.
        put("sequence", JSONObject().apply {
            put("event", eventSequence)
        })
        // Canonical envelope v1 (packages/shared/events.ts::EventContext). With
        // envelope enforcement on, ingestion rejects release-critical events
        // that omit sequence, schemaVersion or surface (envelope_missing:<field>).
        put("schemaVersion", "1.0.0")
        put("surface", "android")
        // Source-native correlation rides on every event (WS-C / #12).
        sourceCorrelation?.let { put("correlation", it.toJson()) }
    }

    private fun loadOrCreateAnonymousId(): String {
        prefs?.getString("anonymousId", null)?.let { return it }
        val id = UUID.randomUUID().toString()
        prefs?.edit()?.putString("anonymousId", id)?.apply()
        return id
    }

    private fun startFlushTimer() {
        flushJob?.cancel()
        flushJob = scope.launch {
            while (isActive) {
                delay(config?.flushIntervalMs ?: 5000L)
                sendBatch()
            }
        }
    }

    private fun setupErrorTracking() {
        val defaultHandler = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            try {
                enqueueEvent("error", mapOf(
                    "type" to "uncaught_exception",
                    "message" to (throwable.message ?: "Unknown"),
                    "stack" to (throwable.stackTraceToString().take(2000)),
                    "thread" to thread.name
                ))
                scope.launch { sendBatch() }
            } catch (_: Exception) {}
            defaultHandler?.uncaughtException(thread, throwable)
        }
    }

    private fun emitSessionStart(ctx: Context) {
        val memInfo = ActivityManager.MemoryInfo()
        (ctx.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager)?.getMemoryInfo(memInfo)
        val startupMs = SystemClock.elapsedRealtime() - appStartTimeMs

        enqueueEvent("track", mapOf(
            "event" to "session_start",
            "startupTimeMs"       to startupMs,
            "totalMemoryMB"       to (memInfo.totalMem / 1048576L),
            "availableMemoryMB"   to (memInfo.availMem / 1048576L),
            "lowMemory"           to memInfo.lowMemory,
            "networkType"         to getNetworkType(),
            "osVersion"           to Build.VERSION.RELEASE,
            "sdkInt"              to Build.VERSION.SDK_INT,
            "device"              to "${Build.MANUFACTURER} ${Build.MODEL}",
        ))
    }

    private fun getNetworkType(): String {
        val cm = context?.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return "unknown"
        val nc = cm.getNetworkCapabilities(cm.activeNetwork) ?: return "none"
        return when {
            nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)     -> "wifi"
            nc.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "cellular"
            nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
            else -> "other"
        }
    }

    private fun sha256(input: String): String {
        val bytes = java.security.MessageDigest.getInstance("SHA-256")
            .digest(input.lowercase().trim().toByteArray())
        return bytes.joinToString("") { "%02x".format(it) }
    }

    private val canonicalConsentReceiptHashFields = listOf(
        "tenant_id", "subject_id", "anonymous_id", "purposes", "state", "source",
        "provider", "policy_version", "jurisdiction_context", "mode", "lawful_basis",
        "granted_at", "denied_at", "revoked_at", "expires_at", "gpc_observed",
        "dnt_observed", "provider_consent_id", "metadata",
    )

    private fun sha256Canonical(input: String): String =
        java.security.MessageDigest.getInstance("SHA-256")
            .digest(input.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }

    private fun canonicalConsentReceiptValues(input: CanonicalConsentReceiptInput): Map<String, Any?> = mapOf(
        "tenant_id" to input.tenantId,
        "subject_id" to input.subjectId,
        "anonymous_id" to input.anonymousId,
        "purposes" to input.purposes,
        "state" to input.state,
        "source" to input.source,
        "provider" to input.provider,
        "policy_version" to input.policyVersion,
        "jurisdiction_context" to input.jurisdictionContext,
        "mode" to input.mode,
        "lawful_basis" to input.lawfulBasis,
        "granted_at" to input.grantedAt,
        "denied_at" to input.deniedAt,
        "revoked_at" to input.revokedAt,
        "expires_at" to input.expiresAt,
        "gpc_observed" to input.gpcObserved,
        "dnt_observed" to input.dntObserved,
        "provider_consent_id" to input.providerConsentId,
        "metadata" to input.metadata,
    )

    private fun canonicalConsentReceiptPreimage(input: CanonicalConsentReceiptInput): String {
        val values = canonicalConsentReceiptValues(input)
        return buildString {
            append("aether-consent-receipt/v1\n")
            canonicalConsentReceiptHashFields.forEach { field ->
                val value = canonicalConsentHashValue(values[field])
                append(field).append('=').append(value.toByteArray(Charsets.UTF_8).size)
                    .append(':').append(value).append('\n')
            }
        }
    }

    private fun canonicalConsentHashValue(value: Any?): String = when (value) {
        null -> ""
        is Boolean -> value.toString()
        is Collection<*> -> value.map { it?.toString() ?: "null" }
            .distinct().sorted().joinToString("\u001f")
        is Map<*, *> -> if (value.isEmpty()) "" else canonicalJson(value)
        else -> value.toString()
    }

    private fun canonicalJson(value: Any?): String = when (value) {
        null -> "null"
        is String -> JSONObject.quote(value)
        is Number, is Boolean -> value.toString()
        is Collection<*> -> value.joinToString(prefix = "[", postfix = "]") { canonicalJson(it) }
        is Map<*, *> -> value.entries.sortedBy { it.key.toString() }.joinToString(
            prefix = "{", postfix = "}",
        ) { (key, item) -> "${JSONObject.quote(key.toString())}:${canonicalJson(item)}" }
        else -> JSONObject.quote(value.toString())
    }

    private fun canonicalConsentReceiptJson(receipt: CanonicalConsentReceipt): JSONObject {
        val json = JSONObject()
        canonicalConsentReceiptValues(receipt.input).forEach { (key, value) ->
            json.put(key, if (value == null) JSONObject.NULL else JSONObject.wrap(value))
        }
        json.put("receipt_id", receipt.receiptId)
        json.put("integrity_hash", receipt.integrityHash)
        json.put("idempotency_key", receipt.idempotencyKey)
        return json
    }

    private fun consentReceiptRequestJson(receipt: CanonicalConsentReceipt): JSONObject =
        JSONObject().apply {
            put("user_id", receipt.input.subjectId)
            put("subject_id", receipt.input.subjectId)
            put("anonymous_id", receipt.input.anonymousId)
            put("purposes", JSONArray(receipt.input.purposes))
            put("granted", receipt.input.state == "granted")
            put("source", receipt.input.source)
            put("mode", receipt.input.mode)
            put("jurisdiction", receipt.input.jurisdictionContext)
            put("gpc_observed", receipt.input.gpcObserved)
            put("dnt_observed", receipt.input.dntObserved)
            put("idempotency_key", receipt.idempotencyKey)
            put("canonical_receipt", canonicalConsentReceiptJson(receipt))
        }

    private suspend fun resolveIdentity(walletAddress: String?, userId: String?, email: String?, walletVm: String = "evm") = withContext(Dispatchers.IO) {
        val cfg = config ?: return@withContext
        try {
            val url = URL("${cfg.endpoint}/sdk/identity/resolve")
            val connection = url.openConnection() as HttpURLConnection
            connection.requestMethod = "POST"
            connection.setRequestProperty("Content-Type", "application/json")
            connection.setRequestProperty("x-api-key", cfg.apiKey)
            connection.setAetherSite(cfg.siteId)
            connection.doOutput = true
            connection.connectTimeout = 5000
            connection.readTimeout = 5000

            val wallets = JSONArray()
            if (!walletAddress.isNullOrEmpty()) {
                wallets.put(JSONObject().apply { put("address", walletAddress); put("vm", walletVm) })
            }
            val body = JSONObject().apply {
                put("wallets", wallets)
                put("anonymous_id", anonymousId)
                put("device_fingerprint", fingerprintId)
                put("platform", "android")
                if (userId != null) put("user_id", userId)
                if (!email.isNullOrBlank()) put("email_hash", sha256(email))
                // fingerprint_signals omitted in GDPR mode until analytics consent is granted
                if (config?.privacy?.gdprMode != true || "analytics" in consentState.snapshot) {
                    put("fingerprint_signals", org.json.JSONObject().apply {
                        put("android_id", android.provider.Settings.Secure.getString(context?.contentResolver, android.provider.Settings.Secure.ANDROID_ID) ?: "")
                        put("model", android.os.Build.MODEL)
                        put("manufacturer", android.os.Build.MANUFACTURER)
                        put("os_version", android.os.Build.VERSION.RELEASE)
                        put("locale", java.util.Locale.getDefault().toString())
                        put("timezone", java.util.TimeZone.getDefault().id)
                    })
                }
            }

            connection.outputStream.use { it.write(body.toString().toByteArray()) }

            if (connection.responseCode != 200) { connection.disconnect(); return@withContext }

            val response = JSONObject(connection.inputStream.bufferedReader().readText())
            connection.disconnect()

            if (!response.optBoolean("resolved")) return@withContext

            val identity = response.optJSONObject("identity") ?: return@withContext
            val resolvedAnonymousId = identity.optString("anonymous_id")
            val resolvedUserId = identity.optString("user_id").takeIf { it.isNotEmpty() }

            if (resolvedAnonymousId.isEmpty() || resolvedAnonymousId == anonymousId) return@withContext

            // WS-C / Invariant #4: in subject-hints-only mode the SDK stops
            // re-stamping the resolved canonical user id into its persisted
            // identity (no client-side canonical restamp); the backend resolves
            // identity from the source-asserted hints. Legacy mode keeps it.
            if (config?.subjectHintsOnly != true) {
                resolvedUserId?.let { uid ->
                    this@Aether.userId = uid
                    prefs?.edit()?.putString("userId", uid)?.apply()
                }
            }
            enqueueEvent("journey_resumed", mapOf(
                "resolvedAnonymousId" to resolvedAnonymousId,
                "resolvedUserId" to (resolvedUserId ?: "")
            ))
            log("Journey resumed from prior device")
            cfg.onJourneyResumed?.invoke(resolvedAnonymousId, resolvedUserId)
        } catch (_: Exception) { }
    }

    private fun log(message: String) {
        if (config?.debug == true) Log.d(TAG, message)
    }

    /** Debug log accessor for same-module optional integrations (interaction). */
    internal fun debugLog(message: String) = log(message)


    // =========================================================================
    // DEVICE FINGERPRINT
    // =========================================================================

    private object DeviceFingerprint {
        fun generate(context: Context): String {
            val signals = listOf(
                Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID) ?: "",
                Build.MODEL,
                Build.MANUFACTURER,
                Build.VERSION.RELEASE,
                context.resources.displayMetrics.widthPixels.toString(),
                context.resources.displayMetrics.heightPixels.toString(),
                context.resources.displayMetrics.density.toString(),
                Locale.getDefault().toString(),
                TimeZone.getDefault().id,
                Runtime.getRuntime().availableProcessors().toString(),
            )
            return sha256(signals.joinToString("|"))
        }

        private fun sha256(input: String): String {
            val bytes = java.security.MessageDigest.getInstance("SHA-256").digest(input.toByteArray())
            return bytes.joinToString("") { "%02x".format(it) }
        }
    }

    // =========================================================================
    // ACTIVITY TRACKER
    // =========================================================================

    /**
     * Automatic deep-link attribution: observes ACTION_VIEW launch intents at
     * activity creation. Warm-start deliveries to singleTop/singleTask
     * activities require the host app to forward [onNewIntent]. Dedup is
     * handled inside [handleAttributionIntent].
     */
    private class DeepLinkIntentTracker : Application.ActivityLifecycleCallbacks {
        override fun onActivityCreated(activity: android.app.Activity, savedInstanceState: android.os.Bundle?) {
            try { handleAttributionIntent(activity.intent) } catch (_: Exception) { }
        }
        override fun onActivityStarted(a: android.app.Activity) {}
        override fun onActivityResumed(a: android.app.Activity) {}
        override fun onActivityPaused(a: android.app.Activity) {}
        override fun onActivityStopped(a: android.app.Activity) {}
        override fun onActivitySaveInstanceState(a: android.app.Activity, s: android.os.Bundle) {}
        override fun onActivityDestroyed(a: android.app.Activity) {}
    }

    private class ActivityTracker : Application.ActivityLifecycleCallbacks {
        override fun onActivityResumed(activity: android.app.Activity) {
            val name = activity.javaClass.simpleName
            if (!name.startsWith("_")) {
                screenView(name)
            }
        }
        override fun onActivityCreated(a: android.app.Activity, s: android.os.Bundle?) {}
        override fun onActivityStarted(a: android.app.Activity) {}
        override fun onActivityPaused(a: android.app.Activity) {}
        override fun onActivityStopped(a: android.app.Activity) {}
        override fun onActivitySaveInstanceState(a: android.app.Activity, s: android.os.Bundle) {}
        override fun onActivityDestroyed(a: android.app.Activity) {}
    }
}
