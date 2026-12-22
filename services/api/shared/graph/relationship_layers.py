"""
Aether Shared — @aether/graph/relationship_layers
Classifies graph edges into four relationship layers:
  H2H (Human-to-Human)  — existing behavioral analytics
  H2A (Human-to-Agent)   — delegation, attribution, reward passthrough
  A2H (Agent-to-Human)   — notifications, recommendations, deliveries, escalations
  A2A (Agent-to-Agent)    — orchestration, hiring, payments, protocol composition

  EXCLUDED is a fifth non-canonical bucket for edges that are intentionally
  outside the four-layer analytics graph (pure graph-topology or metadata edges).
  Edges classified as EXCLUDED are never counted in the four operational layers.

  EXCLUDED is also the home of the Financial Normalization reference layer
  (WP6a): financial/asset reference relationships between global reference
  vertices (asset, deployment, chain, fiat currency, issuer, price provider,
  venue, bridge) are non-actor edges and mirror the stablecoin-domain edges
  below — they are never H2H/H2A/A2H/A2A.

Used by: Analytics, Agent, Commerce, On-Chain services.
"""

from __future__ import annotations

import os
from collections.abc import Collection
from enum import Enum

from shared.graph.graph import Edge, EdgeType, GraphClient, Vertex, VertexType, tenant_of
from shared.logger.logger import get_logger

logger = get_logger("aether.graph.layers")


# ═══════════════════════════════════════════════════════════════════════════
# RELATIONSHIP LAYERS
# ═══════════════════════════════════════════════════════════════════════════

class RelationshipLayer(str, Enum):
    H2H = "H2H"         # Human-to-Human
    H2A = "H2A"         # Human-to-Agent
    A2H = "A2H"         # Agent-to-Human
    A2A = "A2A"         # Agent-to-Agent
    EXCLUDED = "EXCLUDED"  # Intentionally outside the four operational layers


# ═══════════════════════════════════════════════════════════════════════════
# UNKNOWN EDGE TYPE ERROR
# ═══════════════════════════════════════════════════════════════════════════

class UnknownEdgeTypeError(ValueError):
    """Raised when an EdgeType has no layer classification in staging/production."""


# ═══════════════════════════════════════════════════════════════════════════
# ENVIRONMENT GATE
# ═══════════════════════════════════════════════════════════════════════════

def _is_strict() -> bool:
    """Return True in staging/production — unknown edges raise instead of defaulting."""
    return os.getenv("AETHER_ENV", "local").lower() not in ("local", "test", "")


# ═══════════════════════════════════════════════════════════════════════════
# EDGE CLASSIFICATION MAP
# Every EdgeType constant MUST have an entry here. Unmapped edges raise
# UnknownEdgeTypeError in staging/production. Only EXCLUDED edges are
# intentionally outside the four operational layers.
# ═══════════════════════════════════════════════════════════════════════════

