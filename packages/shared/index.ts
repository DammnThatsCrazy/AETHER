// =============================================================================
// Aether SDK — Shared Contracts (canonical source of truth)
// All SDK packages (web, ios, android, react-native) MUST align to these.
// =============================================================================

export * from './schema-version';
export * from './sdk-version';
export * from './provenance';
export * from './consent';
export * from './consent-receipt';
export * from './integration-consent';
export * from './measurement-contract';
export * from './wallet';
export * from './identity';
export * from './entities';
export * from './commerce';
export * from './agent';
export * from './x402-lifecycle';
export * from './events'; // includes reward enablement event types (A6)
// Canonical envelope context v1 — declared explicitly as public SDK surface so
// every SDK/consumer discovers the additive envelope shape from the barrel
// (these are also covered by the star export above; the explicit list documents
// intent and keeps the public envelope contract greppable).
export type {
  ApplicationContext,
  OperatingSystemContext,
  NetworkContext,
  SemanticInputContext,
  SemanticHints,
  SamplingContext,
  CorrelationContext,
  SequenceContext,
} from './events';
export * from './agentic-observability'; // agentic observability contracts
export * from './capabilities';
export * from './economic';
// NOTE (WS-C row 28 / SDK thinness): ./economic-metrics was previously
// star-exported here. It ships SDK-side interpretation of backend economic
// aggregation; canonical home is the backend
// (services/api/value/economic/economic360_contracts.py).
// Consumers that still need the passive UnifiedEconomicBreakdown contract type
// import it via the explicit subpath '@olympuslabs/aether-shared/economic-metrics'
// (packages/shared/profile360-contract.ts), NOT from this public barrel. Do NOT
// re-add it to the SDK public surface.
export * from './contextual';
export * from './graph-relationships';
export * from './graph-contract';
export * from './graph-context-contract';
export * from './observation-envelope';
export * from './intelligence';
export * from './financials';
export * from './profile360-contract';
export * from './operational-intelligence'; // includes Phase 20 path intelligence types (RelationshipPath, PathQuery, PathExplanation, TraversalSnapshot, DeepTraversalJob)
export * from './decision-outcome-intelligence';

// Governed action runtime. DecisionStatus intentionally remains owned by
// decision-outcome-intelligence at the package root; consumers that need the
// action state machine use the unambiguous RuntimeDecisionStatus alias.
export {
  ActionRuntimeTransitionError,
  canMarkDecisionExecuted,
  resolveCapabilityState,
  transitionActionExecution,
  transitionDecision,
  validateApproval,
  validateDecision,
  validateExecution,
  validateImpactPreview,
} from './action-runtime-contract';
export type {
  ActionCapabilityEvaluation,
  ActionEvidenceLink,
  ActionExecutionLinks,
  ActionExecutionStatus,
  ActionRuntimeDecision,
  ActionRuntimeExecution,
  ActionRuntimeSourceLinks,
  ActorRef,
  ApprovalReference,
  ApprovalValidationInput,
  CapabilityAvailability,
  CapabilityMatrix,
  DecisionAlternative,
  DecisionTransitionContext,
  EconomicValue,
  ExecutionResult,
  ExecutionStep,
  ExecutionStatus,
  ExecutionTrigger,
  ExternalExecutionConstraints,
  ImpactPreview,
  ReversibilityCategory,
  RollbackMetadata,
  RuntimeDecisionStatus,
  RuntimePermissionRequirement,
  RuntimeTransitionErrorCode,
  TransitionContext,
} from './action-runtime-contract';

// Existing partial contracts (already referenced by RN SDK).
export * from './ecommerce-types';
export * from './feature-flag-types';
export * from './feedback-types';
export * from './solution-packages';
export * from './gtm-pricing';
export * from './customer-onboarding';
export * from './security-governance';
export * from './suggestions';
export * from './connector-taxonomy';
export * from './campaign-exploration-contract';
export * from './acquisition-evidence';
export * from './traffic-source';

