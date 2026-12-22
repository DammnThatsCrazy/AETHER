import { invokeAccessOperation } from './access-operations.mjs';
import {
  governedConnectionInput,
  governedCoverageInput,
  governedGraphChangesInput,
  governedLineageInput,
  governedSourcesInput,
} from './governed-reads.mjs';
import { registerNamedReadTools } from './profile360-tools.mjs';

// Named governed-read MCP tools (WO-09), delegating to the closed operation table.

const TOOLS = [
  {
    name: 'governed_sources', operation: 'governed.sources', title: 'Read source health',
    description: 'Every SDK app and provider connection for this tenant with its state and last evidence time, plus readiness blocking reasons. Read the state and limitations: a degraded answer means part of the picture could not be read.',
    input: governedSourcesInput, failure: 'The source health read could not be completed.',
  },
  {
    name: 'governed_connection', operation: 'governed.connection', title: 'Read a connection',
    description: 'One provider connection and its health report. Credential references and configuration values are never returned.',
    input: governedConnectionInput, failure: 'The connection read could not be completed.',
  },
  {
    name: 'governed_coverage', operation: 'governed.coverage', title: 'Read coverage gaps',
    description: 'Which product 360 surfaces are missing required slots or could not be measured, and which readiness stages are not ready.',
    input: governedCoverageInput, failure: 'The coverage read could not be completed.',
  },
  {
    name: 'governed_lineage', operation: 'governed.lineage', title: 'Traverse agent lineage',
    description: 'An agent\'s ancestors and direct children (sub-agents) from the persisted lineage fold, with the fold\'s disclosure. Agent ids of sub-agents look like orchestrator/child.',
    input: governedLineageInput, failure: 'The lineage read could not be completed.',
  },
  {
    name: 'governed_graph_changes', operation: 'governed.graph_changes', title: 'Read graph changes',
    description: 'Mutation ledger rows for one graph subject (offset, operation, times and structural keys, never fact properties). Page with since_offset.',
    input: governedGraphChangesInput, failure: 'The graph changes read could not be completed.',
  },
];

export const GOVERNED_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));

export function registerGovernedTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  registerNamedReadTools(server, TOOLS, env, { invoke });
}