_EDGE_LAYER_MAP: dict[str, RelationshipLayer] = {
    # ── H2H — Behavioral analytics / identity graph ──────────────────────
    EdgeType.HAS_SESSION: RelationshipLayer.H2H,
    EdgeType.VIEWED_PAGE: RelationshipLayer.H2H,
    EdgeType.TRIGGERED_EVENT: RelationshipLayer.H2H,
    EdgeType.USED_DEVICE: RelationshipLayer.H2H,
    EdgeType.BELONGS_TO: RelationshipLayer.H2H,
    EdgeType.RESOLVED_AS: RelationshipLayer.H2H,
    EdgeType.ENRICHED_BY: RelationshipLayer.H2H,
    EdgeType.HAS_FINGERPRINT: RelationshipLayer.H2H,
    EdgeType.SEEN_FROM_IP: RelationshipLayer.H2H,
    EdgeType.LOCATED_IN: RelationshipLayer.H2H,
    EdgeType.HAS_EMAIL: RelationshipLayer.H2H,
    EdgeType.HAS_PHONE: RelationshipLayer.H2H,
    EdgeType.OWNS_WALLET: RelationshipLayer.H2H,
    # A calculated grouping, not contact between people; see SHOWN_WITH_LAYER.
    EdgeType.MEMBER_OF_CLUSTER: RelationshipLayer.EXCLUDED,
    EdgeType.SIMILAR_TO: RelationshipLayer.H2H,
    EdgeType.IP_MAPS_TO: RelationshipLayer.H2H,

    # ── H2A — Human-to-Agent (delegation, ownership, authorization) ───────
    EdgeType.LAUNCHED_BY: RelationshipLayer.H2A,
    EdgeType.DELEGATES: RelationshipLayer.H2A,
    EdgeType.INTERACTS_WITH: RelationshipLayer.H2A,
    EdgeType.ATTRIBUTED_TO: RelationshipLayer.H2A,

    # ── A2H — Agent-to-Human (delivery, notification, escalation) ─────────
    EdgeType.NOTIFIES: RelationshipLayer.A2H,
    EdgeType.RECOMMENDS: RelationshipLayer.A2H,
    EdgeType.DELIVERS_TO: RelationshipLayer.A2H,
    EdgeType.ESCALATES_TO: RelationshipLayer.A2H,
    EdgeType.HAS_RECOMMENDATION: RelationshipLayer.A2H,
    EdgeType.SUPPORTED_BY: RelationshipLayer.A2H,
    EdgeType.SELECTED_BY: RelationshipLayer.A2H,

    # ── A2A — Agent-to-Agent / protocol orchestration ─────────────────────
    EdgeType.PAYS: RelationshipLayer.A2A,
    EdgeType.CONSUMES: RelationshipLayer.A2A,
    EdgeType.HIRED: RelationshipLayer.A2A,
    EdgeType.DEPLOYED: RelationshipLayer.A2A,
    EdgeType.CALLED: RelationshipLayer.A2A,
    EdgeType.COMPOSED_WITH: RelationshipLayer.A2A,
    EdgeType.UPGRADED: RelationshipLayer.A2A,
    EdgeType.GOVERNED_BY: RelationshipLayer.A2A,
    EdgeType.DEPENDS_ON: RelationshipLayer.A2A,
    EdgeType.PERFORMED_ACTION: RelationshipLayer.A2A,
    EdgeType.REFERENCES_DELEGATION_RECORD: RelationshipLayer.EXCLUDED,
    EdgeType.CORRELATED_WITH_ECONOMIC_RECORD: RelationshipLayer.EXCLUDED,
    EdgeType.CORRELATED_ACROSS_SOURCES: RelationshipLayer.EXCLUDED,
    EdgeType.MESSAGED: RelationshipLayer.A2A,
    EdgeType.WROTE_RESOURCE: RelationshipLayer.A2A,
    EdgeType.READ_RESOURCE: RelationshipLayer.A2A,
    EdgeType.EXECUTED_AS: RelationshipLayer.A2A,
    EdgeType.PRODUCED: RelationshipLayer.A2A,
    EdgeType.UPDATES_CONFIDENCE_FOR: RelationshipLayer.A2A,

    # ── Profile 360 — generic relationship edges ───────────────────────────
    EdgeType.OWNS: RelationshipLayer.H2A,           # Entity → Agent/Wallet/Asset ownership
    EdgeType.MEMBER_OF: RelationshipLayer.H2H,      # Entity → Organization
    EdgeType.GRANTED_BY: RelationshipLayer.H2A,     # Delegation → grantor Entity
    EdgeType.GRANTED_TO: RelationshipLayer.H2A,     # Delegation → grantee Entity/Agent
    EdgeType.EXECUTED: RelationshipLayer.A2A,       # Agent → AgentExecution record
    EdgeType.TRANSFERRED: RelationshipLayer.H2H,    # Entity → Entity (financial flow)

    # ── Web3 — Wallet ↔ Entity / Protocol edges ───────────────────────────
    EdgeType.USES_PROTOCOL: RelationshipLayer.H2H,
    EdgeType.USES_APP: RelationshipLayer.H2H,
    EdgeType.TOUCHES_DOMAIN: RelationshipLayer.H2H,
    EdgeType.HOLDS_TOKEN: RelationshipLayer.H2H,
    EdgeType.BRIDGES_VIA: RelationshipLayer.H2H,
    EdgeType.PARTICIPATES_IN: RelationshipLayer.H2H,
    EdgeType.VOTES_ON: RelationshipLayer.H2H,
    EdgeType.DELEGATES_TO: RelationshipLayer.H2H,   # Wallet → Wallet governance
    EdgeType.LINKED_TO_SOCIAL: RelationshipLayer.H2H,
    EdgeType.TRADED_ON: RelationshipLayer.H2H,
    EdgeType.EXPOSED_TO: RelationshipLayer.H2H,

    # ── Web3 — Contract/Protocol topology ─────────────────────────────────
    EdgeType.INSTANCE_OF: RelationshipLayer.H2H,
    EdgeType.PART_OF_SYSTEM: RelationshipLayer.H2H,
    EdgeType.SUCCESSOR_OF: RelationshipLayer.H2H,
    EdgeType.MIGRATED_TO: RelationshipLayer.H2H,
    EdgeType.CONTROLS: RelationshipLayer.H2H,
    EdgeType.DEPLOYED_ON: RelationshipLayer.H2H,
    EdgeType.FRONTS_PROTOCOL: RelationshipLayer.H2H,
    EdgeType.ASSOCIATED_WITH: RelationshipLayer.H2H,
    EdgeType.SERVED_BY: RelationshipLayer.H2H,
    EdgeType.TOKEN_OF: RelationshipLayer.H2H,
    EdgeType.TRADED_ON_VENUE: RelationshipLayer.H2H,
    EdgeType.POOL_FOR: RelationshipLayer.H2H,
    EdgeType.GOVERNED_BY_SPACE: RelationshipLayer.H2H,
    EdgeType.LATER_CLASSIFIED_AS: RelationshipLayer.H2H,

    # ── Cross-Domain — Entity ↔ Account / Instrument ──────────────────────
    EdgeType.OWNS_ACCOUNT: RelationshipLayer.H2H,
    EdgeType.BENEFICIAL_OF: RelationshipLayer.H2H,
    EdgeType.AUTHORIZED_ON: RelationshipLayer.H2H,
    EdgeType.ADVISES: RelationshipLayer.H2H,
    EdgeType.PARENT_OF: RelationshipLayer.H2H,
    EdgeType.MEMBER_OF_HOUSEHOLD: RelationshipLayer.H2H,
    EdgeType.HOLDS_POSITION: RelationshipLayer.H2H,
    EdgeType.PLACED_ORDER: RelationshipLayer.H2H,
    EdgeType.ORDER_FOR: RelationshipLayer.H2H,
    EdgeType.TRADED_AT_VENUE: RelationshipLayer.H2H,
    EdgeType.CASH_FLOW: RelationshipLayer.H2H,
    EdgeType.FUNDED_BY: RelationshipLayer.H2H,

    # ── Cross-Domain — Institution / Business ─────────────────────────────
    EdgeType.SERVICES_ACCOUNT: RelationshipLayer.H2H,
    EdgeType.ISSUES: RelationshipLayer.H2H,
    EdgeType.CUSTODIES: RelationshipLayer.H2H,
    EdgeType.MARKETS_TO: RelationshipLayer.H2H,
    EdgeType.OPERATES: RelationshipLayer.H2H,
    EdgeType.OFFERS_PRODUCT: RelationshipLayer.H2H,

    # ── Cross-Domain — Instrument topology ────────────────────────────────
    EdgeType.ISSUED_BY: RelationshipLayer.H2H,
    EdgeType.IN_SECTOR: RelationshipLayer.H2H,
    EdgeType.UNDERLYING_OF: RelationshipLayer.H2H,
    EdgeType.TOKENIZED_AS: RelationshipLayer.H2H,
    EdgeType.CORRELATED_WITH: RelationshipLayer.H2H,

    # ── Cross-Domain — Compliance / Risk ──────────────────────────────────
    EdgeType.RESTRICTED_ON: RelationshipLayer.H2H,
    EdgeType.COMPLIANCE_ACTED_ON: RelationshipLayer.H2H,
    EdgeType.KYC_FOR: RelationshipLayer.H2H,

    # ── Cross-Domain — Behavioral / Pre-trade ─────────────────────────────
    EdgeType.RESEARCHED: RelationshipLayer.H2H,
    EdgeType.WATCHLISTED: RelationshipLayer.H2H,
    EdgeType.INQUIRED_ABOUT: RelationshipLayer.H2H,
    EdgeType.VISITED: RelationshipLayer.H2H,

    # ── Cross-Domain — Identity fusion ────────────────────────────────────
    EdgeType.OVERLAPS_WITH: RelationshipLayer.H2H,
    EdgeType.LINKED_VIA: RelationshipLayer.H2H,

    # ── Economic Graph Layer — Agent economies ────────────────────────────
    EdgeType.PAYS_FOR: RelationshipLayer.A2A,
    EdgeType.PURCHASES_EXECUTION_FROM: RelationshipLayer.A2A,
    EdgeType.SETTLED_VIA: RelationshipLayer.A2A,
    EdgeType.REQUESTED_QUOTE_FROM: RelationshipLayer.A2A,
    EdgeType.ABANDONED_DUE_TO_COST: RelationshipLayer.A2A,
    EdgeType.RELIES_ON_PROVIDER: RelationshipLayer.A2A,
    EdgeType.USES_APPLICATION: RelationshipLayer.A2A,
    EdgeType.USES_EMAIL_SERVICE: RelationshipLayer.A2A,
    EdgeType.SPECIALIZES_IN: RelationshipLayer.A2A,
    EdgeType.COMMUNICATES_WITH: RelationshipLayer.A2A,
    EdgeType.EXECUTED_ON: RelationshipLayer.A2A,
    EdgeType.ECONOMICALLY_IDENTIFIED_AS: RelationshipLayer.A2A,
    EdgeType.PROFILED_AS: RelationshipLayer.A2A,
    EdgeType.QUOTED_AS: RelationshipLayer.A2A,
    EdgeType.EVALUATED_AS: RelationshipLayer.A2A,
    EdgeType.SETTLED_AS: RelationshipLayer.A2A,
    EdgeType.RESULTED_IN_EXECUTION: RelationshipLayer.A2A,
    EdgeType.RESULTED_IN_OUTCOME: RelationshipLayer.A2A,

    # ── Agentic Commerce — Control Plane ──────────────────────────────────
    EdgeType.REQUIRES_PAYMENT: RelationshipLayer.A2A,
    EdgeType.OFFERS_PAYMENT_OPTION: RelationshipLayer.A2A,
    EdgeType.AUTHORIZED_BY: RelationshipLayer.A2A,
    EdgeType.VERIFIED_BY: RelationshipLayer.A2A,
    EdgeType.SETTLED_BY: RelationshipLayer.A2A,
    EdgeType.GRANTS_ACCESS_TO: RelationshipLayer.A2A,
    EdgeType.FULFILLED_BY: RelationshipLayer.A2A,
    EdgeType.PRICES_IN: RelationshipLayer.A2A,
    EdgeType.ACCEPTS_ASSET: RelationshipLayer.A2A,
    EdgeType.PREFERS_NETWORK: RelationshipLayer.A2A,
    EdgeType.CONSTRAINED_BY: RelationshipLayer.H2A,       # User/Agent → BudgetPolicy
    EdgeType.SUBSCRIBES_TO: RelationshipLayer.H2A,        # User/Agent → ServicePlan
    EdgeType.REUSES_ENTITLEMENT: RelationshipLayer.A2A,
    EdgeType.RETRIED_AS: RelationshipLayer.A2A,
    EdgeType.ESCALATES_PAYMENT_TO: RelationshipLayer.A2H, # ApprovalRequest → User
    EdgeType.GUARDED_BY_POLICY: RelationshipLayer.A2A,
    EdgeType.ROUTES_VIA: RelationshipLayer.A2A,
    EdgeType.APPROVED_BY: RelationshipLayer.A2H,          # ApprovalDecision → User
    EdgeType.REJECTED_BY: RelationshipLayer.A2H,          # ApprovalDecision → User
    EdgeType.REQUESTS_APPROVAL_FROM: RelationshipLayer.A2H,  # Agent → User
    EdgeType.GOVERNED_BY_POLICY: RelationshipLayer.A2A,
    EdgeType.FUNDED_FROM_TREASURY: RelationshipLayer.A2A,

    # ── Agent Lifecycle — Ownership / Identity ────────────────────────────
    EdgeType.OWNS_AGENT: RelationshipLayer.H2A,
    EdgeType.AUTHORIZED_AGENT: RelationshipLayer.H2A,
    EdgeType.HAS_CAPABILITY: RelationshipLayer.A2A,
    EdgeType.REVOKED_CAPABILITY: RelationshipLayer.A2A,
    EdgeType.ACTED_FOR: RelationshipLayer.A2H,           # Agent acted on behalf of User

    # ── Agent Lifecycle — Task control-flow ───────────────────────────────
    EdgeType.CREATED_TASK: RelationshipLayer.A2A,
    EdgeType.RUN_CONTAINS_TASK: RelationshipLayer.A2A,
    EdgeType.DECOMPOSED_INTO: RelationshipLayer.A2A,
    EdgeType.STARTED_TASK: RelationshipLayer.A2A,
    EdgeType.COMPLETED_TASK: RelationshipLayer.A2A,
    EdgeType.FAILED_TASK: RelationshipLayer.A2A,
    EdgeType.CALLED_TOOL: RelationshipLayer.A2A,
    EdgeType.REQUESTED_RESOURCE: RelationshipLayer.A2A,
    EdgeType.DELEGATED_TO: RelationshipLayer.A2A,
    EdgeType.SPAWNED_SUBAGENT: RelationshipLayer.A2A,
    EdgeType.EVALUATED_BY_POLICY: RelationshipLayer.A2A,
    EdgeType.HANDED_OFF_TO: RelationshipLayer.A2A,
    EdgeType.ESCALATED_TO_HUMAN: RelationshipLayer.A2H,

    # ── Tier ──────────────────────────────────────────────────────────────
    EdgeType.IN_TIER_GROUP: RelationshipLayer.H2H,

    # ── Behavioral signals ────────────────────────────────────────────────
    EdgeType.HAS_BEHAVIORAL_SIGNAL: RelationshipLayer.H2H,

    # ── Social ────────────────────────────────────────────────────────────
    EdgeType.HAS_SOCIAL_PROFILE: RelationshipLayer.H2H,
    EdgeType.FOLLOWS_SOCIAL: RelationshipLayer.H2H,

    # ── Location ──────────────────────────────────────────────────────────
    EdgeType.PRIMARY_LOCATION: RelationshipLayer.H2H,
    EdgeType.SECONDARY_LOCATION: RelationshipLayer.H2H,
    EdgeType.ACCESSED_FROM: RelationshipLayer.H2H,

    # ── Geographic360 — location-fact edges (outside the 4 actor layers) ──
    # Evidence-carrying WHERE facts (located-at / observed-in / under-
    # jurisdiction) resolved by services/api/graph/geo from LocationFact records. They
    # are domain location facts, not human/agent interactions, so they sit in
    # the EXCLUDED bucket with the other domain edges (Python-only — no TS
    # RelationshipLayer bucket, mirroring SEMANTIC_RELATES_TO).
    EdgeType.LOCATED_AT: RelationshipLayer.EXCLUDED,         # subject → Place|Region
    EdgeType.OBSERVED_IN: RelationshipLayer.EXCLUDED,        # subject/source → Region|coarse_cell
    EdgeType.UNDER_JURISDICTION: RelationshipLayer.EXCLUDED, # subject → Jurisdiction

    # ── Unified entity specialization ─────────────────────────────────────
    EdgeType.IS_GOVERNANCE_ORG: RelationshipLayer.H2H,
    EdgeType.IS_BRAND: RelationshipLayer.H2H,
    EdgeType.IS_MARKETPLACE: RelationshipLayer.H2H,
    EdgeType.IS_MEDIA_ENTITY: RelationshipLayer.H2H,
    EdgeType.IS_YIELD_PLATFORM: RelationshipLayer.H2H,
    EdgeType.IS_DAO: RelationshipLayer.H2H,
    EdgeType.IS_DEX: RelationshipLayer.H2H,

    # ── External integration ──────────────────────────────────────────────
    EdgeType.HAS_PLAID_ACCOUNT: RelationshipLayer.H2H,
    EdgeType.HAS_CREDIT_PROFILE: RelationshipLayer.H2H,
    EdgeType.HAS_TRADFI_POSITION: RelationshipLayer.H2H,

    # ── Campaign intelligence ─────────────────────────────────────────────
    EdgeType.TARGETED_BY_CAMPAIGN: RelationshipLayer.H2H,
    EdgeType.HAS_RETARGET_RECOMMENDATION: RelationshipLayer.A2H,

    # ── Entity → Protocol / Onchain ───────────────────────────────────────
    EdgeType.TRADES_ON_PROTOCOL: RelationshipLayer.H2H,
    EdgeType.STAKES_IN: RelationshipLayer.H2H,
    EdgeType.DEPLOYS_CONTRACT_FROM: RelationshipLayer.H2H,

    # ── Entity → Entity (universal relationship graph) ────────────────────
    EdgeType.CO_INVESTS_WITH: RelationshipLayer.H2H,
    EdgeType.LISTED_ON: RelationshipLayer.H2H,
    EdgeType.LISTS_AGENT_TEMPLATE: RelationshipLayer.H2H,
    EdgeType.DISTRIBUTES_VIA: RelationshipLayer.H2H,
    EdgeType.CONTENT_ON: RelationshipLayer.H2H,
    EdgeType.COMPETES_WITH: RelationshipLayer.H2H,
    EdgeType.REVIEWS: RelationshipLayer.H2H,
    EdgeType.SELLS_ON: RelationshipLayer.H2H,
    EdgeType.OPERATES_CHANNEL: RelationshipLayer.H2H,

    # ── Human → Business / Org ────────────────────────────────────────────
    EdgeType.EMPLOYEE_OF: RelationshipLayer.H2H,
    EdgeType.FOUNDER_OF: RelationshipLayer.H2H,
    EdgeType.CUSTOMER_OF: RelationshipLayer.H2H,
    EdgeType.INVESTOR_IN: RelationshipLayer.H2H,
    EdgeType.CONTRACTOR_FOR: RelationshipLayer.H2H,

    # ── H2A — human/org delegation to agent (agentic observability wave) ──
    EdgeType.HUMAN_DELEGATED_TO_AGENT: RelationshipLayer.H2A,
    EdgeType.ORG_DELEGATED_TO_AGENT: RelationshipLayer.H2A,

    # ── A2H — agent signals/notifications delivered to humans ─────────────
    EdgeType.AGENT_PRODUCED_RISK_SIGNAL: RelationshipLayer.A2H,
    EdgeType.EXTERNAL_ACCOUNT_EMITTED_NOTIFICATION: RelationshipLayer.A2H,
    EdgeType.INTERACTION_FLAGGED_REPLAY_RISK: RelationshipLayer.A2H,

    # ── A2A — agentic observability: MCP, inbox, x402, external accounts ──
    EdgeType.AGENT_ACTED_ON_BEHALF_OF: RelationshipLayer.A2A,
    # High-cardinality lineage: identity hierarchy (definition → deployment →
    # instance) is agent-internal; principal/supervision edges cross H2A.
    EdgeType.DEPLOYED_AS: RelationshipLayer.A2A,
    EdgeType.INSTANTIATED_AS: RelationshipLayer.A2A,
    EdgeType.PRINCIPAL_OF: RelationshipLayer.H2A,
    EdgeType.SUPERVISES: RelationshipLayer.H2A,
    EdgeType.AGENT_CONNECTED_VIA_MCP: RelationshipLayer.A2A,
    EdgeType.AGENT_GENERATED_TRADE_INTENT: RelationshipLayer.A2A,
    EdgeType.AGENT_HAS_INBOX: RelationshipLayer.A2A,
    EdgeType.AGENT_LINKED_TO_EXTERNAL_ACCOUNT: RelationshipLayer.A2A,
    EdgeType.AGENT_REQUESTED_RESOURCE_OBS: RelationshipLayer.A2A,
    EdgeType.AGENT_TRIGGERED_ACTIVITY: RelationshipLayer.A2A,
    EdgeType.AGENT_USED_TOOL_OBS: RelationshipLayer.A2A,
    EdgeType.CHALLENGE_HAS_PAYMENT_REQUIREMENT: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_DISCONNECTED: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_EMITTED_ACTIVITY: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_HAS_BUDGET_OBSERVED: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_HAS_PERMISSION_OBSERVED: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_OBSERVED_FILL: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_OBSERVED_ORDER: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_OBSERVED_PORTFOLIO: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_OBSERVED_POSITION: RelationshipLayer.A2A,
    EdgeType.EXTERNAL_ACCOUNT_OBSERVED_REJECTION: RelationshipLayer.A2A,
    EdgeType.INBOX_CONTAINS_THREAD: RelationshipLayer.A2A,
    EdgeType.INBOX_HAS_EMAIL_ADDRESS: RelationshipLayer.A2A,
    EdgeType.INTERACTION_HAS_RESOURCE_ACCESS_OUTCOME: RelationshipLayer.A2A,
    EdgeType.INTERACTION_HAS_SETTLEMENT_OBSERVED: RelationshipLayer.A2A,
    EdgeType.INTERACTION_HAS_SIGNATURE_OBSERVED: RelationshipLayer.A2A,
    EdgeType.INTERACTION_HAS_VERIFICATION_OBSERVED: RelationshipLayer.A2A,
    EdgeType.MESSAGE_EXTRACTED_ENTITY: RelationshipLayer.A2A,
    EdgeType.MESSAGE_HAS_ATTACHMENT: RelationshipLayer.A2A,
    EdgeType.MESSAGE_REFERENCES_INVOICE: RelationshipLayer.A2A,
    EdgeType.MESSAGE_REFERENCES_SUPPORT_CASE: RelationshipLayer.A2A,
    EdgeType.PROTOCOL_OBSERVED_FROM_PROVIDER: RelationshipLayer.A2A,
    EdgeType.RESOURCE_PROVIDED_BY: RelationshipLayer.A2A,
    EdgeType.RESOURCE_RETURNED_X402_CHALLENGE: RelationshipLayer.A2A,
    EdgeType.STRATEGY_PRODUCED_INTENT: RelationshipLayer.A2A,
    EdgeType.THREAD_CONTAINS_MESSAGE: RelationshipLayer.A2A,

    # ── Fraud Network Intelligence ─────────────────────────────────────────
    EdgeType.MEMBER_OF_FRAUD_NETWORK: RelationshipLayer.H2H,
    EdgeType.HAS_RISK_ROLE: RelationshipLayer.H2H,
    EdgeType.SCORED_AS_RISKY: RelationshipLayer.H2H,
    EdgeType.SUPPORTED_BY_EVIDENCE: RelationshipLayer.H2H,
    EdgeType.PART_OF_FLOW_TRACE: RelationshipLayer.H2H,
    EdgeType.FLOW_PATH_NEXT: RelationshipLayer.H2H,
    EdgeType.HAS_SOURCE: RelationshipLayer.H2H,
    EdgeType.HAS_SINK: RelationshipLayer.H2H,
    EdgeType.HAS_CONTROLLER: RelationshipLayer.H2H,
    EdgeType.USES_MULE: RelationshipLayer.H2H,
    EdgeType.LINKED_BY_DEVICE: RelationshipLayer.H2H,
    EdgeType.LINKED_BY_IP: RelationshipLayer.H2H,
    EdgeType.LINKED_BY_WALLET: RelationshipLayer.H2H,
    EdgeType.LINKED_BY_AGENT: RelationshipLayer.A2A,
    EdgeType.LINKED_BY_DELEGATION: RelationshipLayer.H2A,
    EdgeType.ATTACHED_TO_CASE: RelationshipLayer.H2H,
    # ── Silver-sourced commerce & outcome edges ──────────────────────────
    EdgeType.PURCHASED:        RelationshipLayer.H2A,  # User → Product/Order
    EdgeType.ACHIEVED_OUTCOME: RelationshipLayer.H2H,  # User → Goal
    EdgeType.CONTACTED:        RelationshipLayer.A2H,  # Agent/System → User

    # ── Phase 2: Economic flow edges ─────────────────────────────────────
    EdgeType.TRANSFERS_TO:           RelationshipLayer.H2H,  # Entity → Entity (fiat/onchain transfer)
    EdgeType.REFUNDED_BY:            RelationshipLayer.H2H,  # Order → Entity (refund)
    EdgeType.CHARGED_BACK_BY:        RelationshipLayer.H2H,  # Order → Entity (chargeback)

    # ── Phase 2: Fraud ring edges ─────────────────────────────────────────
    EdgeType.LAYERED_THROUGH:        RelationshipLayer.H2H,  # Entity → Entity (money layering)
    EdgeType.SMURFED_VIA:            RelationshipLayer.H2H,  # Entity → Entity (structuring)

    # ── Phase 2: Campaign and attribution edges ───────────────────────────
    EdgeType.ACQUIRED_VIA:           RelationshipLayer.H2H,  # Entity → Campaign
    EdgeType.CONVERTED_FROM:         RelationshipLayer.H2H,  # Entity → Touchpoint (source)
    EdgeType.ATTRIBUTED_TO_CAMPAIGN: RelationshipLayer.H2H,  # Conversion → Campaign
    EdgeType.TOUCHPOINT_IN:          RelationshipLayer.H2H,  # Touchpoint → Journey

    # ── Traffic intelligence — source/attribution edges (spec §13.6) ──────
    # Source/Placement/SourceLink/PlatformEvidence are non-human attribution
    # nodes, so these entity→node edges are intentionally EXCLUDED from the
    # four operational interaction layers. REFERRED_ENTITY is a genuine
    # agent/AI → human referral (A2H).
    EdgeType.ARRIVED_THROUGH_SOURCE:          RelationshipLayer.EXCLUDED,  # Entity/Session → Source
    EdgeType.USED_PLACEMENT:                  RelationshipLayer.EXCLUDED,  # Session → Placement
    EdgeType.ORIGINATED_FROM_LINK:            RelationshipLayer.EXCLUDED,  # Journey → SourceLink
    EdgeType.ATTRIBUTED_TO_PLATFORM_EVIDENCE: RelationshipLayer.EXCLUDED,  # Install → PlatformEvidence
    # Semantic relationship overlay: a derived entity→entity analytics edge
    # projected from gold_relationship_semantic_state — not a human/agent
    # interaction, so it sits outside the four operational layers.
    EdgeType.SEMANTIC_RELATES_TO:             RelationshipLayer.EXCLUDED,  # Entity → Entity (semantic)
    EdgeType.REFERRED_ENTITY:                 RelationshipLayer.A2H,       # Agent/AI → Entity

    # ── Phase 2: Journey step edges ──────────────────────────────────────
    EdgeType.NEXT_IN_JOURNEY:        RelationshipLayer.H2H,  # Touchpoint → Touchpoint (sequence)
    EdgeType.ABANDONED_AT:           RelationshipLayer.H2H,  # Entity → Touchpoint (drop-off)
    EdgeType.CONVERTED_AT:           RelationshipLayer.H2H,  # Entity → Touchpoint (conversion)

    # ── Phase 2: Cluster lifecycle edges ─────────────────────────────────
    EdgeType.BRIDGES:                RelationshipLayer.H2H,  # Entity → Cluster (bridge)
    EdgeType.MERGED_INTO:            RelationshipLayer.H2H,  # Cluster → Cluster (merge)
    EdgeType.SPLIT_FROM:             RelationshipLayer.H2H,  # Cluster → Cluster (split)

    # ── Derivatives Intelligence — actor edges (parity with
    #    DERIVATIVES_ACTOR_EDGE_LAYER_MAP in packages/shared/derivatives.ts) ─
    EdgeType.REFERRED_TO_VENUE:           RelationshipLayer.H2H,
    EdgeType.FUNDED:                      RelationshipLayer.H2H,
    EdgeType.SHARES_TRADING_ACCOUNT_WITH: RelationshipLayer.H2H,
    EdgeType.AUTHORIZED:                  RelationshipLayer.H2H,
    EdgeType.COPIES_STRATEGY_FROM:        RelationshipLayer.H2H,
    EdgeType.PARTICIPATES_IN_VAULT_WITH:  RelationshipLayer.H2H,
    EdgeType.MEMBER_OF_TRADING_ORG_WITH:  RelationshipLayer.H2H,
    EdgeType.POSSIBLY_COORDINATED_WITH:   RelationshipLayer.H2H,
    EdgeType.POSSIBLY_MIRRORS:            RelationshipLayer.H2H,
    EdgeType.DELEGATES_TRADING_TO:        RelationshipLayer.H2A,
    EdgeType.AUTHORIZES_MARKETS_FOR:      RelationshipLayer.H2A,
    EdgeType.SETS_RISK_POLICY_FOR:        RelationshipLayer.H2A,
    EdgeType.APPROVES_TRADE_FROM:         RelationshipLayer.H2A,
    EdgeType.FUNDS_AGENT:                 RelationshipLayer.H2A,
    EdgeType.OVERRIDES_AGENT:             RelationshipLayer.H2A,
    EdgeType.REVOKES_TRADING_AUTHORITY:   RelationshipLayer.H2A,
    EdgeType.RECOMMENDS_TRADE_TO:         RelationshipLayer.A2H,  # Agent → User
    EdgeType.WARNS:                       RelationshipLayer.A2H,  # Agent → User
    EdgeType.REQUESTS_MARGIN_FROM:        RelationshipLayer.A2H,  # Agent → User
    EdgeType.REPORTS_PNL_TO:              RelationshipLayer.A2H,  # Agent → User
    EdgeType.ESCALATES_RISK_TO:           RelationshipLayer.A2H,  # Agent → User
    EdgeType.EXPLAINS_DECISION_TO:        RelationshipLayer.A2H,  # Agent → User
    EdgeType.PROPOSES_TRADE_TO:           RelationshipLayer.A2A,
    EdgeType.REQUESTS_RISK_REVIEW_FROM:   RelationshipLayer.A2A,
    EdgeType.APPROVES_EXECUTION_FOR:      RelationshipLayer.A2A,
    EdgeType.VETOES_EXECUTION_FOR:        RelationshipLayer.A2A,
    EdgeType.ROUTES_ORDER_TO:             RelationshipLayer.A2A,
    EdgeType.VERIFIES_FILL_FROM:          RelationshipLayer.A2A,
    EdgeType.RECONCILES_POSITION_FOR:     RelationshipLayer.A2A,

    # ── Derivatives Intelligence — domain edges (outside actor layers) ────
    EdgeType.AUTHENTICATES:         RelationshipLayer.EXCLUDED,
    # Trading observability (WO-18): reported portfolio relationships.
    EdgeType.ACTED_ON_PORTFOLIO:              RelationshipLayer.EXCLUDED,
    EdgeType.OWNS_REPORTED_PORTFOLIO:         RelationshipLayer.EXCLUDED,
    EdgeType.PORTFOLIO_ROUTED_VIA:            RelationshipLayer.EXCLUDED,
    EdgeType.PORTFOLIO_REFERENCES_INSTRUMENT: RelationshipLayer.EXCLUDED,
    EdgeType.PORTFOLIO_USES_WALLET:           RelationshipLayer.EXCLUDED,
    # Card-linked payment rails — behavioral/economic evidence, never
    # identity-merge evidence (identity rule: card-linked activity alone
    # may not merge humans).
    EdgeType.CAME_FROM:             RelationshipLayer.EXCLUDED,
    EdgeType.PARTICIPATED_IN:       RelationshipLayer.EXCLUDED,
    EdgeType.USED_PROVIDER:         RelationshipLayer.EXCLUDED,
    EdgeType.FUNDED:                RelationshipLayer.EXCLUDED,
    EdgeType.OCCURRED_ON:           RelationshipLayer.EXCLUDED,
    EdgeType.USED_ASSET:            RelationshipLayer.EXCLUDED,
    EdgeType.RUNS_ON:               RelationshipLayer.EXCLUDED,
    EdgeType.FOLLOWED_BY:           RelationshipLayer.EXCLUDED,
    EdgeType.INITIATED_OR_INFLUENCED: RelationshipLayer.EXCLUDED,
    EdgeType.HAS_SUBACCOUNT:        RelationshipLayer.EXCLUDED,
    EdgeType.PARTICIPATES_IN_VAULT: RelationshipLayer.EXCLUDED,
    EdgeType.CREATED_ORDER:         RelationshipLayer.EXCLUDED,
    EdgeType.CONTAINS_FILL:         RelationshipLayer.EXCLUDED,
    EdgeType.ON_MARKET:             RelationshipLayer.EXCLUDED,
    EdgeType.SETTLES_IN:            RelationshipLayer.EXCLUDED,
    EdgeType.MARGINED_BY:           RelationshipLayer.EXCLUDED,
    EdgeType.BACKED_BY:             RelationshipLayer.EXCLUDED,
    EdgeType.PRICED_BY:             RelationshipLayer.EXCLUDED,
    EdgeType.INCURRED_FEE:          RelationshipLayer.EXCLUDED,
    EdgeType.PAID_FUNDING:          RelationshipLayer.EXCLUDED,
    EdgeType.RECEIVED_FUNDING:      RelationshipLayer.EXCLUDED,
    EdgeType.LIQUIDATED_BY:         RelationshipLayer.EXCLUDED,
    EdgeType.GENERATED_PNL:         RelationshipLayer.EXCLUDED,
    EdgeType.PART_OF_JOURNEY:       RelationshipLayer.EXCLUDED,
    EdgeType.DERIVED_FROM_EVENT:    RelationshipLayer.EXCLUDED,

    # ── Stablecoin Intelligence — actor edges ─────────────────────────────
    EdgeType.SENT_STABLECOIN_TO:           RelationshipLayer.H2H,
    EdgeType.PAID_MERCHANT:                RelationshipLayer.H2H,
    EdgeType.SHARES_TREASURY_WITH:         RelationshipLayer.H2H,
    EdgeType.AUTHORIZED_STABLECOIN_SPEND:  RelationshipLayer.H2A,
    EdgeType.FUNDS_AGENT_WALLET:           RelationshipLayer.H2A,
    EdgeType.REQUESTED_STABLECOIN_PAYMENT: RelationshipLayer.A2H,  # Agent → User
    EdgeType.REPORTS_FLOW_TO:              RelationshipLayer.A2H,  # Agent → User
    EdgeType.SETTLES_WITH_AGENT:           RelationshipLayer.A2A,
    EdgeType.ROUTES_PAYMENT_TO:            RelationshipLayer.A2A,

    # ── Stablecoin Intelligence — domain edges (outside actor layers) ─────
    EdgeType.TRANSFERRED_STABLECOIN: RelationshipLayer.EXCLUDED,
    EdgeType.BRIDGED_STABLECOIN:     RelationshipLayer.EXCLUDED,
    EdgeType.SWAPPED_STABLECOIN:     RelationshipLayer.EXCLUDED,
    EdgeType.DEPLOYED_ON_CHAIN:      RelationshipLayer.EXCLUDED,
    EdgeType.SUPPORTS_ASSET:         RelationshipLayer.EXCLUDED,
    EdgeType.PEGGED_TO:              RelationshipLayer.EXCLUDED,
    EdgeType.VALUED_AT:              RelationshipLayer.EXCLUDED,
    EdgeType.RECONCILED_WITH:        RelationshipLayer.EXCLUDED,

    # ── Financial Normalization — reference edges (WP6a). Canonical asset /
    #    deployment / chain / fiat reference relationships are graph-topology
    #    edges between non-actor reference vertices. They intentionally live
    #    OFF the four operational layers — mirroring the stablecoin-domain
    #    precedent above (DEPLOYED_ON_CHAIN / PEGGED_TO / VALUED_AT /
    #    RECONCILED_WITH are shared from that block; PRICED_BY is the existing
    #    derivatives domain edge). ISSUED_BY (existing cross-domain edge) stays
    #    on its historical H2H classification — flipping it is non-additive. ──
    EdgeType.DENOMINATED_IN: RelationshipLayer.EXCLUDED,
    EdgeType.PAID_WITH:      RelationshipLayer.EXCLUDED,
    EdgeType.SETTLED_IN:     RelationshipLayer.EXCLUDED,
    EdgeType.CHARGED_IN:     RelationshipLayer.EXCLUDED,
    EdgeType.ASSESSED_IN:    RelationshipLayer.EXCLUDED,
    EdgeType.WRAPS:          RelationshipLayer.EXCLUDED,
    EdgeType.BRIDGED_FROM:   RelationshipLayer.EXCLUDED,
    EdgeType.VALUED_IN:      RelationshipLayer.EXCLUDED,
    EdgeType.DERIVED_FROM:   RelationshipLayer.EXCLUDED,
    EdgeType.REVERSES:       RelationshipLayer.EXCLUDED,
    EdgeType.DISPUTES:       RelationshipLayer.EXCLUDED,

    # ── Interoperability Intelligence — actor edges ────────────────────────
    EdgeType.INITIATED_CROSS_CHAIN_WITH: RelationshipLayer.H2H,
    EdgeType.SHARES_APPLICATION_WITH:    RelationshipLayer.H2H,
    EdgeType.REQUESTED_DELIVERY_FROM:    RelationshipLayer.H2A,
    EdgeType.AUTHORIZED_INTEROP_SPEND:   RelationshipLayer.H2A,
    EdgeType.RELAYED_FOR:                RelationshipLayer.A2H,  # DeliveryActor → User
    EdgeType.REPORTS_DELIVERY_TO:        RelationshipLayer.A2H,  # Agent → User
    EdgeType.COORDINATES_INTENT_WITH:    RelationshipLayer.A2A,
    EdgeType.VERIFIES_FOR:               RelationshipLayer.A2A,

    # ── Interoperability Intelligence — domain edges (outside actor layers) ─
    EdgeType.SENT_VIA_PATH:         RelationshipLayer.EXCLUDED,
    EdgeType.DELIVERED_VIA_GATEWAY: RelationshipLayer.EXCLUDED,
    EdgeType.ROUTES_THROUGH:        RelationshipLayer.EXCLUDED,
    EdgeType.CONNECTS_CHAIN:        RelationshipLayer.EXCLUDED,
    EdgeType.SECURED_BY_POLICY:     RelationshipLayer.EXCLUDED,
    EdgeType.USES_PROVIDER:         RelationshipLayer.EXCLUDED,
    EdgeType.ORIGINATES_FROM_APP:   RelationshipLayer.EXCLUDED,
    EdgeType.DELIVERS_TO_APP:       RelationshipLayer.EXCLUDED,
    EdgeType.HAS_ASSET_LEG:         RelationshipLayer.EXCLUDED,
    EdgeType.HAS_SECURITY_SNAPSHOT: RelationshipLayer.EXCLUDED,
    EdgeType.FULFILLED_INTENT:      RelationshipLayer.EXCLUDED,

    # ── Relationship Intelligence Spine — Social360 predicate edges (M6) ──
    # Every predicate registered in relationship-predicate-registry.json with a
    # graphEdgeType resolves here. Registered edges are NEVER EXCLUDED.
    #   entity→entity / principal relationship predicates          → H2H
    #   RECIPROCAL_COMMUNICATION (aggregate over COMMUNICATES_WITH
    #     substrate, which is itself A2A)                          → A2A
    #   AGENT_MEDIATED_PRINCIPAL_INTERACTION is written between the
    #     PRINCIPAL endpoints (USER/ENTITY), so it is H2H; the agent-chain
    #     evidence that produced it stays on the assertion provenance.
    EdgeType.MUTUAL_SOCIAL_CONNECTION:          RelationshipLayer.H2H,
    EdgeType.SOCIAL_SUBSCRIBES_TO:              RelationshipLayer.H2H,
    EdgeType.SOCIAL_INTERACTS_WITH:             RelationshipLayer.H2H,
    EdgeType.COLLABORATES_WITH:                 RelationshipLayer.H2H,
    EdgeType.PARTICIPATES_WITH:                 RelationshipLayer.H2H,
    EdgeType.COMMUNITY_ASSOCIATION:             RelationshipLayer.H2H,
    EdgeType.RECURRING_SOCIAL_INTERACTION:      RelationshipLayer.H2H,
    EdgeType.RECIPROCAL_COMMUNICATION:          RelationshipLayer.A2A,
    EdgeType.RECURRING_CO_PRESENCE:             RelationshipLayer.H2H,
    EdgeType.PERSISTENT_MULTI_CONTEXT_ASSOCIATION: RelationshipLayer.H2H,
    EdgeType.SHARES_AFFINITY_WITH:              RelationshipLayer.H2H,
    EdgeType.AGENT_MEDIATED_PRINCIPAL_INTERACTION: RelationshipLayer.H2H,
    EdgeType.REFERRED_BY:                       RelationshipLayer.H2H,
    EdgeType.CO_EXPOSED:                        RelationshipLayer.H2H,
    EdgeType.SHARES_RISK_CONTEXT_WITH:          RelationshipLayer.H2H,
    EdgeType.CO_PRESENT_WITH:                   RelationshipLayer.H2H,
}


