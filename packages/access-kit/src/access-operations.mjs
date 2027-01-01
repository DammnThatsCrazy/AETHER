import { financialReads } from './financial-reads.mjs';
import * as z from 'zod/v4';

import { agentChoicesInput, agentWorkInput } from './agent-behavior-tools.mjs';

import {
  getAccountContext,
  getAgentBehavior,
  getAgentChoices,
  getAgentDecision,
  getAgentWork,
  getCapability,
  getCapabilityOverview,
  getEntity,
  getEntityNeighborhood,
  getExperience360Frame,
  getUsageSummary,
  listCapabilities,
  listEntities,
} from './api.mjs';
import {
  adSourcesInput,
  campaignsListInput,
  campaignsShowInput,
  getAdSources,
  getVisibilityGaps,
  getVisibilityOverview,
  listCampaigns,
  showCampaign,
  visibilityGapsInput,
  visibilityOverviewInput,
} from './domain-reads.mjs';
import {
  attributionConversionsInput,
  attributionCoverageInput,
  attributionExplainInput,
  attributionGraphInput,
  campaignWeb3FinanceInput,
  campaignWeb3Input,
  explainAttributedConversion,
  getAttributionCoverage,
  getAttributionGraph,
  getCampaignWeb3,
  getCampaignWeb3Finance,
  listAttributedConversions,
} from './attribution-reads.mjs';
import { experience360FrameInput } from './experience360.mjs';
import {
  classifyTradingRoute,
  getAgentTrading,
  getTradingActivity,
  getTradingCoverage,
  getTradingReconciliation,
  searchTradingPlatforms,
  tradingClassifyInput,
  tradingCoverageInput,
  tradingEntityInput,
  tradingPlatformsInput,
  tradingReconciliationInput,
} from './trading-reads.mjs';
import {
  getProfile360,
  getProfile360Evidence,
  getProfile360Slots,
  profile360EvidenceGetInput,
  profile360GetInput,
  profile360SearchInput,
  profile360SlotGetInput,
  searchProfile360,
} from './profile360.mjs';
import {
  entityRecordInput,
  getEntityRecord,
  getRelationshipRecord,
  relationshipRecordInput,
} from './records.mjs';
import {
  getGovernedConnection,
  getGovernedCoverage,
  getGovernedGraphChanges,
  getGovernedLineage,
  getGovernedSources,
  governedConnectionInput,
  governedCoverageInput,
  governedGraphChangesInput,
  governedLineageInput,
  governedSourcesInput,
} from './governed-reads.mjs';
import {
  attributionFindingInput,
  attributionFindingsInput,
  attributionTaskChainInput,
  attributionTimelineInput,
  getAttributionFinding,
  getAttributionTaskChain,
  getAttributionTimeline,
  getOriginCoverage,
  getOriginExplain,
  listAttributionFindings,
  originCoverageInput,
  originExplainInput,
} from './agent-attribution.mjs';
import {
  communicationAnalysisInput,
  communicationContactsInput,
  communicationInterpretationsInput,
  communicationObservationInput,
  communicationObservationsInput,
  communicationRunInput,
  getAgentCommunicationContacts,
  getCommunicationMessage,
  getCommunicationObservation,
  getLatestCommunicationAnalysis,
  getRunCommunications,
  listCommunicationInterpretations,
  listCommunicationObservations,
} from './agent-communication.mjs';
import { devicesListInput, executionExplainInput, getExecutionExplain, listDevices } from './runtime-reads.mjs';

// This is the Access Kit adapter's closed dispatch table. It describes calls
// this package can make; it is not a tenant grant or an Aether server registry.
// Every handler delegates to the owning tenant API, which resolves the caller
// and makes the authorization and data decisions on each request.
// ``required_server_permission`` declares the permission the owning API checks
// (default ``read``); it is documentation of that check, never a grant.
export const DEFAULT_SERVER_PERMISSION = 'read';
export const SERVER_PERMISSIONS = Object.freeze(['read', 'agent:manage', 'agent_behavior', 'campaign:read', 'analytics']);

// Delegated MCP OAuth tokens carry only ``read``. Operations needing anything
// more are never offered to that caller: the API would always refuse them.
export function isDelegatedOAuth(env = process.env) {
  return Boolean(env?.AETHER_MCP_OAUTH_TOKEN);
}

