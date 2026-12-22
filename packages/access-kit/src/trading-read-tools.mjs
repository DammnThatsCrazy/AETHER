import {
  tradingClassifyInput,
  tradingCoverageInput,
  tradingEntityInput,
  tradingPlatformsInput,
  tradingReconciliationInput,
} from './trading-reads.mjs';
import { getAccessOperation, invokeAccessOperation, offeredToCaller } from './access-operations.mjs';
import { registerNamedReadTools } from './profile360-tools.mjs';

// Named MCP tools for the WO-18 trading observability reads. Aether observes
// trading done elsewhere; none of these tools trades, signs, moves funds or
// submits an observation. They are kept off delegated OAuth sessions.

const TOOLS = [
  {
    name: 'trading_activity', operation: 'trading.activity',
    title: 'Read reported trading activity',
    description: 'Up to 50 recent trading observations where the entity is the actor, the owner or the principal: kind, mode (backtest, practice, paper, live), market family, route platforms and outcome. state suppressed means consent no longer holds; unavailable is not empty. execution_by_aether is always false.',
    input: tradingEntityInput, failure: 'The trading activity could not be read.',
  },
  {
    name: 'trading_agent', operation: 'trading.agent',
    title: 'Read an agent\'s trading profile',
    description: 'An agent\'s reported trading decisions with their gates and review state, strategies, desk roles, the principals it acts for (with delegation IDs) and the platforms its routes touched. A decision marked inconsistent was approved while a gate failed or was stale.',
    input: tradingEntityInput, failure: 'The agent trading profile could not be read.',
  },
  {
    name: 'trading_reconciliation', operation: 'trading.reconciliation',
    title: 'Reconcile reported orders and fills',
    description: 'For an entity, optionally one portfolio and a window (from and to are ISO-8601 instants, both exclusive): each reported order with its quantity, filled quantity from the fills naming it, fees by asset, protection (broker-held stop with its order ID, intended only or none) and named issues. Fills naming no reported order are orphan_fills. Modes are never summed together; amounts are as reported and not verified.',
    input: tradingReconciliationInput, failure: 'The trading reconciliation could not be read.',
  },
  {
    name: 'trading_coverage', operation: 'trading.coverage',
    title: 'Read trading observation coverage',
    description: 'Per provider over 1 to 90 days: accepted, duplicate, conflict, consent-denied and invalid counts; missing actor evidence; unknown and ambiguous route steps. Every rate carries its numerator and denominator. Also data age and the platform label feed states.',
    input: tradingCoverageInput, failure: 'The trading coverage could not be read.',
  },
  {
    name: 'trading_platforms', operation: 'trading.platforms',
    title: 'Search trading platform labels',
    description: 'Search the platform labels this tenant can see (built-in registry, tenant registry, granted Dune labels) by name, alias or hostname. A label identifies a platform only; it is not a trade, an integration or an ownership claim.',
    input: tradingPlatformsInput, failure: 'The trading platforms could not be searched.',
  },
  {
    name: 'trading_classify', operation: 'trading.classify',
    title: 'Classify a trading route',
    description: 'Classify one step, or a route of up to 16 steps, against the visible labels. Name each step by exactly one of platform_id, hostname, or chain_id with contract_address. Each step is known, unknown or ambiguous (with candidates). Changes nothing.',
    input: tradingClassifyInput, failure: 'The trading route could not be classified.',
  },
];

export const TRADING_READ_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));

export function registerTradingReadTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  const offered = TOOLS.filter((tool) => offeredToCaller(getAccessOperation(tool.operation), env));
  registerNamedReadTools(server, offered, env, { invoke });
}