# ═══════════════════════════════════════════════════════════════════════════
# CLASSIFIER
# ═══════════════════════════════════════════════════════════════════════════

def classify_edge(edge: Edge) -> RelationshipLayer:
    """Classify an edge into its relationship layer (H2H, H2A, A2H, or A2A).

    In staging/production (AETHER_ENV not in local/test), an unknown edge type
    raises UnknownEdgeTypeError (fail-closed). In local/test it logs a warning
    and returns H2H for backward compatibility.
    """
    layer = _EDGE_LAYER_MAP.get(edge.edge_type)
    if layer is None:
        if _is_strict():
            raise UnknownEdgeTypeError(
                f"EdgeType {edge.edge_type!r} has no layer classification. "
                "Add it to _EDGE_LAYER_MAP in relationship_layers.py."
            )
        logger.warning("Unknown edge type for layer classification: %s", edge.edge_type)
        return RelationshipLayer.H2H
    return layer


def classify_edge_type(edge_type: str) -> RelationshipLayer:
    """Classify an edge type string into its relationship layer.

    In staging/production, unknown types raise UnknownEdgeTypeError.
    """
    layer = _EDGE_LAYER_MAP.get(edge_type)
    if layer is None:
        if _is_strict():
            raise UnknownEdgeTypeError(
                f"EdgeType {edge_type!r} has no layer classification. "
                "Add it to _EDGE_LAYER_MAP in relationship_layers.py."
            )
        logger.warning("Unknown edge type: %s", edge_type)
        return RelationshipLayer.H2H
    return layer


