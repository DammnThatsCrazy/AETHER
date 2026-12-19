import { adSourcesInput } from './domain-reads.mjs';
import { getAccessOperation, invokeAccessOperation, offeredToCaller } from './access-operations.mjs';
import { registerNamedReadTools } from './profile360-tools.mjs';

// Named MCP tools for the Workstream C domain reads. A tool is registered only
// when its operation is offered to this caller, so a delegated OAuth session
// never sees a read that needs more than `read`.

const TOOLS = [
  {
    name: 'ads_sources', operation: 'ads.sources', title: 'Read connected ad sources',
    description: 'The connected ad sources with family, masked account (last four characters), state, health and sync times. Never returns names, connector IDs, configuration or secret state. Check degraded: true means the overview could not be read.',
    input: adSourcesInput, failure: 'The ad sources read could not be completed.',
  },
];

export const DOMAIN_READ_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));

export function registerDomainReadTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  const offered = TOOLS.filter((tool) => offeredToCaller(getAccessOperation(tool.operation), env));
  registerNamedReadTools(server, offered, env, { invoke });
}
