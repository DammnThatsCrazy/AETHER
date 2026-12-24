<!-- DO NOT EDIT — generated from packages/shared/contracts/intelligence-projection-registry.json -->
<!-- Run: python scripts/generate_platform_contracts.py -->

# Product 360 Surface Catalog

Catalog version: `0.2.0`

This product catalog has 19 surface contracts and is separate from the 25-row technical projection provider registry. Projection mappings are `catalog_only` candidate section bindings. Direct surface-provider mappings use a separate namespace; `runtime_wired` confirms a frame-runtime call path for the declared subjects and slots, not full surface completion.

The 19 product contracts and their lens lists are aligned to the recovered primary backend 360 source of truth. `source_aligned` describes blueprint alignment only. A slot needs a canonical provider read and governed frame evidence before it can be considered implemented; the binding and gap columns below show the current limits.
Declared binding counts are registry coverage, not proof that a slot or surface is complete. A bound slot can still return unknown, degraded, stale, or suppressed for a request.

## Frame lifecycle states

| State | Meaning |
|---|---|
| `ready` | Required slots are resolved and governed for this request. |
| `partial` | Some useful slots are available while other slots are degraded or unavailable. |
| `empty` | Authorities returned a known empty result. |
| `missing` | A required slot or provider is absent. |
| `unknown` | The available evidence cannot establish a state. |
| `suppressed` | Policy removed a slot from this response. |
| `stale` | Source freshness limits were exceeded. |
| `degraded` | A provider returned a partial or degraded result. |
| `unavailable` | No usable provider result is available. |
| `conflicted` | Tenant, identity, or provenance invariants conflict. |

## Catalog overview