# Links outside the four layers that a layer filter still shows, without
# counting them. Mirrored in packages/shared/graph-contract.ts.
SHOWN_WITH_LAYER: dict[str, RelationshipLayer] = {
    EdgeType.MEMBER_OF_CLUSTER: RelationshipLayer.H2H,
}


def layer_words(edge_type: str, layer: str) -> str:
    """The layer as a person should read it: ``EXCLUDED`` is not a word for them."""
    if layer != RelationshipLayer.EXCLUDED:
        return layer
    return "shared group" if edge_type in SHOWN_WITH_LAYER else "not counted"


def in_layers(edge_type: str, layers: Collection[str]) -> bool:
    """Whether a view filtered to ``layers`` shows this edge type."""
    return SHOWN_WITH_LAYER.get(edge_type, classify_edge_type(edge_type)) in layers


# ═══════════════════════════════════════════════════════════════════════════
# LAYER VERTEX SETS
# ═══════════════════════════════════════════════════════════════════════════

H2H_VERTEX_TYPES = frozenset({
    VertexType.USER, VertexType.SESSION, VertexType.DEVICE,
    VertexType.PAGE_VIEW, VertexType.EVENT, VertexType.COMPANY,
    VertexType.EMAIL, VertexType.PHONE, VertexType.WALLET,
    VertexType.DEVICE_FINGERPRINT, VertexType.IP_ADDRESS,
    VertexType.LOCATION, VertexType.IDENTITY_CLUSTER,
    VertexType.TRADING_ACCOUNT, VertexType.AGENT_TEMPLATE,
    VertexType.AGENT_MARKETPLACE_LISTING,
    VertexType.MARKETPLACE, VertexType.EXTERNAL_AGENTIC_ACCOUNT,
})

