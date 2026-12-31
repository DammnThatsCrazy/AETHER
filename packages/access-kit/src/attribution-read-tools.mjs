import {
  attributionConversionsInput,
  attributionCoverageInput,
  attributionExplainInput,
  attributionGraphInput,
  campaignWeb3FinanceInput,
  campaignWeb3Input,
} from './attribution-reads.mjs';
import { getAccessOperation, invokeAccessOperation, offeredToCaller } from './access-operations.mjs';
import { registerNamedReadTools } from './profile360-tools.mjs';

// Named MCP tools for the Workstream D attribution reads. Each needs
// campaign:read, so a delegated OAuth session never sees them.

const TOOLS = [
  {
    name: 'attribution_explain_conversion', operation: 'attribution.explain_conversion',
    title: 'Explain an attributed conversion',
    description: 'Every credit on the conversion\'s active attribution run (this campaign\'s and the others\'), its money as decimal strings with currency, and the agent proof. proof.state is proven only when linked evidence reaches the agent side; a declared principal is never proof. state unavailable means the read failed or no run exists for the model, not zero.',
    input: attributionExplainInput, failure: 'The conversion could not be explained.',
  },
  {
    name: 'attribution_conversions', operation: 'attribution.conversions',
    title: 'List attributed conversions',
    description: 'Conversions with an active credit for the campaign, oldest first. Pass next_cursor back as cursor; a 409 ATTRIBUTION_CURSOR_STALE means the data changed, so start again.',
    input: attributionConversionsInput, failure: 'The attributed conversions could not be listed.',
  },
  {
    name: 'attribution_campaign_graph', operation: 'attribution.campaign_graph',
    title: 'Read the campaign attribution graph',
    description: 'The four-layer (H2H, H2A, A2H, A2A) graph around a conversion\'s credited touchpoints and agent proof, or the campaign\'s credited touchpoints. Edges with counted false (cross-source correlation, credits) are shown but not counted. Pass continuation_token back as cursor for the next page.',
    input: attributionGraphInput, failure: 'The attribution graph could not be read.',
  },
  {
    name: 'attribution_coverage', operation: 'attribution.coverage',
    title: 'Read attribution coverage and ROAS',
    description: 'Spend coverage, gross and net ROAS (only with complete single-currency spend), attributed conversion and credit counts, and proof counts. Each block has a state and reason; unavailable is not zero. Never starts an attribution run.',
    input: attributionCoverageInput, failure: 'The attribution coverage could not be read.',
  },
  {
    name: 'campaigns_web3', operation: 'campaigns.web3',
    title: 'Read verified on-chain campaign results',
    description: 'Connected, active and converting wallets, verified actions by kind, network and app, priced volume, and what was excluded and why. Only actions the workspace approved and a chain confirmed are counted. state empty means no matching evidence in the window; excluded and ambiguous actions are never counted as results.',
    input: campaignWeb3Input, failure: 'The on-chain campaign results could not be read.',
  },
  {
    name: 'campaigns_web3_finance', operation: 'campaigns.web3_finance',
    title: 'Read what campaign wallets did next',
    description: 'Reported payments, receipts and agents funded by the campaign\'s wallets after their first verified action. This is a sequence in time and never proves that the campaign caused the activity. Wallets without consent are only counted. gaps lists every limit that applied; amounts in different units are never added together.',
    input: campaignWeb3FinanceInput, failure: 'The linked financial activity could not be read.',
  },
];

export const ATTRIBUTION_READ_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));

export function registerAttributionReadTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  const offered = TOOLS.filter((tool) => offeredToCaller(getAccessOperation(tool.operation), env));
  registerNamedReadTools(server, offered, env, { invoke });
}