export * from './semantic-sentiment';
export * from './derivatives';
export * from './stablecoin';
export * from './stablecoin-intelligence';

// First-release intelligence/telemetry/payments contracts (8.12.0)
export * from './agent-deployment';
export * from './ai-execution';
export * from './payment-rails';
export * from './payment-catalog';
export * from './card-linked-payments';
export * from './targeting-intelligence';
export * from './interoperability';

// Canonical financial value semantics (USD-first, native-preserving)
export * from './value';

// Universal financial normalization (C1): canonical asset/chain/deployment/alias
// identity, price observations, valuation snapshots, and tenant value policy.
export * from './financial-assets';

// Production-readiness platform contracts
export * from './ingestion-contract';
export * from './problem-details';
export * from './dimension-state';
export * from './epistemic-status';
export * from './temporal';
export * from './temporal-policy';
export * from './exploration-contract';
export * from './continuation';
export * from './sync-event';
export * from './delivery-receipt';
export * from './notification';
export * from './installation';
export * from './mobile-config';
export * from './mobile-projection';
export * from './imports';
export * from './data-exchange';
export * from './managed-integrations';

// Unified-platform registries (generated from packages/shared/contracts/*.json
// by scripts/generate_platform_contracts.py)
export * from './interaction-contract';
export * from './context-capsule';
export * from './location-registry';
export * from './graph-mutation';
export * from './filter-fields';
export * from './surface-capabilities';
export * from './comparison-contract';
export * from './intelligence-projections_generated';
export * from './outcome-types_generated';
export * from './intelligence-projection';
export * from './lenses_generated';

// Multi-model intelligence harness contracts (8.12.0)
export * from './model-registry';
export * from './task-profile';

// Relational Intelligence Spine registries (Social360 + Relationship Fidelity,
// generated from packages/shared/contracts/relationship-*-registry.json)
export * from './relationship-predicate-registry';
export * from './relationship-motif-registry';

// UPR social provider capability vocabulary (M2 runtime-enforced canonical
// surface; generated from packages/shared/contracts/social-provider-capability-vocabulary.json)
export * from './social-provider-capability-vocabulary';

// NOTE (WS-C row 28 / SDK thinness): ./commerce-bridge was previously
// star-exported here. It carries SDK-side interpretation (confirmation / money /
// canonical event mapping) whose canonical home is the backend
// (services/api/shared/integration_contracts/commerce_bridge.py).
// The web SDK imports only the source-observable signal types + schema version it
// needs via the explicit subpath '@olympuslabs/aether-shared/commerce-bridge'
// (packages/sdk/web/src/modules/commerce-detection.ts), NOT from this public barrel.
// Do NOT re-add it to the SDK public surface.

// ADR-011 D3 common spine envelope (composes canonical primitives; redefines nothing).
export * from './spine-envelope';

// Rights Authority structured contracts — canonical TS twin of the
// DataRightsGrant nested authorities (SourceUseAuthority, GeneratedOutputRights,
// LearningAuthority, DisclosureAuthority, TerminationAuthority + rights vocabulary).
// Hand-authored; parity is asserted by tests/unit/test_data_rights_contract_parity.py.
export * from './data-rights';

// ADR-011 Spine Composition Kernel — generated registry twin
// (packages/shared/contracts/spine-registry.json → scripts/generate_platform_contracts.py).
export * from './spine-registry';

// Semantic core (U4 / Semantic Spine 1) — generated twin of
// packages/shared/contracts/semantic-core-registry.json; SemanticFact mirrors
// services/api/shared/semantic/fact.py (parity: tests/unit/test_semantic_core.py).
export * from './semantic-core';

// Pattern Discovery & Unstructured Evidence Intelligence — frontend-safe twin of
// services/api/intelligence/pattern_discovery/contracts.py (vocabulary parity
// asserted by tests/unit/test_pattern_discovery_contract_parity.py).
export * from './pattern-discovery';