H2A_VERTEX_TYPES = frozenset({
    VertexType.USER, VertexType.AGENT, VertexType.SERVICE,
    VertexType.CAMPAIGN, VertexType.TRADING_ACCOUNT,
    VertexType.ENTITY, VertexType.DELEGATION,
})

A2H_VERTEX_TYPES = frozenset({
    VertexType.AGENT, VertexType.USER, VertexType.SERVICE,
    VertexType.DELIVERY_ACTOR,
})

A2A_VERTEX_TYPES = frozenset({
    VertexType.AGENT, VertexType.SERVICE, VertexType.CONTRACT,
    VertexType.PROTOCOL, VertexType.PAYMENT, VertexType.ACTION_RECORD,
    VertexType.VERIFICATION_ACTOR, VertexType.DELIVERY_ACTOR,
    VertexType.EXTERNAL_AGENTIC_ACCOUNT, VertexType.AGENT_EXECUTION_RUN,
    VertexType.TASK, VertexType.OUTCOME_OBSERVATION,
    VertexType.PAYMENT_INTENT, VertexType.SETTLEMENT_EVENT,
})


# ═══════════════════════════════════════════════════════════════════════════
# QUERY HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def _in_tenant(vertices: list[Vertex], tenant_id: str) -> list[Vertex]:
    """Only ``tenant_id``'s vertices; an untagged vertex belongs to no tenant."""
    if not tenant_id:
        raise ValueError("a tenant_id is required to read graph neighbours")
    return [v for v in vertices if tenant_of(v.properties) == tenant_id]