// Whether this caller is offered an operation at all (listing, finding, named
// tools and generic invocation). A delegated caller gets only ``read``
// operations not marked ``delegated: false``; ``delegated: false`` keeps a
// read-permission surface (such as Campaign 360) out of delegated sessions
// until it is decided separately. The API still authorizes every call.
export function offeredToCaller(descriptor, env = process.env) {
  if (!descriptor) return false;
  if (!isDelegatedOAuth(env)) return true;
  return (descriptor.required_server_permission ?? DEFAULT_SERVER_PERMISSION) === 'read'
    && descriptor.delegated !== false;
}

const agentRef = z.string().trim().min(1).max(256);

const definitions = [
  ...financialReads,
  {
    id: 'account.context',
    description: 'Read the authenticated account context.',
    api: 'GET /v1/me',
    owner: 'tenancy',
    cli: 'aether account context',
    mcp: 'account_context',
    input: z.object({}).strict(),
    call: (_input, env) => getAccountContext(env),
  },
  {
    id: 'entities.list',
    description: 'Read a bounded tenant entity page; explicit offset uses stable ordering.',
    api: 'GET /v1/entities',
    owner: 'identity',
    cli: 'aether entities list',
    mcp: 'entities_list',
    input: z.object({
      entity_type: z.string().trim().min(1).max(64).optional(),
      limit: z.number().int().min(1).max(50).optional(),
      offset: z.number().int().min(0).max(100_000).optional(),
    }).strict(),
    call: ({ entity_type, limit, offset }, env) => listEntities({ entityType: entity_type, limit, offset }, env),
  },
  {
    id: 'entities.get',
    description: 'Read one entity through the tenant identity API.',
    api: 'GET /v1/entities/{entity_id}',
    owner: 'identity',
    cli: 'aether entities show',
    mcp: 'entities_get',
    input: z.object({ entity_id: z.string().trim().min(1).max(256) }).strict(),
    call: ({ entity_id }, env) => getEntity(entity_id, env),
  },
  {
    id: 'entities.neighborhood',
    description: 'Read up to 50 one-hop neighbors of one tenant entity.',
    api: 'GET /v1/entities/{entity_id}/neighborhood',
    owner: 'identity',
    cli: 'aether entities neighborhood',
    mcp: 'entities_neighborhood',
    input: z.object({
      entity_id: z.string().trim().min(1).max(256),
      limit: z.number().int().min(1).max(50).optional(),
    }).strict(),
    call: ({ entity_id, limit }, env) => getEntityNeighborhood(entity_id, { limit }, env),
  },
  {
    id: 'agent_access.observed.list',
    description: 'Read observed third-party agent access inventory; records are not executable grants.',
    api: 'GET /v1/capability-catalog',
    owner: 'agent_access_intelligence',
    cli: 'aether agents capabilities list',
    mcp: 'agent_access_capabilities_list',
    input: z.object({
      provider: z.string().max(128).optional(),
      server_name: z.string().max(128).optional(),
      tool_name: z.string().max(128).optional(),
      limit: z.number().int().min(1).max(100).optional(),
      offset: z.number().int().min(0).max(100_000).optional(),
    }).strict(),
    call: ({ provider, server_name, tool_name, limit, offset }, env) => listCapabilities({
      provider, serverName: server_name, toolName: tool_name, limit, offset,
    }, env),
  },
  {
    id: 'agent_access.observed.overview',
    description: 'Read a summary of observed third-party agent access.',
    api: 'GET /v1/capability-catalog/overview',
    owner: 'agent_access_intelligence',
    cli: 'aether agents capabilities overview',
    mcp: 'agent_access_capabilities_overview',
    input: z.object({}).strict(),
    call: (_input, env) => getCapabilityOverview(env),
  },
  {
    id: 'agent_access.observed.get',
    description: 'Read one observed third-party agent access record.',
    api: 'GET /v1/capability-catalog/{capability_id}',
    owner: 'agent_access_intelligence',
    cli: 'aether agents capabilities show',
    mcp: null,
    input: z.object({ capability_id: z.string().regex(/^cap_[a-f0-9]{24}$/) }).strict(),
    call: ({ capability_id }, env) => getCapability(capability_id, env),
  },
  {
    id: 'agents.behavior',
    description: 'Read the evidence-qualified Agent360 behavior read model for one source-reported agent ref; not an identity resolution.',
    api: 'GET /v1/agent/agents/{agent_ref}/behavior',
    owner: 'agent_behavior',
    required_server_permission: 'agent:manage',
    cli: 'aether agents behavior show',
    mcp: 'agents_behavior',
    input: z.object({ agent_ref: agentRef }).strict(),
    call: ({ agent_ref }, env) => getAgentBehavior(agent_ref, env),
  },
  {
    id: 'agents.decision',
    description: 'Read one reconstructed agent decision with attribution, responsibility roles, and a labelled counterfactual.',
    api: 'GET /v1/agent/agents/{agent_ref}/decisions/{decision_id}',
    owner: 'agent_behavior',
    required_server_permission: 'agent:manage',
    cli: 'aether agents decisions show',
    mcp: 'agents_decision',
    input: z.object({ agent_ref: agentRef, decision_id: z.string().trim().min(1).max(256) }).strict(),
    call: ({ agent_ref, decision_id }, env) => getAgentDecision(agent_ref, decision_id, env),
  },
  {
    id: 'agents.choices',
    description: 'Read one pattern across the tenant’s own tracked agents: selection, instructions, corrections, dependencies, commitments or assignments; reported by agents, not verified, and withheld rates say why.',
    api: 'GET /v1/choice360/patterns/{about}',
    owner: 'agent_behavior',
    required_server_permission: 'agent:manage',
    cli: 'aether agents choices show',
    mcp: 'agents_choices',
    input: agentChoicesInput,
    call: (input, env) => getAgentChoices(input, env),
  },
  {
    id: 'agents.work',
    description: 'Find the agent runs behind one exact reference: a run, task, action, event, object, payment, agent, model or person; each run keeps its evidence and gaps, and several runs for one payment are ambiguous.',
    api: 'GET /v1/agent/agents/work',
    owner: 'agent_behavior',
    required_server_permission: 'agent:manage',
    cli: 'aether agents work find',
    mcp: 'agents_work',
    input: agentWorkInput,
    call: (input, env) => getAgentWork(input, env),
  },
  {
    id: 'experience360.frame.get',
    description: 'Read one governed 360 frame for a subject; slot status, evidence, and partial or unknown results are returned exactly as the server reports them.',
    api: 'POST /v1/experience360/frames',
    owner: 'experience360_projection',
    cli: 'aether experience360 frame get',
    mcp: null,
    input: experience360FrameInput,
    call: (input, env) => getExperience360Frame(input, env),
  },
  {
    id: 'profile360.get',
    description: 'Read the full governed Profile360 frame for one entity: every slot with its server-reported state, per-slot freshness verdict, evidence and limitations.',
    api: 'POST /v1/experience360/frames',
    owner: 'experience360_projection',
    cli: 'aether profile360 get',
    mcp: 'profile360_get',
    input: profile360GetInput,
    call: (input, env) => getProfile360(input, env),
  },
  {
    id: 'profile360.slot.get',
    description: 'Read up to 8 named Profile360 slots (for example risk_summary or value_summary) with evidence, without composing the whole frame.',
    api: 'POST /v1/experience360/frames',
    owner: 'experience360_projection',
    cli: 'aether profile360 slots',
    mcp: 'profile360_slot_get',
    input: profile360SlotGetInput,
    call: (input, env) => getProfile360Slots(input, env),
  },
  {
    id: 'profile360.evidence.get',
    description: 'Read the evidence trace for a Profile360 frame or selected slots: evidence references, provenance, claim evidence, freshness and reason codes as reported by the server; slot content is omitted.',
    api: 'POST /v1/experience360/frames',
    owner: 'experience360_projection',
    cli: 'aether profile360 evidence',
    mcp: 'profile360_evidence_get',
    input: profile360EvidenceGetInput,
    call: (input, env) => getProfile360Evidence(input, env),
  },
  {
    id: 'profile360.search',
    description: 'Resolve exactly one known identifier (email, wallet, device, session, social or customer) to the canonical entity ID to open with profile360.get. The identifier is sent in the request body.',
    api: 'POST /v1/profile/resolve',
    owner: 'identity_profile',
    cli: 'aether profile360 search',
    mcp: 'profile360_search',
    input: profile360SearchInput,
    call: (input, env) => searchProfile360(input, env),
  },
  {
    id: 'records.entity.get',
    description: 'Read the Entity Record (or Agent Record with subject_kind agent) for one subject: identity, relationships, communications, journeys, delegation, value, outcomes and risk sections composed from governed 360 frames, each slot with its server-reported state and evidence, plus activity split direct / delegated / downstream.',
    api: 'GET /v1/profile/{entity_id}/record',
    owner: 'identity_records',
    cli: 'aether records entity',
    mcp: 'record_entity_get',
    input: entityRecordInput,
    call: (input, env) => getEntityRecord(input, env),
  },
  {
    id: 'records.relationship.get',
    description: 'Read the Relationship Record for a directed pair of entities: relationship graph, influence and risk sections composed from governed 360 frames, grants both ways and lineage attribution between them.',
    api: 'GET /v1/relationships/{source_entity_id}/{target_entity_id}/record',
    owner: 'identity_records',
    cli: 'aether records relationship',
    mcp: 'record_relationship_get',
    input: relationshipRecordInput,
    call: (input, env) => getRelationshipRecord(input, env),
  },
  {
    id: 'governed.sources',
    description: 'Read the health of every source: each SDK app and provider connection with its state and last evidence time, plus readiness blocking reasons. Reports its own state and limitations.',
    api: 'GET /v1/governed-reads/sources',
    owner: 'governed_reads',
    cli: 'aether governed sources',
    mcp: 'governed_sources',
    input: governedSourcesInput,
    call: (input, env) => getGovernedSources(input, env),
  },
  {
    id: 'governed.connection',
    description: 'Read one provider connection and its health report. Credential references and configuration values are never returned (only config keys).',
    api: 'GET /v1/governed-reads/sources/{connection_id}',
    owner: 'governed_reads',
    cli: 'aether governed connection',
    mcp: 'governed_connection',
    input: governedConnectionInput,
    call: (input, env) => getGovernedConnection(input, env),
  },
  {
    id: 'governed.coverage',
    description: 'Read coverage gaps: per product 360 surface, the required slots missing and the authorities that could not be measured, plus readiness stages that are not ready.',
    api: 'GET /v1/governed-reads/coverage',
    owner: 'governed_reads',
    cli: 'aether governed coverage',
    mcp: 'governed_coverage',
    input: governedCoverageInput,
    call: (input, env) => getGovernedCoverage(input, env),
  },
  {
    id: 'governed.lineage',
    description: 'Traverse agent lineage: an agent\'s ancestors and direct children (sub-agents) from the persisted lineage fold, with its disclosure.',
    api: 'GET /v1/governed-reads/lineage/agents/{agent_id}',
    owner: 'governed_reads',
    cli: 'aether governed lineage',
    mcp: 'governed_lineage',
    input: governedLineageInput,
    call: (input, env) => getGovernedLineage(input, env),
  },
  {
    id: 'governed.graph_changes',
    description: 'Read graph changes for one subject from the mutation ledger: offset, operation, times and structural keys only (no fact properties), paged by ledger offset.',
    api: 'GET /v1/governed-reads/graph/changes',
    owner: 'governed_reads',
    cli: 'aether governed graph-changes',
    mcp: 'governed_graph_changes',
    input: governedGraphChangesInput,
    call: (input, env) => getGovernedGraphChanges(input, env),
  },
  {
    id: 'attribution.timeline',
    description: 'Read the WO-13 agent attribution timeline for a person across their agents (principal_entity_id) or for one agent (agent_entity_id): proven links, reported-but-unverified records, records near in time but not linked, and gaps, side by side. Read-only.',
    api: 'GET /v1/observability/agent/correlation/timeline',
    owner: 'agent_correlation',
    cli: 'aether attribution timeline',
    mcp: 'attribution_timeline',
    input: attributionTimelineInput,
    call: (input, env) => getAttributionTimeline(input, env),
  },
  {
    id: 'attribution.task_chain',
    description: 'Read one agent task\'s evidence-graded correlation chain: the observations joined to it, each link\'s proof class, and explicit gaps. Read-only.',
    api: 'GET /v1/observability/agent/correlation/tasks/{task_ref}/chain',
    owner: 'agent_correlation',
    cli: 'aether attribution chain',
    mcp: 'attribution_task_chain',
    input: attributionTaskChainInput,
    call: (input, env) => getAttributionTaskChain(input, env),
  },
  {
    id: 'attribution.findings',
    description: 'List suspicious-activity findings for this tenant, optionally for one person. A finding shows evidence and open competing hypotheses labelled unusual or unexplained, never a verdict. Opening and reviewing findings are not offered here.',
    api: 'GET /v1/observability/agent/correlation/findings',
    owner: 'agent_correlation',
    cli: 'aether attribution findings',
    mcp: 'attribution_findings_list',
    input: attributionFindingsInput,
    call: (input, env) => listAttributionFindings(input, env),
  },
  {
    id: 'attribution.finding',
    description: 'Read one suspicious-activity finding: its observations with evidence, competing hypotheses, proven actions, gaps and any reviewer conclusions. Read-only.',
    api: 'GET /v1/observability/agent/correlation/findings/{finding_id}',
    owner: 'agent_correlation',
    cli: 'aether attribution finding',
    mcp: 'attribution_finding_get',
    input: attributionFindingInput,
    call: (input, env) => getAttributionFinding(input, env),
  },
  {
    id: 'origins.explain',
    description: 'Explain one request\'s origin: who started it, how it ran, which model produced it, how it entered the application and what it changed. Every field carries its own evidence state (confirmed, reported, candidate, conflicting, unknown or withheld) and the chain lists its gaps. Read-only.',
    api: 'GET /v1/observability/agent/origins/requests/{request_ref}/explain',
    owner: 'agent_correlation',
    cli: 'aether origins explain',
    mcp: 'origin_explain',
    input: originExplainInput,
    call: (input, env) => getOriginExplain(input, env),
  },
  {
    id: 'origins.coverage',
    description: 'Origin coverage for a window of at most 31 days (default 7): per hop, how many requests have each evidence state, plus requests with no initiation, unknown users, children with no model of their own, replayed receipts and unrecognized client labels. Read-only.',
    api: 'GET /v1/observability/agent/origins/coverage',
    owner: 'agent_correlation',
    cli: 'aether origins coverage',
    mcp: 'origin_coverage',
    input: originCoverageInput,
    call: (input, env) => getOriginCoverage(input, env),
  },
  {
    id: 'communications.observations',
    description: 'List observed agent ↔ agent messages (WO-15) by run, sender, channel or transport: metadata, decode state and language, never the body. Read-only.',
    api: 'GET /v1/agent-communications/observations',
    owner: 'agent_communication',
    // services/api/shared/agent_communication/contracts.py METADATA_PERMISSION
    required_server_permission: 'agent_behavior',
    cli: 'aether communications list',
    mcp: 'agent_communications_list',
    input: communicationObservationsInput,
    call: (input, env) => listCommunicationObservations(input, env),
  },
  {
    id: 'communications.observation',
    description: 'Read one observed agent message\'s metadata record, never the body. Read-only.',
    api: 'GET /v1/agent-communications/observations/{observation_id}',
    owner: 'agent_communication',
    // services/api/shared/agent_communication/contracts.py METADATA_PERMISSION
    required_server_permission: 'agent_behavior',
    cli: 'aether communications get',
    mcp: 'agent_communication_get',
    input: communicationObservationInput,
    call: (input, env) => getCommunicationObservation(input, env),
  },
  {
    id: 'communications.message',
    description: 'Read the Communication 360 detail of one agent message: resolved ends, layers, structural fingerprint and interpretations, without the body or translation. Read-only.',
    api: 'GET /v1/agent-communications/observations/{observation_id}/detail',
    owner: 'agent_communication',
    // services/api/shared/agent_communication/contracts.py METADATA_PERMISSION
    required_server_permission: 'agent_behavior',
    cli: 'aether communications message',
    mcp: 'agent_communication_message',
    input: communicationObservationInput,
    call: (input, env) => getCommunicationMessage(input, env),
  },
  {
    id: 'communications.contacts',
    description: 'Read the Agent 360 communication view for one canonical Agent: peers, channels, decode states, tool calls, contact assessments and swarms. Read-only.',
    api: 'GET /v1/agent-communications/agents/{agent_entity_id}/contacts',
    owner: 'agent_communication',
    // services/api/shared/agent_communication/contracts.py METADATA_PERMISSION
    required_server_permission: 'agent_behavior',
    cli: 'aether communications contacts',
    mcp: 'agent_communication_contacts',
    input: communicationContactsInput,
    call: (input, env) => getAgentCommunicationContacts(input, env),
  },
  {
    id: 'communications.run',
    description: 'Read the Execution 360 communication view for one run: messages and tool calls in event-time order. Read-only.',
    api: 'GET /v1/agent-communications/runs/{run_id}',
    owner: 'agent_communication',
    // services/api/shared/agent_communication/contracts.py METADATA_PERMISSION
    required_server_permission: 'agent_behavior',
    cli: 'aether communications run',
    mcp: 'agent_communication_run',
    input: communicationRunInput,
    call: (input, env) => getRunCommunications(input, env),
  },
  {
    id: 'communications.analysis',
    description: 'Read the latest structural communication analysis: run trees, swarms, payload clusters and dark channels, as labelled interpretations. Running an analysis is not offered here.',
    api: 'GET /v1/agent-communications/analysis',
    owner: 'agent_communication',
    // services/api/shared/agent_communication/contracts.py METADATA_PERMISSION
    required_server_permission: 'agent_behavior',
    cli: 'aether communications analysis',
    mcp: 'agent_communication_analysis',
    input: communicationAnalysisInput,
    call: (input, env) => getLatestCommunicationAnalysis(input, env),
  },
  {
    id: 'communications.interpretations',
    description: 'List agent communication interpretations with method, confidence, evidence refs and review state. Reviewing is not offered here.',
    api: 'GET /v1/agent-communications/interpretations',
    owner: 'agent_communication',
    // services/api/shared/agent_communication/contracts.py METADATA_PERMISSION
    required_server_permission: 'agent_behavior',
    cli: 'aether communications interpretations',
    mcp: 'agent_communication_interpretations',
    input: communicationInterpretationsInput,
    call: (input, env) => listCommunicationInterpretations(input, env),
  },
  {
    id: 'usage.summary',
    description: 'Read the current non-billable Access Kit interaction count.',
    api: 'GET /v1/billing/usage/summary',
    owner: 'billing_usage',
    cli: 'aether usage summary',
    mcp: 'usage_summary',
    input: z.object({}).strict(),
    call: (_input, env) => getUsageSummary(env),
  },
  {
    id: 'ads.sources',
    description: 'Read the connected ad sources: family, masked account (last four characters), state, health and sync times. Names, connector IDs, configuration and secret state are never returned; non-ad sources are excluded.',
    api: 'GET /v1/campaign-sources/overview',
    owner: 'campaign',
    required_server_permission: 'campaign:read',
    cli: 'aether ads sources',
    mcp: 'ads_sources',
    input: adSourcesInput,
    call: (input, env) => getAdSources(input, env),
  },
  {
    id: 'campaigns.list',
    description: 'List campaigns, oldest first, with cursor paging and optional status and channel filters. Returns identity, channel, status, origin, dates, budget and UTM parameters; never the tenant or free-form properties.',
    api: 'GET /v1/campaigns',
    owner: 'campaign',
    cli: 'aether campaigns list',
    mcp: 'campaigns_list',
    // The list route checks only `read` (members and standard keys use it),
    // but it is offered to key and session callers only until a delegated
    // audit exists.
    delegated: false,
    input: campaignsListInput,
    call: (input, env) => listCampaigns(input, env),
  },
  {
    id: 'campaigns.show',
    description: 'Read one campaign\'s Campaign 360 frame limited to its identity, source classification and signal sources, each with its own state, evidence and limitations. Conversions, journeys and attribution are not offered.',
    api: 'POST /v1/experience360/frames',
    owner: 'experience360',
    cli: 'aether campaigns show',
    mcp: 'campaigns_show',
    // The frame route checks only `read`, but these slots are offered to
    // key and session callers only until a delegated audit exists.
    delegated: false,
    input: campaignsShowInput,
    call: (input, env) => showCampaign(input, env),
  },
  {
    id: 'campaigns.web3',
    description: 'Read a campaign\'s verified on-chain results: connected, active and converting wallets, bridges, transfers, swaps, mints and stakes, priced volume, and what was excluded and why. Counts only actions the workspace approved and a chain confirmed. Read-only.',
    api: 'GET /v1/campaigns/{campaign_id}/web3',
    owner: 'campaign',
    required_server_permission: 'campaign:read',
    cli: 'aether campaigns web3',
    mcp: 'campaigns_web3',
    delegated: false,
    input: campaignWeb3Input,
    call: (input, env) => getCampaignWeb3(input, env),
  },
  {
    id: 'campaigns.web3_finance',
    description: 'Read what a campaign\'s wallets did after their first verified action: reported payments, receipts and the agents they paid. Uses recorded wallet links and people who consented to financial activity; the rest are only counted. A sequence in time, never proof the campaign caused it. Read-only.',
    api: 'GET /v1/campaigns/{campaign_id}/web3/finance',
    owner: 'campaign',
    required_server_permission: 'campaign:read',
    cli: 'aether campaigns web3-finance',
    mcp: 'campaigns_web3_finance',
    delegated: false,
    input: campaignWeb3FinanceInput,
    call: (input, env) => getCampaignWeb3Finance(input, env),
  },
  {
    id: 'visibility.overview',
    description: 'Read the stored AI visibility overview: synthetic probe results (question sets, claims, cited sources, agents), first-party AI referrals, site checks and gaps, each with its state and a label for what kind of evidence it is. Never starts a probe run.',
    api: 'GET /v1/ai-visibility/overview',
    owner: 'ai_visibility',
    required_server_permission: 'analytics',
    cli: 'aether visibility overview',
    mcp: 'visibility_overview',
    input: visibilityOverviewInput,
    call: (input, env) => getVisibilityOverview(input, env),
  },
  {
    id: 'visibility.gaps',
    description: 'Read the AI visibility gaps for one question set from its latest completed probe run, site checks and listings. Never starts a probe run.',
    api: 'GET /v1/ai-visibility/gaps',
    owner: 'ai_visibility',
    required_server_permission: 'analytics',
    cli: 'aether visibility gaps',
    mcp: 'visibility_gaps',
    input: visibilityGapsInput,
    call: (input, env) => getVisibilityGaps(input, env),
  },
  {
    id: 'executions.explain',
    description: 'Explain one action in one run: its model-call attempts in retry order (requested and served model, where it ran, status, cost), the agent\'s creator, owner, operator and parent, the grant it ran under and the gaps. Every field is graded observed, declared or unavailable; cost_total is null unless every attempt has an observed cost in one currency. Read-only.',
    api: 'GET /v1/executions/{action_id}/explain',
    owner: 'agent_runtime',
    cli: 'aether executions explain',
    mcp: 'execution_explain',
    input: executionExplainInput,
    call: (input, env) => getExecutionExplain(input, env),
  },
  {
    id: 'devices.list',
    description: 'List your own registered app installations with platform, app version, the roles each played in the window and its last evidence time, plus coverage over non-revoked installations. Never returns device names or push tokens. Read-only.',
    api: 'GET /v1/devices',
    owner: 'agent_runtime',
    cli: 'aether devices list',
    mcp: 'devices_list',
    input: devicesListInput,
    call: (input, env) => listDevices(input, env),
  },
  {
    id: 'attribution.explain_conversion',
    description: 'Explain one attributed conversion: every credit on its active run (this campaign\'s and others\'), its gross, net, refund and chargeback money, and the exact agent proof joined through the tenant\'s account binding. Never starts a run.',
    api: 'GET /v1/campaigns/{campaign_id}/attribution/conversions/{conversion_id}',
    owner: 'campaign',
    required_server_permission: 'campaign:read',
    cli: 'aether attribution explain',
    mcp: 'attribution_explain_conversion',
    delegated: false,
    input: attributionExplainInput,
    call: (input, env) => explainAttributedConversion(input, env),
  },
  {
    id: 'attribution.conversions',
    description: 'List conversions with an active attribution credit for a campaign, oldest first, with a cursor bound to the filters and data snapshot.',
    api: 'GET /v1/campaigns/{campaign_id}/attribution/conversions',
    owner: 'campaign',
    required_server_permission: 'campaign:read',
    cli: 'aether attribution conversions',
    mcp: 'attribution_conversions',
    delegated: false,
    input: attributionConversionsInput,
    call: (input, env) => listAttributedConversions(input, env),
  },
  {
    id: 'attribution.campaign_graph',
    description: 'Read the four-layer attribution graph (H2H, H2A, A2H, A2A) around a conversion or a campaign\'s credited touchpoints, bounded by depth, nodes and edges, with a resumable cursor. With focus, also explain one event, one link or campaign:<id>: its links in order, every path from the conversion, every other possible source and where the view stops. Excluded edges are shown but not counted.',
    api: 'POST /v1/campaigns/{campaign_id}/graph',
    owner: 'campaign',
    required_server_permission: 'campaign:read',
    cli: 'aether attribution graph',
    mcp: 'attribution_campaign_graph',
    delegated: false,
    input: attributionGraphInput,
    call: (input, env) => getAttributionGraph(input, env),
  },
  {
    id: 'attribution.coverage',
    description: 'Read a campaign\'s attribution coverage: spend coverage, gross and net ROAS under Campaign 360\'s rules, attributed conversion and credit counts, and agent proof counts, each with a state and reason. Never starts a run.',
    api: 'GET /v1/campaigns/{campaign_id}/attribution/coverage',
    owner: 'campaign',
    required_server_permission: 'campaign:read',
    cli: 'aether attribution coverage',
    mcp: 'attribution_coverage',
    delegated: false,
    input: attributionCoverageInput,
    call: (input, env) => getAttributionCoverage(input, env),
  },
  // WO-18 trading observability reads. Aether observes trading done
  // elsewhere and never trades, signs or moves funds. Reported trading is
  // consent-gated financial activity, so these are offered to key and session
  // callers only until a delegated audit exists. Submitting observations,
  // registry and Dune feed changes are not named.
  {
    id: 'trading.activity',
    description: 'Read a person\'s or agent\'s recent reported trading activity (up to 50 observations as actor, owner or principal): kind, mode, market family, route platforms and outcome. Rows whose consent no longer holds are suppressed; state unavailable is not empty.',
    api: 'GET /v1/profile/{entity_id}/trading-activity',
    owner: 'trading_observability',
    cli: 'aether trading activity',
    mcp: 'trading_activity',
    delegated: false,
    input: tradingEntityInput,
    call: (input, env) => getTradingActivity(input, env),
  },
  {
    id: 'trading.agent',
    description: 'Read an agent\'s trading profile: reported decisions with their gates and review state, strategies, desk roles, the principals it acts for and the platforms its routes touched. Observation only; Aether never executes.',
    api: 'GET /v1/profile/{entity_id}/agent/trading',
    owner: 'trading_observability',
    cli: 'aether trading agent',
    mcp: 'trading_agent',
    delegated: false,
    input: tradingEntityInput,
    call: (input, env) => getAgentTrading(input, env),
  },
  {
    id: 'trading.reconciliation',
    description: 'Reconcile an entity\'s reported orders with their reported fills over an optional window (from, to; optional portfolio): quantity against filled, fees by asset, the broker-held protective stop and its order ID, and named issues such as overfilled, fills short of a filled status, missing protection and fills naming no reported order. Modes are never summed; amounts are as reported.',
    api: 'GET /v1/profile/{entity_id}/trading-reconciliation',
    owner: 'trading_observability',
    cli: 'aether trading reconciliation',
    mcp: 'trading_reconciliation',
    delegated: false,
    input: tradingReconciliationInput,
    call: (input, env) => getTradingReconciliation(input, env),
  },
  {
    id: 'trading.coverage',
    description: 'Read trading observation coverage per provider over a window of 1 to 90 days: accepted, duplicate, conflict, consent-denied and invalid counts, missing actor evidence, unknown and ambiguous route steps, each rate with its numerator and denominator, data age and platform label feed states.',
    api: 'GET /v1/observability/external-accounts/trading-observations/coverage',
    owner: 'trading_observability',
    cli: 'aether trading coverage',
    mcp: 'trading_coverage',
    delegated: false,
    input: tradingCoverageInput,
    call: (input, env) => getTradingCoverage(input, env),
  },
  {
    id: 'trading.platforms',
    description: 'Search the trading platform labels visible to this tenant (the built-in registry, the tenant registry, granted Dune labels) by name, alias or hostname, with each label source\'s state. A label identifies a platform; it creates no trade, integration or ownership claim.',
    api: 'GET /v1/web3/trading-platforms',
    owner: 'trading_observability',
    cli: 'aether trading platforms',
    mcp: 'trading_platforms',
    delegated: false,
    input: tradingPlatformsInput,
    call: (input, env) => searchTradingPlatforms(input, env),
  },
  {
    id: 'trading.classify',
    description: 'Classify one route step or a route of up to 16 steps against the visible platform labels. Each step is named by exactly one of platform_id, hostname or chain_id plus contract_address, and comes back known, unknown or ambiguous with its sources. Changes nothing.',
    api: 'POST /v1/web3/classify/trading-platform',
    owner: 'trading_observability',
    cli: 'aether trading classify',
    mcp: 'trading_classify',
    delegated: false,
    input: tradingClassifyInput,
    call: (input, env) => classifyTradingRoute(input, env),
  },
];

