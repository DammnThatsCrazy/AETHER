import { invokeAccessOperation } from './access-operations.mjs';
import {
  attributionFindingInput,
  attributionFindingsInput,
  attributionTaskChainInput,
  attributionTimelineInput,
  originCoverageInput,
  originExplainInput,
} from './agent-attribution.mjs';
import { registerNamedReadTools } from './profile360-tools.mjs';

// Named WO-13 agent attribution MCP tools (decision 4). A model the customer
// brings can investigate the human -> delegation -> agent -> action graph
// through these reads only: no tool opens or reviews a finding, registers a
// task or reports an observation, and every call goes through the existing
// governed route, which authorizes it per request.

const TOOLS = [
  {
    name: 'attribution_timeline', operation: 'attribution.timeline', title: 'Read an agent attribution timeline',
    description: 'What a person\'s agents did (principal_entity_id) or what one agent did (agent_entity_id): proven links, reported-but-unverified records, records near in time but not linked, and gaps. A wallet is controlled by the person only with a signed proof; otherwise it was only used. Near in time is never caused by.',
    input: attributionTimelineInput, failure: 'The attribution timeline read could not be completed.',
  },
  {
    name: 'attribution_task_chain', operation: 'attribution.task_chain', title: 'Read an agent task chain',
    description: 'One agent task\'s evidence-graded correlation chain: observations, link proof classes and gaps.',
    input: attributionTaskChainInput, failure: 'The task chain read could not be completed.',
  },
  {
    name: 'attribution_findings_list', operation: 'attribution.findings', title: 'List suspicious-activity findings',
    description: 'Findings for this tenant, optionally for one person. Each shows evidence and open competing hypotheses labelled unusual or unexplained. A finding is never a verdict; only a named reviewer records a conclusion, outside this tool.',
    input: attributionFindingsInput, failure: 'The findings read could not be completed.',
  },
  {
    name: 'attribution_finding_get', operation: 'attribution.finding', title: 'Read a suspicious-activity finding',
    description: 'One finding: observations with their evidence, competing hypotheses, proven actions, gaps and any reviewer conclusions. Do not describe unusual or unexplained activity as malicious unless a reviewer concluded so.',
    input: attributionFindingInput, failure: 'The finding read could not be completed.',
  },
];

// Workstream B origin reads: graded per-field origin chains and coverage.
const ORIGIN_TOOLS = [
  {
    name: 'origin_explain', operation: 'origins.explain', title: 'Explain a request\'s origin',
    description: 'One request (request ID, entry record ID or receipt ID): its origin chain hop by hop, each field with its own evidence state, and the gaps. Report reported, candidate, conflicting and unknown fields as such; never present them as confirmed, and never infer a person from a name.',
    input: originExplainInput, failure: 'The origin explain read could not be completed.',
  },
  {
    name: 'origin_coverage', operation: 'origins.coverage', title: 'Read origin coverage',
    description: 'For a window of at most 31 days: per hop, how many requests have each evidence state, plus missing initiations, unknown users, children without their own model, replayed receipts and unrecognized client labels, and whether origins still arrive while agents work.',
    input: originCoverageInput, failure: 'The origin coverage read could not be completed.',
  },
];

export const ATTRIBUTION_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));
export const ORIGIN_TOOL_NAMES = Object.freeze(ORIGIN_TOOLS.map(({ name }) => name));

export function registerAttributionTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  registerNamedReadTools(server, [...TOOLS, ...ORIGIN_TOOLS], env, { invoke });
}
