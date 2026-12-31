import * as z from 'zod/v4';
import { requestAether } from './api.mjs';

const route = '/v1/observability/mcp/intelligence';
const descriptions = [
  ['footprint', 'get_agent_financial_footprint', 'Read financial activity, providers, instruments and reported cost components for a graph subject.'],
  ['relationships', 'get_human_agent_relationships', 'Inspect co-reported participant roles. Association alone establishes no delegation.'],
  ['wallet', 'get_wallet_exposure', 'Read a wallet’s reported balances, activities and dependencies.'],
  ['trace', 'trace_payment_lineage', 'Trace explicit prior receipts for a payment, up to twelve steps.'],
  ['compare', 'compare_agent_performance', 'Compare two subjects’ reported activity, shared exposures and unit-separated costs in the same window.'],
  ['delegation', 'get_delegation_evidence', 'Compare reported actions with recorded delegations: the period, amounts, daily limits and assets each grant allows. Missing evidence stays unknown.'],
  ['market', 'get_market_context_at_time', 'Read public samples known by the cutoff. A receipt restricts the read to its instrument and execution time.'],
  ['gaps', 'get_observation_gaps', 'Find stale reports, missing evidence and conflicting measurements for one subject.'],
  ['outcome', 'explain_financial_outcome', 'Inspect a reported outcome and its receipt chain without inferring causation.'],
  ['cost', 'get_agent_costs', 'Read reported cost components, savings and revenue by unit. Repeated claims are excluded.'],
  ['exposure', 'get_economic_dependencies', 'Read reported tools, providers and instruments linked to an entity.'],
  ['reconcile', 'reconcile_financial_reports', 'Compare reports with explicit event references and matching units.'],
  ['portfolio', 'get_portfolio_exposure', 'Read the latest reported positions and balances, with totals and concentration inside each unit.'],
  ['liquidation', 'model_liquidation_risk', 'Measure the distance to each venue’s reported liquidation price and test a price change.'],
  ['lifecycle', 'get_payment_lifecycle', 'Follow a payment from authorization to capture, settlement, refund or chargeback, with inconsistent phases listed.'],
  ['profitability', 'attribute_profitability', 'Attribute booked revenue, costs and trading profit to each source, per unit.'],
  ['capital', 'trace_capital_movement', 'Read booked transfers between named parties, bridge crossings with a shared reference, and who requested, approved or operated them.'],
  ['control', 'get_ownership_and_control', 'Read recorded ownership and authority up to three steps away, the wallets, funders and payees that connect several agents, and actors that only share a report.'],
  ['replay', 'replay_financial_history', 'Step through reported history, with what Aether had received by each time.'],
  ['anomalies', 'detect_financial_anomalies', 'Find values, timing and counterparties that differ from earlier reports. Signals are not evidence of fraud.'],
  ['propagation', 'model_risk_propagation', 'Model how a price change, or the failure of one provider, could reach the subject through holdings, booked transfers and ownership. Give an instrument or an outage. A scenario, not a forecast.'],
  ['completeness', 'check_source_completeness', 'Check each source’s freshness, gaps, missing units and references. Omit the subject to check public sources.'],
];

const actor = z.object({
  kind: z.enum(['human', 'agent', 'wallet', 'organization']),
  id: z.string().min(1).max(256).regex(/^[^\u0000-\u001f\u007f]+$/),
}).strict();
const time = z.iso.datetime({ offset: true }).optional();
const receipt = z.string().regex(/^[a-f0-9]{32}$/);
const windowFields = {
  since: time, until: time, as_of: time, limit: z.number().int().min(1).max(100).optional(),
  instrument: z.string().max(64).optional(), provider: z.string().max(96).optional(),
};

// A what-if price change in percent.
const shock = z.string().regex(/^-?\d{1,4}(\.\d{1,4})?$/)
  .refine(value => Number(value) >= -100 && Number(value) <= 1000).optional()
  .describe('Percent price change to model, from -100 to 1000. For example -20.');

export const financialReads = descriptions.map(([recipe, mcp, description]) => {
  const anchored = recipe === 'trace' || recipe === 'outcome';
  const fields = z.object({
    ...windowFields,
    ...(!anchored && { cursor: z.string().min(1).max(1024).optional()
      .describe('Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.') }),
    subject: anchored || recipe === 'market' || recipe === 'completeness' ? actor.optional() :
      recipe === 'wallet' ? actor.extend({ kind: z.literal('wallet') }) : actor,
    ...(recipe === 'compare' && { compare_to: actor }),
    ...(['liquidation', 'propagation'].includes(recipe) && { shock }),
    ...(recipe === 'propagation' && { outage: z.string().regex(/^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$/).optional()
      .describe('Provider whose failure to model, without instrument, provider or shock.') }),
    ...(anchored && { receipt }),
    ...(recipe === 'market' && { receipt: receipt.optional() }),
  }).strict();
  const input = recipe !== 'propagation' ? fields : fields.refine(
    q => q.outage ? !q.instrument && !q.provider && q.shock === undefined : !!q.instrument,
    'Give an instrument, or an outage without instrument, provider or shock.');
  return {
    id: 'financial.' + recipe, description, api: 'POST ' + route, owner: 'agentic_observability',
    cli: 'aether access invoke financial.' + recipe, mcp, delegated: false, input,
    async call(params, env) {
      return requestAether(route, undefined, env, {
        method: 'POST', body: { ...params, recipe }, bareResponse: true,
      });
    },
  };
});
