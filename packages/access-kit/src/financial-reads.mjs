import * as z from 'zod/v4';
import { requestAether } from './api.mjs';

const route = '/v1/observability/mcp/intelligence';
const descriptions = [
  ['footprint', 'get_agent_financial_footprint', 'Read financial activity, providers, instruments and reported cost components for a graph subject.'],
  ['relationships', 'get_human_agent_relationships', 'Inspect co-reported participant roles. Association alone establishes no delegation.'],
  ['wallet', 'get_wallet_exposure', 'Read a wallet’s reported balances, activities and dependencies.'],
  ['trace', 'trace_payment_lineage', 'Trace explicit prior receipts for a payment, up to twelve steps.'],
  ['compare', 'compare_agent_performance', 'Compare two subjects’ reported activity, shared exposures and unit-separated costs in the same window.'],
  ['delegation', 'get_delegation_evidence', 'Compare reported participants with dated delegation records. Scope compliance remains unknown.'],
  ['market', 'get_market_context_at_time', 'Read public samples known by the cutoff. A receipt restricts the read to its instrument and execution time.'],
  ['gaps', 'get_observation_gaps', 'Find stale reports, missing evidence and conflicting measurements for one subject.'],
  ['outcome', 'explain_financial_outcome', 'Inspect a reported outcome and its receipt chain without inferring causation.'],
  ['cost', 'get_agent_costs', 'Read reported cost components, savings and revenue by unit. Repeated claims are excluded.'],
  ['exposure', 'get_economic_dependencies', 'Read reported tools, providers and instruments linked to an entity.'],
  ['reconcile', 'reconcile_financial_reports', 'Compare reports with explicit event references and matching units.'],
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

export const financialReads = descriptions.map(([recipe, mcp, description]) => {
  const anchored = recipe === 'trace' || recipe === 'outcome';
  const input = z.object({
    ...windowFields,
    ...(!anchored && { cursor: z.string().min(1).max(1024).optional()
      .describe('Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.') }),
    subject: anchored || recipe === 'market' ? actor.optional() :
      recipe === 'wallet' ? actor.extend({ kind: z.literal('wallet') }) : actor,
    ...(recipe === 'compare' && { compare_to: actor }),
    ...(anchored && { receipt }),
    ...(recipe === 'market' && { receipt: receipt.optional() }),
  }).strict();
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
