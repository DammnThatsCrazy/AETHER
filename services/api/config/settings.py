"""
Aether Backend — Central Configuration
12-Factor compliant: all config sourced from environment variables with sensible defaults.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

import yaml


class Environment(str, Enum):
    LOCAL = "local"
    DEV = "dev"
    # Hermetic CI/compose environment (infra/integration/*): production-shaped
    # strictness — non-local fail-closed startup checks apply and explicit
    # integration-only secrets/backends must be provided — but never a deploy
    # target, so staging/production-only gates (e.g. mandatory route-policy
    # enforcement, strict worker-start abort) do not apply.
    INTEGRATION = "integration"
    STAGING = "staging"
    PRODUCTION = "production"


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def _env_int(key: str, default: int = 0) -> int:
    return int(os.environ.get(key, str(default)))


def _env_bool(key: str, default: bool = False) -> bool:
    return os.environ.get(key, str(default)).lower() in ("true", "1", "yes")


def _env_list(key: str, default: str = "", sep: str = ",") -> list[str]:
    raw = os.environ.get(key, default)
    return [item.strip() for item in raw.split(sep) if item.strip()] if raw else []


def _is_local_default() -> bool:
    """True when the process runs in the LOCAL deployment environment.

    Used to make production-grade defaults (e.g. the durable payment-rail
    credential authority) mandatory OUTSIDE local while preserving a
    local-development compatibility path. An explicit env var always overrides.
    """
    return _env("AETHER_ENV", "local").strip().lower() == Environment.LOCAL.value


# ---------------------------------------------------------------------------
# Database connections
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TimescaleDBConfig:
    host: str = _env("TSDB_HOST", "localhost")
    port: int = _env_int("TSDB_PORT", 5432)
    database: str = _env("TSDB_DATABASE", "aether")
    user: str = _env("TSDB_USER", "aether")
    password: str = _env("TSDB_PASSWORD", "")
    pool_min: int = _env_int("TSDB_POOL_MIN", 5)
    pool_max: int = _env_int("TSDB_POOL_MAX", 20)

    @property
    def dsn(self) -> str:
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.database}"


@dataclass(frozen=True)
class NeptuneConfig:
    endpoint: str = _env("NEPTUNE_ENDPOINT", "localhost")
    port: int = _env_int("NEPTUNE_PORT", 8182)
    region: str = _env("AWS_REGION", "us-east-1")

    @property
    def url(self) -> str:
        return f"wss://{self.endpoint}:{self.port}/gremlin"


@dataclass(frozen=True)
class RedisConfig:
    host: str = _env("REDIS_HOST", "localhost")
    port: int = _env_int("REDIS_PORT", 6379)
    db: int = _env_int("REDIS_DB", 0)
    password: str = _env("REDIS_PASSWORD", "")

    @property
    def url(self) -> str:
        auth = f":{self.password}@" if self.password else ""
        return f"redis://{auth}{self.host}:{self.port}/{self.db}"


@dataclass(frozen=True)
class DynamoDBConfig:
    region: str = _env("AWS_REGION", "us-east-1")
    endpoint: Optional[str] = _env("DYNAMODB_ENDPOINT", "") or None


@dataclass(frozen=True)
class OpenSearchConfig:
    region: str = _env("AWS_REGION", "us-east-1")


# ---------------------------------------------------------------------------
# Event bus (Kafka / SNS+SQS)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class EventBusConfig:
    broker_type: str = _env("EVENT_BROKER", "kafka")  # "kafka" or "sns_sqs"
    sns_topic_arn: str = _env("SNS_TOPIC_ARN", "")
    sqs_queue_url: str = _env("SQS_QUEUE_URL", "")


# ---------------------------------------------------------------------------
# API / Rate limit settings
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RateLimitConfig:
    """Self-serve plan rate limiting configuration.

    Burst RPM limits are sourced from shared.plans.catalog.PLAN_CATALOG —
    P1=100, P2=500, P3=1200, P4=3000. The legacy free_rpm/pro_rpm/
    enterprise_rpm fields are deprecated and will be removed once all
    callers migrate to PlanTier.
    """
    pricing_option: str = _env("PRICING_OPTION", "B")
    quota_flush_interval_s: int = _env_int("QUOTA_FLUSH_INTERVAL_S", 60)
    # Requests per minute one credential may make to one Access Kit operation,
    # under the tenant burst pool. 0 disables the cap. Proposal pending
    # billing-owner approval (docs/architecture/target/access-kit-w4-limits-contract.md).
    access_kit_credential_rpm: int = _env_int("ACCESS_KIT_CREDENTIAL_RPM", 120)
    # Deprecated: legacy 3-tier RPM limits. Removed in step 03.
    free_rpm: int = 60
    pro_rpm: int = 600
    enterprise_rpm: int = 6000


@dataclass(frozen=True)
class APIConfig:
    version: str = "v1"
    title: str = "Aether API"
    description: str = "Aether Backend — Unified API"
    cors_origins: list[str] = field(default_factory=lambda: _env_list(
        "CORS_ORIGINS", "http://localhost:3000,https://app.aether.io"
    ))
    # Host suffix of per-PR frontend previews (e.g. "d123.amplifyapp.com").
    # When set, origins exactly "https://pr-<number>.<suffix>" are also
    # allowed; see shared/security/cors.py. Never honored in production.
    cors_preview_origin_suffix: str = _env("CORS_PREVIEW_ORIGIN_SUFFIX", "")
    deprecation_window_months: int = 12
    max_request_body_bytes: int = _env_int("MAX_REQUEST_BODY_MB", 10) * 1024 * 1024


# ---------------------------------------------------------------------------
# JWT / Auth
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AuthConfig:
    jwt_secret: str = _env("JWT_SECRET", "change-me-in-production")
    jwt_secret_previous: str = _env("JWT_SECRET_PREVIOUS", "")
    jwt_algorithm: str = "HS256"
    jwt_expiry_minutes: int = _env_int("JWT_EXPIRY_MINUTES", 60)
    api_key_header: str = "X-API-Key"


# ---------------------------------------------------------------------------
# Intelligence Graph — feature flags for progressive layer activation
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IntelligenceGraphConfig:
    """Feature flags for Unified On-Chain Intelligence Graph layers."""
    enable_agent_layer: bool = _env_bool("IG_AGENT_LAYER", False)           # L2
    enable_commerce_layer: bool = _env_bool("IG_COMMERCE_LAYER", False)     # L3a
    enable_x402_layer: bool = _env_bool("IG_X402_LAYER", False)             # L3b
    enable_onchain_layer: bool = _env_bool("IG_ONCHAIN_LAYER", False)       # L0
    enable_trust_scoring: bool = _env_bool("IG_TRUST_SCORING", False)       # Composite
    # x402 is observation-only (ADR-012): there is no commerce control plane
    # flag. These RPC URLs are the local/test-only default for on-chain
    # settlement verification; deployed environments use the tenant's own RPC
    # credential (value/x402/rpc_resolver.py).
    commerce_base_rpc: str = _env("COMMERCE_BASE_RPC", "https://mainnet.base.org")
    commerce_solana_rpc: str = _env("COMMERCE_SOLANA_RPC", "https://api.mainnet-beta.solana.com")


# ---------------------------------------------------------------------------
# Communications Intelligence — rollout feature flags (Phase 36)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CommsConfig:
    """Feature flags for Communications Intelligence rollout.

    Recommended activation order: ingestion → campaign projection →
    journeys → graph → profile360 → campaign360 → noesis
    (docs/product/comms/COMMS_RELEASE_READINESS.md).
    """
    ingestion_enabled: bool = _env_bool("AETHER_COMMS_INGESTION_ENABLED", True)
    # Aether never writes suppressions back to a provider (observation-only,
    # ADR-012), so there is no write-back flag.


# ---------------------------------------------------------------------------
# Tenant Activation — turnkey activation state (flag-gated OFF by default)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ActivationConfig:
    """Feature flags for tenant activation state rollout."""
    activation_enabled: bool = _env_bool("AETHER_ACTIVATION_ENABLED", False)


@dataclass(frozen=True)
class CommandCenterConfig:
    """Feature flag for the read-only tenant Command Center aggregator."""
    command_center_enabled: bool = _env_bool("AETHER_COMMAND_CENTER_ENABLED", False)


# ---------------------------------------------------------------------------
# Kyber Missions — mission control plane + monitoring loop (OFF by default)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class KyberMissionsConfig:
    """Feature flags for Kyber missions control plane and monitoring loop."""
    missions_enabled: bool = _env_bool("KYBER_MISSIONS_ENABLED", False)
    monitoring_loop_enabled: bool = _env_bool("KYBER_MISSION_MONITORING_ENABLED", False)


@dataclass(frozen=True)
class QuickNodeConfig:
    """L6 Infrastructure Backbone — single shared RPC gateway."""
    api_key: str = _env("QUICKNODE_API_KEY", "")
    endpoint: str = _env("QUICKNODE_ENDPOINT", "")
    x402_enabled: bool = _env_bool("QUICKNODE_X402_ENABLED", False)
    max_rps: int = _env_int("QUICKNODE_MAX_RPS", 100)
    # Per-tenant BYOK RPC endpoint/credential resolution (default OFF, observe-only).
    # When enabled, a tenant-scoped RPCGateway resolves the tenant's OWN read-only
    # RPC endpoint+key as an ATOMIC pair from the BYOK vault; OFF resolves to this
    # global endpoint (identity behavior). x402_enabled/max_rps stay platform-level.
    tenant_byok_enabled: bool = _env_bool("AETHER_ONCHAIN_TENANT_BYOK_RPC_ENABLED", False)


# ---------------------------------------------------------------------------
# Provider Gateway — BYOK, failover, usage metering
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProviderGatewayConfig:
    """Multi-provider abstraction with BYOK support and automatic failover."""
    enabled: bool = _env_bool("PROVIDER_GATEWAY_ENABLED", False)
    # BYOK_ENCRYPTION_KEY is the canonical name; PROVIDER_GATEWAY_ENCRYPTION_KEY is a legacy alias.
    encryption_key: str = _env("BYOK_ENCRYPTION_KEY", "") or _env("PROVIDER_GATEWAY_ENCRYPTION_KEY", "")
    # Set during key rotation: old key so in-flight tokens remain decryptable.
    # Clear once all rows are re-encrypted (see scripts/byok_reencrypt.py).
    encryption_key_previous: str = _env("BYOK_ENCRYPTION_KEY_PREVIOUS", "")
    # Additional provider API keys (system defaults)
    alchemy_api_key: str = _env("ALCHEMY_API_KEY", "")
    alchemy_endpoint: str = _env("ALCHEMY_ENDPOINT", "")
    infura_api_key: str = _env("INFURA_API_KEY", "")
    infura_project_id: str = _env("INFURA_PROJECT_ID", "")
    etherscan_api_key: str = _env("ETHERSCAN_API_KEY", "")
    moralis_api_key: str = _env("MORALIS_API_KEY", "")
    # Failover tunables
    max_retries: int = _env_int("PROVIDER_MAX_RETRIES", 2)
    # Metering
    meter_flush_interval_s: int = _env_int("PROVIDER_METER_FLUSH_S", 60)
    # ── Durable credential authority ───────────────────────────────────────
    # Encryption cipher for the durable multi-slot provider-credential store.
    # "local"   → AES-256-GCM (non-production, for local/test only)
    # "aws_kms" → KMS envelope encryption (customer-managed CMK)
    # Fail-closed: staging/production MUST be "aws_kms" with a key id set (see
    # CredentialCipherStartupValidator).
    credential_cipher: str = _env("CREDENTIAL_CIPHER", "local")
    credential_kms_key_id: str = _env("CREDENTIAL_KMS_KEY_ID", "")
    aws_region: str = _env("AWS_REGION", "us-east-1")
    # Bounded caches for decrypted values / metadata (Redis is never the sole
    # authority — the durable table is). TTLs in seconds; overlap window in hours.
    credential_decrypt_cache_ttl_s: int = _env_int("CREDENTIAL_DECRYPT_CACHE_TTL_S", 60)
    credential_rotation_overlap_hours: int = _env_int("CREDENTIAL_ROTATION_OVERLAP_HOURS", 24)


# ---------------------------------------------------------------------------
# Model Extraction Defense
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelExtractionDefenseConfig:
    """Model extraction defense layer — protects ML serving endpoints."""
    enabled: bool = _env_bool("ENABLE_EXTRACTION_DEFENSE", False)
    # When True, protected ML prediction routes fail closed (HTTP 503) if
    # neither the Extraction Defense Mesh nor the legacy defense layer is
    # available. Left False by default (allow-but-warn) for backward
    # compatibility; production profiles set REQUIRE_EXTRACTION_DEFENSE=true.
    require_defense: bool = _env_bool("REQUIRE_EXTRACTION_DEFENSE", False)
    enable_output_noise: bool = _env_bool("ENABLE_OUTPUT_NOISE", True)
    enable_watermark: bool = _env_bool("ENABLE_WATERMARK", True)
    enable_query_analysis: bool = _env_bool("ENABLE_QUERY_ANALYSIS", True)
    watermark_secret_key: str = _env("WATERMARK_SECRET_KEY", "aether-wm-default-change-me")
    canary_secret_seed: str = _env("CANARY_SECRET_SEED", "aether-canary-seed-change-me")
    # Output perturbation
    output_precision: int = _env_int("EXTRACTION_OUTPUT_PRECISION", 2)


@dataclass(frozen=True)
class ExtractionMeshConfig:
    """Extraction Defense Mesh — distributed multi-identity defense layer."""
    enabled: bool = _env_bool("ENABLE_EXTRACTION_MESH", False)
    # Attribution / canary
    canary_secret_seed: str = _env("EXTRACTION_CANARY_SEED", "aether-mesh-canary-seed")
    # Privileged callers (comma-separated tenant IDs)
    privileged_tenants: list[str] = field(default_factory=lambda: _env_list(
        "EXTRACTION_PRIVILEGED_TENANTS", ""
    ))
    privileged_api_keys: list[str] = field(default_factory=lambda: _env_list(
        "EXTRACTION_PRIVILEGED_API_KEYS", ""
    ))
    # Batch restriction
    batch_internal_only: bool = _env_bool("EXTRACTION_BATCH_INTERNAL_ONLY", True)
    # Disclosure defaults
    default_output_precision: int = _env_int("EXTRACTION_OUTPUT_PRECISION", 2)


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class EmailConfig:
    """Transactional email configuration.

    provider=ses   → uses boto3 (AWS SDK). Requires AWS credentials in env.
    provider=sendgrid → uses requests + SENDGRID_API_KEY.
    EMAIL_ENABLED=false disables all sending (default) — safe for local dev.
    """
    enabled: bool = _env_bool("EMAIL_ENABLED", False)
    provider: str = _env("EMAIL_PROVIDER", "ses")       # "ses" | "sendgrid"
    from_address: str = _env("EMAIL_FROM_ADDRESS", "noreply@aether.io")
    from_name: str = _env("EMAIL_FROM_NAME", "AETHER")
    aws_region: str = _env("EMAIL_AWS_REGION", "us-east-1")
    sendgrid_api_key: str = _env("SENDGRID_API_KEY", "")
    enterprise_inquiry_email: str = _env("ENTERPRISE_INQUIRY_EMAIL", "team@olympuslabsml.com")
    lead_notification_email: str = _env("LEAD_NOTIFICATION_EMAIL", "team@olympuslabsml.com")
    app_url: str = _env("APP_URL", "http://localhost:3000")


# ---------------------------------------------------------------------------
# Auth0 / SSO
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Auth0Config:
    """Auth0 tenant configuration for SSO (Google, Apple, Microsoft, Twitter/X, Slack).

    Set AUTH0_DOMAIN and AUTH0_API_AUDIENCE from the Auth0 Dashboard.
    Leave blank in AETHER_ENV=local to bypass RS256 validation and run without Auth0.
    """
    domain: str = _env("AUTH0_DOMAIN", "")
    api_audience: str = _env("AUTH0_API_AUDIENCE", "")
    # Exact public MCP resource URI. Empty keeps delegated MCP OAuth disabled.
    mcp_audience: str = _env("AUTH0_MCP_AUDIENCE", "")
    client_id: str = _env("AUTH0_CLIENT_ID", "")


# ---------------------------------------------------------------------------
# Stripe Billing
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StripeBillingConfig:
    """Stripe Billing integration configuration.

    All Price IDs map to entries in shared.plans.catalog.PLAN_CATALOG. Pricing
    amounts are NOT duplicated here — only the Stripe Price IDs themselves.

    In non-local environments with enabled=True, secret_key, webhook_secret,
    the self-service price_alpha..price_delta set, and checkout/portal URLs are
    required (validated in Settings.__post_init__). Contract-tier identifiers
    remain optional operator mappings. In AETHER_ENV=local, missing values are
    tolerated and provider operations return an explicit unavailable response.

    overage_price_id is OPTIONAL. It is only required when charging Aether
    overage through Stripe invoices. When absent, Stripe overage invoicing is
    disabled and existing internal overage calculation remains authoritative.
    """
    enabled: bool = _env_bool("STRIPE_BILLING_ENABLED", False)
    secret_key: str = _env("STRIPE_SECRET_KEY", "")
    webhook_secret: str = _env("STRIPE_WEBHOOK_SECRET", "")
    price_alpha: str = _env("STRIPE_PRICE_ALPHA", "")
    price_beta: str = _env("STRIPE_PRICE_BETA", "")
    price_gamma: str = _env("STRIPE_PRICE_GAMMA", "")
    price_delta: str = _env("STRIPE_PRICE_DELTA", "")
    price_epsilon: str = _env("STRIPE_PRICE_EPSILON", "")
    price_omicron: str = _env("STRIPE_PRICE_OMICRON", "")
    price_omega: str = _env("STRIPE_PRICE_OMEGA", "")
    # Optional yearly prices for the paid self-service tiers. A tier without
    # one offers monthly billing only; Alpha is free and has no annual price.
    price_beta_annual: str = _env("STRIPE_PRICE_BETA_ANNUAL", "")
    price_gamma_annual: str = _env("STRIPE_PRICE_GAMMA_ANNUAL", "")
    price_delta_annual: str = _env("STRIPE_PRICE_DELTA_ANNUAL", "")
    overage_price_id: str = _env("STRIPE_OVERAGE_PRICE_ID", "")
    checkout_success_url: str = _env(
        "STRIPE_CHECKOUT_SUCCESS_URL",
        "http://localhost:3000/billing/success?session_id={CHECKOUT_SESSION_ID}",
    )
    checkout_cancel_url: str = _env(
        "STRIPE_CHECKOUT_CANCEL_URL",
        "http://localhost:3000/billing/cancel",
    )
    portal_return_url: str = _env(
        "STRIPE_PORTAL_RETURN_URL",
        "http://localhost:3000/billing",
    )

    @property
    def overage_invoicing_enabled(self) -> bool:
        return bool(self.overage_price_id)


def stripe_key_mode_error(env: "Environment", secret_key: str) -> str | None:
    """Reject a Stripe key whose mode does not match the deployment environment.

    Staging talks to the Stripe sandbox (test-mode keys) and production to the
    live account (live-mode keys). The key itself is never included in the
    message. Other environments and keys of unrecognised shape are not judged.
    """
    key = (secret_key or "").strip()
    if not key:
        return None
    is_live = key.startswith(("sk_live_", "rk_live_"))
    is_test = key.startswith(("sk_test_", "rk_test_"))
    if env == Environment.STAGING and is_live:
        return "STRIPE_SECRET_KEY is a live-mode key but AETHER_ENV=staging; staging must use the Stripe sandbox"
    if env == Environment.PRODUCTION and is_test:
        return "STRIPE_SECRET_KEY is a test-mode key but AETHER_ENV=production; production must use the live Stripe account"
    return None


# ---------------------------------------------------------------------------
# ClickHouse (CIS cognitive telemetry warehouse)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ClickHouseConfig:
    host: str = _env("CLICKHOUSE_HOST", "localhost")
    port: int = _env_int("CLICKHOUSE_PORT", 9000)
    database: str = _env("CLICKHOUSE_DB", "aether_cis")
    user: str = _env("CLICKHOUSE_USER", "default")
    password: str = _env("CLICKHOUSE_PASSWORD", "")


# ---------------------------------------------------------------------------
# Cognitive Integrity System
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CISConfig:
    enabled: bool = _env_bool("CIS_ENABLED", False)
    quarantine_on_high_risk: bool = _env_bool("CIS_QUARANTINE_HIGH_RISK", True)
    # Scoring weights (must sum to 1.0; validated at runtime)
    health_weight_structural: float = float(_env("CIS_WEIGHT_STRUCTURAL", "0.20"))
    health_weight_semantic: float = float(_env("CIS_WEIGHT_SEMANTIC", "0.20"))
    health_weight_retrieval: float = float(_env("CIS_WEIGHT_RETRIEVAL", "0.15"))
    health_weight_provenance: float = float(_env("CIS_WEIGHT_PROVENANCE", "0.20"))
    health_weight_contamination: float = float(_env("CIS_WEIGHT_CONTAMINATION", "0.15"))
    health_weight_volatility: float = float(_env("CIS_WEIGHT_VOLATILITY", "0.10"))


# ---------------------------------------------------------------------------
# Decision & Outcome Intelligence feature flags
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DecisionOutcomeIntelligenceConfig:
    recommendations_enabled: bool = _env_bool("AETHER_RECOMMENDATIONS_ENABLED", False)
    decision_records_enabled: bool = _env_bool("AETHER_DECISION_RECORDS_ENABLED", False)
    outcome_feedback_enabled: bool = _env_bool("AETHER_OUTCOME_FEEDBACK_ENABLED", False)
    playbooks_enabled: bool = _env_bool("AETHER_PLAYBOOKS_ENABLED", False)
    confidence_threshold: float = float(_env("AETHER_RECOMMENDATION_CONFIDENCE_THRESHOLD", "0.35"))


@dataclass(frozen=True)
class SecurityGovernanceConfig:
    """Governance control-plane settings.

    Kyber security routes are restricted to Olympus operators. An operator is
    recognised ONLY by an explicit signal that Aether tenant tokens never carry:
    the ``kyber:operator`` permission, or membership in this allowlist of
    internal operator tenant IDs. No regular Aether tenant — even one holding the
    legacy ``admin`` permission — may access Kyber.
    """
    kyber_operator_permission: str = _env("KYBER_OPERATOR_PERMISSION", "kyber:operator")
    kyber_operator_tenant_ids: list[str] = field(default_factory=lambda: _env_list(
        "KYBER_OPERATOR_TENANT_IDS", ""
    ))
    # Tenants that RUN the platform (Olympus staff and invited advisors) rather
    # than consume it. They resolve to the top plan and bypass customer burst
    # limits, monthly quota/overage metering and ML extraction budgets. This is
    # deliberately separate from Kyber access above. In staging the tenant
    # bound by the single-use first-admin bootstrap is added automatically
    # (shared/auth/platform_operator.py).
    platform_operator_tenant_ids: list[str] = field(default_factory=lambda: _env_list(
        "PLATFORM_OPERATOR_TENANT_IDS", ""
    ))
    # Verified sign-in emails that join the platform operator tenant as owner
    # when they have no user or invitation yet (services/api/tenancy/auth/sso_membership.py).
    # Staging lists the founders and internal team so their access survives a
    # database reset; unset elsewhere.
    platform_operator_emails: list[str] = field(default_factory=lambda: [
        email.casefold() for email in _env_list("PLATFORM_OPERATOR_EMAILS", "")
    ])


# ---------------------------------------------------------------------------
# Trust Plane — staged-activation flags (PR 1: sessions, credentials, legacy
# auth containment). Under the founding-tenant posture these are ON in
# staging/production and OFF in local/dev, so existing frontends and the
# current test suite keep the legacy API-key path. Each flag may be explicitly
# overridden by its env var. See config/posture/founding_tenant_production.yaml
# and docs/operations/FOUNDING-TENANT-PRODUCTION.md.
# ---------------------------------------------------------------------------

# Default-ON for non-local environments; explicit env var always wins.
_TRUST_DEFAULT_ON = _env("AETHER_ENV", "local") not in ("local", "dev")


@dataclass(frozen=True)
class TrustPlaneConfig:
    """Human sessions vs. service credentials vs. public ingest identifiers."""

    # Master switch for the trust plane.
    trust_plane_enabled: bool = _env_bool("TRUST_PLANE_ENABLED", _TRUST_DEFAULT_ON)
    # Human auth paths issue durable sessions, never reusable API keys.
    human_sessions_enabled: bool = _env_bool("HUMAN_SESSIONS_ENABLED", _TRUST_DEFAULT_ON)
    # Scoped, rotatable, revocable machine credentials.
    service_credentials_enabled: bool = _env_bool("SERVICE_CREDENTIALS_ENABLED", _TRUST_DEFAULT_ON)
    # Non-secret, ingest-only public identifiers.
    public_ingest_identifier_enabled: bool = _env_bool(
        "PUBLIC_INGEST_IDENTIFIER_ENABLED", _TRUST_DEFAULT_ON
    )
    # Legacy broad tenant registration is CONTAINED in staging/production and
    # preserved in local/dev (so existing local flows keep working). Explicit
    # env var always wins.
    legacy_tenant_registration_enabled: bool = _env_bool(
        "LEGACY_TENANT_REGISTRATION_ENABLED", not _TRUST_DEFAULT_ON
    )
    # Staging is internal-only: an Auth0 sign-in there must belong to an
    # existing user or accept a pending organization invitation; it never
    # self-provisions a new tenant. Other environments keep self-signup.
    sso_self_signup_enabled: bool = _env_bool(
        "SSO_SELF_SIGNUP_ENABLED", _env("AETHER_ENV", "local") != "staging"
    )
    # A first-time Auth0 sign-up (any connection) must enter a one-time code
    # emailed to its address before a workspace is created. Returning users and
    # accepted invitations are never asked.
    sso_signup_email_code_required: bool = _env_bool("SSO_SIGNUP_EMAIL_CODE_REQUIRED", True)

    # One-time, staging-only first-admin bootstrap.  This is deliberately
    # disabled by default and requires a high-entropy operator token plus an
    # allowlisted contact address when enabled.  The token is injected from
    # Secrets Manager at runtime; it is never committed or logged.
    first_admin_bootstrap_enabled: bool = _env_bool(
        "FIRST_ADMIN_BOOTSTRAP_ENABLED", False
    )
    first_admin_bootstrap_token: str = _env("FIRST_ADMIN_BOOTSTRAP_TOKEN", "")
    first_admin_bootstrap_email: str = _env("FIRST_ADMIN_BOOTSTRAP_EMAIL", "")

    # Session lifetimes (minutes). Conservative defaults; override per env.
    session_idle_minutes: int = _env_int("SESSION_IDLE_MINUTES", 60)
    session_absolute_minutes: int = _env_int("SESSION_ABSOLUTE_MINUTES", 12 * 60)


# ---------------------------------------------------------------------------
# Route Policy Registry (PR 2) — authorization-as-protocol.
#
# The per-route Kyber operator gate (services/api/governance/security/request_context.py) is
# always active. These flags govern the middleware authorization boundary
# that classifies every request against config/route_registry.yaml:
#   - policy_enforcement_enabled: run the policy boundary.
#   - route_registry_enforced: when True, the hook DENIES unclassified routes and
#     Kyber routes reached by non-operators. False is an explicit local/dev
#     observe mode; staging and production reject it during validation.
#   - kyber_operator_gate_enforced: informational — the canonical per-route gate
#     is unconditional; documents that operator gating is active.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RouteRegistryConfig:
    policy_enforcement_enabled: bool = _env_bool("POLICY_ENFORCEMENT_ENABLED", True)
    route_registry_enforced: bool = _env_bool(
        "ROUTE_REGISTRY_ENFORCED", _env("AETHER_ENV", "local") not in ("local", "dev", "test")
    )
    kyber_operator_gate_enforced: bool = _env_bool("KYBER_OPERATOR_GATE_ENFORCED", True)


# ---------------------------------------------------------------------------
# Kyber workforce identity plane.
#
# Kyber operators are Olympus WORKFORCE principals (Google SSO + a trusted
# device + role templates + purpose-bound tenant access scopes), not Aether
# tenants carrying a `kyber:operator` permission. The legacy tenant-permission
# path remains available in local/dev via
# KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED so existing local flows and the current
# test suite keep working; staging/production reject that combination during
# validation (see Settings.__post_init__ →
# KYBER_WORKFORCE_ENFORCEMENT_REQUIRED).
#
# Every flag is independently overridable so the migration can be rolled out and
# rolled BACK per environment without a code change.
# ---------------------------------------------------------------------------

# Default-ON for deploy targets; local/dev default OFF. Explicit env var wins.
_KYBER_DEFAULT_ON = _env("AETHER_ENV", "local") not in ("local", "dev")


@dataclass(frozen=True)
class KyberWorkforceConfig:
    """Workforce identity, device trust, backend authorization and bootstrap."""

    # ── Plane switches ────────────────────────────────────────────────────────
    #: Master switch: resolve Kyber callers as workforce principals.
    workforce_identity_enabled: bool = _env_bool(
        "KYBER_WORKFORCE_IDENTITY_ENABLED", _KYBER_DEFAULT_ON
    )
    #: A Kyber session must be bound to an approved, non-revoked device. Off by
    #: default: Kyber is identity-approved (an invited Google Workspace identity
    #: with Workspace 2-Step Verification signs in from any device; presented
    #: devices are still recorded and revocable). Step-up stays required.
    device_trust_required: bool = _env_bool("KYBER_DEVICE_TRUST_REQUIRED", False)
    #: Enforce declared route capabilities at the authorization boundary.
    #: False is an explicit observe mode (warn + metric, no denial).
    backend_authz_enforced: bool = _env_bool("KYBER_BACKEND_AUTHZ_ENFORCED", _KYBER_DEFAULT_ON)
    #: Purpose-bound, expiring tenant access scopes (scope v2).
    scope_v2_enabled: bool = _env_bool("KYBER_SCOPE_V2_ENABLED", True)
    #: Require fresh step-up for high-disclosure / high-impact actions.
    step_up_required: bool = _env_bool("KYBER_STEP_UP_REQUIRED", _KYBER_DEFAULT_ON)
    #: Keep honouring the legacy tenant-permission / tenant-id operator path.
    legacy_operator_identity_allowed: bool = _env_bool(
        "KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED", not _KYBER_DEFAULT_ON
    )

    # ── Google Workspace SSO (OIDC) ───────────────────────────────────────────
    google_client_id: str = _env("KYBER_GOOGLE_CLIENT_ID", "")
    google_client_secret: str = _env("KYBER_GOOGLE_CLIENT_SECRET", "")
    google_redirect_uri: str = _env("KYBER_GOOGLE_REDIRECT_URI", "")
    # Deploy targets use the organization's Google Workspace domain by
    # default; local/dev remain unset so their mock/local flows are not
    # coupled to production identity configuration. Terraform injects the
    # reviewed value explicitly for staging and production.
    google_hosted_domain: str = _env(
        "KYBER_GOOGLE_HOSTED_DOMAIN",
        "olympuslabsml.com" if _KYBER_DEFAULT_ON else "",
    )
    google_discovery_url: str = _env(
        "KYBER_GOOGLE_DISCOVERY_URL",
        "https://accounts.google.com/.well-known/openid-configuration",
    )

    # ── WebAuthn device binding / step-up ─────────────────────────────────────
    webauthn_rp_id: str = _env("KYBER_WEBAUTHN_RP_ID", "")
    webauthn_rp_name: str = _env("KYBER_WEBAUTHN_RP_NAME", "Kyber")
    webauthn_origin: str = _env("KYBER_WEBAUTHN_ORIGIN", "")

    # ── Founder bootstrap (a break-glass first-principal path) ────────────────
    bootstrap_enabled: bool = _env_bool("KYBER_BOOTSTRAP_ENABLED", False)
    bootstrap_founder_email: str = _env("KYBER_BOOTSTRAP_FOUNDER_EMAIL", "")
    bootstrap_founder_google_subject: str = _env("KYBER_BOOTSTRAP_FOUNDER_GOOGLE_SUBJECT", "")

    # ── Directory sync ────────────────────────────────────────────────────────
    directory_sync_enabled: bool = _env_bool("KYBER_DIRECTORY_SYNC_ENABLED", False)

    # ── Session cookie ────────────────────────────────────────────────────────
    session_cookie_secure: bool = _env_bool("KYBER_SESSION_COOKIE_SECURE", _KYBER_DEFAULT_ON)


# ---------------------------------------------------------------------------
# Runtime roles, deployment profile & backend selectors (PR 4 / FT-4).
#
# AETHER_ROLE selects which slice of the process runs: the HTTP API server, a
# specific class of background worker, or (default) EVERYTHING in one process.
# The single-process "all" role is the local/dev default and stays behaviourally
# identical to today. Non-local deployments run explicit roles so the API
# process no longer starts every worker, consumer, and cron in-request.
#
# Backend selectors declare which concrete backend each subsystem binds to;
# PRODUCTION rejects in-memory backends (a memory cache/database is never a
# correctness source in production). See services/api/workers/runtime/roles.py for the
# role → worker mapping and docs/architecture/BACKEND-EXECUTION-MODEL.md.
# ---------------------------------------------------------------------------

# Canonical set of runtime roles accepted by AETHER_ROLE / run_role. "all" is
# the single-process default (local/dev); "api" is the pure HTTP server; the
# worker classes are split out of the request lifecycle; and "lean-worker" is
# the consolidated execution group that packs every worker role into a single
# task for the cost-capped profiles (see services/api/workers/runtime/roles.py::
# EXECUTION_GROUPS). Packing is a deployment decision only — each hosted role
# keeps its own queue, consumer group, DLQ and metrics label.
#
# tests/unit/test_runtime_roles.py asserts this set equals roles.ALL_ROLES.
# That is not busywork: this is the set AETHER_ROLE is validated against, so a
# role present in roles.py but missing here is a task that refuses to boot.
RUNTIME_ROLES: frozenset[str] = frozenset(
    {
        "api",
        "outbox-relay",
        "stream-worker",
        "identity-worker",
        "graph-writer",
        "measurement-worker",
        "semantic-worker",
        "materializer",
        "maintenance",
        "lean-worker",
        "all",
    }
)


@dataclass(frozen=True)
class RuntimeConfig:
    """Runtime role selection, deployment profile, and backend selectors."""

    # Which slice of the process to run. "all" (default) = single-process;
    # explicit roles required in staging/production (see __post_init__).
    aether_role: str = _env("AETHER_ROLE", "all")
    # Deployment profile label — drives compose/helm wiring & ops tooling.
    deployment_profile: str = _env("DEPLOYMENT_PROFILE", "local-live")
    # Additive staging overlay. The canonical deployment profile remains
    # `staging`; `pilot` only defers the private Kyber/GCP/Google gates.
    deployment_lane: str = _env("DEPLOYMENT_LANE", "full")

    # Backend selectors — the concrete backend each subsystem binds to.
    database_backend: str = _env("DATABASE_BACKEND", "postgres")
    cache_backend: str = _env("CACHE_BACKEND", "memory")
    graph_backend: str = _env("GRAPH_BACKEND", "postgres")
    # EVENT_BACKEND and ANALYTICS_BACKEND are deliberately absent: they are
    # deployment-profile selectors (the release profile tooling checks them, and
    # Terraform gates the ClickHouse appliance and CLICKHOUSE_HOST on the
    # analytics one). The backend never branches on either — the event bus is
    # chosen by EVENT_BROKER (shared/events/events.py), the analytics event store
    # is PostgreSQL in every profile, and ClickHouse is reached through
    # CLICKHOUSE_HOST (shared/cis/clickhouse.py).
    object_backend: str = _env("OBJECT_BACKEND", "s3")
    ml_mode: str = _env("ML_MODE", "inline")

    # Master switch for the role-aware worker/consumer gating in the FastAPI
    # lifespan. Default-ON for non-local so the API process stops starting every
    # worker; OFF keeps the historical single-process lifespan byte-identical.
    worker_roles_enabled: bool = _env_bool("WORKER_ROLES_ENABLED", _TRUST_DEFAULT_ON)

    @property
    def allowed_roles(self) -> frozenset[str]:
        """The validated set of role tokens AETHER_ROLE may take."""
        return RUNTIME_ROLES

    @property
    def is_api_role(self) -> bool:
        return self.aether_role == "api"

    @property
    def is_all_role(self) -> bool:
        return self.aether_role == "all"


# ---------------------------------------------------------------------------
# Server-authoritative consent enforcement (PR 3) — consent as authority.
#
# Under the founding-tenant posture the SERVER consent-receipt store, not the
# SDK per-event `context.consent` snapshot, is the source of truth for whether
# ingestion may process an event. Absence of a server receipt is NOT permission
# (fail-closed). These flags follow the trust-plane default: ON in
# staging/production and OFF in local/dev, so existing local ingestion tests
# keep the legacy SDK-snapshot behavior. Explicit env var always wins.
#   - authoritative_consent_enforcement_enabled: /v1/batch consults the server
#     ConsentReceipt store via governance.consent.authority.evaluate_consent and
#     rejects events with a stable rejection code when not allowed.
#   - tenant_compliance_policy_enabled: evaluate_data_policy consults the
#     tenant compliance profile and rejects prohibited data classes.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ConsentAuthorityConfig:
    authoritative_consent_enforcement_enabled: bool = _env_bool(
        "AUTHORITATIVE_CONSENT_ENFORCEMENT_ENABLED", _TRUST_DEFAULT_ON
    )
    tenant_compliance_policy_enabled: bool = _env_bool(
        "TENANT_COMPLIANCE_POLICY_ENABLED", _TRUST_DEFAULT_ON
    )


# ---------------------------------------------------------------------------
# Ingress consent-on-every-path (WS-B3) — per-seam controls for the non-batch
# ingestion paths. Each path is classified S / C / T (module docstring of
# services/api/ingestion/ingestion/validation.py).
#
# WS-B3 rule: every path runs the MANDATORY minimization layer UNCONDITIONALLY
# (default ON, never gated by these flags) — scrub of sensitive values, strip of
# client-asserted canonical entity ids, and T-class tenant data-policy removal.
# That layer is a pure convergence (scrub never rejects and
# governance.consent.authority.evaluate_data_policy is default-allow — a
# prohibition needs an explicit tenant compliance profile), so closing the
# Invariant #9 gap cannot be switched off. Each flag below authorizes ONLY the
# per-subject (S) SERVER-receipt rejection for its path; an S toggle OFF degrades
# the path to the mandatory scrub/data-policy layer (no per-subject lookup).
# Disabling a T-class flag cannot bypass its mandatory layer either: the import
# flag's OFF state DENIES the commit (fail closed). The authoritative receipt
# check is additionally gated on
# settings.consent_authority.authoritative_consent_enforcement_enabled (ON in
# staging/production). Explicit env vars always win per flag.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IngressConsentConfig:
    # T class — API feed (POST /v1/ingest/feed): mandatory scrub + strip + data-
    # policy always run; the flag enables the optional per-subject escalation
    # declared via APIFeedEvent.subject_id/anonymous_id/purpose.
    feed_ingress_consent_enforcement_enabled: bool = _env_bool(
        "FEED_INGRESS_CONSENT_ENFORCEMENT_ENABLED", True
    )
    # First use of a feed source (``feed:<source>``) needs an active
    # DataRightsGrant allowing the tenant lake. Sources a tenant already fed keep
    # working as unclassified, tenant-lake-only rows until converged.
    feed_source_grant_required: bool = _env_bool("FEED_SOURCE_GRANT_REQUIRED", True)
    # Same rule for the Dune feeder (``dune:<source_tag>``), in the scope that will
    # own the rows: a tenant's, or the reserved ``olympus`` scope for global ingests.
    dune_source_grant_required: bool = _env_bool("DUNE_SOURCE_GRANT_REQUIRED", True)
    # C class — connector/communication durability seam (services/api/journeys/comms/ingest):
    # scrub + data-policy always run; the flag enables the per-subject (S)
    # server-receipt rejection (additionally gated by the authoritative flag AND
    # a subject-resolvable event).
    connector_comms_consent_enforcement_enabled: bool = _env_bool(
        "CONNECTOR_COMMS_CONSENT_ENFORCEMENT_ENABLED", True
    )
    # C class — payment-rails webhook ingress value redaction before
    # reconciliation writes (the existing domain _consent_permits_session gate
    # is untouched). Scrub-only seam; redaction is unconditional when enabled.
    payment_rails_ingress_scrub_enabled: bool = _env_bool(
        "PAYMENT_RAILS_INGRESS_SCRUB_ENABLED", True
    )
    # C class — provider runtime event bridge (services/api/connectors/provider_runtime/bridge):
    # scrub + data-policy always run; the flag enables the per-subject (S)
    # server-receipt rejection (additionally gated by the authoritative flag AND
    # a resolvable subject).
    provider_runtime_consent_enforcement_enabled: bool = _env_bool(
        "PROVIDER_RUNTIME_CONSENT_ENFORCEMENT_ENABLED", True
    )
    # T class — import engine commit seam (services/api/ingestion/imports/commit): scrub of
    # secret-key columns on staged rows + the data-policy gate are the MANDATORY
    # T-class layer and run unconditionally BEFORE any Bronze('tenant_import')
    # write. There is no per-path S toggle on the import path, so disabling this
    # flag cannot bypass the policy layer: OFF DENIES the commit (fail closed)
    # instead of ingesting without data-policy.
    imports_consent_policy_enabled: bool = _env_bool(
        "IMPORTS_CONSENT_POLICY_ENABLED", True
    )


# ---------------------------------------------------------------------------
# Semantic Intelligence — durable semantic/sentiment pipeline.
#
# All flags default OFF/inert in local so `make ci-check` and unit tests keep
# the deterministic in-memory store and never spin up the worker or hit a DB.
#   - durable_store_enabled: inject the Postgres-backed semantic store at
#     startup (ON in staging/prod). Local keeps the in-memory default.
#   - the semantic-worker ConsumerSpec on SDK_EVENTS_VALIDATED attaches whenever
#     that role (or local `all`) runs — deploying the role is the enable switch.
#   - replay_enabled / reconciler_enabled / retention_enabled: Phase B workers.
#   - classifier_provider: "deterministic" (default, tool-less, CI-safe),
#     "production" / "multilingual" (fail closed without creds), or "disabled".
#   - shadow_provider: candidate provider mode run IN SHADOW alongside the
#     primary ('' = off). Divergences are recorded to
#     semantic_shadow_divergences; the shadow never affects the primary write.
#   - canary_tenants: tenants routed to the candidate (production) classifier,
#     fail-closed without creds (mirrors IngestionV2Config.canary_tenants).
#   - subject_confidence_threshold: below this a resolution enters the review
#     queue instead of asserting a canonical subject.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SemanticIntelligenceConfig:
    durable_store_enabled: bool = _env_bool("SEMANTIC_DURABLE_STORE_ENABLED", _TRUST_DEFAULT_ON)
    replay_enabled: bool = _env_bool("SEMANTIC_REPLAY_ENABLED", False)
    reconciler_enabled: bool = _env_bool("SEMANTIC_RECONCILER_ENABLED", False)
    retention_enabled: bool = _env_bool("SEMANTIC_RETENTION_ENABLED", False)
    graph_projector_enabled: bool = _env_bool("SEMANTIC_GRAPH_PROJECTOR_ENABLED", False)
    # Force the mutation-gateway mode ladder for the graph projector's own writes
    # ('' = inherit the global temporal_observatory.mutation_gateway_mode). Lets
    # the projector ledger its projections regardless of the global rollout stage.
    graph_projector_gateway_mode: str = _env("SEMANTIC_GRAPH_PROJECTOR_GATEWAY_MODE", "")
    # Also project entity Gold as governed graph VERTICES (edges-only when off).
    graph_vertex_projection_enabled: bool = _env_bool(
        "SEMANTIC_GRAPH_VERTEX_PROJECTION_ENABLED", False
    )
    # Gate auto-projection on a consent/quality policy: an edge failing the
    # auto-project predicate is deferred to the review queue instead of projected
    # (off = auto-project every edge, the existing behavior).
    graph_promotion_review_enabled: bool = _env_bool(
        "SEMANTIC_GRAPH_PROMOTION_REVIEW_ENABLED", False
    )
    classifier_provider: str = _env("SEMANTIC_CLASSIFIER_PROVIDER", "deterministic")
    shadow_provider: str = _env("SEMANTIC_SHADOW_PROVIDER", "")
    canary_tenants: list[str] = field(
        default_factory=lambda: _env_list("SEMANTIC_CANARY_TENANTS", "")
    )


# ---------------------------------------------------------------------------
# Integration consent governance — additive, default-off rollout controls.
#
# These names are generated into the public integration-consent contract. The
# runtime settings carry the three the backend consults, so code never infers
# rollout state from generated constants; the contract's other flags
# (preference center, checkout hardening, consent lifecycle enforcement) have no
# backend setting because nothing reads them. The connector policy gate is only consulted
# when both it and the V2 control plane are enabled; flag-off behavior remains
# the existing connector behavior.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IntegrationConsentConfig:
    control_plane_v2_enabled: bool = _env_bool(
        "AETHER_CONSENT_CONTROL_PLANE_V2", False
    )
    connector_policy_gate_enabled: bool = _env_bool(
        "AETHER_CONNECTOR_POLICY_GATE", False
    )
    integration_discovery_enabled: bool = _env_bool(
        "AETHER_INTEGRATION_DISCOVERY", False
    )


# ---------------------------------------------------------------------------
# Credential platform — provider-neutral credential storage backend selector.
#
# ``backend`` chooses the concrete CredentialBackend (shared/credentials):
#   in_memory           — tests only (non-durable process dict)
#   local_encrypted     — default; Fernet-encrypted rows in tenant_credentials
#   aws_secrets_manager — AWS Secrets Manager (lazy boto3)
# ``aws_secret_prefix`` namespaces secrets when the AWS backend is selected.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CredentialPlatformConfig:
    backend: str = _env("AETHER_CREDENTIAL_BACKEND", "local_encrypted")
    aws_secret_prefix: str = _env("AETHER_CREDENTIAL_AWS_PREFIX", "aether/credentials")


# ---------------------------------------------------------------------------
# Ingestion V2 (PR 5) — typed Bronze + transactional outbox for /v1/batch.
#
# Canary rollout, default OFF. When `enabled` is True (or the request's tenant
# is listed in `canary_tenants`), POST /v1/batch routes to the V2 path:
# bulk-insert typed Bronze + the transactional outbox in ONE transaction, with
# DB uniqueness (not Redis) as the idempotency source of truth. The existing V1
# path is unchanged and used for every other tenant. `outbox_relay_enabled` is
# config-only here; the relay WORKER that drains event_outbox to the bus is a
# later PR (PR 6).
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IngestionV2Config:
    # One SDK durable authority: deploy targets default to the transactional
    # typed Bronze + outbox path; an explicit env var still wins.
    enabled: bool = _env_bool(
        "INGESTION_V2_ENABLED", _env("AETHER_ENV", "local") in ("staging", "production")
    )
    canary_tenants: list[str] = field(
        default_factory=lambda: _env_list("INGESTION_V2_CANARY_TENANTS", "")
    )
    # Envelope required-field enforcement (staged): when ON, release-critical
    # events missing any of context.sequence / schemaVersion / surface are
    # rejected with reason `envelope_missing:<field>` (see
    # services/api/ingestion/ingestion/validation.py). Default derives from the release
    # profile, same mechanism as ROUTE_REGISTRY_ENFORCED / _TRUST_DEFAULT_ON:
    # OFF in local/dev/integration (older SDK payloads without the canonical
    # envelope v1 stay accepted, promotion remains downstream), ON in the
    # staging/production ingestion profile. Explicit env var always wins, so
    # the enforcement can be rolled back per environment without a code change.
    envelope_required_fields_enforced: bool = _env_bool(
        "INGESTION_ENVELOPE_REQUIRED_FIELDS_ENFORCED",
        _env("AETHER_ENV", "local") in ("staging", "production"),
    )
    outbox_relay_enabled: bool = _env_bool("OUTBOX_RELAY_ENABLED", False)
    # Relay tuning (PR 6 / FT-6): claim batch size, idle poll cadence, claim
    # lease duration (crashed relays release rows when the lease lapses) and
    # the attempt ceiling after which a row is parked in dead_letter.
    outbox_relay_batch_size: int = _env_int("OUTBOX_RELAY_BATCH_SIZE", 100)
    outbox_relay_poll_interval_s: int = _env_int("OUTBOX_RELAY_POLL_INTERVAL_S", 2)
    outbox_relay_lease_seconds: int = _env_int("OUTBOX_RELAY_LEASE_SECONDS", 60)
    outbox_relay_max_attempts: int = _env_int("OUTBOX_RELAY_MAX_ATTEMPTS", 8)


# ---------------------------------------------------------------------------
# UniversalObservationEnvelope (WS-A5) — Envelope B server-side canonical
# observation model. Default OFF: when ON, the /v1/batch SDK path also builds
# a UniversalObservationEnvelope per accepted event (services/api/ingestion/ingestion/
# observation_envelope.py) and persists it additively on the normalized
# payload (normalized["observation_envelope"]). Consumers are unchanged — the
# flat SDK dict remains the consumption surface until WS-B converges adapters
# onto Envelope B as the single observation model (Invariant #1). Structural
# enforcement of Envelope-B required blocks / curated vocabularies happens at
# build time only; source-trust/consent/idempotency ordering is the WS-B
# gateway's scope.
@dataclass(frozen=True)
class ObservationEnvelopeConfig:
    enabled: bool = _env_bool("AETHER_OBSERVATION_ENVELOPE_ENABLED", False)


# ---------------------------------------------------------------------------
# Universal ingress gateway (WS-B1): the one validated gateway that Envelope-B
# observations (built by the ingress adapters) route through. Default OFF:
# when ON together with the observation-envelope flag, /v1/batch ALSO runs each
# accepted SDK envelope through services/api/ingestion/ingestion/gateway.validate_and_stamp —
# Envelope-B schema re-validation, canonical type/family checks against the
# Contract Spine, tenant match, and credential/source-trust provenance + quality
# stamping. A rejected envelope degrades to the flat SDK path (the A-side event
# is already accepted) so the flag can never take ingestion down. Consent /
# idempotency / durable-Bronze ordering is adopted per family in WS-B2..WS-B5.
@dataclass(frozen=True)
class IngressGatewayConfig:
    enabled: bool = _env_bool("AETHER_UNIVERSAL_INGRESS_GATEWAY_ENABLED", False)


# ---------------------------------------------------------------------------
# Deprecated ingest aliases (WS-B2): the POST /v1/ingest/events and
# /v1/ingest/events/batch aliases are already converged onto the canonical V1
# spine (services/api/ingestion/ingestion/batch.ingest_events — validation/consent/scrub/
# Bronze-durable/idempotency/publish), flag-gated OFF below. Turning the kill
# flag ON retires them with HTTP 410 (routes stay mounted for gateway
# discovery; only their bodies go away) so SDKs MUST use POST /v1/batch.
# Default OFF: flag-off callers still reach the converged canonical path.
@dataclass(frozen=True)
class DeprecatedIngestAliasesConfig:
    kill_enabled: bool = _env_bool("AETHER_KILL_DEPRECATED_INGEST_ALIASES", False)


# Ingestion-level replay (WS-B4): the OPERATOR-triggered, scan-run re-delivery
# of durable Bronze SDK events through the universal ingestion gateway with
# original-time preservation (Invariant #15). Default OFF: an operator may
# always dry-run a replay (counts only, zero publishes). A real run requires
# this flag and is additionally restricted by replay.py to an explicit local,
# in-memory backend. Hosted live replay remains unavailable until durable
# replay-delivery identity and consumer idempotency are implemented. Replay
# reads Bronze only and publishes to Topic.SDK_EVENTS_VALIDATED with
# source_service "ingestion.replay" (the Bronze writer consumer skips those —
# the durable row already exists). This is NOT a durable-jobs control plane.
@dataclass(frozen=True)
class IngestReplayConfig:
    enabled: bool = _env_bool("AETHER_INGESTION_REPLAY_ENABLED", False)


# Consumption-side normalization spine (WS-B5). Default OFF: when ON, downstream
# consumers on SDK_EVENTS_VALIDATED (ingestion workers, semantic_intelligence,
# resolution) read validated-topic payloads through
# services/api/ingestion/ingestion/spine.to_observation_view — one spine that projects the
# additive ``observation_envelope`` key when present (Envelope B, WS-A5) and
# maps the legacy flat SDK/comms dict or the provider_runtime AetherEvent
# model_dump() otherwise. OFF keeps every legacy flat-key read (byte/row parity
# for the Silver write path); ON additionally makes AetherEvent subject_id/
# actor_id reachable as user_id/agent_id subjects. Emission convergence (every
# publisher attaching an envelope) stays deferred to WS-B2/WS-B3.
# The server-owned source check for MCP feeds applies in either mode.
@dataclass(frozen=True)
class NormalizationSpineConfig:
    enabled: bool = _env_bool("AETHER_NORMALIZATION_SPINE_ENABLED", False)


# Native identity -> subject-hints convergence (WS-C / Invariant #4). Default
# OFF: the legacy SDK contract (client-stamped canonical top-level ids +
# identityConfidence/identitySignals persisted verbatim to Silver) is honored
# unchanged. When ON, the backend treats the SDK as subject-hints-only — the
# client is no longer an authority on canonical entity id / identity confidence,
# so normalization neutralizes client-asserted identityConfidence/identitySignals
# instead of persisting them verbatim and resolution drives identity from the
# additive ``subjects`` hint list (Envelope B). Validation and projectors honor
# BOTH modes until the flip; this flag is the deployment switch the coordinator
# turns on after native + web SDKs converge.
@dataclass(frozen=True)
class SubjectHintsConfig:
    enabled: bool = _env_bool("AETHER_SUBJECT_HINTS_ONLY_ENABLED", False)


# ---------------------------------------------------------------------------
# Backend interpretation (WS-D) — the SDK + Universal Ingestion blueprint's
# backend-interpretation slice (REPO_TRUTH_AND_GAP_MATRIX rows 7/8/9/22/24/26/31,
# invariants #7/#11/#12/#13/#14). Every behavior-changing mechanism in WS-D is
# gated by ONE of the default-OFF flags below; nothing changes while they are
# OFF. Flip sequences are documented per item in docs/architecture/
# BACKEND_INTERPRETATION_WS_D.md (authored WS-D close-out surface).
#
#   relationship_fact_enabled     AETHER_BACKEND_RELATIONSHIP_FACT_ENABLED —
#                                 Typed canonical RelationshipFact
#                                 (resolution-method + validity) and carrying
#                                 evidence_refs on relationships/edges and on
#                                 derived-claim writes (Invariant #14; row 26).
#   episode_engine_enabled        AETHER_BACKEND_EPISODE_ENGINE_ENABLED —
#                                 canonical episode primitive + episode360
#                                 surface over the outcome truth store
#                                 (rows 24/26/31).
#   outcome_truth_store_enabled   AETHER_OUTCOME_TRUTH_STORE_ENABLED —
#                                 durable outcome truth store; derived claims
#                                 retain evidence + model/policy lineage
#                                 instead of the outcome store returning None
#                                 (Invariant #14; row 26/31).
#   evidence_dedupe_enabled       AETHER_EVIDENCE_DEDUPE_ENABLED —
#                                 Section-25 evidence dedupe (several source
#                                 observations may evidence ONE canonical
#                                 outcome; blueprint §25). WS-A/B evidence
#                                 back-links rely on the dedupe fingerprint.
#   silver_temporal_envelope_enabled  AETHER_SILVER_TEMPORAL_ENVELOPE_ENABLED —
#                                 carry the server-built EventTemporalEnvelope
#                                 through to the Silver projection boundary so
#                                 projectors stop re-reading the raw client
#                                 timestamp once the flag is on (Invariant #11;
#                                 rows 7/22).
#   correlation_first_class_enabled  AETHER_CORRELATION_FIRST_CLASS_ENABLED —
#                                 correlation promoted from opaque JSONB to
#                                 canonical columns/registry and carried end-to-
#                                 end on the promotion path (Invariant #12;
#                                 row 8).
#   silver_exact_money_enabled    AETHER_SILVER_EXACT_MONEY_ENABLED —
#                                 ingestion→Silver money path consumes the
#                                 financial-normalization Decimal/exact-money
#                                 machinery so missing/empty/zero/degraded stay
#                                 DISTINCT instead of collapsing missing→0.0 and
#                                 currency→'USD' (Invariant #13; row 13).
#
# Derived-truth governance (row 658) is NOT a separate flag: it rides the
# existing mutation-gateway ladder (AETHER_MUTATION_GATEWAY_MODE, default
# "off" → off|shadow|enforce) plus this block's relationship_fact_enabled /
# outcome_truth_store_enabled switches where they stamp lineage on derived
# writes. The gateway itself is pre-existing shared/graph/mutation_gateway.py
# (default OFF); WS-D only wires derived-truth writers through its governance
# semantics and completes the claim_type/model-version/evidence lineage.
@dataclass(frozen=True)
class BackendInterpretationConfig:
    relationship_fact_enabled: bool = _env_bool(
        "AETHER_BACKEND_RELATIONSHIP_FACT_ENABLED", False
    )
    episode_engine_enabled: bool = _env_bool(
        "AETHER_BACKEND_EPISODE_ENGINE_ENABLED", False
    )
    outcome_truth_store_enabled: bool = _env_bool(
        "AETHER_OUTCOME_TRUTH_STORE_ENABLED", False
    )
    evidence_dedupe_enabled: bool = _env_bool(
        "AETHER_EVIDENCE_DEDUPE_ENABLED", False
    )
    silver_temporal_envelope_enabled: bool = _env_bool(
        "AETHER_SILVER_TEMPORAL_ENVELOPE_ENABLED", False
    )
    correlation_first_class_enabled: bool = _env_bool(
        "AETHER_CORRELATION_FIRST_CLASS_ENABLED", False
    )
    silver_exact_money_enabled: bool = _env_bool(
        "AETHER_SILVER_EXACT_MONEY_ENABLED", False
    )


# ---------------------------------------------------------------------------
# Ingestion funnel observability + Kyber ingestion control plane (WS-E 1/2/3).
# Default OFF: when ON, services/api/ingestion/ingestion/ingestion_observability.py records
# per-stage ingestion-funnel telemetry (RECEIVED → VALIDATED → BRONZE →
# NORMALIZED → PROJECTIONS; blueprint §17 ladder) and per-observation traces
# keyed by ``{tenant_id}:{event_id}`` for the Kyber Observation Inspector, and
# the Kyber operator surfaces (GET /v1/kyber/ingest/observability/*) plus
# GET /v1/health/pipeline serve live from that ledger. OFF = zero recording and
# every surface reports the feature disabled (routes stay mounted; bodies are
# flag-gated — the same adoption posture as the replay kill switch). The ledger
# is in-process (it mirrors the existing in-process MetricsCollector
# conventions), never changes event dispositions, and never rejects.
@dataclass(frozen=True)
class IngestionObservabilityConfig:
    enabled: bool = _env_bool("AETHER_INGESTION_OBSERVABILITY_ENABLED", False)


# ---------------------------------------------------------------------------
# SDK version-compatibility tiers (Invariant #18, WS-E 6): the version-band
# model (supported / deprecated / read-compatible / blocked-after-date) served
# as the SDK capability manifest at GET /v1/config/sdk/versions. Default OFF:
# when ON, /v1/batch ALSO consults each event's ``context.library.version`` and
# attaches an advisory tier label (normalized["sdk_tier"]) — advisory only
# unless MODE=enforce, which additionally REJECTS events whose SDK band is past
# its blocked_after date (see services/api/ingestion/ingestion/sdk_version_tiers.py). OFF keeps
# every SDK client treated identically (today's behavior).
@dataclass(frozen=True)
class SdkVersionCompatibilityConfig:
    enabled: bool = _env_bool("AETHER_SDK_VERSION_COMPAT_ENABLED", False)
    # Enforcement switch for the ingress consultation once ENABLED is ON
    # (mirrors the stack's shadow/observe conventions): "off"/"shadow"/"warn"
    # attach the advisory sdk_tier label only (identical behavior, differing
    # recorded mode); "enforce" additionally rejects blocked-after-date bands.
    mode: str = _env("AETHER_SDK_VERSION_COMPAT_MODE", "off")


# ---------------------------------------------------------------------------
# Storage Plane (PR 7 / FT-7 + PR 8 / FT-8) — Elastic Data Plane descriptor +
# object layer, object-backed Bronze compaction, and cross-store lifecycle.
#
# All flags default OFF/inert in local. The storage-policy registry itself
# (config/storage_policies.yaml) is always enforced by CI regardless of these
# flags; they gate only the RUNTIME behaviors:
#   - externalization_enabled: master switch for StorageManager.externalize()
#     writing packed objects to the object store. Per-resource-type permission
#     still comes from the policy registry (allow_object_externalization).
#   - reconciler_enabled: scheduling switch for the storage reconciler that
#     diffs the descriptor index against the object store (missing / orphan /
#     checksum-drift detection). Scheduled by the bronze_object_compaction
#     worker loop (services/api/ingestion/storage_lifecycle/worker.py).
#   - object_bucket: S3 bucket for externalized objects when
#     settings.runtime.object_backend == "s3" (fail-closed: required then).
#   - audit_archive_bucket: S3 bucket with object lock on by default that holds
#     the write-once copy of the security audit ledger
#     (governance/security/audit_archive.py). Empty means no archive.
#   - bronze_compaction_enabled: FT-8 write path — pack cold Bronze payloads
#     into objects (hot searchable metadata always stays in Postgres).
#     Compaction only runs when externalization_enabled is ALSO true.
#   - bronze_compaction_min_age_hours / _batch_size / _interval_s: compaction
#     sweep tuning (only rows older than the age threshold are packed).
#   - lifecycle_retention_enabled: FT-8 retention — the retention sweep worker
#     additionally ages out externalized objects + Bronze rows per the policy
#     registry's retention_class/delete_behavior (legal holds always block).
#   - retention_standard_days: age applied to retention_class "standard"
#     resources by the storage-plane lifecycle (legal class is never swept).
#   - retention_short_lived_days: age applied to retention_class "short_lived"
#     resources — operational state (workforce sessions, step-up grants,
#     single-use WebAuthn / device-proof challenges) that must NOT inherit the
#     standard year-long window. Deliberately short; legal class is still
#     never swept.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StoragePlaneConfig:
    externalization_enabled: bool = _env_bool("STORAGE_EXTERNALIZATION_ENABLED", False)
    reconciler_enabled: bool = _env_bool("STORAGE_RECONCILER_ENABLED", False)
    object_bucket: str = _env("STORAGE_OBJECT_BUCKET", "")
    audit_archive_bucket: str = _env("STORAGE_AUDIT_ARCHIVE_BUCKET", "")
    bronze_compaction_enabled: bool = _env_bool("BRONZE_OBJECT_COMPACTION_ENABLED", False)
    bronze_compaction_min_age_hours: int = _env_int("BRONZE_COMPACTION_MIN_AGE_HOURS", 72)
    bronze_compaction_batch_size: int = _env_int("BRONZE_COMPACTION_BATCH_SIZE", 500)
    bronze_compaction_interval_s: int = _env_int("BRONZE_COMPACTION_INTERVAL_S", 3600)
    lifecycle_retention_enabled: bool = _env_bool("STORAGE_LIFECYCLE_RETENTION_ENABLED", False)
    retention_standard_days: int = _env_int("STORAGE_RETENTION_STANDARD_DAYS", 365)
    retention_short_lived_days: int = _env_int("STORAGE_RETENTION_SHORT_LIVED_DAYS", 7)


# ---------------------------------------------------------------------------
# Data Quality, Drift Detection & Graph Intelligence Reliability
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DataQualityConfig:
    """Tenant-facing data-quality views + Kyber intelligence-quality command
    center. Both default OFF; routes mount only when enabled."""
    enabled: bool = _env_bool("AETHER_DATA_QUALITY_ENABLED", False)
    kyber_intelligence_quality_enabled: bool = _env_bool("KYBER_INTELLIGENCE_QUALITY_ENABLED", False)


# ---------------------------------------------------------------------------
# Data Exchange Plane (governed tenant import/export layer)
# ---------------------------------------------------------------------------
# The plane is a policy/control layer that composes onto the existing
# import/export engines and the shared ObjectStore — never a second ingestion
# or storage path.  These flags gate *surface availability* only and default
# OFF (declared-but-dark M0).  Rollout order is tracked in
# docs/architecture/plans/DATA_EXCHANGE_PHASES.md: M1 object-store migration, M2 signed
# transfers, M3 import control surface, M4 export control surface,
# M5 reports.

@dataclass(frozen=True)
class DataExchangeConfig:
    """Data Exchange Plane surface toggles (all OFF until the plane ships)."""
    enabled: bool = _env_bool("DATA_EXCHANGE_ENABLED", False)
    object_store_enabled: bool = _env_bool("DATA_EXCHANGE_OBJECT_STORE_ENABLED", False)
    parquet_enabled: bool = _env_bool("DATA_EXCHANGE_PARQUET_ENABLED", False)
    reports_enabled: bool = _env_bool("DATA_EXCHANGE_REPORTS_ENABLED", False)
    signed_transfers_enabled: bool = _env_bool("DATA_EXCHANGE_SIGNED_TRANSFERS_ENABLED", False)


# ---------------------------------------------------------------------------
# Rights Authority (IRRL) — activation toggles for the rights execution seams.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RightsAuthorityConfig:
    """Rights Authority execution toggles (fail-closed; all OFF by default).

    ``deletion_executor_enabled`` is the explicit opt-in for the retention
    DELETION EXECUTOR (``tenancy.rights_authority.deletion_executor``), the
    sweep that finally performs the deletions the retention seam schedules. It
    is one of three gates: the sweep also requires the rights rollout phase to
    be ``enforce`` (``RIGHTS_AUTHORITY_ROLLOUT``) AND a registered deletion
    adapter for the row's ``component_type``. Deletion is irreversible, so the
    default is OFF and an unset/invalid value never activates it.
    """
    deletion_executor_enabled: bool = _env_bool(
        "RIGHTS_AUTHORITY_DELETION_EXECUTOR_ENABLED", False
    )


# ---------------------------------------------------------------------------
# Reconciled Control Plane (managed-integration desired/observed reconciliation)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ReconciledControlPlaneConfig:
    """Reconciled Control Plane surface toggles (all OFF until the plane ships).

    Phase 0 establishes the ManagedIntegration abstraction + reconcile *loop
    machinery* only. ``enabled`` is the plane master switch; ``reconciler_enabled``
    gates the reconciliation skeleton (exercised by tests only in Phase 0 — there
    is no live scheduler yet); ``kyber_route_enabled`` gates the read-only
    operator surface under ``/v1/admin/kyber/managed-integrations``;
    ``scheduler_enabled`` gates the Phase-3 continuous reconcile scheduler
    (a WorkerSpec, supervised, never auto-enabled by ``enabled`` alone).
    No flag here ever enables a mutation of a managed integration's desired or
    observed state outside the governed executor path.
    """
    enabled: bool = _env_bool("AETHER_RECONCILED_CONTROL_PLANE_ENABLED", False)
    reconciler_enabled: bool = _env_bool("AETHER_RECONCILED_CONTROL_RECONCILER_ENABLED", False)
    kyber_route_enabled: bool = _env_bool("AETHER_RECONCILED_CONTROL_KYBER_ROUTE_ENABLED", False)
    scheduler_enabled: bool = _env_bool("AETHER_RECONCILED_CONTROL_SCHEDULER_ENABLED", False)
    scheduler_interval_seconds: int = _env_int("AETHER_RECONCILED_CONTROL_SCHEDULER_INTERVAL_SECONDS", 300)


# ---------------------------------------------------------------------------
# External billing / payment provider readiness (behind flags)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExternalBillingConfig:
    """Provider-safe external billing integration. Defaults to internal-only; no
    external billing env vars are required for local dev unless sync is enabled.
    The internal billing/revops layer is unaffected when these are off."""
    external_billing_enabled: bool = _env_bool("AETHER_EXTERNAL_BILLING_ENABLED", False)
    stripe_billing_enabled: bool = _env_bool("AETHER_STRIPE_BILLING_ENABLED", False)
    kyber_provider_sync_enabled: bool = _env_bool("KYBER_BILLING_PROVIDER_SYNC_ENABLED", False)
    provider_mode: str = _env("BILLING_PROVIDER_MODE", "internal_only")
    stripe_secret_key: str = _env("STRIPE_SECRET_KEY", "")
    stripe_webhook_secret: str = _env("STRIPE_WEBHOOK_SECRET", "")
    stripe_product_mapping_json: str = _env("STRIPE_PRODUCT_MAPPING_JSON", "")
    stripe_price_mapping_json: str = _env("STRIPE_PRICE_MAPPING_JSON", "")


# ---------------------------------------------------------------------------
# Inbound data-provider / connector ingestion
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ConnectorsConfig:
    """Non-SDK connector ingestion. Master switch is OFF by default; per-connector
    enablement is per-tenant config (also off by default). Provider credentials
    are required only when a connector is enabled for a tenant."""
    enabled: bool = _env_bool("AETHER_CONNECTORS_ENABLED", False)
    kyber_connector_health_enabled: bool = _env_bool("KYBER_CONNECTOR_HEALTH_ENABLED", False)


# ---------------------------------------------------------------------------
# Universal Provider Runtime (plugin-based providers; additive to connectors)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProviderRuntimeConfig:
    """Universal Provider Runtime. Master switch is OFF by default; mounting in
    main.py is the only gate. Entry points (package plugin discovery) and the
    Kyber operator health view are separate switches.

    Follow-on runtime controls (all OFF by default, fail-closed):
    * sync scheduler — a background pull loop; cadence is interval-driven only
      this build (``provider_sync_interval_seconds``); there is no cron setting.
    * migrations — provider runtime data migrations.
    * legacy decommission — decommissioning legacy connector paths under the
      runtime.
    * Kyber operator UI — gates the provider-connections read/monitor + certify
      surface (aggregate-only; never tenant-scoped create/test/sync).
    """
    enabled: bool = _env_bool("AETHER_PROVIDER_RUNTIME_ENABLED", False)
    kyber_health_enabled: bool = _env_bool("KYBER_PROVIDER_RUNTIME_HEALTH_ENABLED", False)
    # Background sync scheduler (pull loop) — OFF by default.
    provider_sync_scheduler_enabled: bool = _env_bool("AETHER_PROVIDER_SYNC_SCHEDULER_ENABLED", False)
    # Interval cadence in seconds when the scheduler is interval-driven.
    provider_sync_interval_seconds: int = _env_int("AETHER_PROVIDER_SYNC_INTERVAL_SECONDS", 3600)
    # The scheduler is interval-driven only; there is no cron setting.
    # Keeps one source inventory per workspace and day for as-of reads. Internal reads only.
    source_snapshots_enabled: bool = _env_bool("AETHER_SOURCE_SNAPSHOTS_ENABLED", False)
    provider_migrations_enabled: bool = _env_bool("AETHER_PROVIDER_MIGRATIONS_ENABLED", False)
    provider_legacy_decommission: bool = _env_bool("AETHER_PROVIDER_LEGACY_DECOMMISSION", False)
    # Gates the Kyber operator provider-connections UI (read/monitor + certify).
    kyber_runtime_ui_enabled: bool = _env_bool("KYBER_PROVIDER_RUNTIME_UI_ENABLED", False)


# ---------------------------------------------------------------------------
# Provider Corpus & Data Lake (Olympus-owned sources + Dune)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProviderCorpusConfig:
    """Olympus-owned provider corpus and data lake feature flags.

    All flags default False (fail-closed). Safety policy gates (data rights
    fail-closed checks, provenance quarantine) are NOT behind these flags —
    they are always active regardless of flag state.
    """
    # Connector taxonomy
    connector_data_rights_enabled: bool = _env_bool("AETHER_CONNECTOR_DATA_RIGHTS_ENABLED", False)

    # Provider source catalog
    kyber_provider_source_catalog_enabled: bool = _env_bool("KYBER_PROVIDER_SOURCE_CATALOG_ENABLED", False)

    # Anti-distillation controls
    anti_distillation_enabled: bool = _env_bool("AETHER_ANTI_DISTILLATION_ENABLED", False)


# ---------------------------------------------------------------------------
# OODA Suggestion Intelligence
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SuggestionsConfig:
    """Unified OODA Suggestion Intelligence layer. Master switch is OFF by
    default. Execution is a separate hard gate (also OFF by default) so
    suggestions can be created, reviewed, and delivered without enabling
    automated execution. Noesis read-only suggestion queries are independent
    of the main `enabled` flag."""
    enabled: bool = _env_bool("AETHER_SUGGESTIONS_ENABLED", False)
    execution_enabled: bool = _env_bool("AETHER_SUGGESTIONS_EXECUTION_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_SUGGESTIONS_ENABLED", True)
    tenant_enabled: bool = _env_bool("AETHER_TENANT_SUGGESTIONS_ENABLED", True)


# ---------------------------------------------------------------------------
# Fraud Network Intelligence
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FraudIntelligenceConfig:
    fraud_networks_enabled: bool = _env_bool("FEATURE_FRAUD_NETWORKS", False)
    flow_trace_enabled: bool = _env_bool("FEATURE_FLOW_TRACE", False)
    risk_overlays_enabled: bool = _env_bool("FEATURE_RISK_OVERLAYS", False)
    max_network_depth: int = _env_int("FRAUD_NETWORK_MAX_DEPTH", 4)
    max_flow_trace_hops: int = _env_int("FLOW_TRACE_MAX_HOPS", 10)


# ---------------------------------------------------------------------------
# WO-15 Tenant surfaces and agent communication
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TenantSurfaceCommunicationConfig:
    # Tenant surface registry, proposals, cross-surface policy and assignment.
    tenant_surfaces_enabled: bool = _env_bool("FEATURE_TENANT_SURFACES", False)
    # Agent-to-agent communication capture, resolution and governed payloads.
    agent_communications_enabled: bool = _env_bool("FEATURE_AGENT_COMMUNICATIONS", False)
    agent_communications_max_payload_bytes: int = _env_int("AGENT_COMMUNICATIONS_MAX_PAYLOAD_BYTES", 262144)
    # Model id (from the model registry) used for literal translation; empty means translation is off.
    agent_communications_translation_model: str = _env("AGENT_COMMUNICATIONS_TRANSLATION_MODEL", "")
    # How long captured bodies are kept: metadata_only, bodies_7d, bodies_30d (default) or bodies_90d.
    agent_communications_retention_preset: str = _env("AGENT_COMMUNICATIONS_RETENTION_PRESET", "bodies_30d")


@dataclass(frozen=True)
class WorkEvidenceConfig:
    """Work evidence and accountability for AI-agent work (intelligence/work_evidence, ADR-014).

    ``enabled`` mounts ``/v1/work-evidence``: cases, observed grants, attempts,
    verdicts, costs, evidence packets, scorecards and exports. Aether observes,
    verifies and assesses; it never executes, approves or pays (ADR-012).
    ``marketplace_enabled`` turns on the read-only marketplace connectors
    (AgenC), ``chain_checks_enabled`` the Solana corroboration through the
    tenant's or operator's RPC. ``economics_enabled`` mounts
    ``/v1/work-evidence/economics`` for the tenants in ``economics_tenants``;
    an empty list admits nobody.
    """

    enabled: bool = _env_bool("FEATURE_WORK_EVIDENCE", False)
    marketplace_enabled: bool = _env_bool("FEATURE_WORK_EVIDENCE_MARKETPLACE", False)
    chain_checks_enabled: bool = _env_bool("FEATURE_WORK_EVIDENCE_CHAIN_CHECKS", False)
    economics_enabled: bool = _env_bool("FEATURE_WORK_EVIDENCE_ECONOMICS", False)
    economics_tenants: tuple[str, ...] = field(default_factory=lambda: tuple(
        t.strip() for t in os.getenv("WORK_EVIDENCE_ECONOMICS_TENANTS", "").split(",") if t.strip()
    ))

    def economics_for(self, tenant_id: str) -> bool:
        return self.enabled and self.economics_enabled and tenant_id in self.economics_tenants


@dataclass(frozen=True)
class TradingObservabilityConfig:
    """Trading observability (connectors/external_account_observability, WO-18, ADR-015).

    ``enabled`` accepts reported trading observations (15 kinds, single and
    batch) and serves the Trading & DeFi, Agent 360 decision and coverage reads.
    ``platform_labels_enabled`` turns on the private tenant Dune label feed and
    the operator-managed Olympus Labs feed. Aether observes reports only; it
    never trades, signs, protects orders or moves funds (ADR-012).
    ``olympus_query_ids`` is the operator allowlist for the shared feed and is
    empty by default.
    """

    enabled: bool = _env_bool("FEATURE_TRADING_OBSERVABILITY", False)
    platform_labels_enabled: bool = _env_bool("FEATURE_TRADING_PLATFORM_LABELS", False)
    olympus_query_ids: tuple[str, ...] = field(default_factory=lambda: tuple(
        q.strip() for q in os.getenv("AETHER_OLYMPUS_TRADING_PLATFORM_QUERY_IDS", "").split(",") if q.strip()
    ))


@dataclass(frozen=True)
class AIVisibilityConfig:
    """AI visibility / answer engine optimisation (intelligence/ai_visibility, ADR-013).

    ``enabled`` mounts ``/v1/ai-visibility``: question sets, facts, site checks,
    sources, scores, fixes. ``probes_enabled`` lets entitled tenants send their
    questions to answer engines through Aether's operator credentials (metered
    and capped). ``scheduler_enabled`` runs question sets on their cadence.
    ``harness_enabled`` turns on coding-agent install certification.
    """

    enabled: bool = _env_bool("FEATURE_AI_VISIBILITY", False)
    probes_enabled: bool = _env_bool("FEATURE_AI_VISIBILITY_PROBES", False)
    scheduler_enabled: bool = _env_bool("FEATURE_AI_VISIBILITY_SCHEDULER", False)
    harness_enabled: bool = _env_bool("FEATURE_AI_VISIBILITY_HARNESS", False)
    probe_concurrency: int = _env_int("AI_VISIBILITY_PROBE_CONCURRENCY", 4)
    scheduler_interval_seconds: int = _env_int("AI_VISIBILITY_SCHEDULER_INTERVAL_SECONDS", 3600)


# ---------------------------------------------------------------------------
# Pattern Discovery & Unstructured Evidence Intelligence
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PatternDiscoveryConfig:
    """Governed discovery of unknown patterns (intelligence/pattern_discovery).

    ``enabled`` mounts the tenant and Kyber routes. Discovery itself never
    writes canonical graph facts. ``risk_promotion_enabled`` /
    ``graph_promotion_enabled`` control what a reviewer's promotion writes
    (attributed Risk360 signals / governed RiskCluster membership edges).
    ``graph_motifs_enabled`` lets motif discovery read the tenant's canonical
    graph; ``ml_scoring_enabled`` scores hourly traffic windows with the ML
    ``anomaly_detection`` model; ``scheduler_enabled`` runs discovery for
    every active tenant every ``scheduler_interval_minutes``;
    ``notifications_enabled`` raises one in-app notification per day when
    high or critical patterns surface.
    """

    enabled: bool = _env_bool("AETHER_PATTERN_DISCOVERY_ENABLED", False)
    window_hours: int = _env_int("PATTERN_DISCOVERY_WINDOW_HOURS", 72)
    max_events: int = _env_int("PATTERN_DISCOVERY_MAX_EVENTS", 50_000)
    risk_promotion_enabled: bool = _env_bool("AETHER_PATTERN_RISK_PROMOTION_ENABLED", True)
    graph_promotion_enabled: bool = _env_bool("AETHER_PATTERN_GRAPH_PROMOTION_ENABLED", True)
    graph_motifs_enabled: bool = _env_bool("PATTERN_DISCOVERY_GRAPH_MOTIFS_ENABLED", True)
    ml_scoring_enabled: bool = _env_bool("PATTERN_DISCOVERY_ML_ENABLED", False)
    scheduler_enabled: bool = _env_bool("PATTERN_DISCOVERY_SCHEDULER_ENABLED", True)
    scheduler_interval_minutes: int = _env_int("PATTERN_DISCOVERY_INTERVAL_MINUTES", 360)
    notifications_enabled: bool = _env_bool("AETHER_PATTERN_NOTIFICATIONS_ENABLED", True)


# ---------------------------------------------------------------------------
# Delivery Worker
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DeliveryConfig:
    """Durable delivery worker configuration.

    Controls the DeliveryWorker poll loop and batch size; lease and retry limits live with the jobs repository.
    Provider credentials are resolved from the vault (ProvidersRepository)
    via secret_ref — never stored in this config.
    """
    enabled: bool = _env_bool("AETHER_DELIVERY_WORKER_ENABLED", True)
    batch_size: int = _env_int("DELIVERY_WORKER_BATCH_SIZE", 10)
    poll_interval_seconds: float = float(_env("DELIVERY_WORKER_POLL_INTERVAL_S", "5"))

    # Inbound Linear webhook HMAC secret (system-level default; the inbox
    # processor resolves per-row secrets first, then falls back to this).
    linear_webhook_secret: str = _env("DELIVERY_LINEAR_WEBHOOK_SECRET", "")

    # Inbound Jira webhook HMAC secret (same resolution order as Linear).
    jira_webhook_secret: str = _env("DELIVERY_JIRA_WEBHOOK_SECRET", "")

    # Public inbound routes without a per-connection provider secret yet, so
    # off unless explicitly enabled; when off, the route answers 404 and
    # persists nothing.
    inbound_jira_webhook_enabled: bool = _env_bool("INBOUND_JIRA_WEBHOOK_ENABLED", False)
    inbound_telegram_callback_enabled: bool = _env_bool("INBOUND_TELEGRAM_CALLBACK_ENABLED", False)


# ---------------------------------------------------------------------------
# Master settings
# ---------------------------------------------------------------------------

@dataclass
class AgenticObservabilityConfig:
    enabled: bool = _env_bool("AGENTIC_OBSERVABILITY_ENABLED", True)
    mcp_enabled: bool = _env_bool("AGENTIC_MCP_OBSERVABILITY_ENABLED", True)
    external_accounts_enabled: bool = _env_bool("AGENTIC_EXTERNAL_ACCOUNTS_ENABLED", True)
    communication_enabled: bool = _env_bool("AGENTIC_COMMUNICATION_OBSERVABILITY_ENABLED", True)
    protocol_enabled: bool = _env_bool("AGENTIC_PROTOCOL_OBSERVABILITY_ENABLED", True)
    # Read connected financial accounts every hour (actions.agentic_observability.financial_accounts).
    # Read-only provider calls; default OFF. A person can still check one account by hand.
    financial_account_sync_enabled: bool = _env_bool("AETHER_FINANCIAL_ACCOUNT_SYNC_ENABLED", False)


@dataclass(frozen=True)
class AgentCorrelationConfig:
    """Cross-role agent correlation (agent runtime / tool bridge / system of
    record / network observer / authority issuer).

    ``token_keys`` is a comma-separated ``key_id:base64url_secret`` list; the
    first entry signs new correlation tokens and every entry verifies, so a key
    rotates by prepending the new key and dropping the old one after its tokens
    expire. Each secret must decode to at least 32 bytes. With no keys the
    routes still accept observations but cannot issue or verify tokens.
    """
    enabled: bool = _env_bool("AGENT_CORRELATION_ENABLED", True)
    token_keys: tuple[str, ...] = field(
        default_factory=lambda: tuple(_env_list("AGENT_CORRELATION_TOKEN_KEYS"))
    )
    time_window_seconds: int = _env_int("AGENT_CORRELATION_TIME_WINDOW_SECONDS", 300)


@dataclass(frozen=True)
class AgentAttributionPauseConfig:
    """Emergency pauses, by part (``shared.agents.pause``). Empty, the default, pauses nothing.
    A name that is no part stops startup: a misspelt pause would otherwise look like one that works.
    """
    parts: tuple[str, ...] = field(default_factory=lambda: tuple(_env_list("AGENT_ATTRIBUTION_PAUSED")))

    def __post_init__(self) -> None:
        unknown = sorted(set(self.parts) - {"collection", "enrichment", "resolution", "reads", "accounting"})
        if unknown:
            raise ValueError(f"AGENT_ATTRIBUTION_PAUSED names no such part: {', '.join(unknown)}")


@dataclass(frozen=True)
class ObservedModelsConfig:
    """Public Hugging Face model IDs (``owner/name``, comma-separated) whose public
    descriptions are read once a day for the observed-model history. Empty, the
    default, makes no outside request. Never put a private model's ID here: it is
    sent to the Hub.
    """
    hub_ids: tuple[str, ...] = field(default_factory=lambda: tuple(_env_list("OBSERVED_MODELS_HUB_IDS")))
    #: Vendors (``openai``, ``anthropic``) whose own model list is read once a day with the platform's key.
    vendors: tuple[str, ...] = field(default_factory=lambda: tuple(_env_list("OBSERVED_MODELS_VENDORS")))


@dataclass(frozen=True)
class AgentSessionImportConfig:
    """Import of content-free agent session files (``/v1/agent-sessions``).

    Default OFF, and off in staging and production: development only.
    """
    enabled: bool = _env_bool("AGENT_SESSION_IMPORT_ENABLED", False)


@dataclass(frozen=True)
class Choice360Config:
    """Choice 360: one agent decision explained (``/v1/choice360`` and its product frame).

    Default OFF, and off in staging and production: development only.
    """
    enabled: bool = _env_bool("CHOICE360_ENABLED", False)
    # An email for each new alert that says only that something needs a look. Also needs EMAIL_ENABLED.
    alert_emails_enabled: bool = _env_bool("CHOICE360_ALERT_EMAILS_ENABLED", False)


@dataclass(frozen=True)
class AgentCityConfig:
    """The agent city page: five made-up companies (``/v1/agent-city``).

    Needs ``HUMAN_SESSIONS_ENABLED``: without it sign-in hands out one fixed key that
    cannot read agents, so a visitor would find nothing. Its stories also need
    ``CHOICE360_ENABLED`` and ``AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED``.
    Default OFF, and off in staging and production: development only.
    """
    enabled: bool = _env_bool("AGENT_CITY_ENABLED", False)


@dataclass(frozen=True)
class AgenticObservabilityIngestionConfig:
    """Routes agentic observations through the canonical durable ingestion spine
    (typed Bronze + event_outbox → relay → SilverDispatcher → projectors) instead
    of the legacy per-service repo + synchronous graph write.

    Default OFF. When ``canonical_spine_enabled`` is True (or the request's tenant
    is listed in ``canary_tenant_ids``), agentic routes delegate to
    ``actions.agentic_observability.pipeline.ingest_observation`` and graph
    projection happens asynchronously via the relay. Every other tenant keeps the
    existing synchronous path unchanged.
    """
    canonical_spine_enabled: bool = _env_bool("AGENTIC_OBS_CANONICAL_SPINE_ENABLED", False)
    canary_tenant_ids: tuple[str, ...] = field(
        default_factory=lambda: tuple(_env_list("AGENTIC_OBS_CANONICAL_SPINE_CANARY_TENANTS"))
    )


@dataclass(frozen=True)
class StablecoinIntelligenceConfig:
    """Safe rollout flags for Stablecoin Intelligence.

    Defaults are OFF until PR2-PR4 provide verified ingestion, Profile360,
    product surfaces, Kyber operations, Olympus benchmarks, and release evidence.
    """
    enabled: bool = _env_bool("AETHER_STABLECOIN_INTELLIGENCE_ENABLED", False)
    kill_switch: bool = _env_bool("AETHER_STABLECOIN_KILL_SWITCH", False)
    # Usage metering on the stablecoin observation path (default OFF, opt-in).
    # Accept-then-meter, fail-open: records a RevOps usage-metering event AFTER an
    # observation is persisted, keyed by the deterministic observation_id so
    # replays dedupe; a metering-store failure never rejects/drops the
    # observation. Aether writes only its own billing bookkeeping.
    usage_metering_enabled: bool = _env_bool(
        "AETHER_STABLECOIN_USAGE_METERING_ENABLED", False
    )


@dataclass(frozen=True)
class ExternalAgentTelemetryConfig:
    """External agent observations (default OFF; no hosting or execution).

    Tenant execution telemetry and a separate public marketplace catalog
    observer are opt-in. Catalog observations store source labels and URLs only;
    they do not collect bot configuration or grant execution authority.
    """
    enabled: bool = _env_bool("AETHER_EXTERNAL_AGENT_TELEMETRY_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_EXTERNAL_AGENT_TELEMETRY_ENABLED", False)
    registry_enabled: bool = _env_bool("AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED", False)
    graph_enabled: bool = _env_bool("AETHER_AGENT_DEPLOYMENT_GRAPH_ENABLED", False)
    profile360_enabled: bool = _env_bool("AETHER_AGENT_DEPLOYMENT_PROFILE360_ENABLED", False)
    marketplace_catalog_enabled: bool = _env_bool(
        "AETHER_AGENT_MARKETPLACE_CATALOG_ENABLED", False
    )
    catalog_poll_interval_seconds: int = max(
        900, _env_int("AETHER_AGENT_MARKETPLACE_CATALOG_POLL_SECONDS", 21_600)
    )
    #: Scheduled agent behavior job: records each deployment agent's last complete
    #: UTC day snapshot, compares stored windows, and persists Risk360 assessments
    #: from agent behavior evidence. Derived caches only; default OFF.
    behavior_jobs_enabled: bool = _env_bool("AETHER_AGENT_BEHAVIOR_JOBS_ENABLED", False)
    behavior_jobs_interval_seconds: int = max(
        900, _env_int("AETHER_AGENT_BEHAVIOR_JOBS_INTERVAL_SECONDS", 21_600)
    )
    #: Days an unreviewed agent continuity review item stays open after it was
    #: last reported. The behavior job expires older items (it leaves the queue;
    #: nothing is merged or deleted, and a new report reopens it). 0 disables.
    continuity_review_expiry_days: int = max(
        0, _env_int("AETHER_AGENT_CONTINUITY_REVIEW_EXPIRY_DAYS", 30)
    )


@dataclass(frozen=True)
class DeviceIntegrityConfig:
    """Mobile app attestation: Apple App Attest and Google Play Integrity (default OFF).

    The SDKs request a single-use challenge, attest, and receive a short-lived
    signed integrity token that ingestion verifies on every event. Verification
    proves a genuine app on a genuine device; it is device-integrity evidence,
    never proof that a human (rather than an agent) is acting.
    See docs/architecture/AGENT-DETECTION-RELIABILITY.md.
    """
    enabled: bool = _env_bool("AETHER_DEVICE_INTEGRITY_ENABLED", False)
    #: App Attest app IDs, "<TEAM_ID>.<bundle id>" (comma-separated).
    apple_app_ids: list[str] = field(default_factory=lambda: _env_list("AETHER_APP_ATTEST_APP_IDS", ""))
    #: "production" or "development" (the App Attest environment the app is signed for).
    apple_environment: str = _env("AETHER_APP_ATTEST_ENVIRONMENT", "production")
    #: Android package names allowed for Play Integrity (comma-separated).
    play_package_names: list[str] = field(default_factory=lambda: _env_list("AETHER_PLAY_INTEGRITY_PACKAGES", ""))
    #: Base64url SHA-256 digests of the app signing certificate (comma-separated).
    play_certificate_digests: list[str] = field(
        default_factory=lambda: _env_list("AETHER_PLAY_INTEGRITY_CERT_DIGESTS", "")
    )
    #: Google service-account JSON with the Play Integrity API enabled (secret).
    play_service_account_json: str = _env("AETHER_PLAY_INTEGRITY_SERVICE_ACCOUNT_JSON", "")
    #: HMAC key for issued integrity tokens (secret).
    token_secret: str = _env("AETHER_DEVICE_INTEGRITY_TOKEN_SECRET", "")
    token_ttl_hours: int = max(1, min(24 * 30, _env_int("AETHER_DEVICE_INTEGRITY_TOKEN_TTL_HOURS", 168)))
    challenge_ttl_seconds: int = max(30, min(900, _env_int("AETHER_DEVICE_INTEGRITY_CHALLENGE_TTL_SECONDS", 300)))


@dataclass(frozen=True)
class PaymentRailsConfig:
    """Payment Rail Observability V1 rollout flags (default OFF).

    Named providers only — Privy, Stripe merchant payment/onramp, Coinbase, MoonPay,
    Bridge. No generic webhook fallback. Aether observes and reconciles;
    it never executes or settles payments or custodies funds.
    """
    enabled: bool = _env_bool("AETHER_PAYMENT_RAILS_ENABLED", False)
    privy_enabled: bool = _env_bool("AETHER_PROVIDER_PRIVY_ENABLED", False)
    stripe_enabled: bool = _env_bool("AETHER_PROVIDER_STRIPE_ENABLED", False)
    coinbase_enabled: bool = _env_bool("AETHER_PROVIDER_COINBASE_ENABLED", False)
    moonpay_enabled: bool = _env_bool("AETHER_PROVIDER_MOONPAY_ENABLED", False)
    bridge_enabled: bool = _env_bool("AETHER_PROVIDER_BRIDGE_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_PAYMENT_RAILS_ENABLED", False)

    # Webhook admission controls (public endpoint hardening). Rate limiting is a
    # per-endpoint fixed-minute-window budget enforced before signature
    # verification so a flood of unverifiable bodies can't burn CPU on crypto;
    # denied webhooks (bad/stale signature, oversized body) are quarantined
    # metadata-only (sha256 + size, never the raw body) for forensics.
    webhook_rate_limit_enabled: bool = _env_bool(
        "AETHER_PAYMENT_WEBHOOK_RATE_LIMIT_ENABLED", True
    )
    webhook_rate_limit_per_minute: int = _env_int(
        "AETHER_PAYMENT_WEBHOOK_RATE_LIMIT_PER_MINUTE", 600
    )
    webhook_quarantine_denied: bool = _env_bool(
        "AETHER_PAYMENT_WEBHOOK_QUARANTINE_DENIED", True
    )
    # Consent gate on the payment-rails observation path (default OFF, opt-in).
    # When enabled, a normalized funding session is persisted/emitted only when
    # its subject (user_id) has granted the ``commerce`` consent purpose; a denied
    # observation is dropped (never persisted) and recorded metadata-only. A
    # session with no resolvable subject is allowed (there is no subject whose
    # consent could be evaluated). Fails closed: a missing consent record or an
    # unavailable consent store denies the observation.
    webhook_consent_gate_enabled: bool = _env_bool(
        "AETHER_PAYMENT_WEBHOOK_CONSENT_GATE_ENABLED", False
    )
    # Canonical-event delivery path (default OFF, opt-in). When enabled, implied
    # payment_* canonical events are written atomically to the durable Bronze +
    # event_outbox spine (ingest_many) — the supervised outbox relay publishes
    # them to the validated-events bus — instead of a direct EventProducer.publish.
    # The deterministic canonical event id is the Bronze/outbox key, so a retry is
    # a no-op (ingest_many writes an outbox row only for a newly-accepted Bronze
    # row). Default OFF keeps the direct-publish path until the relay is validated
    # end-to-end for this source.
    canonical_outbox_enabled: bool = _env_bool(
        "AETHER_PAYMENT_CANONICAL_OUTBOX_ENABLED", False
    )
    # Usage metering on the observation path (default OFF, opt-in). When enabled,
    # an accept-then-meter, fail-open hook records a RevOps usage-metering event
    # AFTER a payment_* canonical event is emitted — keyed by the deterministic
    # canonical event id so replays dedupe. A metering-store failure is swallowed
    # and never rejects or drops the observation (billing-outage-safe). Aether
    # only writes its own billing bookkeeping — never provider state.
    usage_metering_enabled: bool = _env_bool(
        "AETHER_PAYMENT_USAGE_METERING_ENABLED", False
    )
    # Credential-authority-backed secret resolution. MANDATORY outside local
    # development (default = not-local): payment-rail adapters resolve their
    # webhook signing secret AND their read-only polling API key ONLY from the
    # durable multi-slot CredentialAuthority (active + rotation-overlap previous,
    # NO in-memory vault fallback). In LOCAL the default is OFF so the legacy
    # BYOKKeyVault preserves developer ergonomics; an explicit env var overrides
    # in either direction. This is the completed cutover: the in-memory
    # BYOKKeyVault is no longer a financial-provider credential source outside
    # local development.
    credential_authority_enabled: bool = _env_bool(
        "AETHER_PAYMENT_CREDENTIAL_AUTHORITY_ENABLED", not _is_local_default()
    )
    # Canonical-repair worker enablement. The supervised financial canonical
    # repair worker (scan incomplete receipts / funding sessions missing
    # canonical events / canonical events missing outbox rows / unpublished
    # outbox rows and re-drive idempotently) runs only when this is set. Default
    # ON outside local so staging/production self-heal delivery gaps; OFF in local.
    canonical_repair_enabled: bool = _env_bool(
        "AETHER_PAYMENT_CANONICAL_REPAIR_ENABLED", not _is_local_default()
    )
    # Legacy header-tenant webhook route (/{provider} + X-Aether-Tenant-ID). It
    # lets a public caller choose the tenant via a header and is unsafe outside
    # local development. Mounted ONLY in local development AND only when this flag
    # is set; the durable /{provider}/{endpoint_id} route is authoritative
    # everywhere. Default OFF — opt-in for local backward compatibility only.
    legacy_webhook_route_enabled: bool = _env_bool(
        "AETHER_PAYMENT_LEGACY_WEBHOOK_ROUTE_ENABLED", False
    )
    # Per-tenant, per-minute budgets for the tenant-initiated write actions
    # (manual provider sync + manual canonical repair) so an authorized tenant
    # cannot hammer provider polling / repair. 0 disables the limiter for that
    # action. Fails open on a cache outage (the endpoints stay permission-gated).
    tenant_sync_rate_limit_per_minute: int = _env_int(
        "AETHER_PAYMENT_TENANT_SYNC_RATE_LIMIT_PER_MINUTE", 20
    )
    tenant_repair_rate_limit_per_minute: int = _env_int(
        "AETHER_PAYMENT_TENANT_REPAIR_RATE_LIMIT_PER_MINUTE", 10
    )

    # ── Payment-rail derived-alert thresholds (env-aware) ──────────────────────
    # These drive the in-process alert evaluator
    # (services/api/connectors/integrations/providers/payment_rails/alert_eval.py), which
    # classifies DERIVED health conditions that have no clean single-series PromQL
    # expression — most importantly the reconciliation-conflict backlog, which is
    # NOT emitted as a counter and can only be read from the durable
    # reconciliation records. Keeping the thresholds here (rather than hardcoding
    # them in the evaluator) makes them per-environment tunable: staging runs the
    # tight defaults below; a production overlay can raise them via these env vars
    # WITHOUT a code change, exactly like ROUTE_REGISTRY_ENFORCED and the storage
    # sweep tunables. Every threshold is a non-secret integer (seconds or a count)
    # — no secret or provider payload is ever expressed through an alert.
    #
    # no-webhook-in-window: a webhook-capable provider that has produced no
    # verified delivery (receipt with source="webhook") for longer than this is
    # silently broken (rotated/misconfigured endpoint, provider outage). 24h
    # mirrors the PromQL PaymentRailNoWebhookInWindow ceiling. Absence of ANY
    # webhook receipt is reported as UNKNOWN (no-data), never as a 0-second age —
    # "no data" must be visibly distinct from "fresh".
    alert_no_webhook_seconds: int = _env_int(
        "AETHER_PAYMENT_ALERT_NO_WEBHOOK_SECONDS", 24 * 60 * 60
    )
    # oldest-incomplete-receipt age: a delivery stuck short of `completed`. Warn at
    # 15m (a couple of missed sync/repair sweeps), critical at 1h (matches the
    # PromQL PaymentRailOldestIncompleteReceipt gauge threshold so the two agree).
    alert_oldest_receipt_warn_seconds: int = _env_int(
        "AETHER_PAYMENT_ALERT_OLDEST_RECEIPT_WARN_SECONDS", 15 * 60
    )
    alert_oldest_receipt_critical_seconds: int = _env_int(
        "AETHER_PAYMENT_ALERT_OLDEST_RECEIPT_CRITICAL_SECONDS", 60 * 60
    )
    # canonical-delivery backlog: count of incomplete receipts. Warn well before
    # the PromQL absolute ceiling (100) so a steadily growing backlog is caught
    # early; critical once the backlog is unambiguously falling behind.
    alert_canonical_backlog_warn: int = _env_int(
        "AETHER_PAYMENT_ALERT_CANONICAL_BACKLOG_WARN", 50
    )
    alert_canonical_backlog_critical: int = _env_int(
        "AETHER_PAYMENT_ALERT_CANONICAL_BACKLOG_CRITICAL", 200
    )
    # dead-letter backlog: receipts parked in `dead_lettered` — a delivery that
    # can never self-heal and needs manual replay. Any dead-letter warns; a batch
    # of them is critical. Fail-loud: a dead-letter must never be silent.
    alert_dead_letter_warn: int = _env_int("AETHER_PAYMENT_ALERT_DEAD_LETTER_WARN", 1)
    alert_dead_letter_critical: int = _env_int(
        "AETHER_PAYMENT_ALERT_DEAD_LETTER_CRITICAL", 10
    )
    # reconciliation conflict: SDK-observed vs provider-truth disagreement
    # (a `conflict` reconciliation record). This is the genuinely-missing signal —
    # no counter is emitted for the durable conflict backlog, so only the
    # evaluator can surface it. Any conflict warns (a financial discrepancy always
    # merits a look); a burst is critical.
    alert_reconciliation_conflict_warn: int = _env_int(
        "AETHER_PAYMENT_ALERT_RECONCILIATION_CONFLICT_WARN", 1
    )
    alert_reconciliation_conflict_critical: int = _env_int(
        "AETHER_PAYMENT_ALERT_RECONCILIATION_CONFLICT_CRITICAL", 25
    )
    # reconciliation stale: SDK-only sessions no provider ever confirmed within the
    # staleness window. Informational-to-warning — a surge can mean a provider is
    # silently dropping traffic. Only warns once a meaningful number accumulate.
    alert_reconciliation_stale_warn: int = _env_int(
        "AETHER_PAYMENT_ALERT_RECONCILIATION_STALE_WARN", 25
    )
    # webhook signature/verification failures within the recent window: repeated
    # rejected/quarantined webhook receipts — a rotated/misconfigured signing
    # secret or a probing caller. Window default 5m matches the PromQL rate
    # windows; warn on a handful, critical on a sustained burst.
    alert_webhook_verification_failure_window_seconds: int = _env_int(
        "AETHER_PAYMENT_ALERT_WEBHOOK_VERIFICATION_WINDOW_SECONDS", 5 * 60
    )
    alert_webhook_verification_failure_warn: int = _env_int(
        "AETHER_PAYMENT_ALERT_WEBHOOK_VERIFICATION_FAILURE_WARN", 5
    )
    alert_webhook_verification_failure_critical: int = _env_int(
        "AETHER_PAYMENT_ALERT_WEBHOOK_VERIFICATION_FAILURE_CRITICAL", 25
    )
    # Derived-condition alert evaluator worker (services/.../payment_rails/
    # alert_worker.py). The Prometheus rules fire on their own, but the derived
    # conditions with no single-series PromQL form (reconciliation-conflict
    # backlog, backlog growth, outbox stalling, provider silence) are only
    # surfaced by the in-process evaluator — which does nothing unless a worker
    # runs it. Default OFF like every payment-rails rollout flag; enable in
    # staging/prod once the plane is live so the derived alerts actually fire.
    # The interval is the evaluator cadence in seconds (per-environment tunable).
    alert_eval_enabled: bool = _env_bool("AETHER_PAYMENT_ALERT_EVAL_ENABLED", False)
    alert_eval_interval_seconds: int = _env_int(
        "AETHER_PAYMENT_ALERT_EVAL_INTERVAL_SECONDS", 5 * 60
    )


@dataclass(frozen=True)
class CardLinkedPaymentRailsConfig:
    """Card-linked payment rail observability V1 rollout and safety flags.

    Default-off observation surfaces for card-linked activity. PaymentScan is
    catalog/benchmark-only unless tenant-authorized provider evidence exists.
    EU/APAC restricted modes and provider PII blocking default on.
    """
    enabled: bool = _env_bool("AETHER_CARD_LINKED_PAYMENT_RAILS_ENABLED", False)
    paymentscan_catalog_enabled: bool = _env_bool("AETHER_PAYMENTSCAN_CATALOG_ENABLED", False)
    paymentscan_benchmarks_enabled: bool = _env_bool("AETHER_PAYMENTSCAN_BENCHMARKS_ENABLED", False)
    profile360_enabled: bool = _env_bool("AETHER_CARD_LINKED_PROFILE360_ENABLED", False)
    campaign_attribution_enabled: bool = _env_bool("AETHER_CARD_LINKED_CAMPAIGN_ATTRIBUTION_ENABLED", False)
    clustering_enabled: bool = _env_bool("AETHER_CARD_LINKED_CLUSTERING_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_CARD_LINKED_PAYMENT_RAILS_ENABLED", False)
    eu_restricted_mode: bool = _env_bool("AETHER_CARD_LINKED_EU_RESTRICTED_MODE", True)
    apac_restricted_mode: bool = _env_bool("AETHER_CARD_LINKED_APAC_RESTRICTED_MODE", True)
    provider_pii_block: bool = _env_bool("AETHER_CARD_LINKED_PROVIDER_PII_BLOCK", True)


@dataclass(frozen=True)
class AIEconomicsConfig:
    """AI Outcome Efficiency / AI Economics rollout flags (default OFF).

    Observes AI execution facts, prices cost from effective-dated price
    cards, aggregates workflow/outcome economics, and generates governed
    efficiency recommendations. Never changes production models, prompts,
    or routing.
    """
    enabled: bool = _env_bool("AETHER_AI_OUTCOME_EFFICIENCY_ENABLED", False)
    execution_facts_enabled: bool = _env_bool("AETHER_AI_EXECUTION_FACTS_ENABLED", False)
    recommendations_enabled: bool = _env_bool("AETHER_AI_EFFICIENCY_RECOMMENDATIONS_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_AI_EFFICIENCY_HEALTH_ENABLED", False)


@dataclass(frozen=True)
class TargetingIntelligenceConfig:
    """Cluster Targeting Intelligence rollout flags (default OFF).

    Observation-first: Aether observes targeting, leakage, holdouts, and
    journey deltas and generates OODA suggestions/export packages. It never
    executes campaigns or targets inside external platforms.
    """
    enabled: bool = _env_bool("AETHER_CLUSTER_TARGETING_INTELLIGENCE_ENABLED", False)
    exports_enabled: bool = _env_bool("AETHER_TARGETING_EXPORTS_ENABLED", False)
    ooda_suggestions_enabled: bool = _env_bool("AETHER_TARGETING_OODA_SUGGESTIONS_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_TARGETING_INTELLIGENCE_ENABLED", False)


@dataclass(frozen=True)
class OnePersonOpsConfig:
    """Aether/Kyber one-person operations rollout flags (default OFF).

    Worker execution bridge, durable runtime, staged graph mutation
    review-to-commit, Catalyst/Cycle automation, and the Kyber agent
    command center. Human approval gates are never removed by these flags.
    """
    runtime_durable_enabled: bool = _env_bool("AETHER_AGENT_RUNTIME_DURABLE_ENABLED", False)
    worker_bridge_enabled: bool = _env_bool("AETHER_AGENT_WORKER_BRIDGE_ENABLED", False)
    staged_mutation_review_enabled: bool = _env_bool("AETHER_STAGED_GRAPH_MUTATION_REVIEW_ENABLED", False)
    catalyst_cycle_enabled: bool = _env_bool("AETHER_CATALYST_CYCLE_AUTOMATION_ENABLED", False)
    command_center_enabled: bool = _env_bool("KYBER_AGENT_COMMAND_CENTER_ENABLED", False)
    one_person_ops_enabled: bool = _env_bool("KYBER_ONE_PERSON_OPS_ENABLED", False)


@dataclass(frozen=True)
class StablecoinDomainConfig:
    """Stablecoin economic-intelligence domain rollout flags
    (services/api/value/stablecoin — coexists with the observer-stack
    StablecoinIntelligenceConfig above). Observation-only domain —
    all flags default False (fail-closed) until staging validation."""
    ingestion_enabled: bool = _env_bool("AETHER_STABLECOIN_INGESTION_ENABLED", False)
    valuation_enabled: bool = _env_bool("AETHER_STABLECOIN_VALUATION_ENABLED", False)
    flows_enabled: bool = _env_bool("AETHER_STABLECOIN_FLOWS_ENABLED", False)
    profile360_enabled: bool = _env_bool("AETHER_STABLECOIN_PROFILE360_ENABLED", False)
    api_enabled: bool = _env_bool("AETHER_STABLECOIN_API_ENABLED", False)
    noesis_enabled: bool = _env_bool("AETHER_STABLECOIN_NOESIS_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_STABLECOIN_OPS_ENABLED", False)


@dataclass(frozen=True)
class PredictionMarketConfig:
    """Prediction-market observation rollout flags. Observation-only — Aether
    never places orders. All flags default False (fail-closed)."""
    ingestion_enabled: bool = _env_bool("AETHER_PREDICTION_MARKET_INGESTION_ENABLED", False)
    polymarket_enabled: bool = _env_bool("AETHER_PROVIDER_POLYMARKET_ENABLED", False)
    kalshi_enabled: bool = _env_bool("AETHER_PROVIDER_KALSHI_ENABLED", False)


@dataclass(frozen=True)
class DerivativesIntelligenceConfig:
    """Derivatives Intelligence rollout flags. Observation-only domain —
    no execution capability exists behind any flag. All default False."""
    runtime_enabled: bool = _env_bool("AETHER_DERIVATIVES_RUNTIME_ENABLED", False)
    reconciliation_enabled: bool = _env_bool("AETHER_DERIVATIVES_RECONCILIATION_ENABLED", False)
    pnl_enabled: bool = _env_bool("AETHER_DERIVATIVES_PNL_ENABLED", False)
    profile360_enabled: bool = _env_bool("AETHER_DERIVATIVES_PROFILE360_ENABLED", False)
    api_enabled: bool = _env_bool("AETHER_DERIVATIVES_API_ENABLED", False)
    noesis_enabled: bool = _env_bool("AETHER_DERIVATIVES_NOESIS_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_DERIVATIVES_OPS_ENABLED", False)
    # Tenant-held venue account links (wallet proof / read-only key / OAuth /
    # tenant push) that scope account-level venue data to one tenant subject.
    venue_account_links_enabled: bool = _env_bool("AETHER_VENUE_ACCOUNT_LINKS_ENABLED", False)


@dataclass(frozen=True)
class InteropIntelligenceConfig:
    """Interoperability Intelligence rollout flags. Observation-only domain —
    Aether never relays, routes, or recovers messages. All default False."""
    ingestion_enabled: bool = _env_bool("AETHER_INTEROP_INGESTION_ENABLED", False)
    adapters_enabled: bool = _env_bool("AETHER_INTEROP_ADAPTERS_ENABLED", False)
    layerzero_enabled: bool = _env_bool("AETHER_INTEROP_LAYERZERO_ENABLED", False)
    graph_enabled: bool = _env_bool("AETHER_INTEROP_GRAPH_ENABLED", False)
    profile360_enabled: bool = _env_bool("AETHER_INTEROP_PROFILE360_ENABLED", False)
    api_enabled: bool = _env_bool("AETHER_INTEROP_API_ENABLED", False)
    noesis_enabled: bool = _env_bool("AETHER_INTEROP_NOESIS_ENABLED", False)
    kyber_enabled: bool = _env_bool("KYBER_INTEROP_OPS_ENABLED", False)


@dataclass(frozen=True)
class UniversalAssetRegistryConfig:
    """Universal financial-normalization asset registry (services/api/graph/assets) — the
    canonical reference registry (financial-normalization WP2/WP3). Reference +
    observational domain: it registers canonical assets/chains/deployments and
    records UNRESOLVED references; no execution capability exists behind any
    flag. All flags default False (fail-closed) until staging validation.

    W5 (C5-ADMIN) adds the registry-admin + automated-discovery surface:
    ``admin_enabled`` mounts the /v1/admin/assets console (registry reference
    data reads + suggested discovery candidates, global-ADMIN gated) and
    ``admin_mode`` is the apply capability that lets an explicitly-posted,
    human/global-admin-confirmed reference-data write actually register an
    alias/asset/chain/deployment. Both default False: the surface is absent
    until enabled, and even when mounted in review mode it never auto-applies
    a discovery suggestion."""
    ingestion_enabled: bool = _env_bool("AETHER_ASSETS_INGESTION_ENABLED", False)
    graph_enabled: bool = _env_bool("AETHER_ASSETS_GRAPH_ENABLED", False)
    api_enabled: bool = _env_bool("AETHER_ASSETS_API_ENABLED", False)
    admin_enabled: bool = _env_bool("AETHER_ASSETS_ADMIN_ENABLED", False)
    admin_mode: bool = _env_bool("AETHER_ASSETS_ADMIN_MODE", False)


@dataclass(frozen=True)
class ValuationConfig:
    """Universal financial-normalization event-time valuation
    (services/api/value/valuation) — observation/reporting surface over the asset registry
    (financial-normalization WP2/WP3 lane C3). Reads and writes OBSERVE and
    REPORT tenant-scoped valuation snapshots; no execution capability exists
    behind any flag (execution_by_aether is always False). All flags default
    False (fail-closed) until staging validation."""
    api_enabled: bool = _env_bool("AETHER_VALUATION_API_ENABLED", False)
    ingestion_enabled: bool = _env_bool("AETHER_VALUATION_INGESTION_ENABLED", False)


# ---------------------------------------------------------------------------
# Unified Intelligence Plane — capability flags (all default OFF; safety
# defaults ON). New planes must add zero runtime cost while disabled: every
# consumer checks its flag before doing any work, and nothing here is read
# eagerly at import time by hot paths.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TemporalIntegrityConfig:
    """Strict-ingestion mode ladder: off → shadow → warn → enforce.

    Reason codes and meters are computed identically in every active mode so
    shadow telemetry predicts enforcement impact. Canary tenants get the
    configured mode while everyone else stays at ``off``.
    """

    enforcement_mode: str = _env("AETHER_TEMPORAL_ENFORCEMENT_MODE", "off")
    canary_tenants: list[str] = field(
        default_factory=lambda: _env_list("AETHER_TEMPORAL_CANARY_TENANTS", "")
    )
    viewer_preferences_enabled: bool = _env_bool(
        "AETHER_VIEWER_TIMEZONE_ENABLED", False
    )

    def mode_for_tenant(self, tenant_id: str) -> str:
        if self.enforcement_mode == "off":
            return "off"
        if not self.canary_tenants or tenant_id in self.canary_tenants:
            return self.enforcement_mode
        return "off"


@dataclass(frozen=True)
class ProductIntelligenceConfig:
    catalog_enabled: bool = _env_bool("AETHER_PRODUCT_CATALOG_ENABLED", False)


@dataclass(frozen=True)
class ContextIntelligenceConfig:
    enrichment_enabled: bool = _env_bool("AETHER_CONTEXT_ENRICHMENT_ENABLED", False)
    # Raw IP never persists and context never merges identities: both are
    # structural, not flags (tests/security/test_no_raw_ip_persistence.py and
    # tests/unit/test_context_has_no_identity_merge_path.py).
    trusted_proxy_cidrs: list[str] = field(
        default_factory=lambda: _env_list("AETHER_TRUSTED_PROXY_CIDRS", "")
    )
    cloudflare_proxy_enabled: bool = _env_bool(
        "AETHER_CLOUDFLARE_PROXY_ENABLED", False
    )
    ip_hmac_rotation_hours: int = _env_int("AETHER_IP_HMAC_ROTATION_HOURS", 24)


@dataclass(frozen=True)
class TemporalObservatoryConfig:
    mutation_gateway_mode: str = _env("AETHER_MUTATION_GATEWAY_MODE", "off")
    # While the mode is ``shadow``, a tenant whose parity run passed is written
    # through ``enforce`` automatically (graph/temporal360/enforcement.py).
    auto_enforce_on_parity: bool = _env_bool("AETHER_MUTATION_GATEWAY_AUTO_ENFORCE", True)


@dataclass(frozen=True)
class ExplorationConfig:
    enabled: bool = _env_bool("AETHER_EXPLORATION_ENABLED", False)


@dataclass(frozen=True)
class ContinuationConfig:
    # Cross-device continuation plane (/v1/continuations). Default OFF: a
    # disabled surface answers 404, indistinguishable from an unmounted route.
    enabled: bool = _env_bool("AETHER_CONTINUATION_ENABLED", False)


@dataclass(frozen=True)
class ClientSyncConfig:
    # Client-sync cursor feed (/v1/client-sync). Default OFF.
    enabled: bool = _env_bool("AETHER_CLIENT_SYNC_ENABLED", False)


@dataclass(frozen=True)
class MobileConfig:
    # Mobile gateway (/v1/mobile — installations + push subscriptions). Default OFF.
    enabled: bool = _env_bool("AETHER_MOBILE_ENABLED", False)
    # Apple Ads attribution-token exchange (/v1/attribution/apple-ads). Default
    # OFF: the backend calls Apple's AdServices API with the token the iOS SDK
    # reads from AAAttribution, so enable it only where that egress is allowed.
    apple_ads_attribution_enabled: bool = _env_bool("AETHER_APPLE_ADS_ATTRIBUTION_ENABLED", False)


@dataclass(frozen=True)
class ComparisonConfig:
    enabled: bool = _env_bool("AETHER_COMPARISON_INTELLIGENCE_ENABLED", False)


# ---------------------------------------------------------------------------
# Social360 + Relationship Fidelity — product-surface rollout flags
# (docs/architecture/blueprints/social360.md §121-122 rollout_controls). The rollout_controls
# flags below mirror the blueprint verbatim (the trailing noesis gate is an
# extra read-only NL surface knob, not a rollout_control); every flag defaults
# OFF / "off" until the corresponding plane is implemented and verified. New
# product behavior behind these flags stays inert while disabled. Consumers
# read these defensively and must NOT flip the defaults here.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Social360Config:
    """Feature flags for the Social360 + Relationship Fidelity spine surfaces.

    All flags default OFF / "off" (flag-gated rollout, blueprint §121-122).
    AETHER_RELATIONSHIP_FIDELITY_MODE follows the shared off → shadow → warn →
    enforce mode ladder; validated in Settings.__post_init__.
    """
    # Master switch: any Social360 product surface is inert until true.
    social360_enabled: bool = _env_bool("AETHER_SOCIAL360_ENABLED", False)
    # Relationship-motif detection (registry-driven higher-order structure).
    relationship_motifs_enabled: bool = _env_bool("AETHER_RELATIONSHIP_MOTIFS_ENABLED", False)
    # Relationship-fidelity enforcement mode: off | shadow | warn | enforce.
    relationship_fidelity_mode: str = _env("AETHER_RELATIONSHIP_FIDELITY_MODE", "off")
    # Fidelity-aware, relationship-intelligent path composition (M8).
    path_fidelity_enabled: bool = _env_bool("AETHER_PATH_FIDELITY_ENABLED", False)
    # Propagation & Diffusion lens: tenant-scoped exposure -> adoption paths
    # over Relationship360/Social360 (read-only derived computation).
    propagation_lens_enabled: bool = _env_bool("AETHER_PROPAGATION_LENS_ENABLED", False)
    # Relationship / spine read-only Noesis surface (Wave 3a). Observation-only
    # NL answers over relationship spine evidence; default False (fail-closed)
    # until the read plane and its consent evaluation are verified.
    noesis_enabled: bool = _env_bool("AETHER_RELATIONSHIP_SPINE_NOESIS_ENABLED", False)

@dataclass(frozen=True)
class MeasurementAttributionConfig:
    # Queue an attribution run on the durable jobs plane whenever a canonical
    # conversion is written (journeys.measurement.attribution_jobs). On by
    # default; the kill switch stops new automatic runs only.
    auto_on_conversion_enabled: bool = _env_bool("ATTRIBUTION_AUTO_ON_CONVERSION_ENABLED", True)
    # Recheck the chain for the campaign actions each tenant approved
    # (journeys.measurement.web3_policy). Read-only RPC calls; default OFF.
    web3_refresh_enabled: bool = _env_bool("AETHER_WEB3_CAMPAIGN_REFRESH_ENABLED", False)


@dataclass(frozen=True)
class CampaignSourceSyncConfig:
    # Supervised loop that pulls spend from connected ad accounts on a schedule
    # and runs requested syncs (journeys.measurement.source_sync). Off by
    # default: it calls the ad platforms with tenants' stored credentials.
    enabled: bool = _env_bool("AETHER_CAMPAIGN_SOURCE_SYNC_ENABLED", False)


@dataclass(frozen=True)
class IdentityContinuityConfig:
    resolution_enabled: bool = _env_bool("IDENTITY_RESOLUTION_ENABLED", False)
    auto_merge_enabled: bool = _env_bool("IDENTITY_AUTO_MERGE_ENABLED", False)
    manual_review_enabled: bool = _env_bool("IDENTITY_MANUAL_REVIEW_ENABLED", False)
    conflict_detection_enabled: bool = _env_bool("IDENTITY_CONFLICT_DETECTION_ENABLED", False)
    split_enabled: bool = _env_bool("IDENTITY_SPLIT_ENABLED", False)
    manual_split_enabled: bool = _env_bool("IDENTITY_MANUAL_SPLIT_ENABLED", False)
    # Reserved fail-closed flag. No automatic split-candidate generator is
    # registered yet; manual split review remains a separate operator path.
    auto_split_candidates_enabled: bool = _env_bool("IDENTITY_AUTO_SPLIT_CANDIDATES_ENABLED", False)
    sdk_late_binding_enabled: bool = _env_bool("SDK_LATE_BINDING_ENABLED", False)
    anonymous_to_known_binding_enabled: bool = _env_bool("ANONYMOUS_TO_KNOWN_BINDING_ENABLED", False)
    multi_sdk_stitching_enabled: bool = _env_bool("MULTI_SDK_IDENTITY_STITCHING_ENABLED", False)
    connector_backfill_enabled: bool = _env_bool("CONNECTOR_BACKFILL_IDENTITY_RESOLUTION_ENABLED", False)
    projection_restatement_enabled: bool = _env_bool("PROJECTION_RESTATEMENT_ENABLED", False)
    campaign_restatement_enabled: bool = _env_bool("CAMPAIGN_RESTATEMENT_ENABLED", False)
    value_restatement_enabled: bool = _env_bool("VALUE_RESTATEMENT_ENABLED", False)
    explainability_enabled: bool = _env_bool("IDENTITY_EXPLAINABILITY_ENABLED", False)
    activation_dashboard_enabled: bool = _env_bool("TENANT_IDENTITY_ACTIVATION_DASHBOARD_ENABLED", False)
    # Server-issued cross-device journey handoff tokens (mobile -> web).
    journey_handoff_enabled: bool = _env_bool("JOURNEY_HANDOFF_ENABLED", False)
    # Recompile the journey of each identity that receives new canonical
    # activity (debounced per identity, process-local). Without it a journey
    # only rebuilds on identity restatement, comms, privacy, repair, a redeemed
    # handoff or an operator rebuild, so late events never reach it.
    journey_activity_rebuild_enabled: bool = _env_bool("JOURNEY_ACTIVITY_REBUILD_ENABLED", False)


@dataclass(frozen=True)
class RiskFraud360Config:
    # Risk360 / Fraud360 intelligence-projection convergence planes
    # (services/api/intelligence/risk360, services/api/intelligence/fraud360). Default OFF: flag-gated until the
    # registry rows flip to implemented and the re-cut runs the full ci-check.
    risk360_enabled: bool = _env_bool("AETHER_RISK360_ENABLED", False)
    fraud360_enabled: bool = _env_bool("AETHER_FRAUD360_ENABLED", False)


@dataclass
class Settings:
    env: Environment = Environment(_env("AETHER_ENV", "local"))
    debug: bool = _env_bool("DEBUG", False)

    # Databases
    timescaledb: TimescaleDBConfig = field(default_factory=TimescaleDBConfig)
    neptune: NeptuneConfig = field(default_factory=NeptuneConfig)
    redis: RedisConfig = field(default_factory=RedisConfig)
    dynamodb: DynamoDBConfig = field(default_factory=DynamoDBConfig)
    opensearch: OpenSearchConfig = field(default_factory=OpenSearchConfig)

    # Infrastructure
    event_bus: EventBusConfig = field(default_factory=EventBusConfig)
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    api: APIConfig = field(default_factory=APIConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)

    # Intelligence Graph
    intelligence_graph: IntelligenceGraphConfig = field(default_factory=IntelligenceGraphConfig)
    decision_outcome: DecisionOutcomeIntelligenceConfig = field(default_factory=DecisionOutcomeIntelligenceConfig)
    security_governance: SecurityGovernanceConfig = field(default_factory=SecurityGovernanceConfig)
    trust_plane: TrustPlaneConfig = field(default_factory=TrustPlaneConfig)
    route_registry: RouteRegistryConfig = field(default_factory=RouteRegistryConfig)
    kyber_workforce: KyberWorkforceConfig = field(default_factory=KyberWorkforceConfig)
    runtime: RuntimeConfig = field(default_factory=RuntimeConfig)
    consent_authority: ConsentAuthorityConfig = field(default_factory=ConsentAuthorityConfig)
    ingress_consent: IngressConsentConfig = field(default_factory=IngressConsentConfig)
    semantic: SemanticIntelligenceConfig = field(default_factory=SemanticIntelligenceConfig)
    integration_consent: IntegrationConsentConfig = field(default_factory=IntegrationConsentConfig)
    credential_platform: CredentialPlatformConfig = field(default_factory=CredentialPlatformConfig)
    ingestion_v2: IngestionV2Config = field(default_factory=IngestionV2Config)
    observation_envelope: ObservationEnvelopeConfig = field(default_factory=ObservationEnvelopeConfig)
    ingress_gateway: IngressGatewayConfig = field(default_factory=IngressGatewayConfig)
    deprecated_ingest_aliases: DeprecatedIngestAliasesConfig = field(default_factory=DeprecatedIngestAliasesConfig)
    ingest_replay: IngestReplayConfig = field(default_factory=IngestReplayConfig)
    normalization_spine: NormalizationSpineConfig = field(default_factory=NormalizationSpineConfig)
    subject_hints: SubjectHintsConfig = field(default_factory=SubjectHintsConfig)
    backend_interpretation: BackendInterpretationConfig = field(
        default_factory=BackendInterpretationConfig
    )
    ingestion_observability: IngestionObservabilityConfig = field(
        default_factory=IngestionObservabilityConfig,
    )
    sdk_version_compat: SdkVersionCompatibilityConfig = field(
        default_factory=SdkVersionCompatibilityConfig,
    )
    storage_plane: StoragePlaneConfig = field(default_factory=StoragePlaneConfig)
    quicknode: QuickNodeConfig = field(default_factory=QuickNodeConfig)
    stablecoin_intelligence: StablecoinIntelligenceConfig = field(default_factory=StablecoinIntelligenceConfig)

    # Communications Intelligence
    comms: CommsConfig = field(default_factory=CommsConfig)


    # Tenant Activation
    activation: ActivationConfig = field(default_factory=ActivationConfig)

    # Tenant Command Center (read-only aggregator)
    command_center: CommandCenterConfig = field(default_factory=CommandCenterConfig)

    # Kyber Missions
    kyber_missions: KyberMissionsConfig = field(default_factory=KyberMissionsConfig)

    # Provider Gateway
    provider_gateway: ProviderGatewayConfig = field(default_factory=ProviderGatewayConfig)

    # Model Extraction Defense
    extraction_defense: ModelExtractionDefenseConfig = field(
        default_factory=ModelExtractionDefenseConfig,
    )

    # Extraction Defense Mesh
    extraction_mesh: ExtractionMeshConfig = field(
        default_factory=ExtractionMeshConfig,
    )

    # Email
    email: EmailConfig = field(default_factory=EmailConfig)

    # Auth0 / SSO
    auth0: Auth0Config = field(default_factory=Auth0Config)

    # Stripe Billing
    stripe_billing: StripeBillingConfig = field(default_factory=StripeBillingConfig)

    # ClickHouse (CIS telemetry warehouse)
    clickhouse: ClickHouseConfig = field(default_factory=ClickHouseConfig)

    # Cognitive Integrity System
    cis: CISConfig = field(default_factory=CISConfig)

    # Data Quality / Drift / Intelligence Quality
    data_quality: DataQualityConfig = field(default_factory=DataQualityConfig)

    # Data Exchange Plane (governed tenant import/export layer; all OFF in M0)
    data_exchange: DataExchangeConfig = field(default_factory=DataExchangeConfig)

    # Rights Authority (IRRL) execution toggles — the retention deletion
    # executor stays OFF until an operator opts in explicitly.
    rights_authority: RightsAuthorityConfig = field(
        default_factory=RightsAuthorityConfig
    )

    # Reconciled Control Plane (managed-integration desired/observed reconcile;
    # all OFF in Phase 0 — no live reconcile trigger or actuator)
    reconciled_control: ReconciledControlPlaneConfig = field(
        default_factory=ReconciledControlPlaneConfig
    )

    # External billing / payment provider readiness (behind flags)
    external_billing: ExternalBillingConfig = field(default_factory=ExternalBillingConfig)

    # Inbound connector ingestion (master switch; per-tenant config gates each)
    connectors: ConnectorsConfig = field(default_factory=ConnectorsConfig)

    # Universal Provider Runtime (plugin-based providers; additive to connectors)
    provider_runtime: ProviderRuntimeConfig = field(default_factory=ProviderRuntimeConfig)

    # Olympus-owned provider corpus, Dune ingestion, data lake provenance, anti-distillation
    provider_corpus: ProviderCorpusConfig = field(default_factory=ProviderCorpusConfig)

    # OODA Suggestion Intelligence (disabled by default; execution gated separately)
    suggestions: SuggestionsConfig = field(default_factory=SuggestionsConfig)

    # Fraud Network Intelligence + Flow-of-Funds (disabled by default)
    fraud_intelligence: FraudIntelligenceConfig = field(default_factory=FraudIntelligenceConfig)
    ai_visibility: AIVisibilityConfig = field(default_factory=AIVisibilityConfig)
    work_evidence: WorkEvidenceConfig = field(default_factory=WorkEvidenceConfig)
    trading_observability: TradingObservabilityConfig = field(default_factory=TradingObservabilityConfig)
    tenant_surface_communication: TenantSurfaceCommunicationConfig = field(
        default_factory=TenantSurfaceCommunicationConfig)
    pattern_discovery: PatternDiscoveryConfig = field(default_factory=PatternDiscoveryConfig)

    # Delivery Worker (durable provider dispatch + outcome tracking)
    delivery: DeliveryConfig = field(default_factory=DeliveryConfig)

    # Agentic Intelligence observability rollout flags
    agentic_observability: AgenticObservabilityConfig = field(default_factory=AgenticObservabilityConfig)

    # Cross-role agent correlation (source roles, join rules, correlation tokens)
    agent_correlation: AgentCorrelationConfig = field(default_factory=AgentCorrelationConfig)
    agent_attribution_pause: AgentAttributionPauseConfig = field(default_factory=AgentAttributionPauseConfig)

    # Import of content-free agent session files (default OFF)
    agent_session_import: AgentSessionImportConfig = field(default_factory=AgentSessionImportConfig)
    observed_models: ObservedModelsConfig = field(default_factory=ObservedModelsConfig)
    choice360: Choice360Config = field(default_factory=Choice360Config)
    agent_city: AgentCityConfig = field(default_factory=AgentCityConfig)

    # Agentic observation ingestion through the canonical durable spine (default OFF)
    agentic_observability_ingestion: AgenticObservabilityIngestionConfig = field(
        default_factory=AgenticObservabilityIngestionConfig
    )

    # Stablecoin Intelligence rollout flags
    stablecoin_intelligence: StablecoinIntelligenceConfig = field(default_factory=StablecoinIntelligenceConfig)

    # External Agent Telemetry Plane rollout flags
    external_agent_telemetry: ExternalAgentTelemetryConfig = field(default_factory=ExternalAgentTelemetryConfig)
    device_integrity: DeviceIntegrityConfig = field(default_factory=DeviceIntegrityConfig)

    # Payment Rail Observability rollout flags
    payment_rails: PaymentRailsConfig = field(default_factory=PaymentRailsConfig)
    card_linked_payment_rails: CardLinkedPaymentRailsConfig = field(default_factory=CardLinkedPaymentRailsConfig)

    # AI Outcome Efficiency / AI Economics rollout flags
    ai_economics: AIEconomicsConfig = field(default_factory=AIEconomicsConfig)

    # Cluster Targeting Intelligence rollout flags
    targeting_intelligence: TargetingIntelligenceConfig = field(default_factory=TargetingIntelligenceConfig)

    # One-person operations rollout flags
    one_person_ops: OnePersonOpsConfig = field(default_factory=OnePersonOpsConfig)

    # Stablecoin / Derivatives / Interoperability economic-intelligence domains
    # and the universal asset registry (financial-normalization WP2/WP3).
    stablecoin: StablecoinDomainConfig = field(default_factory=StablecoinDomainConfig)
    derivatives: DerivativesIntelligenceConfig = field(default_factory=DerivativesIntelligenceConfig)
    prediction_markets: PredictionMarketConfig = field(default_factory=PredictionMarketConfig)
    interop: InteropIntelligenceConfig = field(default_factory=InteropIntelligenceConfig)
    assets: UniversalAssetRegistryConfig = field(default_factory=UniversalAssetRegistryConfig)
    valuation: ValuationConfig = field(default_factory=ValuationConfig)

    # Unified Intelligence Plane
    temporal_integrity: TemporalIntegrityConfig = field(default_factory=TemporalIntegrityConfig)
    product_intelligence: ProductIntelligenceConfig = field(default_factory=ProductIntelligenceConfig)
    context_intelligence: ContextIntelligenceConfig = field(default_factory=ContextIntelligenceConfig)
    temporal_observatory: TemporalObservatoryConfig = field(default_factory=TemporalObservatoryConfig)
    exploration: ExplorationConfig = field(default_factory=ExplorationConfig)
    continuation: ContinuationConfig = field(default_factory=ContinuationConfig)
    client_sync: ClientSyncConfig = field(default_factory=ClientSyncConfig)
    mobile: MobileConfig = field(default_factory=MobileConfig)
    comparison: ComparisonConfig = field(default_factory=ComparisonConfig)
    risk_fraud_360: RiskFraud360Config = field(default_factory=RiskFraud360Config)

    # Identity Continuity runtime (blueprint §15)
    identity_continuity: IdentityContinuityConfig = field(default_factory=IdentityContinuityConfig)
    campaign_source_sync: CampaignSourceSyncConfig = field(default_factory=CampaignSourceSyncConfig)
    measurement_attribution: MeasurementAttributionConfig = field(default_factory=MeasurementAttributionConfig)

    # Social360 + Relationship Fidelity product-surface rollout flags
    social360: Social360Config = field(default_factory=Social360Config)

    def __post_init__(self):
        _is_non_local = self.env != Environment.LOCAL
        _is_prod = self.env == Environment.PRODUCTION

        # A lane is an overlay, never a replacement deployment profile or a
        # second state namespace. Keep this validation in the backend as well
        # as in Terraform/workflows so a hand-launched task cannot boot with a
        # profile/lane combination the reviewed path would reject.
        if self.runtime.deployment_lane not in ("full", "pilot"):
            raise RuntimeError(
                "DEPLOYMENT_LANE must be full or pilot "
                f"(got: {self.runtime.deployment_lane!r})"
            )
        if self.runtime.deployment_lane == "pilot" and not (
            self.env == Environment.STAGING
            and self.runtime.deployment_profile == "staging"
        ):
            raise RuntimeError(
                "DEPLOYMENT_LANE=pilot requires AETHER_ENV=staging and "
                "DEPLOYMENT_PROFILE=staging"
            )

        # ── Pricing option ────────────────────────────────────────────────────
        if self.rate_limit.pricing_option not in ("A", "B", "C"):
            raise RuntimeError(
                f"PRICING_OPTION must be one of A, B, C "
                f"(got: {self.rate_limit.pricing_option!r})"
            )

        # ── Unified-platform mode flags ──────────────────────────────────────
        if self.temporal_integrity.enforcement_mode not in ("off", "shadow", "warn", "enforce"):
            raise RuntimeError(
                "AETHER_TEMPORAL_ENFORCEMENT_MODE must be one of off, shadow, warn, enforce "
                f"(got: {self.temporal_integrity.enforcement_mode!r})"
            )
        if self.temporal_observatory.mutation_gateway_mode not in ("off", "shadow", "enforce"):
            raise RuntimeError(
                "AETHER_MUTATION_GATEWAY_MODE must be one of off, shadow, enforce "
                f"(got: {self.temporal_observatory.mutation_gateway_mode!r})"
            )

        # ── Social360 / relationship-fidelity mode ladder (blueprint §121-122) ──
        if self.social360.relationship_fidelity_mode not in ("off", "shadow", "warn", "enforce"):
            raise RuntimeError(
                "AETHER_RELATIONSHIP_FIDELITY_MODE must be one of off, shadow, warn, enforce "
                f"(got: {self.social360.relationship_fidelity_mode!r})"
            )

        # ── Interop flag coherence ────────────────────────────────────────────
        # A provider-specific adapter flag without the adapter framework flag is
        # a misconfiguration: the adapter could never be mounted.
        if self.interop.layerzero_enabled and not self.interop.adapters_enabled:
            raise RuntimeError(
                "AETHER_INTEROP_LAYERZERO_ENABLED requires "
                "AETHER_INTEROP_ADAPTERS_ENABLED=true"
            )

        # ── JWT secret ────────────────────────────────────────────────────────
        if _is_non_local and self.auth.jwt_secret == "change-me-in-production":
            raise RuntimeError(
                "JWT_SECRET must be set in non-local environments. "
                "Generate one with: python scripts/generate_secrets.py"
            )

        # ── First-admin bootstrap ────────────────────────────────────────────
        # This escape hatch is intentionally narrow: it can only be enabled in
        # staging, and both the operator token and allowlisted address must be
        # present.  Production must never boot with this path enabled.
        bootstrap = self.trust_plane
        if bootstrap.first_admin_bootstrap_enabled:
            if self.env != Environment.STAGING:
                raise RuntimeError(
                    "FIRST_ADMIN_BOOTSTRAP_ENABLED is only permitted in staging"
                )
            if len(bootstrap.first_admin_bootstrap_token) < 32:
                raise RuntimeError(
                    "FIRST_ADMIN_BOOTSTRAP_TOKEN must be at least 32 characters"
                )
            if not bootstrap.first_admin_bootstrap_email.strip():
                raise RuntimeError(
                    "FIRST_ADMIN_BOOTSTRAP_EMAIL must be set when first-admin bootstrap is enabled"
                )

        # ── Database URL ──────────────────────────────────────────────────────
        if _is_non_local and not _env("DATABASE_URL"):
            raise RuntimeError(
                "DATABASE_URL must be set in non-local environments. "
                "Example: postgresql://aether:pass@db:5432/aether"
            )

        # Route policy is a runtime boundary, not just a registry coverage
        # check.  Staging/production may never boot in observe-only mode.
        # Dev/integration keep explicit flag control: default dev configs run
        # observe-only, so the mandatory check applies to deploy targets only.
        _is_deploy_target = self.env in (Environment.STAGING, Environment.PRODUCTION)
        if _is_deploy_target and not (
            self.route_registry.policy_enforcement_enabled
            and self.route_registry.route_registry_enforced
            and self.route_registry.kyber_operator_gate_enforced
        ):
            raise RuntimeError(
                "ROUTE_POLICY_ENFORCEMENT_REQUIRED: POLICY_ENFORCEMENT_ENABLED, "
                "ROUTE_REGISTRY_ENFORCED, and KYBER_OPERATOR_GATE_ENFORCED must be true"
            )

        # ── Kyber workforce identity plane ────────────────────────────────────
        # Mirrors the route-policy precedent above: the workforce plane is a
        # runtime boundary, so a deploy target may never boot with it disabled,
        # in observe mode, without step-up, with legacy operator identity
        # still accepted alongside it, with the founder bootstrap path open, or
        # with its SSO / WebAuthn anchors unset. Dev/integration keep explicit
        # flag control.
        kw = self.kyber_workforce
        if _is_deploy_target and self.runtime.deployment_lane == "pilot":
            # The pilot is still a full Aether backend/runtime deployment, but
            # it is intentionally not a Kyber operator deployment. Keep the
            # flags explicit and fail closed if a task definition accidentally
            # re-enables the workforce plane or its bootstrap escape hatch.
            _pilot_kyber_problems: list[str] = []
            if kw.workforce_identity_enabled:
                _pilot_kyber_problems.append(
                    "KYBER_WORKFORCE_IDENTITY_ENABLED must be false in pilot lane"
                )
            for _name, _value in (
                ("KYBER_DEVICE_TRUST_REQUIRED", kw.device_trust_required),
                ("KYBER_BACKEND_AUTHZ_ENFORCED", kw.backend_authz_enforced),
                ("KYBER_SCOPE_V2_ENABLED", kw.scope_v2_enabled),
                ("KYBER_STEP_UP_REQUIRED", kw.step_up_required),
            ):
                if _value:
                    _pilot_kyber_problems.append(f"{_name} must be false in pilot lane")
            if kw.legacy_operator_identity_allowed:
                _pilot_kyber_problems.append(
                    "KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED must be false in pilot lane"
                )
            if kw.bootstrap_enabled:
                _pilot_kyber_problems.append(
                    "KYBER_BOOTSTRAP_ENABLED must be false in pilot lane"
                )
            if _pilot_kyber_problems:
                raise RuntimeError(
                    "KYBER_WORKFORCE_DEFERRED_IN_PILOT: "
                    + "; ".join(_pilot_kyber_problems)
                )
        elif _is_deploy_target:
            _kyber_problems: list[str] = []
            if not kw.workforce_identity_enabled:
                _kyber_problems.append("KYBER_WORKFORCE_IDENTITY_ENABLED must be true")
            if not kw.backend_authz_enforced:
                _kyber_problems.append("KYBER_BACKEND_AUTHZ_ENFORCED must be true")
            # Device trust is optional (identity-approved Kyber: an invited
            # Google Workspace identity with Workspace 2-Step Verification may
            # sign in from any device). Step-up stays mandatory: without a
            # device gate it is what stands before high-disclosure and
            # high-impact actions, satisfied by a fresh Google re-authentication.
            if not kw.step_up_required:
                _kyber_problems.append("KYBER_STEP_UP_REQUIRED must be true")
            if kw.legacy_operator_identity_allowed and kw.workforce_identity_enabled:
                _kyber_problems.append(
                    "KYBER_LEGACY_OPERATOR_IDENTITY_ALLOWED must be false when "
                    "workforce identity is enabled"
                )
            if kw.bootstrap_enabled:
                _kyber_problems.append("KYBER_BOOTSTRAP_ENABLED must be false")
            if kw.workforce_identity_enabled:
                for _var, _value in (
                    ("KYBER_GOOGLE_CLIENT_ID", kw.google_client_id),
                    ("KYBER_GOOGLE_CLIENT_SECRET", kw.google_client_secret),
                    ("KYBER_GOOGLE_REDIRECT_URI", kw.google_redirect_uri),
                    ("KYBER_GOOGLE_HOSTED_DOMAIN", kw.google_hosted_domain),
                    ("KYBER_WEBAUTHN_RP_ID", kw.webauthn_rp_id),
                    ("KYBER_WEBAUTHN_ORIGIN", kw.webauthn_origin),
                ):
                    if not _value:
                        _kyber_problems.append(f"{_var} must be set")
            if _kyber_problems:
                raise RuntimeError(
                    "KYBER_WORKFORCE_ENFORCEMENT_REQUIRED: " + "; ".join(_kyber_problems)
                )

        # ── BYOK encryption key ────────────────────────────────────────────────
        # Required in production so the BYOK vault is always encrypted at rest,
        # regardless of whether the Provider Gateway is explicitly enabled.
        if _is_prod and not self.provider_gateway.encryption_key:
            raise RuntimeError(
                "BYOK_ENCRYPTION_KEY (BYOK vault key) must be set in production. "
                "Generate one with: python scripts/generate_secrets.py"
            )

        # ── Provider Gateway encryption key ───────────────────────────────────
        if (
            self.provider_gateway.enabled
            and _is_non_local
            and not self.provider_gateway.encryption_key
        ):
            raise RuntimeError(
                "BYOK_ENCRYPTION_KEY must be set when "
                "Provider Gateway is enabled in non-local environments"
            )

        # ── Extraction defense secrets ────────────────────────────────────────
        # Guard unconditionally in non-local environments: a misconfigured
        # deployment with extraction defense disabled still has the secrets in
        # the codebase, and enabling it later without rotating secrets is silently
        # broken. Fail at startup so the mistake is caught before it matters.
        if (
            _is_non_local
            and self.extraction_defense.watermark_secret_key
            == "aether-wm-default-change-me"
        ):
            raise RuntimeError(
                "WATERMARK_SECRET_KEY must be set to a non-default value in "
                "non-local environments"
            )
        if (
            _is_non_local
            and self.extraction_defense.canary_secret_seed
            == "aether-canary-seed-change-me"
        ):
            raise RuntimeError(
                "CANARY_SECRET_SEED must be set to a non-default value in "
                "non-local environments"
            )

        # ── Extraction Mesh canary seed ──────────────────────────────────────
        if (
            _is_non_local
            and self.extraction_mesh.canary_secret_seed
            == "aether-mesh-canary-seed"
        ):
            raise RuntimeError(
                "EXTRACTION_CANARY_SEED must be set to a non-default value in "
                "non-local environments"
            )

        # ── SDK Config signing secret ─────────────────────────────────────────
        import os as _os
        _sdk_secret = _os.getenv("SDK_CONFIG_SECRET", "default-dev-secret-change-in-production")
        if _is_non_local and _sdk_secret == "default-dev-secret-change-in-production":
            raise RuntimeError(
                "SDK_CONFIG_SECRET must be set to a non-default value in "
                "non-local environments"
            )

        # ── Neptune ──────────────────────────────────────────────────────────
        # Neptune requires AWS infrastructure. In non-local envs where the
        # endpoint is still the placeholder "localhost", emit a clear warning so
        # operators know graph-layer features will be disabled.
        if _is_non_local and self.neptune.endpoint in ("localhost", ""):
            import logging as _logging
            _logging.getLogger("aether.settings").warning(
                "NEPTUNE_ENDPOINT is not configured (still 'localhost'). "
                "Graph intelligence features (H2H/H2A/A2H/A2A) will be "
                "unavailable until AWS Neptune is provisioned and "
                "NEPTUNE_ENDPOINT is set."
            )

        # ── Stripe Billing: required vars in non-local when enabled ───────────
        if self.stripe_billing.enabled and _is_non_local:
            sb = self.stripe_billing
            missing: list[str] = []
            if not sb.secret_key:
                missing.append("STRIPE_SECRET_KEY")
            if not sb.webhook_secret:
                missing.append("STRIPE_WEBHOOK_SECRET")
            price_fields = (
                ("STRIPE_PRICE_ALPHA", sb.price_alpha),
                ("STRIPE_PRICE_BETA", sb.price_beta),
                ("STRIPE_PRICE_GAMMA", sb.price_gamma),
                ("STRIPE_PRICE_DELTA", sb.price_delta),
            )
            # Epsilon, Omicron, and Omega are contract tiers. They are not
            # self-service Checkout products and remain optional operator-side
            # mappings; the pilot lane's paid path is Alpha through Delta.
            for field_name, price_id in price_fields:
                if not price_id:
                    missing.append(field_name)
                elif not re.fullmatch(r"price_[A-Za-z0-9]+", price_id):
                    missing.append(f"{field_name} (must match price_...)")
            for field_name, price_id in (
                ("STRIPE_PRICE_BETA_ANNUAL", sb.price_beta_annual),
                ("STRIPE_PRICE_GAMMA_ANNUAL", sb.price_gamma_annual),
                ("STRIPE_PRICE_DELTA_ANNUAL", sb.price_delta_annual),
            ):
                if price_id and not re.fullmatch(r"price_[A-Za-z0-9]+", price_id):
                    missing.append(f"{field_name} (must match price_...)")
            if not sb.checkout_success_url:
                missing.append("STRIPE_CHECKOUT_SUCCESS_URL")
            if not sb.checkout_cancel_url:
                missing.append("STRIPE_CHECKOUT_CANCEL_URL")
            if not sb.portal_return_url:
                missing.append("STRIPE_PORTAL_RETURN_URL")
            if missing:
                raise RuntimeError(
                    "Stripe Billing is enabled but required env vars are missing "
                    f"in non-local environment: {', '.join(missing)}"
                )

        # ── Stripe mode must match the environment (sandbox vs live) ──────────
        _stripe_mode_error = stripe_key_mode_error(self.env, self.stripe_billing.secret_key)
        if _stripe_mode_error:
            raise RuntimeError(_stripe_mode_error)

        # ── Runtime role (PR 4) ───────────────────────────────────────────────
        # AETHER_ROLE must name a known role in every environment. In
        # staging/production the single-process "all" role is rejected: those
        # deployments must run an explicit role so the API process does not start
        # every worker/consumer/cron in-request. Local/dev keep "all" as the
        # default single-process convenience.
        if self.runtime.aether_role not in RUNTIME_ROLES:
            raise RuntimeError(
                f"AETHER_ROLE={self.runtime.aether_role!r} is not a valid role. "
                f"Valid roles: {', '.join(sorted(RUNTIME_ROLES))}"
            )
        if _is_non_local and self.runtime.aether_role == "all":
            raise RuntimeError(
                "AETHER_ROLE=all is not allowed in staging/production. Run an "
                "explicit role (api or a worker role) so the API process no "
                "longer starts every worker. See docs/architecture/BACKEND-EXECUTION-MODEL.md."
            )

        # ── Backend selectors (PR 4) ──────────────────────────────────────────
        # In-memory cache/database backends are a local-only convenience; a
        # memory backend is never a correctness source in production. Reject
        # them there so a mis-scaled deployment fails fast at startup.
        if _is_prod:
            _memory_backends = [
                name
                for name, value in (
                    ("CACHE_BACKEND", self.runtime.cache_backend),
                    ("DATABASE_BACKEND", self.runtime.database_backend),
                )
                if value == "memory"
            ]
            if _memory_backends:
                raise RuntimeError(
                    "In-memory backends are not allowed in production: "
                    f"{', '.join(_memory_backends)}=memory. Configure a durable "
                    "backend (e.g. redis/postgres). See "
                    "docs/architecture/BACKEND-EXECUTION-MODEL.md."
                )

    @property
    def is_production(self) -> bool:
        return self.env == Environment.PRODUCTION

    @property
    def log_level(self) -> str:
        return {
            Environment.LOCAL: "DEBUG",
            Environment.DEV: "DEBUG",
            Environment.INTEGRATION: "INFO",
            Environment.STAGING: "INFO",
            Environment.PRODUCTION: "WARNING",
        }.get(self.env, "INFO")


# Singleton
settings = Settings()


def get_settings() -> Settings:
    """Accessor for the settings singleton (used by dependency-style imports)."""
    return settings