async def get_layer_subgraph(
    graph_client: GraphClient,
    user_id: str,
    layer: RelationshipLayer,
    tenant_id: str,
    max_hops: int = 2,
    max_results: int = 200,
) -> dict:
    """
    Get ``tenant_id``'s subgraph for a relationship layer starting from a user vertex.
    Returns dict with 'vertices' and 'edges' lists.

    max_hops limits BFS depth (default 2). max_results caps total vertex count.
    """
    allowed_vertex_types = {
        RelationshipLayer.H2H: H2H_VERTEX_TYPES,
        RelationshipLayer.H2A: H2A_VERTEX_TYPES,
        RelationshipLayer.A2H: A2H_VERTEX_TYPES,
        RelationshipLayer.A2A: A2A_VERTEX_TYPES,
        RelationshipLayer.EXCLUDED: frozenset(),
    }[layer]

    allowed_edge_types = {
        et for et, el in _EDGE_LAYER_MAP.items() if el == layer
    }

    vertices: list[Vertex] = []
    visited: set[str] = {user_id}
    frontier: list[str] = [user_id]

    for _ in range(max_hops):
        if not frontier or len(vertices) >= max_results:
            break
        next_frontier: list[str] = []
        for vid in frontier:
            if len(vertices) >= max_results:
                break
            neighbors = _in_tenant(await graph_client.get_neighbors(vid, direction="both"), tenant_id)
            for neighbor in neighbors:
                if neighbor.vertex_id in visited:
                    continue
                if neighbor.vertex_type not in allowed_vertex_types:
                    continue
                visited.add(neighbor.vertex_id)
                vertices.append(neighbor)
                next_frontier.append(neighbor.vertex_id)
                if len(vertices) >= max_results:
                    break
        frontier = next_frontier

    return {
        "layer": layer.value,
        "root_user_id": user_id,
        "vertices": [
            {"id": v.vertex_id, "type": v.vertex_type, "properties": v.properties}
            for v in vertices
        ],
        "vertex_count": len(vertices),
        "edge_types": sorted(allowed_edge_types),
    }