const byId = new Map(definitions.map((definition) => [definition.id, definition]));
if (byId.size !== definitions.length) throw new Error('Duplicate Access Kit operation ID.');
for (const definition of definitions) {
  if (!SERVER_PERMISSIONS.includes(definition.required_server_permission ?? DEFAULT_SERVER_PERMISSION)) {
    throw new Error(`Unknown server permission for Access Kit operation ${definition.id}.`);
  }
}

function describe(definition) {
  return {
    id: definition.id,
    description: definition.description,
    operation: 'query',
    required_server_permission: definition.required_server_permission ?? DEFAULT_SERVER_PERMISSION,
    api: definition.api,
    owner: definition.owner,
    cli: definition.cli,
    mcp: definition.mcp,
    delegated: definition.delegated !== false,
    mcp_invoke: 'access_invoke_read',
    authorization: 'server_decides_per_request',
  };
}

export const accessOperationIds = Object.freeze(definitions.map(({ id }) => id));

export function listAccessOperations() {
  return definitions.map(describe);
}

export function listOfferedOperations(env = process.env) {
  return listAccessOperations().filter((descriptor) => offeredToCaller(descriptor, env));
}

// The zod input schema of one operation (for discovery hints only; the
// operation still validates its own input when invoked).
export function getAccessOperationInput(id) {
  return byId.get(id)?.input ?? null;
}

export function getAccessOperation(id) {
  const definition = byId.get(id);
  return definition ? describe(definition) : null;
}

export async function invokeAccessOperation(id, input = {}, env = process.env) {
  const definition = byId.get(id);
  if (!definition) throw new Error('Unsupported Access Kit operation ID.');
  const parsed = definition.input.safeParse(input);
  if (!parsed.success) throw new Error(`Invalid input for Access Kit operation ${id}.`);
  return definition.call(parsed.data, env);
}
