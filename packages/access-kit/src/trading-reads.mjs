import * as z from 'zod/v4';

import { requestAether } from './api.mjs';
import { CONTROL_CHARACTERS } from './experience360.mjs';

// WO-18 trading observability reads. Aether observes trading that people and
// agents do elsewhere; it never trades, signs or moves funds. These reads show
// what was reported (decisions, routes, gates, outcomes), the platform labels
// that classify a route, and how complete the reporting is. None writes:
// classification is a POST only because a route travels in the body.
// Responses are passed through minus any tenant ID, with a deep link.

const id = (label, max = 256) => z.string().min(1).max(max)
  .refine((value) => value === value.trim() && !CONTROL_CHARACTERS.test(value), {
    message: `${label} must not have surrounding whitespace or control characters.`,
  });

export const ROUTE_ROLES = Object.freeze([
  'wallet_app', 'aggregator', 'venue', 'pool', 'protocol', 'bridge', 'broker', 'launchpad',
  'reporting_source', 'other',
]);

export const tradingEntityInput = z.object({ entity_id: id('Entity IDs') }).strict();

// An ISO-8601 instant with a timezone; the server rejects anything else.
const instant = z.string().min(10).max(40)
  .regex(/^\d{4}-\d{2}-\d{2}T[^\s]+(Z|[+-]\d{2}:\d{2})$/, 'Use an ISO-8601 instant with a timezone.');

export const tradingReconciliationInput = z.object({
  entity_id: id('Entity IDs'),
  portfolio_id: id('Portfolio IDs').optional(),
  from: instant.optional(),
  to: instant.optional(),
}).strict();

export const tradingCoverageInput = z.object({
  days: z.number().int().min(1).max(90).optional(),
}).strict();

export const tradingPlatformsInput = z.object({
  q: z.string().max(128).optional(),
  limit: z.number().int().min(1).max(200).optional(),
}).strict();

// One route step: exactly one identifying key is classified server-side.
const routeStep = z.object({
  role: z.enum(ROUTE_ROLES).optional(),
  platform_id: id('Platform IDs', 128).optional(),
  hostname: id('Hostnames', 253).optional(),
  chain_id: id('Chains', 64).optional(),
  contract_address: id('Contract addresses', 128).optional(),
}).strict();

export const tradingClassifyInput = z.object({
  step: routeStep.optional(),
  route: z.array(routeStep).min(1).max(16).optional(),
}).strict().refine((value) => (value.step === undefined) !== (value.route === undefined), {
  message: 'Send either step or route, not both.',
});

const enc = encodeURIComponent;
// Coverage, search and classify return their contract object directly; the
// profile reads use the usual data envelope.
const BARE = { bareResponse: true };
const isRecord = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

function withoutTenant(value) {
  if (Array.isArray(value)) return value.map(withoutTenant);
  if (!isRecord(value)) return value;
  return Object.fromEntries(Object.entries(value)
    .filter(([key]) => key !== 'tenant_id' && key !== 'tenantId')
    .map(([key, inner]) => [key, withoutTenant(inner)]));
}

const pass = (result, deepLink) => ({
  ...result,
  data: { ...withoutTenant(isRecord(result.data) ? result.data : {}), deep_link: deepLink },
});

export async function getTradingActivity(input, env = process.env) {
  const result = await requestAether(`/v1/profile/${enc(input.entity_id)}/trading-activity`, undefined, env);
  return pass(result, `/users/${enc(input.entity_id)}?tab=trading`);
}

export async function getAgentTrading(input, env = process.env) {
  const result = await requestAether(`/v1/profile/${enc(input.entity_id)}/agent/trading`, undefined, env);
  return pass(result, `/agents/${enc(input.entity_id)}#trading`);
}

export async function getTradingReconciliation(input, env = process.env) {
  const result = await requestAether(`/v1/profile/${enc(input.entity_id)}/trading-reconciliation`,
    { portfolio_id: input.portfolio_id, from: input.from, to: input.to }, env);
  return pass(result, `/users/${enc(input.entity_id)}?tab=trading`);
}

export async function getTradingCoverage(input, env = process.env) {
  const result = await requestAether('/v1/observability/external-accounts/trading-observations/coverage',
    { days: input.days }, env, BARE);
  return pass(result, '/settings/integrations/trading-platforms#coverage');
}

export async function searchTradingPlatforms(input, env = process.env) {
  const result = await requestAether('/v1/web3/trading-platforms', { q: input.q, limit: input.limit }, env, BARE);
  return pass(result, '/settings/integrations/trading-platforms');
}

export async function classifyTradingRoute(input, env = process.env) {
  const body = input.step ? { step: input.step } : { route: input.route };
  const result = await requestAether('/v1/web3/classify/trading-platform', undefined, env,
    { method: 'POST', body, ...BARE });
  return pass(result, '/settings/integrations/trading-platforms');
}