async def get_cross_layer_paths(
    graph_client: GraphClient,
    user_id: str,
    tenant_id: str,
    max_depth: int = 3,
) -> list[dict]:
    """
    Find cross-layer paths: Human → Agent → Agent and Agent → Human chains.
    Traces H2A delegation into A2A orchestration and A2H delivery back to humans.

    max_depth limits the H2A→A2A hop chain (default 3).
    """
    paths: list[dict] = []

    # Step 1: Find agents launched/delegated by user (H2A layer)
    agents = _in_tenant(await graph_client.get_neighbors(
        user_id, edge_type=EdgeType.DELEGATES, direction="out"
    ), tenant_id)
    launched = _in_tenant(await graph_client.get_neighbors(
        user_id, edge_type=EdgeType.LAUNCHED_BY, direction="in"
    ), tenant_id)
    all_agents = {a.vertex_id: a for a in agents + launched}

    # Step 2: For each agent, find A2A and A2H connections up to max_depth
    for depth, (agent_id, agent) in enumerate(all_agents.items()):
        if depth >= max_depth:
            break

        hired = _in_tenant(await graph_client.get_neighbors(
            agent_id, edge_type=EdgeType.HIRED, direction="out"
        ), tenant_id)
        consumed = _in_tenant(await graph_client.get_neighbors(
            agent_id, edge_type=EdgeType.CONSUMES, direction="out"
        ), tenant_id)
        deployed = _in_tenant(await graph_client.get_neighbors(
            agent_id, edge_type=EdgeType.DEPLOYED, direction="out"
        ), tenant_id)

        # A2H: agent-initiated interactions back to humans
        notified = _in_tenant(await graph_client.get_neighbors(
            agent_id, edge_type=EdgeType.NOTIFIES, direction="out"
        ), tenant_id)
        delivered = _in_tenant(await graph_client.get_neighbors(
            agent_id, edge_type=EdgeType.DELIVERS_TO, direction="out"
        ), tenant_id)
        escalated = _in_tenant(await graph_client.get_neighbors(
            agent_id, edge_type=EdgeType.ESCALATES_TO, direction="out"
        ), tenant_id)

        if hired or consumed or deployed or notified or delivered or escalated:
            path_entry: dict = {
                "user_id": user_id,
                "agent_id": agent_id,
                "agent_type": agent.properties.get("model_name", "unknown"),
                "h2a_edge": "DELEGATES",
                "a2a_connections": {
                    "hired_agents": [h.vertex_id for h in hired],
                    "consumed_services": [c.vertex_id for c in consumed],
                    "deployed_contracts": [d.vertex_id for d in deployed],
                },
                "a2h_connections": {
                    "notified_users": [n.vertex_id for n in notified],
                    "delivered_to_users": [d.vertex_id for d in delivered],
                    "escalated_to_users": [e.vertex_id for e in escalated],
                },
            }
            paths.append(path_entry)

    return paths


def get_layer_stats(edges: list[Edge]) -> dict[str, int]:
    """Count edges by relationship layer. Unclassified edges counted under 'unknown'."""
    counts: dict[str, int] = {layer.value: 0 for layer in RelationshipLayer}
    counts["unknown"] = 0
    for edge in edges:
        layer = _EDGE_LAYER_MAP.get(edge.edge_type)
        if layer is None:
            counts["unknown"] += 1
        else:
            counts[layer.value] += 1
    return counts
