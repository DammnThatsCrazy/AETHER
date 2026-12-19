import { adSourcesInput, campaignsListInput, campaignsShowInput } from './domain-reads.mjs';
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
  {
    name: 'campaigns_list', operation: 'campaigns.list', title: 'List campaigns',
    description: 'Campaigns oldest first, filtered by status or channel. Pass next_cursor back as cursor for the next page; has_more says whether one exists.',
    input: campaignsListInput, failure: 'The campaign list could not be completed.',
  },
  {
    name: 'campaigns_show', operation: 'campaigns.show', title: 'Show a campaign',
    description: 'One campaign’s Campaign 360 frame for campaign_identity, source_classification and signal_sources. Read each slot’s state: unknown or degraded means the join behind it is not available yet, not that the value is empty.',
    input: campaignsShowInput, failure: 'The campaign read could not be completed.',
  },
];

export const DOMAIN_READ_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));

export function registerDomainReadTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  const offered = TOOLS.filter((tool) => offeredToCaller(getAccessOperation(tool.operation), env));
  registerNamedReadTools(server, offered, env, { invoke });
}
