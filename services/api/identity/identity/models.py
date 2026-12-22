"""Internal domain models for the identity resolution subsystem."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class IdentitySignalType(str, Enum):
    USER_ID = "user_id"
    ANONYMOUS_ID = "anonymous_id"
    SESSION_ID = "session_id"
    DEVICE_FINGERPRINT = "device_fingerprint"
    EMAIL_HASH = "email_hash"
    PHONE_HASH = "phone_hash"
    EXTERNAL_ID = "external_id"
    WALLET_ADDRESS = "wallet_address"
    WALLET_SIGNATURE_VERIFIED = "wallet_signature_verified"
    EMAIL_OWNERSHIP_VERIFIED = "email_ownership_verified"
    AGENT_ID = "agent_id"
    ORG_ID = "org_id"
    CAMPAIGN_ID = "campaign_id"
    JOURNEY_ID = "journey_id"
    COMMERCE_CUSTOMER_ID = "commerce_customer_id"
    PAYMENT_CUSTOMER_ID = "payment_customer_id"
    ACCOUNT_ID = "account_id"
    INSTALLATION_ID = "installation_id"
    BROWSER_ID = "browser_id"
    MOBILE_INSTALL_ID = "mobile_install_id"


class ConfidenceTier(str, Enum):
    BLOCKED = "blocked"
    WEAK = "weak"
    PROBABLE = "probable"
    STRONG = "strong"
    DETERMINISTIC = "deterministic"


class MergeDecision(str, Enum):
    CREATE = "create"
    LINK = "link"
    MERGE = "merge"
    CANDIDATE = "candidate"
    REJECT = "reject"
    NOOP = "noop"
    BLOCKED = "blocked"


class EntityType(str, Enum):
    HUMAN = "human"
    ANONYMOUS_VISITOR = "anonymous_visitor"
    DEVICE = "device"
    SESSION = "session"
    WALLET = "wallet"
    AGENT = "agent"
    ORGANIZATION = "organization"
    ACCOUNT = "account"
    CAMPAIGN = "campaign"
    JOURNEY = "journey"
    COMMERCE_CUSTOMER = "commerce_customer"
    PAYMENT_CUSTOMER = "payment_customer"


class EdgeType(str, Enum):
    SAME_AS = "same_as"
    OBSERVED_AS = "observed_as"
    LOGGED_IN_AS = "logged_in_as"
    USES_DEVICE = "uses_device"
    OWNS_WALLET = "owns_wallet"
    CONTROLS_WALLET = "controls_wallet"
    DELEGATES_TO_AGENT = "delegates_to_agent"
    AGENT_ACTS_FOR = "agent_acts_for"
    BELONGS_TO_ORG = "belongs_to_org"
    CAME_FROM_CAMPAIGN = "came_from_campaign"
    PARTICIPATED_IN_JOURNEY = "participated_in_journey"
    CONVERTED_AFTER_TOUCH = "converted_after_touch"


class ConflictStatus(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class SubjectStatus(str, Enum):
    ACTIVE = "active"
    MERGED = "merged"
    SPLIT = "split"


# ── Identity assurance / verification enums ─────────────────────────────────────

class VerificationMethod(str, Enum):
    EMAIL_OTP = "email_otp"
    EMAIL_MAGIC_LINK = "email_magic_link"
    OIDC_VERIFIED_CLAIM = "oidc_verified_claim"
    SSO_VERIFIED_CLAIM = "sso_verified_claim"
    WALLET_SIGNATURE = "wallet_signature"
    TRUSTED_PROVIDER = "trusted_provider"


class VerificationChallengeState(str, Enum):
    ISSUED = "issued"
    VALIDATED = "validated"
    CONSUMED = "consumed"
    EXPIRED = "expired"
    REVOKED = "revoked"
    LOCKED = "locked"


class VerificationEvidenceType(str, Enum):
    EMAIL_OWNERSHIP_VERIFIED = "email_ownership_verified"
    WALLET_OWNERSHIP_VERIFIED = "wallet_ownership_verified"
    PHONE_OWNERSHIP_VERIFIED = "phone_ownership_verified"


class VerificationEvidenceStatus(str, Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class VerificationPurpose(str, Enum):
    IDENTITY_VERIFICATION = "identity_verification"


class AssuranceLevel(str, Enum):
    VERIFIED = "verified"
    AUTHORITATIVE = "authoritative"


# ── Identity continuity enums (blueprint §5) ──────────────────────────────────────

class ConfidenceBand(str, Enum):
    """Confidence band from blueprint §8.2 — drives merge action."""
    VERY_HIGH = "very_high"    # >= 0.97 — auto-merge if no veto
    HIGH = "high"              # 0.90 - 0.969 — auto-merge for deterministic evidence
    MEDIUM = "medium"          # 0.70 - 0.899 — manual review
    LOW = "low"                # 0.30 - 0.699 — provisional / association only
    BLOCKED = "blocked"        # any veto — no merge


class DecisionType(str, Enum):
    """Identity decision type from blueprint §5.6."""
    AUTO_RESOLVE = "auto_resolve"
    AUTO_MERGE = "auto_merge"
    MANUAL_MERGE = "manual_merge"
    BLOCK_MERGE = "block_merge"
    REVIEW_REQUIRED = "review_required"
    CREATE_PROVISIONAL = "create_provisional"
    SPLIT_CANDIDATE = "split_candidate"
    MANUAL_SPLIT = "manual_split"
    AUTO_SPLIT = "auto_split"
    SUPPRESS = "suppress"
    DELETE = "delete"


class VetoType(str, Enum):
    """Hard veto types from blueprint §8.3."""
    CROSS_TENANT = "cross_tenant"
    DELETED_SUPPRESSED_IDENTITY = "deleted_suppressed_identity"
    REVOKED_CONSENT = "revoked_consent"
    ENTITY_TYPE_MISMATCH = "entity_type_mismatch"
    AGENT_PERSON_MERGE_ATTEMPT = "agent_person_merge_attempt"
    ACCOUNT_PERSON_MERGE_ATTEMPT = "account_person_merge_attempt"
    CONFLICTING_VERIFIED_EMAIL = "conflicting_verified_email"
    CONFLICTING_AUTHENTICATED_USER = "conflicting_authenticated_user"
    SHARED_DEVICE = "shared_device"
    SHARED_INBOX = "shared_inbox"
    PROVIDER_NAMESPACE_COLLISION = "provider_namespace_collision"
    SIMULTANEOUS_CONTRADICTORY_SESSIONS = "simultaneous_contradictory_sessions"
    MANUAL_DO_NOT_MERGE = "manual_do_not_merge"
    CANDIDATE_STATE_UNAVAILABLE = "candidate_state_unavailable"


class ProjectionType(str, Enum):
    """Projection types from blueprint §11.1."""
    PROFILE_360 = "profile_360"
    JOURNEY = "journey"
    CAMPAIGN_360 = "campaign_360"
    COMMUNICATIONS_360 = "communications_360"
    VALUE = "value"
    SIGNALS = "signals"
    SYNDICATES = "syndicates"
    AGENT_360 = "agent_360"
    EXECUTION_360 = "execution_360"
    ACCOUNT_360 = "account_360"


# ── Reason codes ──────────────────────────────────────────────────────────────

REASON_SAME_USER_ID = "same_user_id"
REASON_SAME_EXTERNAL_ID = "same_external_id"
REASON_SAME_VERIFIED_WALLET = "same_verified_wallet"
REASON_SAME_EMAIL_HASH = "same_email_hash"
REASON_SAME_PHONE_HASH = "same_phone_hash"
REASON_SAME_ANONYMOUS_ID = "same_anonymous_id"
REASON_SAME_SESSION_ID = "same_session_id"
REASON_SAME_DEVICE_INSTALL = "same_device_install"
REASON_SAME_CAMPAIGN_PATH = "same_campaign_path"
REASON_SAME_JOURNEY_PATH = "same_journey_path"
REASON_SAME_AGENT_DELEGATION = "same_agent_delegation"
REASON_SAME_ORG_ACCOUNT = "same_org_account"
REASON_CONSENT_ALLOWS_LINK = "consent_allows_link"
REASON_CONSENT_BLOCKS_LINK = "consent_blocks_link"
REASON_CROSS_TENANT_BLOCKED = "cross_tenant_blocked"
REASON_FINGERPRINT_ONLY_BLOCKED = "fingerprint_only_blocked"
REASON_INSUFFICIENT_EVIDENCE = "insufficient_evidence"
REASON_CONFLICTING_ALIAS = "conflicting_alias"
REASON_REVOKED_ALIAS = "revoked_alias"
REASON_MANUAL_OPERATOR_MERGE = "manual_operator_merge"
REASON_MANUAL_OPERATOR_SPLIT = "manual_operator_split"
REASON_NEW_ENTITY = "new_entity"
# ── Fragment-aware identity repair (typed split rejections + markers) ──────────
REASON_FRAGMENT_SPLIT = "fragment_split"
REASON_CAMPAIGN_ONLY_SAMENESS_BLOCKED = "campaign_only_sameness_blocked"
REASON_CROSS_TENANT_FRAGMENT_BLOCKED = "cross_tenant_fragment_blocked"
REASON_IDENTITY_CYCLE_BLOCKED = "identity_cycle_detected"
# ── Identity assurance / verification reason codes ─────────────────────────────
REASON_SAME_VERIFIED_EMAIL = "same_verified_email"
REASON_VERIFIED_EMAIL_EVIDENCE = "verified_email_evidence"
REASON_VERIFIED_WALLET_EVIDENCE = "verified_wallet_evidence"
REASON_VERIFICATION_EVIDENCE_REVOKED = "verification_evidence_revoked"
REASON_VERIFICATION_EVIDENCE_EXPIRED = "verification_evidence_expired"
REASON_UNTRUSTED_VERIFICATION_ISSUER = "untrusted_verification_issuer"
REASON_CONFLICTING_VERIFIED_IDENTIFIER = "conflicting_verified_identifier"
REASON_VERIFICATION_CONSENT_BLOCKED = "verification_consent_blocked"
REASON_RESOLUTION_REPLAY = "resolution_replay"


# ── Domain model dataclasses ──────────────────────────────────────────────────

@dataclass
class IdentitySignal:
    type: IdentitySignalType
    value: str
    normalized_value_hash: Optional[str] = None
    confidence_hint: float = 1.0
    source: str = ""
    observed_at: str = ""
    source_event_id: str = ""
    source_platform: str = ""
    source_sdk: str = ""
    consent_snapshot: Optional[dict] = None
    # Wallet identity must be hashed in its chain namespace so equal-looking
    # addresses on unrelated chains cannot collide and case-sensitive chains
    # retain their canonical representation.
    chain_namespace: str = ""


@dataclass
class IdentitySubject:
    id: str
    tenant_id: str
    canonical_entity_id: str
    entity_type: EntityType
    status: SubjectStatus = SubjectStatus.ACTIVE
    # When status == MERGED, the surviving canonical entity this subject was
    # merged into. Read by the survivor-redirect resolver so a lookup of a
    # merged (secondary) entity id follows the tombstone to the survivor.
    merged_into_entity_id: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""
    first_seen_at: str = ""
    last_seen_at: str = ""
    metadata: dict = field(default_factory=dict)


@dataclass
class IdentityAlias:
    id: str
    tenant_id: str
    canonical_entity_id: str
    alias_type: IdentitySignalType
    alias_value_hash: str
    alias_display_value_redacted: str = ""
    source: str = ""
    source_event_id: str = ""
    source_platform: str = ""
    confidence: float = 1.0
    confidence_tier: ConfidenceTier = ConfidenceTier.DETERMINISTIC
    consent_snapshot: Optional[dict] = None
    first_seen_at: str = ""
    last_seen_at: str = ""
    revoked_at: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class IdentitySignalObservation:
    id: str
    tenant_id: str
    source_event_id: str
    source_platform: str
    source_sdk: str
    signal_type: IdentitySignalType
    signal_value_hash: str
    raw_value_redacted: str = ""
    observed_at: str = ""
    consent_snapshot: Optional[dict] = None
    context: dict = field(default_factory=dict)
    created_at: str = ""


@dataclass
class IdentityCluster:
    id: str
    tenant_id: str
    canonical_entity_id: str
    cluster_version: int = 1
    status: str = "active"
    confidence: float = 1.0
    reason_codes: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


@dataclass
class IdentityEdge:
    id: str
    tenant_id: str
    source_entity_id: str
    target_entity_id: str
    edge_type: EdgeType
    confidence: float = 1.0
    confidence_tier: ConfidenceTier = ConfidenceTier.DETERMINISTIC
    reason_codes: list[str] = field(default_factory=list)
    source_event_ids: list[str] = field(default_factory=list)
    consent_snapshot: Optional[dict] = None
    created_at: str = ""
    revoked_at: Optional[str] = None


@dataclass
class IdentityResolutionDecision:
    tenant_id: str
    canonical_entity_id: str
    decision: MergeDecision
    confidence: float
    confidence_tier: ConfidenceTier
    reason_codes: list[str]
    linked_aliases: list[str] = field(default_factory=list)
    candidate_entity_ids: list[str] = field(default_factory=list)
    conflict_id: Optional[str] = None
    source_event_ids: list[str] = field(default_factory=list)
    graph_edges_written: list[str] = field(default_factory=list)
    blocked_reason: Optional[str] = None
    audit_id: Optional[str] = None
    is_new_entity: bool = False
    resolution_revision_before: Optional[int] = None
    resolution_revision_after: Optional[int] = None
    restatement_status: str = "not_required"
    restatement_job_id: Optional[str] = None
    restatement_error: Optional[str] = None
    policy_version: str = "1.0.0"
    # True only when the resolved subject is a person (no agent or org
    # identifier among the decision's signals). Gates the person-vertex
    # projection so agents and organizations never get an Entity vertex.
    subject_is_human: bool = False


@dataclass
class IdentityMergeEvent:
    id: str
    tenant_id: str
    from_entity_id: str
    into_entity_id: str
    resulting_entity_id: str
    confidence: float
    confidence_tier: ConfidenceTier
    reason_codes: list[str]
    source_event_ids: list[str]
    actor_type: str
    actor_id: str
    created_at: str


@dataclass
class IdentitySplitEvent:
    id: str
    tenant_id: str
    original_entity_id: str
    resulting_entity_ids: list[str]
    reason: str
    actor_type: str
    actor_id: str
    source_merge_event_id: Optional[str]
    created_at: str


@dataclass
class IdentityConflict:
    id: str
    tenant_id: str
    candidate_entity_ids: list[str]
    candidate_aliases: list[dict]
    conflict_type: str
    confidence: float
    reason_codes: list[str]
    status: ConflictStatus = ConflictStatus.OPEN
    created_at: str = ""
    resolved_at: Optional[str] = None
    resolved_by: Optional[str] = None


@dataclass
class IdentityResolutionAuditRecord:
    id: str
    tenant_id: str
    decision: str
    canonical_entity_id: str
    candidate_entity_ids: list[str]
    confidence: float
    confidence_tier: ConfidenceTier
    reason_codes: list[str]
    source_event_ids: list[str]
    policy_result: str
    consent_snapshot: Optional[dict]
    created_at: str



# ── Identity continuity dataclasses (blueprint §5) ──────────────────────────────

@dataclass
class IdentityEvidenceSummary:
    """A summary of one piece of evidence for/against a decision."""
    evidence_type: str
    description: str
    source: str = ""
    confidence_contribution: float = 0.0


@dataclass
class IdentityVeto:
    """A hard veto that blocks auto-merge (blueprint §8.3)."""
    veto_type: VetoType
    reason: str
    severity: str = "blocked"
    details: dict = field(default_factory=dict)


@dataclass
class SourceIdentityRecord:
    """Source-scoped identity (blueprint §5.2)."""
    id: str
    tenant_id: str
    source_system_id: str
    source_kind: str
    source_namespace: str
    external_id: Optional[str] = None
    anonymous_id: Optional[str] = None
    user_id: Optional[str] = None
    device_id: Optional[str] = None
    installation_id: Optional[str] = None
    session_id: Optional[str] = None
    account_id: Optional[str] = None
    agent_id: Optional[str] = None
    runtime_id: Optional[str] = None
    source_record_id: Optional[str] = None
    canonical_entity_id: Optional[str] = None
    status: str = "unresolved"
    first_seen_at: str = ""
    last_seen_at: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass
class IdentityClaimRecord:
    """Identity claim evidence (blueprint §5.3)."""
    id: str
    tenant_id: str
    source_identity_id: str
    claim_type: str
    normalized_value: str
    source_record_id: Optional[str] = None
    import_id: Optional[str] = None
    import_commit_id: Optional[str] = None
    raw_value: Optional[str] = None
    verification_status: str = "unknown"
    confidence_hint: Optional[float] = None
    occurred_at: Optional[str] = None
    ingested_at: str = ""
    expires_at: Optional[str] = None
    pii_classification: str = "none"
    status: str = "active"
    created_at: str = ""
    updated_at: str = ""


@dataclass
class CanonicalEntityRecord:
    """Canonical profile target (blueprint §5.4)."""
    id: str
    tenant_id: str
    entity_type: str = "person"
    status: str = "active"
    current_identity_graph_version: str = ""
    created_from: str = "import"
    created_at: str = ""
    updated_at: str = ""


@dataclass
class IdentityEdgeRecord:
    """Identity graph edge (blueprint §5.5)."""
    id: str
    tenant_id: str
    from_type: str
    from_id: str
    to_type: str
    to_id: str
    edge_type: str
    confidence: float = 0.0
    decision_id: str = ""
    graph_version: str = ""
    effective_from: str = ""
    effective_to: Optional[str] = None
    status: str = "active"
    created_at: str = ""


@dataclass
class IdentityDecisionRecord:
    """Auditable identity decision (blueprint §5.6)."""
    id: str
    tenant_id: str
    decision_type: DecisionType
    candidate_source_identity_ids: list = field(default_factory=list)
    candidate_canonical_entity_ids: list = field(default_factory=list)
    selected_canonical_entity_id: Optional[str] = None
    confidence: float = 0.0
    confidence_band: ConfidenceBand = ConfidenceBand.LOW
    positive_evidence: list = field(default_factory=list)
    negative_evidence: list = field(default_factory=list)
    vetoes: list = field(default_factory=list)
    policy_version: str = ""
    graph_version_before: Optional[str] = None
    graph_version_after: Optional[str] = None
    explanation: str = ""
    decided_by: str = "system"
    decided_at: str = ""
    resolution_revision_before: Optional[int] = None
    resolution_revision_after: Optional[int] = None


@dataclass
class IdentityConflictRecord:
    """Identity conflict (blueprint §5.7)."""
    id: str
    tenant_id: str
    conflict_type: str
    involved_source_identity_ids: list = field(default_factory=list)
    involved_canonical_entity_ids: list = field(default_factory=list)
    severity: str = "low"
    recommended_action: str = "review"
    status: str = "open"
    created_at: str = ""
    resolved_at: Optional[str] = None


@dataclass
class IdentityGraphVersionRecord:
    """Identity graph version (blueprint §5.8)."""
    id: str
    tenant_id: str
    previous_version_id: Optional[str] = None
    version_number: int = 1
    reason: str = "initial_import"
    decision_ids: list = field(default_factory=list)
    created_at: str = ""


@dataclass
class ProjectionRestatementJobRecord:
    """Projection restatement job (blueprint §5.9)."""
    id: str
    tenant_id: str
    trigger_decision_id: str = ""
    graph_version_before: str = ""
    graph_version_after: str = ""
    affected_canonical_entity_ids: list = field(default_factory=list)
    projections: list = field(default_factory=list)
    status: str = "queued"
    error: Optional[str] = None
    created_at: str = ""
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    resolution_revision_before: Optional[int] = None
    resolution_revision_after: Optional[int] = None

# ── Identity assurance / verification records ──────────────────────────────────

@dataclass
class VerificationChallenge:
    """A single-use ownership-verification challenge (OTP / magic link).

    The raw secret is never stored — only ``secret_digest`` (an HMAC of the
    OTP/token under the verification-token key domain). ``source_context`` holds
    PII-safe provenance only.
    """

    id: str
    tenant_id: str
    identifier_type: str          # e.g. "email"
    identifier_hash: str
    method: str                   # VerificationMethod value
    purpose: str = "identity_verification"
    secret_digest: str = ""       # HMAC digest of the OTP/token; never the raw secret
    state: str = "issued"         # VerificationChallengeState value
    subject_hint_id: Optional[str] = None
    issued_at: str = ""
    expires_at: str = ""
    validated_at: Optional[str] = None
    consumed_at: Optional[str] = None
    attempt_count: int = 0
    max_attempts: int = 5
    source_context: dict = field(default_factory=dict)   # PII-safe provenance only
    created_at: str = ""
    updated_at: str = ""

    def to_record(self) -> dict[str, Any]:
        """Serialize to a JSONB-friendly persistence record."""
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "identifier_type": self.identifier_type,
            "identifier_hash": self.identifier_hash,
            "method": self.method,
            "purpose": self.purpose,
            "secret_digest": self.secret_digest,
            "state": self.state,
            "subject_hint_id": self.subject_hint_id,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "validated_at": self.validated_at,
            "consumed_at": self.consumed_at,
            "attempt_count": self.attempt_count,
            "max_attempts": self.max_attempts,
            "source_context": dict(self.source_context),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class VerificationEvidence:
    """Durable, tenant-scoped proof that an identifier's ownership was verified.

    Emitted after a challenge is consumed (or a trusted-provider claim is
    accepted). Consumed by the resolver to raise assurance and to gate
    verified-identifier links.
    """

    id: str
    tenant_id: str
    evidence_type: str            # VerificationEvidenceType value
    identifier_type: str          # "email"/"wallet"/"phone"
    identifier_hash: str
    verification_method: str      # VerificationMethod value
    assurance_level: str = "verified"
    issuer: str = "aether"
    canonical_entity_id: Optional[str] = None
    issuer_subject_hash: Optional[str] = None
    challenge_id: Optional[str] = None
    source_event_id: Optional[str] = None
    proof_reference: Optional[str] = None
    proof_digest: Optional[str] = None
    status: str = "active"        # VerificationEvidenceStatus value
    verified_at: str = ""
    expires_at: Optional[str] = None
    revoked_at: Optional[str] = None
    policy_version: str = "1.0.0"
    consent_snapshot: Optional[dict] = None
    # Wallet replay needs the subject value again after the challenge request
    # has ended. Store it encrypted and tenant-bound; it is never API-visible.
    subject_hint_ciphertext: Optional[str] = None
    identity_namespace: Optional[str] = None
    metadata: dict = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    def to_record(self) -> dict[str, Any]:
        """Serialize to a JSONB-friendly persistence record."""
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "evidence_type": self.evidence_type,
            "identifier_type": self.identifier_type,
            "identifier_hash": self.identifier_hash,
            "verification_method": self.verification_method,
            "assurance_level": self.assurance_level,
            "issuer": self.issuer,
            "canonical_entity_id": self.canonical_entity_id,
            "issuer_subject_hash": self.issuer_subject_hash,
            "challenge_id": self.challenge_id,
            "source_event_id": self.source_event_id,
            "proof_reference": self.proof_reference,
            "proof_digest": self.proof_digest,
            "status": self.status,
            "verified_at": self.verified_at,
            "expires_at": self.expires_at,
            "revoked_at": self.revoked_at,
            "policy_version": self.policy_version,
            "consent_snapshot": self.consent_snapshot,
            "subject_hint_ciphertext": self.subject_hint_ciphertext,
            "identity_namespace": self.identity_namespace,
            "metadata": dict(self.metadata),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