| Product surface | Contract status | Subject kinds | Required slots | Declared required bindings | Explicit partial required slots | Unbound required slots | Optional slots | Projection providers | Direct surface providers |
|---|---|---|---:|---:|---:|---:|---:|---|---|
| [Account 360](#account-360) | source_aligned | `entity` | 11 | 11/11 | 0 | 0 | 4 | `economic360`, `profile360`, `relationship360` | `Account360Provider` (runtime_wired) |
| [Agent 360](#agent-360) | source_aligned | `agent`, `entity` | 11 | 11/11 | 0 | 0 | 5 | `agent360`, `communication360`, `economic360`, `execution360`, `outcome360`, `relationship360`, `risk360` | — |
| [Campaign360](#campaign360) | source_aligned | `campaign` | 11 | 11/11 | 0 | 0 | 0 | `campaign360`, `communication360`, `outcome360` | — |
| [Choice 360](#choice-360) | source_aligned | `decision` | 9 | 9/9 | 2 | 0 | 0 | `choice360` | — |
| [Commerce 360](#commerce-360) | source_aligned | `entity`, `campaign`, `journey`, `product`, `offer` | 11 | 11/11 | 0 | 0 | 0 | `commerce360` | — |
| [Communications 360](#communications-360) | source_aligned | `message`, `thread`, `profile`, `campaign`, `episode`, `agent`, `journey`, `source` | 11 | 11/11 | 0 | 0 | 0 | `communication360` | — |
| [Episode 360](#episode-360) | source_aligned | `episode`, `entity`, `campaign` | 11 | 11/11 | 0 | 0 | 1 | `communication360`, `campaign360`, `episode360`, `profile360`, `relationship360` | — |
| [Execution 360](#execution-360) | source_aligned | `agent`, `entity`, `episode`, `execution`, `workflow_run` | 11 | 11/11 | 0 | 0 | 0 | `execution360` | — |
| [Identity 360](#identity-360) | source_aligned | `entity`, `agent`, `source` | 10 | 10/10 | 0 | 0 | 3 | `agent360`, `execution360`, `profile360`, `relationship360` | `Identity360Provider` (runtime_wired) |
| [Journey 360](#journey-360) | source_aligned | `journey`, `episode`, `entity` | 11 | 11/11 | 0 | 0 | 2 | `episode360`, `profile360`, `communication360` | — |
| [Location 360](#location-360) | source_aligned | `entity`, `population`, `source` | 11 | 11/11 | 0 | 0 | 4 | `geographic360`, `population360`, `profile360` | — |
| [Memory 360](#memory-360) | source_aligned | `entity`, `semantic_entity` | 10 | 10/10 | 0 | 0 | 0 | `memory360` | — |
| [Profile 360](#profile-360) | source_aligned | `entity`, `agent` | 13 | 13/13 | 0 | 0 | 6 | `economic360`, `outcome360`, `profile360`, `geographic360`, `risk360` | — |
| [Risk 360](#risk-360) | source_aligned | `entity`, `agent`, `source`, `contagion_path`, `relationship`, `cluster` | 12 | 12/12 | 0 | 0 | 6 | `economic360`, `execution360`, `fraud360`, `relationship360`, `risk360`, `social360` | — |
| [Signals 360](#signals-360) | source_aligned | `entity`, `signal`, `source`, `event`, `observation`, `stream` | 10 | 10/10 | 0 | 0 | 0 | `signals360` | — |
| [Social 360](#social-360) | source_aligned | `entity`, `relationship`, `source`, `population` | 10 | 10/10 | 0 | 0 | 5 | `geographic360`, `population360`, `relationship360`, `social360`, `source360` | — |
| [Support 360](#support-360) | source_aligned | `support_case`, `callback`, `conversation`, `ticket`, `entity`, `agent`, `episode`, `source` | 10 | 10/10 | 0 | 0 | 6 | `agent360`, `episode360`, `outcome360`, `profile360`, `risk360`, `source360`, `support360` | — |
| [Value 360](#value-360) | source_aligned | `profile`, `account`, `conversion`, `cluster`, `campaign`, `episode`, `journey`, `entity`, `agent`, `source` | 11 | 11/11 | 0 | 0 | 6 | `campaign360`, `economic360`, `outcome360`, `temporal360`, `risk360` | — |
| [Workflow 360](#workflow-360) | source_aligned | `workflow`, `automation`, `run`, `workflow_run` | 11 | 11/11 | 0 | 0 | 0 | `workflow360` | — |

## Account 360

Product surface id: `account360`
Contract status: `source_aligned`
Subject kinds: `entity`

Governed account-level view composed from canonical entity, relationship, economic, and evidence authorities.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 11/11 | 4/4 | — |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `account_identity_and_state` | optional |  | `identity`, `entity_registry` | `profile360` (primary): subjects `entity`; `summary`, `state` | — | — | Resolved account identity and state. |
| `account_relationships` | optional |  | `relationship_facts`, `graph` | `relationship360` (primary): subjects `entity`; `summary`, `interactions`, `evidence` | — | — | Relationships associated with the account. |
| `account_summary` | required |  | `entities`, `entity_registry` | — | `Account360Provider` (runtime_wired) | — | Exact tenant organization or account identity; lifecycle coverage remains unknown. |
| `agents` | required |  | `entity_registry`, `graph` | — | `Account360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Observed canonical agent members of the account; authority and delegation are evaluated in their owning subsystems. |
| `communications` | required |  | `graph`, `entity_registry`, `communication_facts` | — | `Account360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Consent-bound messages to current human members, joined through exact MEMBER_OF graph evidence and each member's independently policy-approved Profile360 communications slot. |
| `contracts` | required |  | `account_subscription_contracts`, `commerce`, `tenant_contract_profiles` | — | `Account360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Exact tenant and canonical account-id contract profiles from the commerce billing authority, and billing-provider subscriptions the tenant tagged with the exact account id; tenant defaults do not imply account contracts. |
| `economic_context` | optional |  | `ai_execution_facts`, `economic_facts` | `economic360` (primary): subjects `entity`; `summary`, `evidence`, `outcomes` | — | — | Economic facts associated with the account. |
| `evidence_and_limitations` | optional |  | `evidence`, `entity_registry`, `graph`, `identity`, `observations`, `temporal` | `profile360` (primary): subjects `entity`; `evidence`, `findings` | — | — | Evidence and coverage for account context. |
| `evidence_trace` | required |  | `evidence`, `entity_registry`, `graph`, `identity`, `observations`, `temporal` | `profile360` (primary): subjects `entity`; `evidence`, `findings` | — | — | Evidence and limits for the account entity only, not a complete member aggregate. |
| `journeys` | required |  | `graph`, `entity_registry`, `journeys` | — | `Account360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Current human member journey participation joined through exact MEMBER_OF graph evidence and independently policy-approved Profile360 journey slots. |
| `members` | required |  | `entity_registry`, `graph` | — | `Account360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Current tenant MEMBER_OF graph edges are candidates only; each positive membership requires an exact live graph mutation-ledger aggregate and canonical member entity. |
| `profiles` | required |  | `identity`, `entity_registry`, `graph` | — | `Account360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Profile views for validated account members with each profile policy independently applied. |
| `relationships` | required |  | `relationship_facts`, `graph` | `relationship360` (primary): subjects `entity`; `summary`, `interactions`, `evidence` | — | Disclosed: 1 limitation(s) | Entity scoped relationship evidence for the exact account identity. |
| `risk` | required |  | `graph`, `entity_registry`, `risk_outputs` | — | `Account360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Direct account-entity risk plus bounded evidence-backed risk frames for exact tenant-scoped members; roster and risk coverage remain partial. |
| `value` | required |  | `ai_execution_facts`, `economic_facts`, `entity_registry`, `graph` | `economic360` (primary): subjects `entity`; `summary` | — | Disclosed: 1 limitation(s) | Each current human member's own observed value from their policy-checked Value360 value summary, joined through exact MEMBER_OF graph evidence, with the members' USD sum when every member's rollup is complete. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `economic360` | `catalog_only` (primary) | `implemented` | `economic360.read`, `economic360.explore` |
| `profile360` | `catalog_only` (primary) | `in_flight` | `profile360.read`, `profile360.explore` |
| `relationship360` | `catalog_only` (primary) | `in_flight` | `relationship360.read`, `relationship360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| `Account360Provider` | `surface_frame_provider` | `runtime_wired` | `entity` | `account_summary`, `members`, `agents`, `profiles`, `risk`, `journeys`, `contracts`, `communications` | `services/api/identity/account360_provider.py` | `services/api/shared/intelligence_projections/frame_runtime.py` |

### Authority and governance contract

Canonical authorities: `account_subscription_contracts`, `ai_execution_facts`, `commerce`, `communication_facts`, `economic_facts`, `entities`, `entity_registry`, `evidence`, `graph`, `identity`, `journeys`, `relationship_facts`, `risk_outputs`, `tenant_contract_profiles`, `observations`, `temporal`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `account_relationships` 86400s (relationship_facts), `communications` 86400s (communication_facts), `economic_context` 86400s (ai_execution_facts, economic_facts), `relationships` 86400s (relationship_facts), `risk` 86400s (risk_outputs), `value` 86400s (ai_execution_facts, economic_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `account`, `identity`, `relationship`, `journey`, `value`, `communications`, `risk`, `policy`.

## Agent 360

Product surface id: `agent360`
Contract status: `source_aligned`
Subject kinds: `agent`, `entity`

Governed view of an agent identity, actor attribution, authority and delegation, execution activity, communications, risk, evidence, and measured outcomes.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `agent` | 11/11 | 5/5 | — |
| `entity` | 11/11 | 2/5 | `agent_behavior`, `business_outcomes`, `communications` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `actor_attribution` | optional |  | `agent_entities`, `identity` | `agent360` (supporting): subjects `agent`, `entity`; `evidence`, `state`, `agent_timeline`; `execution360` (primary): subjects `agent`, `entity`; `evidence`, `state` | — | — | Optional Aether provider context retained for Agent 360: actor attribution. |
| `agent_behavior` | optional |  | `agent_executions`, `observations`, `delegations` | `agent360` (primary): subjects `agent`; `behavior`, `behavior_decisions`, `behavior_journey`, `behavior_influence`, `behavior_authority`, `behavior_value`, `behavior_risk`, `behavior_trust`, `behavior_market`, `behavior_observability` | — | Partial: `The behavior read model is a current bounded rebuild from at most 1,000 recent facts per agent; every rate and confidence is uncalibrated (Wilson intervals only), and event-time windows and as-of anchors are not applied.` | Optional Aether provider context retained for Agent 360: derived agent behavior (decisions, journey, influence, authority, value, risk, trust, market, observability) over source-reported Silver agent facts. Readable only with a server-derived agent_behavior read authorization (agent:manage). |
| `authority_envelope` | required | `slotActorAttribution`, `slotAuthorityDecision` | `agent_access`, `agent_executions`, `identity` | `agent360` (primary): subjects `agent`, `entity`; `evidence`, `state` | — | — | Observed current capability grants and recorded action-scoped delegation decisions; no standing action or resource authorization verdict. |
| `business_outcomes` | optional |  | `outcome_facts` | `outcome360` (primary): subjects `agent`; `evidence`, `outcomes` | — | — | Optional Aether provider context retained for Agent 360: business outcomes. |
| `capabilities` | required |  | `actions`, `resources`, `tools`, `agent_access` | `agent360` (primary): subjects `agent`, `entity`; `state`, `evidence` | — | Disclosed: 1 limitation(s) | Observed capability reach, bounded server-owned MCP tools/call results, and receipt-backed observed reads of exact public HTTPS MCP resources; returned content is established only when complete. Mutation, external effects, standing authorization, historical replay, freshness, and producer coverage remain unknown. |
| `communications` | optional |  | `communication_facts`, `observations` | `agent360` (supporting): subjects `agent`; `interactions`; `communication360` (primary): subjects `agent`; `evidence`, `interactions`, `timeline` | — | — | Optional Aether provider context retained for Agent 360: communications. |
| `delegation_chain` | required | `slotActorAttribution`, `slotAuthorityDecision` | `agent_access`, `identity` | `agent360` (primary): subjects `agent`, `entity`; `evidence`, `state` | — | Disclosed: 1 limitation(s) | Tenant-scoped stored delegation edges with party identity evidence; no transitive or action-specific authority is inferred. |
| `economic_cost_and_settlement` | optional |  | `ai_execution_facts`, `commerce`, `economic_facts`, `payments` | `economic360` (primary): subjects `agent`, `entity`; `evidence`, `summary` | — | — | Optional Aether provider context retained for Agent 360: economic cost and settlement. |
| `evidence_trace` | required |  | `evidence`, `source_provenance` | `agent360` (supporting): subjects `agent`, `entity`; `evidence` | — | Disclosed: 1 limitation(s) | Required Agent 360 blueprint slot: evidence trace. |
| `execution_history` | required |  | `agent_executions`, `execution_facts` | `execution360` (primary): subjects `agent`, `entity`; `evidence`, `state`, `timeline` | — | — | Required Agent 360 blueprint slot: execution history. |
| `identity` | required |  | `agent_entity`, `identity` | `agent360` (primary): subjects `agent`, `entity`; `state`, `summary` | — | — | Required Agent 360 blueprint slot: identity. |
| `owner_delegator` | required | `slotActorAttribution` | `agent_access`, `graph`, `identity` | `agent360` (primary): subjects `agent`, `entity`; `evidence`, `state` | — | Disclosed: 1 limitation(s) | Tenant-scoped owner and delegator records with canonical party identity only where resolved; no effective action authorization is inferred. |
| `policy_boundary` | required |  | `agent_access`, `agent_executions`, `delegations`, `entities`, `identity` | `agent360` (primary): subjects `agent`, `entity`; `policy_boundary` | — | Disclosed: 1 limitation(s) | Exact stored active delegation scopes and recorded execution-scoped policy decisions; complete standing agent policy and a new action decision remain unknown. |
| `risk_summary` | required |  | `agent_entities`, `identity`, `relationship_facts`, `risk_outputs`, `social_observations`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `entity`; `evidence`, `findings`; `agent360` (supporting): subjects `agent`, `entity`; `state` | — | Disclosed: 1 limitation(s) | Required Agent 360 blueprint slot: risk summary. |
| `spawned_agents` | required |  | `graph`, `relationship_facts`, `temporal` | `relationship360` (primary): subjects `agent`, `entity`; `agent_spawned_agents` | — | — | Required Agent 360 blueprint slot: spawned agents. |
| `tool_usage` | required |  | `actions`, `execution_facts`, `resources`, `tools` | `execution360` (primary): subjects `agent`, `entity`; `evidence`, `interactions` | — | — | Required Agent 360 blueprint slot: tool usage. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `agent360` | `catalog_only` (primary) | `in_flight` | `agent360.read`, `agent360.explore` |
| `communication360` | `catalog_only` (primary) | `implemented` | `communication360.read`, `communication360.explore` |
| `economic360` | `catalog_only` (primary) | `implemented` | `economic360.read`, `economic360.explore` |
| `execution360` | `catalog_only` (primary) | `in_flight` | `execution360.read`, `execution360.explore` |
| `outcome360` | `catalog_only` (primary) | `implemented` | `outcome360.read`, `outcome360.explore` |
| `relationship360` | `catalog_only` (primary) | `in_flight` | `relationship360.read`, `relationship360.explore` |
| `risk360` | `catalog_only` (primary) | `implemented` | `risk360.read`, `risk360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `actions`, `agent_access`, `agent_entities`, `agent_entity`, `agent_executions`, `ai_execution_facts`, `commerce`, `communication_facts`, `delegations`, `economic_facts`, `entities`, `evidence`, `execution_facts`, `graph`, `identity`, `observations`, `outcome_facts`, `payments`, `relationship_facts`, `resources`, `risk_outputs`, `social_observations`, `source_provenance`, `temporal`, `tools`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `authority_envelope` 900s (agent_access), `capabilities` 900s (agent_access), `communications` 900s (communication_facts), `delegation_chain` 900s (agent_access), `economic_cost_and_settlement` 900s (ai_execution_facts, economic_facts), `execution_history` 900s (execution_facts), `owner_delegator` 900s (agent_access), `policy_boundary` 900s (agent_access), `risk_summary` 900s (relationship_facts, risk_outputs), `spawned_agents` 900s (relationship_facts), `tool_usage` 900s (execution_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `identity`, `agentic`, `authority`, `execution`, `risk`, `relationship`, `policy`, `provenance`.

## Campaign360

Product surface id: `campaign360`
Contract status: `source_aligned`
Subject kinds: `campaign`

Governed view of canonical campaign identity, source classification, signals, touchpoints, journeys, conversions, attribution, cohorts, performance, anomalies, and evidence.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `campaign` | 11/11 | 0/0 | — |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `anomalies` | required |  | `targeting_leakage_findings`, `risk_outputs`, `source_provenance` | `campaign360` (primary): subjects `campaign`; `anomalies` | — | Disclosed: 1 limitation(s) | Tenant-scoped targeting leakage findings backed by source observation and eligibility-snapshot evidence, alongside exact campaign Risk360 assessment output; producer coverage and source anomalies stay unknown. |
| `attribution` | required |  | `attribution_credits` | `campaign360` (primary): subjects `campaign`; `evidence`, `outcomes`, `findings` | — | — | Active, evidence-backed attribution credits associated with the campaign. |
| `campaign_identity` | required |  | `campaign_facts` | `campaign360` (primary): subjects `campaign`; `summary`, `state`, `evidence` | — | — | Canonical Aether campaign identity and registered state. |
| `cohorts_syndicates` | required |  | `campaign_facts`, `campaign_population_link_events`, `cluster_definitions`, `cluster_membership`, `cohort_membership`, `population_definitions`, `relationship_facts` | `campaign360` (primary): subjects `campaign`; `outcomes` | — | Disclosed: 1 limitation(s) | Explicit campaign-to-population associations with current versioned cluster definitions and consent-scoped membership evidence where exact tenant records resolve. |
| `conversions` | required |  | `attribution_credits`, `canonical_conversions`, `measurement_contract`, `outcome_facts` | `campaign360` (primary): subjects `campaign`; `outcomes`; `outcome360` (primary): subjects `campaign`; `outcomes`, `evidence` | — | Disclosed: 1 limitation(s) | Exact canonical conversion rows reached through active attribution credits scoped to the canonical campaign, preserving conversion and credit evidence. |
| `evidence_trace` | required |  | `attribution_credits`, `campaign_facts`, `campaign_touchpoints`, `journeys`, `touchpoints` | `campaign360` (primary): subjects `campaign`; `evidence` | — | — | Source evidence references supporting the campaign frame and its claims. |
| `journeys` | required |  | `journeys` | `campaign360` (primary): subjects `campaign`; `evidence`, `state` | — | — | Current journey versions that explicitly reference this canonical campaign. |
| `performance` | required |  | `attribution_credits`, `canonical_conversions`, `spend_records` | `campaign360` (primary): subjects `campaign`; `performance`, `state` | — | Disclosed: 1 limitation(s) | Exact active-attribution conversion revenue and bounded campaign spend ledger observations, with incomplete aggregates left unknown. |
| `signal_sources` | required |  | `events`, `observations`, `source_facts` | `campaign360` (primary): subjects `campaign`; `state` | — | Disclosed: 1 limitation(s) | Tenant-scoped signal and source observations associated with the campaign. |
| `source_classification` | required |  | `campaign_touchpoints`, `source_facts`, `source_provenance` | `campaign360` (primary): subjects `campaign`; `state`, `evidence` | — | Disclosed: 1 limitation(s) | Canonical classification of the source that asserted or synchronized campaign evidence. |
| `touchpoints` | required |  | `campaign_touchpoints`, `communication_facts`, `touchpoints` | `campaign360` (primary): subjects `campaign`; `evidence`, `state`; `communication360` (supporting): subjects `campaign`; `timeline`, `interactions`, `evidence` | — | — | Campaign touchpoints with linked, policy-governed communication evidence. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `campaign360` | `catalog_only` (primary) | `in_flight` | `campaign360.read`, `campaign360.explore` |
| `communication360` | `catalog_only` (supporting) | `implemented` | `communication360.read`, `communication360.explore` |
| `outcome360` | `catalog_only` (primary) | `implemented` | `outcome360.read`, `outcome360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `attribution_credits`, `campaign_facts`, `campaign_population_link_events`, `campaign_touchpoints`, `canonical_conversions`, `cluster_definitions`, `cluster_membership`, `cohort_membership`, `communication_facts`, `events`, `journeys`, `measurement_contract`, `observations`, `outcome_facts`, `population_definitions`, `relationship_facts`, `risk_outputs`, `source_facts`, `source_provenance`, `spend_records`, `targeting_leakage_findings`, `touchpoints`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `anomalies` 86400s (risk_outputs), `cohorts_syndicates` 86400s (relationship_facts), `evidence_trace` 86400s (campaign_touchpoints), `source_classification` 86400s (campaign_touchpoints), `touchpoints` 86400s (campaign_touchpoints, communication_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `campaign`, `signals`, `journey`, `attribution`, `value`, `communications`, `risk`, `provenance`.

## Choice 360

Product surface id: `choice360`
Contract status: `source_aligned`
Subject kinds: `decision`

One decision of a tracked agent: who asked, what was available and allowed, what was chosen, tried and replaced, and what is not known. Development only.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `decision` | 9/9 | 0/0 | — |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `attempted` | required |  | `observations` | `choice360` (primary): subjects `decision`; `decision_attempted` | — | Disclosed: 1 limitation(s) | The option an execution was reported for. |
| `available` | required |  | `observations` | `choice360` (primary): subjects `decision`; `decision_available` | — | Disclosed: 1 limitation(s) | The options the agent reported that it considered or found. |
| `evidence_trace` | required |  | `observations` | `choice360` (primary): subjects `decision`; `decision_evidence_trace` | — | Disclosed: 1 limitation(s) | The options with their results, the path taken, the gaps, and the number of facts that were observed. |
| `fulfilled` | required |  | `observations` | `choice360` (primary): subjects `decision`; `decision_fulfilled` | — | Partial: `Delivery is not joined to the decision, so whether the request was fulfilled is not known.` | Whether what was asked for was delivered. |
| `permitted` | required |  | `observations` | `choice360` (primary): subjects `decision`; `decision_permitted` | — | Disclosed: 1 limitation(s) | The options that a recorded policy or authorization check allowed. |
| `recommended` | required |  | `observations` | `choice360` (primary): subjects `decision`; `decision_recommended` | — | Disclosed: 1 limitation(s) | The option another party recommended, when the agent reported one. |
| `replaced` | required |  | `observations` | `choice360` (primary): subjects `decision`; `decision_replaced` | — | Partial: `No source records that a tracked agent replaced one option with another.` | The option that was given up for another one. |
| `request` | required |  | `observations`, `identity` | `choice360` (primary): subjects `decision`; `decision_request` | — | Disclosed: 1 limitation(s) | Who the work was for, then each agent from the top down to the one that decided. |
| `selected` | required |  | `observations` | `choice360` (primary): subjects `decision`; `decision_selected` | — | Disclosed: 1 limitation(s) | The option the agent reported selecting. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `choice360` | `catalog_only` (primary) | `in_flight` | `choice360.read` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `identity`, `observations`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Maximum age is unset pending authority-specific configuration.

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `4`; lens ids: `agentic`, `execution`, `policy`, `identity`.

## Commerce 360

Product surface id: `commerce360`
Contract status: `source_aligned`
Subject kinds: `entity`, `campaign`, `journey`, `product`, `offer`

Governed view of commerce and payment facts, economic value, attributed outcomes, and supporting evidence.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 3/11 | 0/0 | `availability_price`, `campaign_links`, `cart_checkout`, `catalog_links`, `exposures`, `intent`, `product_offer_summary`, `risk` |
| `campaign` | 4/11 | 0/0 | `availability_price`, `cart_checkout`, `catalog_links`, `exposures`, `intent`, `product_offer_summary`, `risk` |
| `journey` | 3/11 | 0/0 | `availability_price`, `campaign_links`, `cart_checkout`, `catalog_links`, `exposures`, `intent`, `product_offer_summary`, `risk` |
| `product` | 8/11 | 0/0 | `campaign_links`, `purchase`, `value` |
| `offer` | 8/11 | 0/0 | `campaign_links`, `purchase`, `value` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `availability_price` | required |  | `commerce_product_offer_graph`, `source_provenance` | `commerce360` (primary): subjects `product`, `offer`; `availability_price` | — | Disclosed: 1 limitation(s) | Exact tenant product or offer catalog lifecycle evidence, with inventory availability, current offer price, and freshness represented independently. |
| `campaign_links` | required |  | `campaign_facts`, `commerce`, `source_provenance` | `commerce360` (primary): subjects `campaign`; `campaign_links` | — | — | Explicit campaign scoped commerce order references. |
| `cart_checkout` | required |  | `commerce_product_offer_graph`, `silver_commerce_flow_facts`, `source_provenance` | `commerce360` (primary): subjects `product`, `offer`; `cart_checkout` | — | Disclosed: 1 limitation(s) | Accepted source cart and checkout events with one explicit tenant catalog product or offer key and Silver event evidence. |
| `catalog_links` | required |  | `commerce_product_offer_graph`, `source_provenance` | `commerce360` (primary): subjects `product`, `offer`; `catalog_links` | — | Disclosed: 1 limitation(s) | Offer to product links from exact tenant-scoped catalog revisions. |
| `evidence_trace` | required |  | `commerce`, `payments`, `commerce_product_offer_graph`, `commerce_intent_authority`, `silver_exposure_facts`, `silver_commerce_flow_facts`, `source_provenance` | `commerce360` (primary): subjects `entity`, `campaign`, `journey`, `product`, `offer`; `evidence_trace` | — | — | Source evidence for exact scoped commerce facts. |
| `exposures` | required |  | `commerce_product_offer_graph`, `silver_exposure_facts`, `source_provenance` | `commerce360` (primary): subjects `product`, `offer`; `exposures` | — | Disclosed: 1 limitation(s) | Accepted source exposure observations with an explicit tenant catalog product or offer key and Silver event evidence. |
| `intent` | required |  | `commerce_intent_authority`, `commerce_product_offer_graph`, `source_provenance` | `commerce360` (primary): subjects `offer`, `product`; `intent` | — | Disclosed: 1 limitation(s) | Explicit tenant-owned intent records joined to an exact product or offer subject, with actor, source revision, timestamps, and evidence. |
| `product_offer_summary` | required |  | `commerce_product_offer_graph`, `source_provenance` | `commerce360` (primary): subjects `product`, `offer`; `product_offer_summary` | — | Disclosed: 1 limitation(s) | Exact tenant-scoped product and offer revisions by canonical product or offer ID. |
| `purchase` | required |  | `commerce`, `payments`, `source_provenance` | `commerce360` (primary): subjects `entity`, `campaign`, `journey`; `purchase` | — | — | Explicit scoped commerce order and payment fact references. |
| `risk` | required |  | `risk_outputs`, `commerce_product_offer_graph`, `risk_assessments`, `risk_signals`, `source_provenance` | `commerce360` (primary): subjects `product`, `offer`; `risk` | — | Disclosed: 1 limitation(s) | Required commerce360 slot: risk. |
| `value` | required |  | `payments`, `source_provenance` | `commerce360` (primary): subjects `entity`, `campaign`, `journey`; `value` | — | — | Observed purchase amounts and currency without unsupported aggregation. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `commerce360` | `catalog_only` (primary) | `in_flight` | `commerce360.read` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `campaign_facts`, `commerce`, `commerce_intent_authority`, `commerce_product_offer_graph`, `payments`, `risk_outputs`, `silver_commerce_flow_facts`, `silver_exposure_facts`, `source_provenance`, `risk_assessments`, `risk_signals`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `catalog_links` 86400s (commerce_product_offer_graph), `product_offer_summary` 86400s (commerce_product_offer_graph), `risk` 86400s (risk_outputs).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `commerce`, `product-offer`, `campaign`, `journey`, `value`, `identity`, `risk`, `provenance`.

## Communications 360

Product surface id: `communications360`
Contract status: `source_aligned`
Subject kinds: `message`, `thread`, `profile`, `campaign`, `episode`, `agent`, `journey`, `source`

Governed view of communication facts, delivery and engagement evidence, campaign and journey context, and applicable consent policy.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `message` | 10/11 | 0/0 | `risk_flags` |
| `thread` | 10/11 | 0/0 | `risk_flags` |
| `profile` | 11/11 | 0/0 | — |
| `campaign` | 10/11 | 0/0 | `risk_flags` |
| `episode` | 10/11 | 0/0 | `risk_flags` |
| `agent` | 11/11 | 0/0 | — |
| `journey` | 10/11 | 0/0 | `risk_flags` |
| `source` | 11/11 | 0/0 | — |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `agent_authorship` | required |  | `communication_facts`, `delegations`, `entities` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `agent_authorship` | — | Disclosed: 1 limitation(s) | Observed agent author bindings with exact event-time delegation decisions when tenant, parties, provider reference, and communication scope resolve. |
| `campaign_links` | required |  | `communication_facts`, `campaign_touchpoints` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `campaign_links` | — | — | Explicit campaign scoped communication and touchpoint refs. |
| `evidence_trace` | required |  | `communication_facts`, `evidence` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `evidence_trace` | — | — | Communication fact and message evidence with partial source provenance. |
| `journey_links` | required |  | `communication_facts`, `journeys` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `journey_links` | — | Disclosed: 1 limitation(s) | Explicit journey references on in-scope communication facts resolved to current tenant journey versions. |
| `message_inventory` | required |  | `communication_facts`, `evidence` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `message_inventory` | — | — | Bounded observed messages with evidence, including exact source-linked Silver facts revalidated against durable provider-thread observations. |
| `participants` | required |  | `communication_facts`, `entities`, `identity`, `evidence` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `participants` | — | Disclosed: 1 limitation(s) | Bounded latest authenticated participant rosters joined to explicit canonical Conversation membership and exact tenant-owned identity evidence. |
| `policy_state` | required |  | `communication_facts`, `consent_policy_decisions`, `evidence` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `policy_state` | — | Disclosed: 1 limitation(s) | Current server-consent decisions for exact tenant-scoped recipient and purpose pairs, separated from historical communication-time decisions. |
| `profile_links` | required |  | `communication_facts`, `entity_registry`, `evidence`, `identity` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `profile_links` | — | Disclosed: 1 limitation(s) | Explicit profile identifiers on evidence-backed communication facts resolved against exact tenant profile records and the same canonical human entity. |
| `response_events` | required |  | `communication`, `communication_facts`, `evidence`, `identity` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `response_events` | — | Disclosed: 1 limitation(s) | Response-like canonical acts and durable Silver replies with exact provider-reported In-Reply-To target associations, independent of actor identity or causal outcomes. |
| `risk_flags` | required |  | `communication_facts`, `consent_policy_decisions`, `evidence`, `identity`, `risk_assessments`, `risk_outputs`, `risk_signals` | `communication360` (primary): subjects `agent`, `profile`, `source`; `risk_flags` | — | Disclosed: 1 limitation(s) | Exact-subject canonical RiskSignal and RiskAssessment observations for resolved agents and sources and mapped recipient entities after current analytics consent; message-edge propagation is never inferred. |
| `thread_summary` | required |  | `communication_facts` | `communication360` (primary): subjects `agent`, `campaign`, `episode`, `journey`, `message`, `profile`, `source`, `thread`; `thread_summary` | — | Disclosed: 1 limitation(s) | Bounded provider/account/thread message composition with explicit authenticated canonical Conversation membership; full upstream history remains unknown. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `communication360` | `catalog_only` (primary) | `implemented` | `communication360.read`, `communication360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `campaign_touchpoints`, `communication`, `communication_facts`, `consent_policy_decisions`, `delegations`, `entities`, `entity_registry`, `evidence`, `identity`, `journeys`, `risk_assessments`, `risk_outputs`, `risk_signals`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `agent_authorship` 900s (communication_facts), `campaign_links` 900s (campaign_touchpoints, communication_facts), `evidence_trace` 900s (communication_facts), `journey_links` 900s (communication_facts), `message_inventory` 900s (communication_facts), `participants` 900s (communication_facts), `policy_state` 900s (communication_facts), `profile_links` 900s (communication_facts), `response_events` 900s (communication_facts), `risk_flags` 900s (communication_facts, risk_outputs), `thread_summary` 900s (communication_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `7`; lens ids: `communications`, `identity`, `campaign`, `journey`, `risk`, `policy`, `provenance`.

## Episode 360

Product surface id: `episode360`
Contract status: `source_aligned`
Subject kinds: `episode`, `entity`, `campaign`

Governed time-bounded view of related events and journey activity, with entity context, evidence, and optional outcomes.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `episode` | 11/11 | 1/1 | — |
| `entity` | 0/11 | 1/1 | `agent_handoffs`, `attribution_links`, `communications`, `conversion_events`, `episode_summary`, `evidence_trace`, `participants`, `risk_flags`, `sessions`, `timeline`, `touchpoints` |
| `campaign` | 0/11 | 1/1 | `agent_handoffs`, `attribution_links`, `communications`, `conversion_events`, `episode_summary`, `evidence_trace`, `participants`, `risk_flags`, `sessions`, `timeline`, `touchpoints` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `agent_handoffs` | required |  | `agent_executions`, `delegations`, `episode_facts`, `episode_journey_authority_records` | `episode360` (primary): subjects `episode`; `interactions`, `evidence` | — | Disclosed: 1 limitation(s) | Explicit exact-episode link joining the canonical agent execution, delegation grant and episode source event with persisted evidence. |
| `attribution_links` | required |  | `attribution_credits`, `attribution_runs`, `canonical_conversions`, `episode_facts`, `episode_journey_authority_records`, `outcome_facts` | `episode360` (primary): subjects `episode`; `outcomes`, `evidence` | — | Disclosed: 1 limitation(s) | Explicit exact-episode and outcome link joining canonical conversion, attribution run and credit evidence. |
| `communications` | required |  | `communication_facts` | `communication360` (supporting): subjects `episode`; `interactions` | — | Disclosed: 1 limitation(s) | Bounded exact tenant episode_id or episode_ids-linked canonical communication facts with event-time and anchored receipt-time filtering; message history and complete conversation membership remain unavailable. |
| `conversion_events` | required |  | `episode_facts`, `outcome_facts`, `evidence` | `episode360` (primary): subjects `episode`; `outcomes` | — | Disclosed: 1 limitation(s) | Canonical conversion outcomes explicitly referenced by exact tenant episode records; only registered conversion definitions are admitted. |
| `entity_and_relationship_context` | optional |  | `campaign_facts`, `episode_facts`, `graph`, `identity`, `relationship_facts`, `entity_registry`, `observations`, `temporal` | `profile360` (primary): subjects `entity`, `episode`; `evidence`, `state`, `summary`; `relationship360` (supporting): subjects `entity`, `episode`; `interactions`, `evidence`; `episode360` (supporting): subjects `campaign`, `entity`, `episode`; `episode_context`; `campaign360` (primary): subjects `campaign`; `evidence`, `state`, `summary` | — | — | Canonical identity for entity and episode subjects, campaign identity for campaign subjects, and graph relationships where the subject has a supported entity graph. |
| `episode_summary` | required |  | `episode_facts`, `evidence` | `episode360` (primary): subjects `episode`; `summary`, `evidence` | — | — | Exact tenant episode record with evidence lineage. |
| `evidence_trace` | required |  | `episode_facts`, `evidence` | `episode360` (primary): subjects `episode`; `evidence` | — | — | Episode record and lineage refs; source event provenance is partial. |
| `participants` | required |  | `episode_facts` | `episode360` (primary): subjects `episode`; `interactions`, `episode_context` | — | — | Primary user or agent subject reference only; full participant resolution is pending. |
| `risk_flags` | required |  | `episode_facts`, `risk_signals`, `risk_outputs` | `episode360` (primary): subjects `episode`; `risk_flags` | — | Disclosed: 1 limitation(s) | Current canonical RiskSignals for an exact tenant episode primary subject; no episode-to-risk causality is inferred. |
| `sessions` | required |  | `episode_facts` | `episode360` (primary): subjects `episode`; `episode_context` | — | — | Primary session reference only; session inventory is pending. |
| `timeline` | required |  | `episode_facts`, `episode_journey_authority_records`, `temporal`, `silver_semantic_observations`, `evidence` | `episode360` (primary): subjects `episode`; `timeline` | — | Disclosed: 1 limitation(s) | Typed episode observation references joined by exact tenant, source namespace, observation ID, source event, association time, and semantic Silver evidence within bounded temporal context. |
| `touchpoints` | required |  | `episode_facts`, `campaign_touchpoints` | `episode360` (primary): subjects `episode`; `interactions` | — | Disclosed: 1 limitation(s) | Exact tenant touchpoints explicitly linked by canonical episode records; journey touchpoints remain separate from attribution credits. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `communication360` | `catalog_only` (supporting) | `implemented` | `communication360.read`, `communication360.explore` |
| `campaign360` | `catalog_only` (primary) | `in_flight` | `campaign360.read`, `campaign360.explore` |
| `episode360` | `catalog_only` (primary) | `in_flight` | `episode360.read`, `episode360.explore` |
| `profile360` | `catalog_only` (primary) | `in_flight` | `profile360.read`, `profile360.explore` |
| `relationship360` | `catalog_only` (supporting) | `in_flight` | `relationship360.read`, `relationship360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `agent_executions`, `attribution_credits`, `attribution_runs`, `campaign_facts`, `campaign_touchpoints`, `canonical_conversions`, `communication_facts`, `delegations`, `episode_facts`, `episode_journey_authority_records`, `evidence`, `graph`, `identity`, `outcome_facts`, `relationship_facts`, `risk_signals`, `silver_semantic_observations`, `temporal`, `risk_outputs`, `entity_registry`, `observations`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `communications` 86400s (communication_facts), `entity_and_relationship_context` 86400s (relationship_facts), `risk_flags` 86400s (risk_outputs), `touchpoints` 86400s (campaign_touchpoints).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `activity`, `journey`, `communications`, `campaign`, `identity`, `location`, `risk`, `provenance`.

## Execution 360

Product surface id: `execution360`
Contract status: `source_aligned`
Subject kinds: `agent`, `entity`, `episode`, `execution`, `workflow_run`

Governed view of one execution lifecycle, attributed actors and delegation, action/tool/resource activity, evidence, and outcomes.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `agent` | 11/11 | 0/0 | — |
| `entity` | 11/11 | 0/0 | — |
| `episode` | 11/11 | 0/0 | — |
| `execution` | 11/11 | 0/0 | — |
| `workflow_run` | 2/11 | 0/0 | `actor_attribution`, `approval_chain`, `authority_check`, `failures`, `inputs_outputs`, `latency_cost`, `plan_steps`, `risk_events`, `tool_calls` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `actor_attribution` | required | `slotActorAttribution` | `agent_access`, `agent_entities`, `identity` | `execution360` (supporting): subjects `agent`, `entity`, `episode`, `execution`; `evidence`, `state` | — | — | Required Execution 360 blueprint slot: actor attribution. |
| `approval_chain` | required | `slotActorAttribution`, `slotAuthorityDecision` | `agent_access`, `agent_entities`, `commerce`, `identity` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`; `interactions` | — | Disclosed: 1 limitation(s) | Exact tenant-scoped x402 commerce approval requests and decisions linked to admitted agent execution records and lifecycle action/resource references where recorded. |
| `authority_check` | required | `slotActorAttribution`, `slotAuthorityDecision` | `agent_access`, `agent_entities`, `identity` | `execution360` (supporting): subjects `agent`, `entity`, `episode`, `execution`; `evidence`, `state` | — | Disclosed: 1 limitation(s) | Required Execution 360 blueprint slot: authority check. |
| `evidence_trace` | required |  | `evidence`, `source_provenance`, `ai_execution_facts` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`, `workflow_run`; `evidence` | — | Disclosed: 1 limitation(s) | Exact execution and invocation evidence, plus bounded Bronze ingress provenance for admitted external telemetry events. |
| `execution_summary` | required |  | `agent_executions`, `execution_facts`, `ai_execution_facts` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`, `workflow_run`; `state`, `summary` | — | Disclosed: 1 limitation(s) | Required Execution 360 blueprint slot: execution summary. |
| `failures` | required |  | `agent_executions`, `execution_facts` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`; `state`, `summary` | — | — | Required Execution 360 blueprint slot: failures. |
| `inputs_outputs` | required |  | `actions`, `agent_executions`, `execution_facts`, `resources`, `tools` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`; `evidence`, `interactions`, `state`, `summary`, `timeline` | — | — | Required Execution 360 blueprint slot: inputs outputs. |
| `latency_cost` | required |  | `agent_executions`, `ai_execution_facts`, `economic_facts`, `execution_facts`, `outcome_facts` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`; `state`, `summary` | — | Disclosed: 1 limitation(s) | Server lifecycle duration and exact action-linked AI invocation latency and selected-cost evidence by currency. |
| `plan_steps` | required |  | `agent_executions`, `episode_facts`, `events`, `execution_facts`, `temporal_kernel` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`; `episode_context`, `evidence`, `state`, `summary`, `timeline` | — | — | Required Execution 360 blueprint slot: plan steps. |
| `risk_events` | required |  | `agent_executions`, `execution_facts`, `risk_signals`, `risk_assessments` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`; `interactions` | — | Disclosed: 1 limitation(s) | Bounded current RiskSignals and RiskAssessment snapshots joined by exact tenant/execution subject to lifecycle-admitted executions; producer coverage, assessment history, freshness, and causal attribution remain unknown. |
| `tool_calls` | required |  | `actions`, `execution_facts`, `resources`, `tools` | `execution360` (primary): subjects `agent`, `entity`, `episode`, `execution`; `evidence`, `interactions` | — | Disclosed: 1 limitation(s) | Tenant-scoped CALLED_TOOL lifecycle observations and separately validated server-owned MCP invocation receipts joined to admitted executions and canonical agent identity; general external effects and producer coverage remain unknown. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `execution360` | `catalog_only` (primary) | `in_flight` | `execution360.read`, `execution360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `actions`, `agent_access`, `agent_entities`, `agent_executions`, `ai_execution_facts`, `commerce`, `economic_facts`, `episode_facts`, `events`, `evidence`, `execution_facts`, `identity`, `outcome_facts`, `resources`, `risk_assessments`, `risk_signals`, `source_provenance`, `temporal_kernel`, `tools`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `actor_attribution` 900s (agent_access), `approval_chain` 900s (agent_access), `authority_check` 900s (agent_access), `evidence_trace` 900s (ai_execution_facts), `execution_summary` 900s (ai_execution_facts, execution_facts), `failures` 900s (execution_facts), `inputs_outputs` 900s (execution_facts), `latency_cost` 900s (ai_execution_facts, economic_facts, execution_facts), `plan_steps` 900s (execution_facts), `risk_events` 900s (execution_facts), `tool_calls` 900s (execution_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `execution`, `authority`, `agentic`, `identity`, `policy`, `risk`, `provenance`, `value`.

## Identity 360

Product surface id: `identity360`
Contract status: `source_aligned`
Subject kinds: `entity`, `agent`, `source`

Governed view of resolved identities, source identifiers, actor bindings, relationships, and supporting evidence.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 10/10 | 3/3 | — |
| `agent` | 10/10 | 2/3 | `relationship_identity_context` |
| `source` | 10/10 | 0/3 | `actor_and_agent_binding`, `relationship_identity_context`, `resolved_subject_identity` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `actor_and_agent_binding` | optional |  | `agent_access`, `agent_entities`, `agent_entity` | `agent360` (primary): subjects `agent`, `entity`; `evidence`, `state`; `execution360` (supporting): subjects `agent`, `entity`; `evidence`, `state` | — | — | Optional Aether provider context retained for Identity 360: actor and agent binding. |
| `aliases` | required |  | `identity`, `evidence` | — | `Identity360Provider` (runtime_wired) | — | Required Identity 360 blueprint slot: aliases. |
| `confidence` | required |  | `identity`, `evidence` | — | `Identity360Provider` (runtime_wired) | — | Required Identity 360 blueprint slot: confidence. |
| `conflicts` | required |  | `identity`, `evidence` | — | `Identity360Provider` (runtime_wired) | — | Required Identity 360 blueprint slot: conflicts. |
| `devices_sessions` | required |  | `identity`, `source_provenance`, `evidence` | — | `Identity360Provider` (runtime_wired) | — | Required Identity 360 blueprint slot: devices sessions. |
| `evidence_trace` | required |  | `identity`, `source_provenance`, `evidence` | — | `Identity360Provider` (runtime_wired) | — | Required Identity 360 blueprint slot: evidence trace. |
| `identifier_inventory` | required |  | `identity`, `source_provenance`, `evidence` | — | `Identity360Provider` (runtime_wired) | — | Required Identity 360 blueprint slot: identifier inventory. |
| `match_evidence` | required |  | `identity`, `entities`, `entity_registry`, `evidence` | — | `Identity360Provider` (runtime_wired) | — | Required Identity 360 blueprint slot: match evidence. |
| `namespace_map` | required |  | `identity`, `provider_registry`, `source_provenance`, `evidence` | — | `Identity360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Maps an exact source-system identity namespace to an already registered provider runtime identity without inferring a provider from namespace prefixes. |
| `policy_redactions` | required |  | `identity`, `evidence` | — | `Identity360Provider` (runtime_wired) | — | Required Identity 360 blueprint slot: policy redactions. |
| `relationship_identity_context` | optional |  | `graph`, `relationship_facts` | `relationship360` (primary): subjects `entity`; `evidence`, `interactions` | — | — | Optional Aether provider context retained for Identity 360: relationship identity context. |
| `resolved_subject_identity` | optional |  | `entity_registry`, `identity` | `profile360` (primary): subjects `agent`, `entity`; `state`, `summary` | — | — | Optional Aether provider context retained for Identity 360: resolved subject identity. |
| `wallets` | required |  | `entity_wallets`, `evidence`, `identity`, `source_provenance` | — | `Identity360Provider` (runtime_wired) | Disclosed: 1 limitation(s) | Exact canonical-entity wallet inventory joined to historical verification evidence; current wallet control and completeness remain unknown. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `agent360` | `catalog_only` (primary) | `in_flight` | `agent360.read`, `agent360.explore` |
| `execution360` | `catalog_only` (supporting) | `in_flight` | `execution360.read`, `execution360.explore` |
| `profile360` | `catalog_only` (primary) | `in_flight` | `profile360.read`, `profile360.explore` |
| `relationship360` | `catalog_only` (primary) | `in_flight` | `relationship360.read`, `relationship360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| `Identity360Provider` | `surface_authority_reader` | `runtime_wired` | `agent`, `entity`, `source` | `identifier_inventory`, `namespace_map`, `match_evidence`, `conflicts`, `confidence`, `aliases`, `devices_sessions`, `wallets`, `policy_redactions`, `evidence_trace` | `services/api/identity/identity/identity360_provider.py` | `services/api/shared/intelligence_projections/frame_runtime.py` |

### Authority and governance contract

Canonical authorities: `agent_access`, `agent_entities`, `agent_entity`, `entities`, `entity_registry`, `entity_wallets`, `evidence`, `graph`, `identity`, `provider_registry`, `relationship_facts`, `source_provenance`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `actor_and_agent_binding` 86400s (agent_access), `relationship_identity_context` 86400s (relationship_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `5`; lens ids: `identity`, `provenance`, `policy`, `risk`, `location`.

## Journey 360

Product surface id: `journey360`
Contract status: `source_aligned`
Subject kinds: `journey`, `episode`, `entity`

Governed temporal view of journey state, stages, events, handoffs, and measured outcomes.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `journey` | 11/11 | 2/2 | — |
| `episode` | 0/11 | 2/2 | `agent_interventions`, `attribution`, `communications`, `conversions`, `dropoffs`, `episodes`, `evidence_trace`, `journey_summary`, `recommended_actions`, `stages`, `touchpoints` |
| `entity` | 0/11 | 2/2 | `agent_interventions`, `attribution`, `communications`, `conversions`, `dropoffs`, `episodes`, `evidence_trace`, `journey_summary`, `recommended_actions`, `stages`, `touchpoints` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `agent_interventions` | required |  | `episode_journey_authority_records`, `evidence`, `journey_steps`, `journeys` | `episode360` (primary): subjects `journey`; `interactions` | — | Disclosed: 1 limitation(s) | Explicit current-journey references to agent-family JourneySteps, with exact step evidence; actor identity, authority, and intervention outcome remain unjoined. |
| `attribution` | required |  | `journeys`, `attribution_runs`, `attribution_credits`, `canonical_conversions`, `touchpoints` | `episode360` (primary): subjects `journey`; `journey_attribution` | — | Disclosed: 1 limitation(s) | Active completed attribution credits linked through a same-tenant run for the exact current JourneyVersion. |
| `communications` | required |  | `communication_facts` | `communication360` (primary): subjects `journey`; `evidence`, `interactions` | — | Disclosed: 1 limitation(s) | Bounded tenant-scoped canonical communication facts carrying this exact typed journey_id or journey_ids reference. |
| `conversions` | required |  | `canonical_conversions`, `journeys` | `episode360` (primary): subjects `journey`; `outcomes` | — | Disclosed: 1 limitation(s) | Canonical conversions explicitly referenced by the current JourneyVersion. |
| `dropoffs` | required |  | `episode_journey_authority_records`, `events`, `evidence`, `journey_steps`, `journeys` | `episode360` (primary): subjects `journey`; `summary`, `interactions`, `evidence` | — | Disclosed: 1 limitation(s) | Exact current-version journey abandonment records with evidence-backed journey-step events; missing history does not imply no dropoff. |
| `entity_context` | optional |  | `episode_facts`, `graph`, `identity`, `journeys`, `entity_registry`, `observations`, `temporal` | `profile360` (primary): subjects `entity`, `episode`, `journey`; `summary`, `state`, `evidence` | — | — | Resolved linked user-profile context for entity, journey, or episode subjects; parent identity is not substituted for the requested subject. |
| `episodes` | required |  | `episode_facts` | `episode360` (primary): subjects `journey`; `episode_context` | — | Disclosed: 1 limitation(s) | Tenant-scoped episodes that explicitly record the exact journey ID. |
| `events_and_episode_context` | optional |  | `episode_facts`, `episode_journey_authority_records`, `events`, `journey_steps`, `journeys` | `episode360` (primary): subjects `journey`, `entity`, `episode`; `timeline`, `evidence` | — | — | Events and episode facts associated with the journey. |
| `evidence_trace` | required |  | `campaign_touchpoints`, `episode_journey_authority_records`, `evidence`, `journey_steps`, `journeys` | `episode360` (primary): subjects `journey`; `evidence` | — | — | Journey version, step, and exact touchpoint record refs. |
| `journey_summary` | required |  | `journeys` | `episode360` (primary): subjects `journey`; `summary` | — | Disclosed: 1 limitation(s) | Exact current JourneyVersion record and version evidence. |
| `recommended_actions` | required |  | `actions`, `episode_journey_authority_records`, `journey_steps`, `journeys` | `episode360` (primary): subjects `journey`; `summary`, `interactions`, `evidence` | — | Disclosed: 1 limitation(s) | Exact current-journey-version non-executable action intent records validated against canonical journey and step evidence. |
| `stages` | required |  | `events`, `evidence`, `journeys` | `episode360` (primary): subjects `journey`; `stages` | — | Disclosed: 1 limitation(s) | Versioned source-role markers on exact current-version journey steps, with typed v3.0 role and event evidence; business stages remain distinct. |
| `touchpoints` | required |  | `campaign_touchpoints`, `episode_journey_authority_records`, `journey_steps`, `journeys` | `episode360` (primary): subjects `journey`; `timeline`, `evidence` | — | — | Exact tenant touchpoints named by current JourneyVersion references. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `episode360` | `catalog_only` (primary) | `in_flight` | `episode360.read`, `episode360.explore` |
| `profile360` | `catalog_only` (primary) | `in_flight` | `profile360.read`, `profile360.explore` |
| `communication360` | `catalog_only` (primary) | `implemented` | `communication360.read`, `communication360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `actions`, `attribution_credits`, `attribution_runs`, `campaign_touchpoints`, `canonical_conversions`, `communication_facts`, `entity_registry`, `episode_facts`, `episode_journey_authority_records`, `events`, `evidence`, `graph`, `identity`, `journey_steps`, `journeys`, `observations`, `temporal`, `touchpoints`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `communications` 86400s (communication_facts), `evidence_trace` 86400s (campaign_touchpoints), `journey_summary` 86400s (journeys), `touchpoints` 86400s (campaign_touchpoints).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `9`; lens ids: `journey`, `activity`, `campaign`, `communications`, `value`, `identity`, `agentic`, `location`, `risk`.

## Location 360

Product surface id: `location360`
Contract status: `source_aligned`
Subject kinds: `entity`, `population`, `source`

Governed view of locations and geographic observations linked to entities, populations, and temporal context.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 11/11 | 4/4 | — |
| `population` | 7/11 | 4/4 | `activity_density`, `journeys`, `profiles`, `value` |
| `source` | 7/11 | 3/4 | `activity_density`, `journeys`, `population_context`, `profiles`, `value` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `activity_density` | required |  | `geo_observations`, `gold_temporal_heatmap`, `context_capsules`, `geo_temporal_timezone_assertions`, `locations` | `geographic360` (primary): subjects `entity`; `activity_density` | — | Disclosed: 1 limitation(s) | Tenant-scoped heatmap density bins only when an explicit location_id or source_observation_id names the exact canonical location fact. |
| `campaigns` | required |  | `campaign_facts`, `campaign_touchpoints`, `locations`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`, `population`, `source`; `campaigns` | — | Disclosed: 1 limitation(s) | Exact campaigns linked to a canonical location fact. |
| `entity_graph_context` | optional |  | `entity_graph`, `graph`, `context_capsules`, `locations`, `entity_registry`, `identity` | `geographic360` (primary): subjects `entity`, `population`, `source`; `summary`, `findings`; `profile360` (supporting): subjects `entity`; `summary`, `findings` | — | — | Entity graph context linked to locations. |
| `evidence_trace` | required |  | `locations`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`, `population`, `source`; `evidence`, `state` | — | — | Location fact and source observation references at allowed precision. |
| `geo_hierarchy` | required |  | `locations`, `geo_observations`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`, `population`, `source`; `state`, `evidence` | — | — | Recorded geographic labels at source supported precision. |
| `geographic_observations` | optional |  | `geo_observations`, `temporal`, `context_capsules`, `locations` | `geographic360` (primary): subjects `entity`, `population`, `source`; `timeline`, `evidence` | — | — | Observed geographic facts and their temporal context. |
| `journeys` | required |  | `journeys`, `locations`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`; `journeys` | — | Disclosed: 1 limitation(s) | Exact journeys linked to a canonical location fact. |
| `location_identity_and_state` | optional |  | `locations`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`, `population`, `source`; `summary`, `state`, `evidence` | — | — | Location registry and geographic context. |
| `normalization` | required |  | `locations` | `geographic360` (primary): subjects `entity`, `population`, `source`; `normalization` | — | Disclosed: 1 limitation(s) | Canonical location-fact source links, capsule transformation version, and materialization time; raw record and validation lineage are explicit unknowns. |
| `place_summary` | required |  | `locations`, `geo_observations`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`, `population`, `source`; `summary`, `state` | — | — | Best supported place fact at policy capped precision. |
| `population_context` | optional |  | `population_definitions`, `cohort_membership` | `population360` (primary): subjects `entity`, `population`; `summary`, `state`, `findings` | — | — | Population context for a location. |
| `profiles` | required |  | `identity`, `locations`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`; `profiles` | — | Disclosed: 1 limitation(s) | Profiles linked to place with profile policy applied. |
| `risk` | required |  | `locations`, `risk_outputs`, `risk_signals`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`, `population`, `source`; `risk` | — | Disclosed: 1 limitation(s) | Risk outputs linked to place with evidence. |
| `timezone` | required |  | `geo_temporal_timezone_assertions`, `locations`, `temporal`, `context_capsules` | `geographic360` (primary): subjects `entity`, `population`, `source`; `state`, `evidence` | — | Disclosed: 1 limitation(s) | Verified time zone and temporal conversion evidence. |
| `value` | required |  | `canonical_conversions`, `economic_facts`, `locations`, `context_capsules`, `geo_temporal_timezone_assertions` | `geographic360` (primary): subjects `entity`; `value` | — | Disclosed: 1 limitation(s) | Economic facts linked to place without subject inference. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `geographic360` | `catalog_only` (primary) | `implemented` | `geographic360.read`, `geographic360.explore` |
| `population360` | `catalog_only` (primary) | `implemented` | `population360.read`, `population360.explore` |
| `profile360` | `catalog_only` (supporting) | `in_flight` | `profile360.read`, `profile360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `canonical_conversions`, `campaign_facts`, `campaign_touchpoints`, `cohort_membership`, `context_capsules`, `economic_facts`, `entity_graph`, `geo_observations`, `geo_temporal_timezone_assertions`, `gold_temporal_heatmap`, `graph`, `identity`, `journeys`, `locations`, `population_definitions`, `risk_outputs`, `risk_signals`, `temporal`, `entity_registry`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `activity_density` 86400s (geo_observations), `geo_hierarchy` 86400s (geo_observations), `geographic_observations` 86400s (geo_observations), `place_summary` 86400s (geo_observations), `risk` 86400s (risk_outputs), `value` 86400s (economic_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `location`, `identity`, `journey`, `signals`, `campaign`, `value`, `risk`, `provenance`.

## Memory 360

Product surface id: `memory360`
Contract status: `source_aligned`
Subject kinds: `entity`, `semantic_entity`

Governed temporal and evidentiary view of entity and agent history, episodes, and observed state; it does not own memory truth.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 10/10 | 0/0 | — |
| `semantic_entity` | 10/10 | 0/0 | — |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `cards` | required |  | `consent_policy_decisions`, `semantic_context_cards`, `semantic_memory_records` | `memory360` (primary): subjects `entity`, `semantic_entity`; `cards` | — | Disclosed: 1 limitation(s) | Append-only exact tenant/subject context-card records with source-memory evidence and recorded policy disposition. |
| `conflicts` | required |  | `semantic_memory_graph` | `memory360` (primary): subjects `entity`, `semantic_entity`; `conflicts` | — | — | Derived stance-split conflict objects reproduced from the current Gold reducer contradiction, naming the exact observations on each side. |
| `decay` | required |  | `semantic_memory_graph` | `memory360` (primary): subjects `entity`, `semantic_entity`; `decay` | — | — | Per-observation recency decay weights recomputed with the Gold reducer version and half-life that produced the current state. |
| `embeddings_meta` | required |  | `consent_policy_decisions`, `semantic_context_cards`, `semantic_embedding_metadata` | `memory360` (primary): subjects `entity`, `semantic_entity`; `embeddings_meta` | — | Disclosed: 1 limitation(s) | Append-only exact tenant/subject embedding producer metadata linked through canonical context cards and source evidence. |
| `evidence_trace` | required |  | `semantic_memory_graph`, `evidence` | `memory360` (primary): subjects `entity`, `semantic_entity`; `evidence_trace` | — | — | Gold and active Silver semantic record lineage. |
| `memories` | required |  | `semantic_memory_graph`, `semantic_memory_records`, `silver_semantic_observations`, `consent_policy_decisions` | `memory360` (primary): subjects `entity`, `semantic_entity`; `memories` | — | Disclosed: 1 limitation(s) | Required memory360 slot: memories. |
| `policy_state` | required |  | `semantic_memory_records`, `consent_policy_decisions`, `evidence` | `memory360` (primary): subjects `entity`, `semantic_entity`; `policy_state` | — | Disclosed: 1 limitation(s) | Required memory360 slot: policy state. |
| `semantic_summary` | required |  | `semantic_memory_graph` | `memory360` (primary): subjects `entity`, `semantic_entity`; `semantic_summary` | — | — | Current Gold semantic entity state with explicit scope and provenance. |
| `source_links` | required |  | `semantic_memory_graph`, `source_provenance` | `memory360` (primary): subjects `entity`, `semantic_entity`; `source_links` | — | — | Exact tenant scoped semantic observation source event references, each joined to its unique same-tenant Bronze event record by event id, type, and time. |
| `topics` | required |  | `semantic_memory_graph` | `memory360` (primary): subjects `entity`, `semantic_entity`; `topics` | — | — | Derived reducer topic labels with inferred epistemic state. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `memory360` | `catalog_only` (primary) | `in_flight` | `memory360.read` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `consent_policy_decisions`, `evidence`, `semantic_context_cards`, `semantic_embedding_metadata`, `semantic_memory_graph`, `semantic_memory_records`, `silver_semantic_observations`, `source_provenance`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Maximum age is unset pending authority-specific configuration.

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `6`; lens ids: `semantic-memory`, `topic`, `identity`, `provenance`, `risk`, `policy`.

## Profile 360

Product surface id: `profile360`
Contract status: `source_aligned`
Subject kinds: `entity`, `agent`

Governed entity-level contextual frame combining identity, observations, relationships, evidence, and optional risk and value context.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 13/13 | 6/6 | — |
| `agent` | 3/13 | 4/6 | `communications`, `evidence_trace`, `identity_spine`, `journey_participation`, `known_unknown_resolution`, `likely_next_states`, `location_temporal`, `relationship_context`, `relationships`, `risk_context`, `session_history`, `syndicates` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `agent_delegations` | required |  | `agent_access`, `agent_executions`, `identity` | `profile360` (primary): subjects `agent`, `entity`; `agent_delegations`, `agent_timeline` | — | Disclosed: 1 limitation(s) | Current delegation and action-scoped authority evidence for an exact Agent subject or canonical Agent entity; for a person entity, the agents acting for that person by recorded grant or declared beneficiary (agent:manage only); unbound profiles remain unknown. |
| `communications` | required |  | `communication_facts` | `profile360` (primary): subjects `entity`; `interactions` | — | Disclosed: 1 limitation(s) | Exact tenant-scoped recipient messages for a resolved profile entity with recorded consent; sender identity, unknown consent, threads, and semantic interaction remain unknown. |
| `economic_value_context` | optional |  | `ai_execution_facts`, `economic_facts`, `outcome_facts` | `economic360` (primary): subjects `entity`, `agent`; `summary`, `evidence`, `outcomes`; `outcome360` (supporting): subjects `entity`; `outcomes`, `evidence` | — | — | Economic facts and measured outcomes. |
| `entity_identity` | optional |  | `identity`, `entity_registry` | `profile360` (primary): subjects `entity`, `agent`; `summary`, `state` | — | — | Resolved entity identity and registry context. |
| `evidence_and_limitations` | optional |  | `evidence`, `entity_registry`, `graph`, `identity`, `observations`, `temporal` | `profile360` (primary): subjects `entity`, `agent`; `evidence`, `findings` | — | — | Evidence supporting the displayed profile claims. |
| `evidence_trace` | required |  | `evidence`, `entity_registry`, `graph`, `identity`, `observations`, `temporal` | `profile360` (primary): subjects `entity`; `evidence`, `findings` | — | — | Source references and coverage limits for the exact tenant profile. |
| `identity_spine` | required |  | `identity`, `entity_registry` | `profile360` (primary): subjects `entity`; `summary`, `state` | — | — | Exact tenant profile and canonical entity identity; other identifier resolution remains unknown. |
| `journey_participation` | required |  | `journeys` | `profile360` (primary): subjects `entity`; `journeys` | — | — | Current journey versions joined by exact tenant and typed profile ID; history and completeness remain explicit. |
| `known_unknown_resolution` | required |  | `identity`, `entity_registry` | `profile360` (primary): subjects `entity`; `summary`, `state` | — | — | Known canonical entity identity and stated unresolved limits, without inferring an anonymous match. |
| `likely_next_states` | required |  | `analytics_events`, `consent_policy_decisions`, `identity_source_identities`, `model_artifact_registry`, `model_governance`, `outcome_facts`, `profile_prediction_outputs` | `profile360` (primary): subjects `entity`; `likely_next_states` | — | Disclosed: 1 limitation(s) | Policy-admitted append-only future-state predictions for an exact canonical human entity, versioned state schema, active production artifact checksum, source event evidence, and bounded validity and freshness. |
| `location_temporal` | required |  | `geo_observations`, `temporal`, `context_capsules`, `locations` | `geographic360` (primary): subjects `entity`; `evidence`, `timeline` | — | Disclosed: 1 limitation(s) | Tenant-scoped observed location facts and their recorded temporal bounds for the exact entity subject. |
| `observed_state_and_activity` | optional |  | `observations`, `graph`, `temporal`, `communication_facts`, `entity_registry`, `identity` | `profile360` (primary): subjects `entity`, `agent`; `state`, `timeline`, `interactions` | — | — | Observed state and temporal activity with explicit provenance. |
| `relationship_context` | optional |  | `graph`, `relationship_facts` | `profile360` (primary): subjects `entity`; `relationships` | — | — | Relationship context through the Profile360 identity and policy gate. |
| `relationships` | required |  | `graph`, `relationship_facts` | `profile360` (primary): subjects `entity`; `relationships` | — | Disclosed: 1 limitation(s) | Tenant-scoped canonical human profile identity gates a nested Relationship360 read over the exact entity's graph mutation ledger with bounded edge evidence. |
| `risk_context` | optional |  | `risk_outputs`, `model_governance`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `entity`; `summary`, `findings`, `evidence` | — | — | Governed risk and fraud context. |
| `risk_summary` | required |  | `evidence`, `risk_outputs`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `entity`; `evidence`, `findings`, `state`, `summary` | — | Disclosed: 1 limitation(s) | Tenant-exact Risk360 assessment and evidence for the same canonical entity or Agent subject; no profile identity is inferred. |
| `session_history` | required |  | `analytics_events`, `evidence`, `identity` | `profile360` (primary): subjects `entity`; `sessions` | — | Disclosed: 1 limitation(s) | Resolved tenant/profile identities join exact analytics session rollups and identity-owned activity event IDs in the requested window. |
| `syndicates` | required |  | `cohort_membership`, `evidence`, `population_definitions` | `profile360` (primary): subjects `entity`; `syndicates` | — | Disclosed: 1 limitation(s) | Exact current tenant entity membership in an explicitly opted-in Syndicates population, verified by the live graph ledger edge. |
| `value_summary` | required |  | `ai_execution_facts`, `economic_facts`, `outcome_facts` | `economic360` (primary): subjects `agent`, `entity`; `evidence`, `summary`; `outcome360` (supporting): subjects `entity`; `outcomes`, `evidence` | — | Disclosed: 1 limitation(s) | Direct tenant-scoped economic facts for the exact canonical entity or Agent subject; measured outcomes and attribution remain unresolved. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `economic360` | `catalog_only` (primary) | `implemented` | `economic360.read`, `economic360.explore` |
| `outcome360` | `catalog_only` (supporting) | `implemented` | `outcome360.read`, `outcome360.explore` |
| `profile360` | `catalog_only` (primary) | `in_flight` | `profile360.read`, `profile360.explore` |
| `geographic360` | `catalog_only` (primary) | `implemented` | `geographic360.read`, `geographic360.explore` |
| `risk360` | `catalog_only` (primary) | `implemented` | `risk360.read`, `risk360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `agent_access`, `agent_executions`, `ai_execution_facts`, `analytics_events`, `cohort_membership`, `communication_facts`, `consent_policy_decisions`, `economic_facts`, `entity_registry`, `evidence`, `geo_observations`, `graph`, `identity`, `identity_source_identities`, `journeys`, `model_artifact_registry`, `model_governance`, `observations`, `outcome_facts`, `population_definitions`, `profile_prediction_outputs`, `relationship_facts`, `risk_outputs`, `temporal`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers`, `context_capsules`, `locations`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `agent_delegations` 86400s (agent_access), `communications` 3600s (communication_facts), `economic_value_context` 86400s (ai_execution_facts, economic_facts), `likely_next_states` 86400s (analytics_events), `location_temporal` 604800s (geo_observations), `observed_state_and_activity` 3600s (communication_facts), `relationship_context` 86400s (relationship_facts), `relationships` 86400s (relationship_facts), `risk_context` 21600s (risk_outputs), `risk_summary` 21600s (risk_outputs), `session_history` 3600s (analytics_events), `value_summary` 86400s (ai_execution_facts, economic_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `10`; lens ids: `identity`, `journey`, `communications`, `agentic`, `relationship`, `value`, `risk`, `location`, `campaign`, `provenance`.

## Risk 360

Product surface id: `risk360`
Contract status: `source_aligned`
Subject kinds: `entity`, `agent`, `source`, `contagion_path`, `relationship`, `cluster`

Governed view of risk findings, evidence, relationship and economic exposure, with explicit coverage and uncertainty.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 8/12 | 6/6 | `agent_amplification`, `financial_contagion`, `policy_flags`, `source_trust` |
| `agent` | 8/12 | 6/6 | `financial_contagion`, `propagation_paths`, `social_contagion`, `source_trust` |
| `source` | 7/12 | 0/6 | `agent_amplification`, `economic_exposure`, `execution_exposure`, `financial_contagion`, `fraud_and_social_patterns`, `policy_flags`, `propagation_paths`, `relationship_network_context`, `risk_assessment_state`, `risk_evidence_and_limitations`, `social_contagion` |
| `contagion_path` | 6/12 | 0/6 | `agent_amplification`, `economic_exposure`, `execution_exposure`, `fraud_and_social_patterns`, `policy_flags`, `propagation_paths`, `relationship_network_context`, `risk_assessment_state`, `risk_evidence_and_limitations`, `risk_summary`, `social_contagion`, `source_trust` |
| `relationship` | 6/12 | 4/6 | `agent_amplification`, `economic_exposure`, `execution_exposure`, `financial_contagion`, `policy_flags`, `propagation_paths`, `social_contagion`, `source_trust` |
| `cluster` | 6/12 | 3/6 | `agent_amplification`, `economic_exposure`, `execution_exposure`, `financial_contagion`, `fraud_and_social_patterns`, `policy_flags`, `propagation_paths`, `social_contagion`, `source_trust` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `agent_amplification` | required |  | `risk_outputs`, `evidence`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`; `evidence`, `findings`, `health` | — | Disclosed: 1 limitation(s) | Persisted agentic delegation abuse signal only for exact agent subject. |
| `anomaly_events` | required |  | `risk_outputs`, `observations`, `risk_signals`, `evidence`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `cluster`, `contagion_path`, `entity`, `relationship`, `source`; `findings`, `evidence`, `health` | — | Disclosed: 1 limitation(s) | Exact tenant and typed-subject Gold anomaly alerts, with optional bounded RiskSignal, event evidence, and Bronze SDK event-record metadata when explicit identifiers match. |
| `audit_history` | required |  | `computation`, `evidence`, `risk_assessments`, `risk_intervention_records`, `bronze_sdk_events`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `cluster`, `contagion_path`, `entity`, `relationship`, `source`; `evidence`, `findings` | — | Disclosed: 1 limitation(s) | Exact-subject assessment-run and intervention histories with bounded, verified direct predecessor links when the stored supersedes reference agrees on tenant, subject, definition, version, and context. |
| `economic_exposure` | optional |  | `ai_execution_facts`, `economic_facts` | `economic360` (primary): subjects `entity`, `agent`; `summary`, `evidence`, `outcomes` | — | — | Economic facts associated with the risk subject and network. |
| `evidence_trace` | required |  | `evidence`, `flow_trace_paths`, `flow_traces`, `risk_assessments`, `risk_outputs`, `risk_signals`, `source_provenance`, `transfers`, `bronze_sdk_events`, `computation`, `entity_graph`, `graph`, `relationship_facts`, `risk_intervention_records`, `social_relationship_evidence_events` | `risk360` (primary): subjects `agent`, `cluster`, `contagion_path`, `entity`, `relationship`, `source`; `evidence`, `findings`, `health` | — | Disclosed: 1 limitation(s) | Exact assessment, signal, and source ingress evidence references. |
| `execution_exposure` | optional |  | `execution_facts` | `execution360` (primary): subjects `entity`, `agent`; `summary`, `timeline`, `evidence` | — | — | Execution facts associated with an agent or execution subject. |
| `financial_contagion` | required |  | `flow_trace_paths`, `flow_traces`, `transfers`, `risk_assessments`, `risk_signals`, `consent_policy_decisions`, `bronze_sdk_events`, `computation`, `entity_graph`, `graph`, `relationship_facts`, `risk_intervention_records`, `social_relationship_evidence_events` | `risk360` (primary): subjects `contagion_path`; `findings` | — | Disclosed: 1 limitation(s) | Exact financial transfer path linked to risk evidence for each node after affirmative current analytics consent for every path entity; causal contagion, exposure, and loss remain unproven. |
| `fraud_and_social_patterns` | optional |  | `fraud_synthesis`, `graph_motifs`, `social_observations` | `fraud360` (primary): subjects `entity`, `relationship`, `agent`; `findings`, `evidence`, `health`; `social360` (supporting): subjects `entity`, `relationship`; `findings`, `evidence` | — | — | Fraud synthesis, graph motifs, and social observations. |
| `interventions` | required |  | `actions`, `risk_intervention_records`, `risk_outputs`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `cluster`, `contagion_path`, `entity`, `relationship`, `source`; `findings`, `evidence`, `health` | — | Disclosed: 1 limitation(s) | Recorded risk interventions and results. |
| `poisoning_evidence` | required |  | `risk_outputs`, `source_provenance`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `cluster`, `contagion_path`, `entity`, `relationship`, `source`; `evidence`, `findings` | — | Disclosed: 1 limitation(s) | Tenant-scoped detector evidence for exact subjects, with versioned lifecycle and evidence references; detector completeness and source reputation remain unknown. |
| `policy_flags` | required |  | `model_governance`, `risk_outputs`, `risk_signals`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`; `evidence`, `findings` | — | Disclosed: 1 limitation(s) | Exact agent risk-signal policy-flag observations with evidence; evaluated flags require versioned model-governance decisions. |
| `propagation_paths` | required |  | `graph`, `relationship_facts`, `consent_policy_decisions`, `evidence`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `entity`; `findings` | — | Disclosed: 1 limitation(s) | Observed, consent-governed social graph paths used as risk investigation context; path evidence alone does not establish risk propagation. |
| `relationship_network_context` | optional |  | `entity_graph`, `relationship_facts`, `graph` | `relationship360` (primary): subjects `agent`, `entity`, `relationship`; `summary`, `interactions`, `evidence`; `risk360` (supporting): subjects `entity`, `relationship`, `cluster`; `summary`, `evidence` | — | — | Entity graph and relationship evidence relevant to risk. |
| `risk_assessment_state` | optional |  | `risk_outputs`, `model_governance`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `entity`, `relationship`, `cluster`; `summary`, `state`, `findings`, `health` | — | — | Risk outputs, model governance context, and assessment state. |
| `risk_evidence_and_limitations` | optional |  | `evidence`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `entity`, `relationship`, `cluster`; `evidence`, `findings` | — | — | Evidence and limitations supporting risk findings. |
| `risk_summary` | required |  | `risk_outputs`, `evidence`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `agent`, `cluster`, `entity`, `relationship`, `source`; `summary`, `state`, `evidence`, `findings` | — | Disclosed: 1 limitation(s) | Exact scoped canonical assessment and dimension state with evidence and confidence. |
| `social_contagion` | required |  | `social_relationship_evidence_events`, `bronze_sdk_events`, `entity_graph`, `relationship_facts`, `risk_signals`, `consent_policy_decisions`, `computation`, `flow_trace_paths`, `flow_traces`, `graph`, `risk_assessments`, `risk_intervention_records`, `transfers` | `risk360` (primary): subjects `entity`; `findings` | — | Disclosed: 1 limitation(s) | Exact source-reported social path evidence joined to tenant-scoped risk, relationship, and event authorities; causality remains unverified. |
| `source_trust` | required |  | `source_provenance`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `source`; `health`, `findings`, `evidence` | — | Disclosed: 1 limitation(s) | Gateway stamped ingress classification for an exact source subject; reliability remains unknown. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `economic360` | `catalog_only` (primary) | `implemented` | `economic360.read`, `economic360.explore` |
| `execution360` | `catalog_only` (primary) | `in_flight` | `execution360.read`, `execution360.explore` |
| `fraud360` | `catalog_only` (primary) | `implemented` | `fraud360.read`, `fraud360.explore` |
| `relationship360` | `catalog_only` (primary) | `in_flight` | `relationship360.read`, `relationship360.explore` |
| `risk360` | `catalog_only` (primary) | `implemented` | `risk360.read`, `risk360.explore` |
| `social360` | `catalog_only` (supporting) | `in_flight` | `social360.read`, `social360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `actions`, `ai_execution_facts`, `bronze_sdk_events`, `computation`, `consent_policy_decisions`, `economic_facts`, `entity_graph`, `evidence`, `execution_facts`, `flow_trace_paths`, `flow_traces`, `fraud_synthesis`, `graph`, `graph_motifs`, `model_governance`, `observations`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_outputs`, `risk_signals`, `social_observations`, `social_relationship_evidence_events`, `source_provenance`, `transfers`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `agent_amplification` 86400s (relationship_facts, risk_outputs), `anomaly_events` 86400s (relationship_facts, risk_outputs), `audit_history` 86400s (relationship_facts), `economic_exposure` 86400s (ai_execution_facts, economic_facts), `evidence_trace` 86400s (relationship_facts, risk_outputs), `execution_exposure` 86400s (execution_facts), `financial_contagion` 86400s (relationship_facts), `interventions` 86400s (relationship_facts, risk_outputs), `poisoning_evidence` 86400s (relationship_facts, risk_outputs), `policy_flags` 86400s (relationship_facts, risk_outputs), `propagation_paths` 86400s (relationship_facts), `relationship_network_context` 86400s (relationship_facts), `risk_assessment_state` 86400s (relationship_facts, risk_outputs), `risk_evidence_and_limitations` 86400s (relationship_facts), `risk_summary` 86400s (relationship_facts, risk_outputs), `social_contagion` 86400s (relationship_facts), `source_trust` 86400s (relationship_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `9`; lens ids: `risk`, `provenance`, `policy`, `identity`, `relationship`, `social`, `value`, `agentic`, `communications`.

## Signals 360

Product surface id: `signals360`
Contract status: `source_aligned`
Subject kinds: `entity`, `signal`, `source`, `event`, `observation`, `stream`

Governed view of risk, fraud, source, social, and outcome signals with evidence and freshness status.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 3/10 | 0/0 | `campaign_links`, `classification`, `linked_entities`, `normalization`, `quality`, `risk_flags`, `source_inventory` |
| `signal` | 2/10 | 0/0 | `campaign_links`, `classification`, `evidence_trace`, `freshness`, `normalization`, `quality`, `signal_summary`, `source_inventory` |
| `source` | 1/10 | 0/0 | `campaign_links`, `classification`, `evidence_trace`, `freshness`, `linked_entities`, `normalization`, `quality`, `signal_summary`, `source_inventory` |
| `event` | 7/10 | 0/0 | `evidence_trace`, `freshness`, `signal_summary` |
| `observation` | 7/10 | 0/0 | `evidence_trace`, `freshness`, `signal_summary` |
| `stream` | 1/10 | 0/0 | `campaign_links`, `classification`, `evidence_trace`, `freshness`, `linked_entities`, `normalization`, `quality`, `signal_summary`, `source_inventory` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `campaign_links` | required |  | `campaign_facts`, `campaign_touchpoints` | `signals360` (primary): subjects `event`, `observation`; `campaign_links` | — | Disclosed: 1 limitation(s) | Exact tenant source-event links from campaign touchpoints, admitted only after the campaign owner resolves the referenced canonical campaign. |
| `classification` | required |  | `events`, `observations`, `silver_semantic_observations` | `signals360` (primary): subjects `event`, `observation`; `classification` | — | Disclosed: 1 limitation(s) | Required signals360 slot: classification. |
| `evidence_trace` | required |  | `behavioral_signals`, `events` | `signals360` (primary): subjects `entity`; `evidence_trace` | — | Disclosed: 1 limitation(s) | Evidence references for bounded derived signal records, traced to the recorded analytics events each engine signal read. |
| `freshness` | required |  | `behavioral_signals`, `events` | `signals360` (primary): subjects `entity`; `freshness` | — | Disclosed: 1 limitation(s) | Whether each stored behavioral-engine signal still reflects the entity's recorded analytics events, and its age against the contract threshold. |
| `linked_entities` | required |  | `behavioral_signals`, `identity` | `signals360` (primary): subjects `signal`, `event`, `observation`; `linked_entities` | — | Disclosed: 1 limitation(s) | Exact tenant signal, event, or observation bindings to active canonical identity subjects; observation IDs join only when recorded as the matching source_event_id. |
| `normalization` | required |  | `observations`, `source_schema` | `signals360` (primary): subjects `event`, `observation`; `normalization` | — | Disclosed: 1 limitation(s) | Exact tenant SDK observation gateway normalization lineage with adapter and envelope schema versions; semantic correctness and producer coverage remain unknown. |
| `quality` | required |  | `ingestion_health`, `source_schema`, `observations` | `signals360` (primary): subjects `event`, `observation`; `quality` | — | Disclosed: 1 limitation(s) | Exact SDK Bronze gateway acceptance and, for an authenticated site namespace, separately observed current site install-signal status; event and fleet health remain unknown. |
| `risk_flags` | required |  | `risk_outputs` | `signals360` (primary): subjects `event`, `observation`, `signal`, `source`, `stream`; `risk_flags` | — | Disclosed: 1 limitation(s) | Required signals360 slot: risk flags. |
| `signal_summary` | required |  | `behavioral_signals` | `signals360` (primary): subjects `entity`; `signal_summary` | — | Disclosed: 1 limitation(s) | Bounded tenant and entity scoped translator-derived signal records. |
| `source_inventory` | required |  | `source_facts`, `source_provenance`, `observations` | `signals360` (primary): subjects `event`, `observation`; `source_inventory` | — | Disclosed: 1 limitation(s) | Authenticated source metadata for an exact SDK event or observation, with an exact current tenant site registration fact when its server-stamped site namespace resolves; fleet inventory remains unknown. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `signals360` | `catalog_only` (primary) | `in_flight` | `signals360.read` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `behavioral_signals`, `campaign_facts`, `campaign_touchpoints`, `events`, `identity`, `ingestion_health`, `observations`, `risk_outputs`, `silver_semantic_observations`, `source_facts`, `source_provenance`, `source_schema`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `campaign_links` 900s (campaign_touchpoints), `risk_flags` 900s (risk_outputs).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `7`; lens ids: `event-signal`, `provenance`, `campaign`, `identity`, `risk`, `location`, `policy`.

## Social 360

Product surface id: `social360`
Contract status: `source_aligned`
Subject kinds: `entity`, `relationship`, `source`, `population`

Governed view of social observations, source-backed relationships, evidence, and optional population or geographic context.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `entity` | 10/10 | 5/5 | — |
| `relationship` | 6/10 | 3/5 | `geographic_context`, `multi_hop_paths`, `population_context`, `social_contagion`, `syndicates`, `trust_edges` |
| `source` | 3/10 | 4/5 | `influence_paths`, `multi_hop_paths`, `population_context`, `propagation`, `risk_edges`, `social_contagion`, `syndicates`, `trust_edges` |
| `population` | 3/10 | 5/5 | `influence_paths`, `multi_hop_paths`, `propagation`, `risk_edges`, `social_contagion`, `syndicates`, `trust_edges` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `communities` | required |  | `social_observations` | `social360` (primary): subjects `entity`, `relationship`, `source`, `population`; `findings`, `evidence` | — | — | Recorded Social Silver community membership observations. |
| `evidence_and_coverage` | optional |  | `evidence`, `source_coverage`, `identity`, `cohort_membership` | `social360` (primary): subjects `entity`, `relationship`, `source`, `population`; `evidence`, `findings`; `source360` (supporting): subjects `source`; `evidence`, `coverage` | — | — | Evidence and source coverage for social claims. |
| `evidence_trace` | required |  | `evidence`, `social_observations` | `social360` (primary): subjects `entity`, `relationship`, `source`, `population`; `evidence` | — | — | Source references for exact scoped social observations. |
| `geographic_context` | optional |  | `geo_observations`, `locations`, `context_capsules` | `geographic360` (primary): subjects `entity`, `source`, `population`; `summary`, `timeline`, `evidence` | — | — | Location context for social observations. |
| `influence_paths` | required |  | `computation`, `graph`, `influence_propagation`, `relationship_facts`, `relationship_fidelity`, `relationship_predicate_registry` | `social360` (primary): subjects `entity`, `relationship`; `influence` | — | Disclosed: 1 limitation(s) | Bounded evidence-backed directed FOLLOWS paths enriched with exact per-hop persisted RelationshipFidelity measurements when their evidence fully matches the graph relationship facts. Paths do not establish actual influence, trust, or causal contagion. |
| `multi_hop_paths` | required |  | `graph`, `relationship_facts` | `social360` (primary): subjects `entity`; `paths` | — | Disclosed: 1 limitation(s) | Bounded observed FOLLOWS edge sequences for an exact entity; no transitive trust, influence, or exhaustive path claim. |
| `population_context` | optional |  | `population_definitions`, `cohort_membership` | `population360` (primary): subjects `entity`, `population`; `summary`, `state`, `evidence` | — | — | Population and cohort context for social observations. |
| `propagation` | required |  | `graph`, `influence_propagation`, `relationship_facts`, `relationship_predicate_registry`, `social_observations` | `social360` (primary): subjects `entity`, `relationship`; `propagation` | — | Disclosed: 1 limitation(s) | Exact tenant-scoped, consent-authorized FOLLOWS paths whose predicates permit propagation analysis; component measurements and full path completeness remain unavailable. |
| `relationship_graph` | optional |  | `relationship_facts`, `graph`, `identity`, `cohort_membership` | `relationship360` (primary): subjects `entity`, `relationship`, `source`, `population`; `summary`, `interactions`, `evidence` | — | — | Relationship facts and graph context. |
| `relationship_map` | required |  | `social_observations` | `social360` (primary): subjects `entity`, `relationship`, `source`, `population`; `findings`, `evidence` | — | — | Recorded Social Silver connection facts; not canonical graph edges. |
| `risk_edges` | required |  | `graph`, `relationship_facts`, `risk_outputs` | `social360` (primary): subjects `entity`, `relationship`; `risk_edges` | — | Disclosed: 1 limitation(s) | Policy governed risk relationship edges. |
| `social_contagion` | required |  | `entity_identity`, `graph`, `relationship_facts`, `risk_outputs`, `risk_signals`, `social_observations`, `social_relationship_evidence_events`, `source_provenance` | `social360` (primary): subjects `entity`; `social_contagion` | — | Disclosed: 1 limitation(s) | Exact source-reported social risk association over a validated canonical entity path with source ingress, risk signal, actor and evidence references; causality remains unverified. |
| `social_observations_and_sources` | optional |  | `social_observations`, `source_facts`, `identity`, `cohort_membership` | `social360` (primary): subjects `entity`, `relationship`, `source`, `population`; `summary`, `timeline`, `interactions`, `evidence` | — | — | Social observations and their source facts. |
| `syndicates` | required |  | `cohort_membership`, `evidence`, `graph`, `population_definitions` | `social360` (primary): subjects `entity`; `syndicates` | — | Disclosed: 1 limitation(s) | Verified syndicate membership and topology. |
| `trust_edges` | required |  | `authenticated_tenant_permission`, `entity_identity`, `relationship_facts`, `social_relationship_evidence_events` | `social360` (primary): subjects `entity`; `trust_edges` | — | Disclosed: 1 limitation(s) | Authenticated tenant operator trust assertion for an exact canonical entity pair, with actor and policy-grant evidence; no inferred trust score or graph edge. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `geographic360` | `catalog_only` (primary) | `implemented` | `geographic360.read`, `geographic360.explore` |
| `population360` | `catalog_only` (primary) | `implemented` | `population360.read`, `population360.explore` |
| `relationship360` | `catalog_only` (primary) | `in_flight` | `relationship360.read`, `relationship360.explore` |
| `social360` | `catalog_only` (primary) | `in_flight` | `social360.read`, `social360.explore` |
| `source360` | `catalog_only` (supporting) | `in_flight` | `source360.read`, `source360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `authenticated_tenant_permission`, `cohort_membership`, `computation`, `entity_identity`, `evidence`, `geo_observations`, `graph`, `identity`, `influence_propagation`, `locations`, `population_definitions`, `relationship_facts`, `relationship_fidelity`, `relationship_predicate_registry`, `risk_outputs`, `risk_signals`, `social_observations`, `social_relationship_evidence_events`, `source_coverage`, `source_facts`, `source_provenance`, `context_capsules`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `geographic_context` 86400s (geo_observations), `influence_paths` 86400s (relationship_facts), `multi_hop_paths` 86400s (relationship_facts), `propagation` 86400s (relationship_facts), `relationship_graph` 86400s (relationship_facts), `risk_edges` 86400s (relationship_facts, risk_outputs), `social_contagion` 86400s (relationship_facts, risk_outputs), `trust_edges` 86400s (relationship_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `relationship`, `social`, `syndicate`, `identity`, `risk`, `communications`, `value`, `provenance`.

## Support 360

Product surface id: `support360`
Contract status: `source_aligned`
Subject kinds: `support_case`, `callback`, `conversation`, `ticket`, `entity`, `agent`, `episode`, `source`

Governed support context composed from communications, episodes and journeys, entity identity, and evidence.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `support_case` | 10/10 | 0/6 | `entity_and_agent_context`, `measured_outcomes`, `risk_context`, `source_lineage_and_coverage`, `support_communications`, `support_episode_and_journey` |
| `callback` | 1/10 | 0/6 | `agents`, `case_summary`, `conversation_history`, `entity_and_agent_context`, `evidence_trace`, `journey_links`, `measured_outcomes`, `participants`, `resolution`, `risk`, `risk_context`, `sla`, `source_lineage_and_coverage`, `support_communications`, `support_episode_and_journey` |
| `conversation` | 10/10 | 0/6 | `entity_and_agent_context`, `measured_outcomes`, `risk_context`, `source_lineage_and_coverage`, `support_communications`, `support_episode_and_journey` |
| `ticket` | 10/10 | 0/6 | `entity_and_agent_context`, `measured_outcomes`, `risk_context`, `source_lineage_and_coverage`, `support_communications`, `support_episode_and_journey` |
| `entity` | 2/10 | 4/6 | `agents`, `callbacks`, `case_summary`, `journey_links`, `measured_outcomes`, `participants`, `resolution`, `risk`, `sla`, `source_lineage_and_coverage` |
| `agent` | 0/10 | 2/6 | `agents`, `callbacks`, `case_summary`, `conversation_history`, `evidence_trace`, `journey_links`, `measured_outcomes`, `participants`, `resolution`, `risk`, `risk_context`, `sla`, `source_lineage_and_coverage`, `support_episode_and_journey` |
| `episode` | 0/10 | 3/6 | `agents`, `callbacks`, `case_summary`, `conversation_history`, `entity_and_agent_context`, `evidence_trace`, `journey_links`, `participants`, `resolution`, `risk`, `risk_context`, `sla`, `source_lineage_and_coverage` |
| `source` | 0/10 | 2/6 | `agents`, `callbacks`, `case_summary`, `conversation_history`, `entity_and_agent_context`, `evidence_trace`, `journey_links`, `measured_outcomes`, `participants`, `resolution`, `risk`, `risk_context`, `sla`, `support_episode_and_journey` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `agents` | required |  | `agent_entities`, `communication_facts`, `support_case_agent_assignment_events`, `support_cases`, `support_case_subjects` | `support360` (primary): subjects `support_case`, `ticket`, `conversation`; `support_agents` | — | Disclosed: 1 limitation(s) | Validated support agent assignments and handoffs. |
| `callbacks` | required |  | `support_callbacks`, `support_callback_events`, `support_cases`, `support_case_events`, `provider_connections`, `evidence`, `support_case_subjects` | `support360` (primary): subjects `support_case`, `callback`, `ticket`, `conversation`; `support_callbacks` | — | Disclosed: 1 limitation(s) | Canonical callback schedule and execution records joined to the exact tenant, support case, provider connection, and retained callback events. |
| `case_summary` | required |  | `support_cases`, `support_case_events`, `provider_connections`, `evidence`, `support_case_subjects` | `support360` (primary): subjects `support_case`, `ticket`, `conversation`; `support_case_summary` | — | Disclosed: 1 limitation(s) | Exact tenant-owned support case identity and observed lifecycle state from persisted source events. |
| `conversation_history` | required |  | `communication_facts`, `evidence`, `provider_connections`, `support_cases`, `support_case_events`, `support_case_subjects` | `support360` (primary): subjects `entity`, `support_case`, `ticket`, `conversation`; `support_conversation_history` | — | Disclosed: 1 limitation(s) | Tenant scoped support communication metadata; bodies require separate content permission. |
| `entity_and_agent_context` | optional |  | `identity`, `agent_entity`, `entity_registry` | `profile360` (primary): subjects `entity`, `agent`; `summary`, `state`; `agent360` (supporting): subjects `entity`, `agent`; `summary`, `state`, `evidence` | — | — | Identity and agent context associated with support activity. |
| `evidence_trace` | required |  | `communication_facts`, `evidence`, `provider_connections`, `support_cases`, `support_case_events`, `support_case_subjects` | `support360` (primary): subjects `entity`, `support_case`, `ticket`, `conversation`; `support_evidence_trace` | — | Disclosed: 1 limitation(s) | Source references for exact support communication metadata or case lifecycle; message bodies are excluded. |
| `journey_links` | required |  | `episode_facts`, `journeys`, `support_case_context_events`, `support_cases`, `support_case_subjects` | `support360` (primary): subjects `support_case`, `ticket`, `conversation`; `support_journey_links` | — | Disclosed: 1 limitation(s) | Exact support case to journey relationships. |
| `measured_outcomes` | optional |  | `outcome_facts` | `outcome360` (primary): subjects `episode`; `outcomes`, `evidence` | — | — | Measured support outcomes where an authoritative provider exists. |
| `participants` | required |  | `communication_facts`, `identity`, `provider_connections`, `support_cases`, `support_case_subjects` | `support360` (primary): subjects `support_case`, `ticket`, `conversation`; `support_participants` | — | Disclosed: 1 limitation(s) | Case participants with identity and content policy. |
| `resolution` | required |  | `support_cases`, `support_case_events`, `support_case_subjects` | `support360` (primary): subjects `support_case`, `ticket`, `conversation`; `support_resolution` | — | Disclosed: 1 limitation(s) | Recorded support outcome and resolution state; lifecycle resolution alone does not prove the business outcome. |
| `risk` | required |  | `evidence`, `provider_connections`, `risk_outputs`, `risk_signals`, `support_case_subjects`, `support_cases`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `support_case`, `ticket`, `conversation`; `summary`, `state`, `evidence`, `findings` | — | Disclosed: 1 limitation(s) | Exact canonical case RiskAssessment and RiskSignal observations, with ticket/conversation scope admitted only through authenticated persisted subject mappings and current verified provider/account connections. |
| `risk_context` | optional |  | `risk_outputs`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `risk_signals`, `social_relationship_evidence_events`, `transfers` | `risk360` (primary): subjects `entity`; `summary`, `findings`, `evidence` | — | — | Risk context from its governing projection, subject to policy. |
| `sla` | required |  | `measurement_contract`, `support_case_context_events`, `support_cases`, `support_case_subjects` | `support360` (primary): subjects `support_case`, `ticket`, `conversation`; `support_sla` | — | Disclosed: 1 limitation(s) | Support service level contract, source timer state, and versioned explicit active elapsed timer comparison. |
| `source_lineage_and_coverage` | optional |  | `source_provenance`, `source_coverage` | `source360` (primary): subjects `source`; `evidence`, `coverage` | — | — | Source provenance and coverage for support context. |
| `support_communications` | optional |  | `communication_facts`, `episode_facts`, `evidence`, `identity`, `provider_connections`, `support_cases` | `support360` (primary): subjects `entity`, `agent`, `episode`, `source`; `summary`, `state`, `timeline`, `evidence`, `interactions`, `outcomes` | — | — | Communication events and interaction evidence. |
| `support_episode_and_journey` | optional |  | `episode_facts`, `journeys`, `events` | `episode360` (primary): subjects `entity`, `episode`; `summary`, `state`, `timeline`, `evidence` | — | — | Episode and journey context for support interactions. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `agent360` | `catalog_only` (supporting) | `in_flight` | `agent360.read`, `agent360.explore` |
| `episode360` | `catalog_only` (primary) | `in_flight` | `episode360.read`, `episode360.explore` |
| `outcome360` | `catalog_only` (primary) | `implemented` | `outcome360.read`, `outcome360.explore` |
| `profile360` | `catalog_only` (primary) | `in_flight` | `profile360.read`, `profile360.explore` |
| `risk360` | `catalog_only` (primary) | `implemented` | `risk360.read`, `risk360.explore` |
| `source360` | `catalog_only` (primary) | `in_flight` | `source360.read`, `source360.explore` |
| `support360` | `catalog_only` (primary) | `in_flight` | `support360.read`, `support360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `agent_entities`, `agent_entity`, `communication_facts`, `episode_facts`, `events`, `evidence`, `identity`, `journeys`, `measurement_contract`, `outcome_facts`, `provider_connections`, `risk_outputs`, `risk_signals`, `source_coverage`, `source_provenance`, `support_callback_events`, `support_callbacks`, `support_case_agent_assignment_events`, `support_case_context_events`, `support_case_events`, `support_case_subjects`, `support_cases`, `bronze_sdk_events`, `computation`, `entity_graph`, `flow_trace_paths`, `flow_traces`, `graph`, `relationship_facts`, `risk_assessments`, `risk_intervention_records`, `social_relationship_evidence_events`, `transfers`, `entity_registry`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `agents` 86400s (communication_facts), `conversation_history` 86400s (communication_facts), `evidence_trace` 86400s (communication_facts), `participants` 86400s (communication_facts), `risk` 86400s (relationship_facts, risk_outputs), `risk_context` 86400s (relationship_facts, risk_outputs), `support_communications` 86400s (communication_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `7`; lens ids: `support`, `communications`, `journey`, `identity`, `risk`, `workflow`, `policy`.

## Value 360

Product surface id: `value360`
Contract status: `source_aligned`
Subject kinds: `profile`, `account`, `conversion`, `cluster`, `campaign`, `episode`, `journey`, `entity`, `agent`, `source`

Governed view of economic facts, payment and commerce evidence, attribution, and measured outcomes; missing values remain explicit.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `profile` | 6/11 | 1/6 | `campaign_and_attribution_context`, `economic_facts_and_state`, `financial_risk`, `measured_outcomes`, `payments_and_commerce_evidence`, `reconciliation`, `temporal_context`, `value_summary`, `web2_value`, `web3_value` |
| `account` | 6/11 | 0/6 | `campaign_and_attribution_context`, `economic_facts_and_state`, `financial_risk`, `measured_outcomes`, `payments_and_commerce_evidence`, `reconciliation`, `reported_trading`, `temporal_context`, `value_summary`, `web2_value`, `web3_value` |
| `conversion` | 5/11 | 0/6 | `campaign_and_attribution_context`, `economic_facts_and_state`, `financial_risk`, `ltv`, `measured_outcomes`, `payments_and_commerce_evidence`, `reconciliation`, `reported_trading`, `temporal_context`, `value_summary`, `web2_value`, `web3_value` |
| `cluster` | 7/11 | 0/6 | `campaign_and_attribution_context`, `economic_facts_and_state`, `measured_outcomes`, `payments_and_commerce_evidence`, `reconciliation`, `reported_trading`, `temporal_context`, `value_summary`, `web2_value`, `web3_value` |
| `campaign` | 10/11 | 4/6 | `financial_risk`, `reported_trading`, `temporal_context` |
| `episode` | 3/11 | 4/6 | `confidence`, `conversion_inventory`, `financial_risk`, `ltv`, `reconciliation`, `reported_trading`, `revenue_events`, `temporal_context`, `web2_value`, `web3_value` |
| `journey` | 10/11 | 3/6 | `campaign_and_attribution_context`, `financial_risk`, `reported_trading`, `temporal_context` |
| `entity` | 11/11 | 2/6 | `campaign_and_attribution_context`, `economic_facts_and_state`, `measured_outcomes`, `payments_and_commerce_evidence` |
| `agent` | 8/11 | 1/6 | `campaign_and_attribution_context`, `economic_facts_and_state`, `measured_outcomes`, `payments_and_commerce_evidence`, `reconciliation`, `temporal_context`, `web2_value`, `web3_value` |
| `source` | 4/11 | 0/6 | `campaign_and_attribution_context`, `confidence`, `conversion_inventory`, `economic_facts_and_state`, `ltv`, `measured_outcomes`, `payments_and_commerce_evidence`, `reconciliation`, `reported_trading`, `revenue_events`, `temporal_context`, `web2_value`, `web3_value` |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `attribution_credits` | required |  | `ai_execution_facts`, `attribution_credits`, `attribution_runs`, `campaign_touchpoints`, `canonical_conversions` | `economic360` (primary): subjects `conversion`, `profile`, `entity`, `cluster`, `campaign`, `journey`, `account`, `agent`, `episode`, `source`; `attribution_credits` | — | Disclosed: 1 limitation(s) | Credited value allocated by canonical attribution authority. |
| `campaign_and_attribution_context` | optional |  | `attribution_credits`, `campaign_facts` | `campaign360` (primary): subjects `campaign`, `episode`; `summary`, `evidence`, `outcomes` | — | — | Campaign facts and attribution credits associated with value. |
| `confidence` | required |  | `ai_execution_facts`, `attribution_credits`, `attribution_runs`, `canonical_conversions`, `model_governance` | `economic360` (primary): subjects `account`, `agent`, `campaign`, `cluster`, `conversion`, `entity`, `journey`, `profile`; `evidence` | — | Disclosed: 1 limitation(s) | Evidence-linked, model-reported attribution confidence only (for Markov runs, the share of credited touchpoints whose channel the tenant's trained chain covers); not a calibrated estimate of realized value or ROI. |
| `conversion_inventory` | required |  | `ai_execution_facts`, `canonical_conversions`, `entity_registry`, `identity_clusters_v2` | `economic360` (primary): subjects `conversion`, `profile`, `entity`, `cluster`, `campaign`, `journey`, `account`, `agent`; `conversion_inventory` | — | Disclosed: 1 limitation(s) | Canonical conversion ledger records linked to exact tenant-scoped subject identity; account subjects resolve through Account360 entity authority and cluster subjects through the active identity-cluster authority before current conversion reads. |
| `economic_facts_and_state` | optional |  | `ai_execution_facts`, `currency_value_normalization`, `economic_facts` | `economic360` (primary): subjects `campaign`, `episode`, `journey`; `summary`, `state`, `evidence` | — | — | Economic facts and value state with currency normalization provenance. |
| `evidence_trace` | required |  | `ai_execution_facts`, `canonical_conversions`, `commerce`, `economic_facts`, `payments` | `economic360` (primary): subjects `agent`, `campaign`, `entity`, `episode`, `journey`, `source`, `conversion`, `profile`, `account`, `cluster`; `summary`, `evidence` | — | Disclosed: 1 limitation(s) | Canonical economic, payment, commerce, and conversion evidence references for exact supported subjects. |
| `financial_risk` | required |  | `ai_execution_facts`, `risk_outputs`, `economic_facts` | `economic360` (primary): subjects `agent`, `cluster`, `entity`, `source`; `evidence`, `summary`; `risk360` (supporting): subjects `agent`, `cluster`, `entity`, `source`; `financial_risk` | — | Disclosed: 1 limitation(s) | Financial risk linked to economic facts by exact subject. |
| `ltv` | required |  | `ai_execution_facts`, `canonical_conversions`, `evidence` | `economic360` (primary): subjects `profile`, `entity`, `account`, `cluster`, `campaign`, `journey`, `agent`; `ltv` | — | Disclosed: 1 limitation(s) | Evidence-backed confirmed or adjusted canonical conversion net value over a defined subject and temporal scope; full lifetime coverage remains unknown and native currencies stay partitioned. |
| `measured_outcomes` | optional |  | `outcome_facts`, `measurement_contract` | `outcome360` (primary): subjects `campaign`, `episode`, `journey`; `summary`, `evidence`, `outcomes` | — | — | Measured outcome facts linked to economic value. |
| `payments_and_commerce_evidence` | optional |  | `ai_execution_facts`, `commerce`, `payments` | `economic360` (primary): subjects `campaign`, `episode`, `journey`; `evidence`, `outcomes` | — | — | Payment and commerce evidence from the corresponding authorities. |
| `reconciliation` | required |  | `ai_execution_facts`, `commerce`, `currency_value_normalization`, `economic_facts`, `evidence`, `payments` | `economic360` (primary): subjects `campaign`, `entity`, `journey`; `value_reconciliation` | — | Disclosed: 1 limitation(s) | Purchase conversion rows reconciled to the commerce ledger by exact order and payment IDs, amount and currency, with unmatched rows and orphan ledger orders listed. |
| `reported_trading` | optional |  | `ai_execution_facts`, `canonical_activity`, `evidence` | `economic360` (primary): subjects `agent`, `entity`, `profile`; `reported_trading` | — | Disclosed: 1 limitation(s) | Trading reported for a person or agent by brokers, exchanges and the tenant's own bots (WO-18): counts by kind and by mode, reported positions, fills and results. Backtest, practice, paper, live and unknown modes stay apart; nothing is summed across them and no return is computed. |
| `revenue_events` | required |  | `ai_execution_facts`, `canonical_conversions`, `economic_facts`, `payments`, `revenue_adjustments` | `economic360` (primary): subjects `conversion`, `profile`, `account`, `cluster`, `campaign`, `entity`, `journey`, `agent`; `revenue_events` | — | Disclosed: 1 limitation(s) | Source-settled payment observations and append-only canonical conversion revenue-adjustment events with exact tenant-scoped joins and transaction evidence; adjustment event-time windows are queried against the exact unwindowed conversion subject or the returned conversion cohort, without a recognized revenue total. |
| `temporal_context` | optional |  | `temporal_kernel` | `temporal360` (primary): subjects `entity`; `state`, `timeline` | — | — | Temporal context for value facts and comparisons. |
| `value_summary` | required |  | `ai_execution_facts`, `currency_value_normalization`, `economic_facts` | `economic360` (primary): subjects `agent`, `campaign`, `entity`, `episode`, `journey`, `source`; `summary` | — | Disclosed: 1 limitation(s) | Subject-scoped computed economic value with explicit missing, zero, and source currency states; no inferred attribution or AI cost aggregation. |
| `web2_value` | required |  | `ai_execution_facts`, `canonical_activity`, `commerce`, `commerce_order_payment_ledger`, `journey_steps`, `payments` | `economic360` (primary): subjects `campaign`, `entity`, `journey`; `evidence` | — | Disclosed: 1 limitation(s) | Evidence-backed Web2 payment observations classified only after exact subject activity or journey-step association, tenant commerce-ledger order reference, and source payment evidence agree on a supported rail. |
| `web3_value` | required |  | `ai_execution_facts`, `canonical_activity`, `commerce`, `commerce_order_payment_ledger`, `currency_value_normalization`, `journey_steps` | `economic360` (primary): subjects `campaign`, `entity`, `journey`; `evidence` | — | Disclosed: 1 limitation(s) | Evidence-backed Web3 native-asset payment observations with exact subject association and commerce-ledger order reference plus explicit flow, rail, chain, asset, amount, and transaction-hash evidence. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `campaign360` | `catalog_only` (primary) | `in_flight` | `campaign360.read`, `campaign360.explore` |
| `economic360` | `catalog_only` (primary) | `implemented` | `economic360.read`, `economic360.explore` |
| `outcome360` | `catalog_only` (primary) | `implemented` | `outcome360.read`, `outcome360.explore` |
| `temporal360` | `catalog_only` (primary) | `implemented` | `temporal360.read`, `temporal360.explore` |
| `risk360` | `catalog_only` (supporting) | `implemented` | `risk360.read`, `risk360.explore` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `ai_execution_facts`, `attribution_credits`, `attribution_runs`, `campaign_facts`, `campaign_touchpoints`, `canonical_activity`, `canonical_conversions`, `commerce`, `commerce_order_payment_ledger`, `currency_value_normalization`, `economic_facts`, `entity_registry`, `evidence`, `identity_clusters_v2`, `journey_steps`, `measurement_contract`, `model_governance`, `outcome_facts`, `payments`, `revenue_adjustments`, `risk_outputs`, `temporal_kernel`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `attribution_credits` 86400s (ai_execution_facts, campaign_touchpoints), `confidence` 86400s (ai_execution_facts), `conversion_inventory` 86400s (ai_execution_facts), `economic_facts_and_state` 86400s (ai_execution_facts, economic_facts), `evidence_trace` 86400s (ai_execution_facts, economic_facts), `financial_risk` 86400s (ai_execution_facts, economic_facts, risk_outputs), `ltv` 86400s (ai_execution_facts), `payments_and_commerce_evidence` 86400s (ai_execution_facts), `reconciliation` 86400s (ai_execution_facts, economic_facts), `revenue_events` 86400s (ai_execution_facts, economic_facts), `value_summary` 86400s (ai_execution_facts, economic_facts), `web2_value` 86400s (ai_execution_facts), `web3_value` 86400s (ai_execution_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `value`, `attribution`, `campaign`, `identity`, `journey`, `commerce`, `risk`, `provenance`.

## Workflow 360

Product surface id: `workflow360`
Contract status: `source_aligned`
Subject kinds: `workflow`, `automation`, `run`, `workflow_run`

Governed operational view of agent executions, actions and tools, integration lifecycle, evidence, and optional outcomes.

### Applicability by subject kind

Which slots each subject kind can be answered for: a slot with no binding or direct provider for that kind is returned as `not_applicable` (do not retry, do not infer absence), never as missing data.

| Subject kind | Required slots that apply | Optional slots that apply | Not applicable |
|---|---|---|---|
| `workflow` | 1/11 | 0/0 | `actions`, `actors`, `agent_steps`, `approvals`, `evidence_trace`, `failures`, `outcomes`, `risk`, `runs`, `triggers` |
| `automation` | 1/11 | 0/0 | `actions`, `actors`, `agent_steps`, `approvals`, `evidence_trace`, `failures`, `outcomes`, `risk`, `runs`, `triggers` |
| `run` | 11/11 | 0/0 | — |
| `workflow_run` | 11/11 | 0/0 | — |

### Domain slots

| Slot | Requirement | Required frame metadata | Canonical authority refs | Explicit projection section bindings | Direct surface provider | Implementation gap | Description |
|---|---|---|---|---|---|---|---|
| `actions` | required |  | `actions`, `agent_executions`, `graph_edges`, `resources`, `tools` | `workflow360` (primary): subjects `run`, `workflow_run`; `actions` | — | Disclosed: 1 limitation(s) | Exact tenant/run agent execution call edges joined to CALLED_TOOL graph edges and Tool vertices, with bounded receipt-backed observed reads of exact public HTTPS MCP resources. |
| `actors` | required |  | `ai_execution_facts`, `agent_entities`, `agent_executions`, `commerce`, `identity` | `workflow360` (primary): subjects `run`, `workflow_run`; `actors` | — | Disclosed: 1 limitation(s) | Exact run-linked AI invocation agents plus human initiator and approver identities resolved through active tenant USER_ID aliases; full actor coverage and workflow authority remain unknown. |
| `agent_steps` | required |  | `agent_executions` | `workflow360` (primary): subjects `run`, `workflow_run`; `agent_steps` | — | Disclosed: 1 limitation(s) | Exact tenant and run-linked AgentExecution records admitted only when stored invocation IDs match run-linked AI facts and the stable action/execution ID; complete workflow step coverage remains unknown. |
| `approvals` | required |  | `agent_access`, `agent_executions`, `commerce` | `workflow360` (primary): subjects `run`, `workflow_run`; `approvals` | — | Disclosed: 1 limitation(s) | Exact x402 approval requests and decisions referenced by tenant and run-linked AgentExecutions; workflow-wide approval coverage and authorization policy remain unknown. |
| `evidence_trace` | required |  | `ai_execution_facts`, `agent_executions`, `events` | `workflow360` (primary): subjects `run`, `workflow_run`; `evidence_trace` | — | — | Lineage of exact workflow run linked AI invocation facts. |
| `failures` | required |  | `ai_execution_facts`, `agent_executions` | `workflow360` (primary): subjects `run`, `workflow_run`; `failures` | — | — | Observed failures of the run's exact-linked AI invocations and canonical agent executions; external workflow engine failure state is unknown. |
| `outcomes` | required |  | `ai_execution_facts`, `outcome_facts`, `evidence` | `workflow360` (primary): subjects `run`, `workflow_run`; `outcomes` | — | Disclosed: 1 limitation(s) | Canonical outcomes explicitly referenced by tenant-scoped invocation facts for an exact workflow run. |
| `risk` | required |  | `agent_executions`, `risk_assessments` | `workflow360` (primary): subjects `run`, `workflow_run`; `risk` | — | Disclosed: 1 limitation(s) | Current canonical RiskAssessments for exact run-linked AgentExecution subjects. |
| `runs` | required |  | `ai_execution_facts` | `workflow360` (primary): subjects `run`, `workflow_run`; `runs` | — | — | AI invocation facts explicitly linked to a workflow run ID; run state is partial. |
| `triggers` | required |  | `agent_executions`, `events` | `workflow360` (primary): subjects `run`, `workflow_run`; `triggers` | — | Disclosed: 1 limitation(s) | Exact run-linked event references stored on admitted AgentExecution records; does not establish workflow trigger causality or coverage. |
| `workflow_summary` | required |  | `execution_facts`, `workflow_definition_revisions`, `identity` | `workflow360` (primary): subjects `workflow`, `automation`, `run`, `workflow_run`; `workflow_summary` | — | Disclosed: 1 limitation(s) | Latest or exact as-of tenant workflow definition revision, with registration evidence, current registrar identity when proven, and bounded caller-reported run association when exact execution references match. |

### Projection provider bindings

| Projection | Binding | Provider implementation metadata | Capability keys |
|---|---|---|---|
| `workflow360` | `catalog_only` (primary) | `in_flight` | `workflow360.read` |

### Direct surface-provider bindings

| Provider class | Provider kind | Binding status | Subjects | Domain slots | Implementation | Frame-runtime call site |
|---|---|---|---|---|---|---|
| none declared | — | — | — | — | — | — |

### Authority and governance contract

Canonical authorities: `actions`, `agent_access`, `agent_entities`, `agent_executions`, `ai_execution_facts`, `commerce`, `events`, `evidence`, `execution_facts`, `graph_edges`, `identity`, `outcome_facts`, `resources`, `risk_assessments`, `tools`, `workflow_definition_revisions`.

The frame owns no canonical truth. It composes governed reads, preserves provider provenance, and cannot mutate the authorities listed above.

Freshness requirement: source timestamps `preserve`; missing timestamps become `unknown`; stale slots become `mark_affected_slots_stale`. Per-slot maximum ages are evaluated against tenant source watermarks: `actors` 86400s (ai_execution_facts), `approvals` 86400s (agent_access), `evidence_trace` 86400s (ai_execution_facts), `failures` 86400s (ai_execution_facts), `outcomes` 86400s (ai_execution_facts), `runs` 86400s (ai_execution_facts), `workflow_summary` 86400s (execution_facts).

Policy requirement: tenant scope `true`, authorization before read `true`, policy evaluation `per_projection_before_composition`, historical consent `required_when_applicable`, redaction `suppress_disallowed_slot_without_inference`.

Required backend capabilities: `experience360.frame.compose`, `experience360.tenant_scope.enforce`, `experience360.policy.evaluate`, `experience360.freshness.evaluate`, `experience360.evidence.provenance`.

Capability and provider status is contract metadata only: `registry_requirements_not_route_attestation`. Provider implementation states are copied from the technical registry and do not imply runtime readiness.

Lens alignment: `source_aligned`; expected count `8`; lens ids: `workflow`, `automation`, `execution`, `agentic`, `policy`, `identity`, `risk`, `value`.
