import { devicesListInput, executionExplainInput } from './runtime-reads.mjs';
import { getAccessOperation, invokeAccessOperation, offeredToCaller } from './access-operations.mjs';
import { registerNamedReadTools } from './profile360-tools.mjs';

// Named MCP tools for the Workstream E runtime reads. Both need only `read`,
// so delegated OAuth sessions are offered them too.

const TOOLS = [
  {
    name: 'execution_explain', operation: 'executions.explain', title: 'Explain one action\'s runtime',
    description: 'One action in one run: its model-call attempts in retry order (requested model, served model and version, where it ran, status, cost), the agent\'s creator, owner, operator and parent, the grant it ran under and its gaps. Every field has a grade: observed (server fact), declared (client report or configuration) or unavailable. cost_total is null unless every attempt has an observed cost in one currency; read total_state.',
    input: executionExplainInput, failure: 'The execution explain read could not be completed.',
  },
  {
    name: 'devices_list', operation: 'devices.list', title: 'List my devices',
    description: 'Your own registered app installations (revoked ones too) with platform, app version, roles seen in the window (reporter, executor, requester) and last evidence time, plus coverage over non-revoked installations. ratio is null when either count cannot be known. Never returns device names or push tokens. Default window: the last seven days.',
    input: devicesListInput, failure: 'The device list could not be completed.',
  },
];

export const RUNTIME_READ_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));

export function registerRuntimeReadTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  const offered = TOOLS.filter((tool) => offeredToCaller(getAccessOperation(tool.operation), env));
  registerNamedReadTools(server, offered, env, { invoke });
}
