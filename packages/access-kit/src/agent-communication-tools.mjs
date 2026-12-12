import { invokeAccessOperation } from './access-operations.mjs';
import {
  communicationAnalysisInput,
  communicationContactsInput,
  communicationInterpretationsInput,
  communicationObservationInput,
  communicationObservationsInput,
  communicationRunInput,
} from './agent-communication.mjs';
import { registerNamedReadTools } from './profile360-tools.mjs';

// Named WO-15 agent communication MCP tools. A model the customer brings can
// read who talked to whom, over which channel, how each payload decoded, the
// run sequence and the structural interpretations. No tool returns a message
// body, translates, ingests, runs analysis, reviews or applies retention, and
// every call goes through the existing governed route.

const OBSERVED = 'Observed metadata only: what was seen, never what a message meant, who authorized it, or who wrote it.';

const TOOLS = [
  {
    name: 'agent_communications_list', operation: 'communications.observations', title: 'List agent communication observations',
    description: `Agent ↔ agent messages for this tenant, filtered by run, sender, channel or transport: sender, recipients, channel, payload kind, decode state and language, never the body. ${OBSERVED}`,
    input: communicationObservationsInput, failure: 'The agent communication list could not be read.',
  },
  {
    name: 'agent_communication_get', operation: 'communications.observation', title: 'Read one agent communication observation',
    description: `One observed message's stored metadata record, never the body. ${OBSERVED}`,
    input: communicationObservationInput, failure: 'The observation could not be read.',
  },
  {
    name: 'agent_communication_message', operation: 'communications.message', title: 'Read an agent message detail',
    description: `The Communication 360 view of one message: resolved sender and recipients, layers, the structural fingerprint and any interpretations with their method and confidence. The body and translation are not included. ${OBSERVED}`,
    input: communicationObservationInput, failure: 'The message detail could not be read.',
  },
  {
    name: 'agent_communication_contacts', operation: 'communications.contacts', title: 'Read an agent\'s communication contacts',
    description: `The Agent 360 view for one canonical Agent: peers, messages per peer, channels, decode states, languages, tool calls, contact assessments (rostered, off roster, unknown authority) and swarms. ${OBSERVED}`,
    input: communicationContactsInput, failure: 'The agent contacts could not be read.',
  },
  {
    name: 'agent_communication_run', operation: 'communications.run', title: 'Read a run\'s agent communication',
    description: `The Execution 360 view of one run: its messages and tool calls in event-time order with evidence refs. ${OBSERVED}`,
    input: communicationRunInput, failure: 'The run communication could not be read.',
  },
  {
    name: 'agent_communication_analysis', operation: 'communications.analysis', title: 'Read the latest communication analysis',
    description: 'The latest structural analysis for this tenant: run trees, declared and inferred swarms, payload clusters and dark channels. An inferred swarm or cluster is a labelled interpretation with a confidence, never a verdict. Running a new analysis is not offered here.',
    input: communicationAnalysisInput, failure: 'The communication analysis could not be read.',
  },
  {
    name: 'agent_communication_interpretations', operation: 'communications.interpretations', title: 'List communication interpretations',
    description: 'Interpretations of agent communication (method, statement, confidence, evidence refs, review state), optionally by method or review state. Reviewing an interpretation is not offered here.',
    input: communicationInterpretationsInput, failure: 'The interpretations could not be read.',
  },
];

export const COMMUNICATION_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));

export function registerCommunicationTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  registerNamedReadTools(server, TOOLS, env, { invoke });
}
