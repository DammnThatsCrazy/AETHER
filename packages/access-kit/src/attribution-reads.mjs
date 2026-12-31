import * as z from 'zod/v4';

import { requestAether } from './api.mjs';
import { CONTROL_CHARACTERS } from './experience360.mjs';

// Workstream D attribution reads. Each calls the one conversion reader the
// web app, Campaign 360 and the graph share, so an agent sees the same
// credits, money, coverage and proof a person sees. None of them starts an
// attribution run. Responses are passed through minus any tenant ID, with a
// deep link into the web app.

const id = (label) => z.string().min(1).max(128)
  .refine((value) => value === value.trim() && !CONTROL_CHARACTERS.test(value), {
    message: `${label} must not have surrounding whitespace or control characters.`,
  });
// A calendar date (an exclusive end adds a day server-side) or an RFC 3339 instant.
const boundary = z.string().max(64).regex(/^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2}))?$/, {
  message: 'Use YYYY-MM-DD or an RFC 3339 timestamp with a timezone.',
});
const model = z.string().trim().min(1).max(64);

export const ATTRIBUTION_LAYERS = Object.freeze(['H2H', 'H2A', 'A2H', 'A2A']);

export const attributionExplainInput = z.object({
  campaign_id: id('Campaign IDs'),
  conversion_id: id('Conversion IDs'),
  model: model.optional(),
}).strict();

export const attributionConversionsInput = z.object({
  campaign_id: id('Campaign IDs'),
  model: model.optional(),
  start: boundary.optional(),
  end: boundary.optional(),
  limit: z.number().int().min(1).max(200).optional(),
  cursor: z.string().min(1).max(2048).optional(),
}).strict();

export const attributionGraphInput = z.object({
  campaign_id: id('Campaign IDs'),
  conversion_id: id('Conversion IDs').optional(),
  model: model.optional(),
  start: boundary.optional(),
  end: boundary.optional(),
  layers: z.array(z.enum(ATTRIBUTION_LAYERS)).min(1).max(4).optional(),
  depth: z.number().int().min(1).max(3).optional(),
  max_nodes: z.number().int().min(1).max(500).optional(),
  max_edges: z.number().int().min(1).max(1500).optional(),
  // Filters choose which links are shown; focus explains one event, one link or campaign:<id>.
  // None of them changes the snapshot, the counts of the run or its money.
  roles: z.array(z.enum(['human', 'agent'])).min(1).max(2).optional(),
  channels: z.array(z.string().trim().min(1).max(64)).min(1).max(20).optional(),
  payment_states: z.array(z.string().trim().min(1).max(64)).min(1).max(20).optional(),
  min_confidence: z.number().min(0).max(1).optional(),
  focus: z.string().min(1).max(256).optional(),
  cursor: z.string().min(1).max(4096).optional(),
}).strict();

export const attributionCoverageInput = z.object({
  campaign_id: id('Campaign IDs'),
  model: model.optional(),
  start: boundary.optional(),
  end: boundary.optional(),
}).strict();

export const campaignWeb3Input = z.object({
  campaign_id: id('Campaign IDs'),
  start: boundary.optional(),
  end: boundary.optional(),
}).strict();

export const campaignWeb3FinanceInput = campaignWeb3Input.extend({
  followup_days: z.number().int().min(1).max(180).optional(),
}).strict();

const enc = encodeURIComponent;
const isRecord = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

function withoutTenant(value) {
  if (Array.isArray(value)) return value.map(withoutTenant);
  if (!isRecord(value)) return value;
  return Object.fromEntries(Object.entries(value)
    .filter(([key]) => key !== 'tenant_id' && key !== 'tenantId')
    .map(([key, inner]) => [key, withoutTenant(inner)]));
}

// Opens Campaign 360 on the same model and window the caller just read, using
// the page's own query parameters.
function campaignLink(campaignId, { conversionId, model, start, end } = {}) {
  const params = [['conversion', conversionId], ['attribution_model', model], ['start', start], ['end', end]]
    .filter(([, value]) => value)
    .map(([key, value]) => `&${key}=${enc(value)}`)
    .join('');
  return `/campaigns/${enc(campaignId)}?tab=attribution${params}`;
}

const pass = (result, deepLink) => ({
  ...result,
  data: { ...withoutTenant(isRecord(result.data) ? result.data : {}), deep_link: deepLink },
});

export async function explainAttributedConversion(input, env = process.env) {
  const result = await requestAether(
    `/v1/campaigns/${enc(input.campaign_id)}/attribution/conversions/${enc(input.conversion_id)}`,
    { model: input.model }, env,
  );
  return pass(result, campaignLink(input.campaign_id, { conversionId: input.conversion_id, model: input.model }));
}

export async function listAttributedConversions(input, env = process.env) {
  const result = await requestAether(`/v1/campaigns/${enc(input.campaign_id)}/attribution/conversions`, {
    model: input.model, start_date: input.start, end_date: input.end, limit: input.limit, cursor: input.cursor,
  }, env);
  return pass(result, campaignLink(input.campaign_id, { model: input.model, start: input.start, end: input.end }));
}

export async function getAttributionCoverage(input, env = process.env) {
  const result = await requestAether(`/v1/campaigns/${enc(input.campaign_id)}/attribution/coverage`, {
    model: input.model, start_date: input.start, end_date: input.end,
  }, env);
  return pass(result, campaignLink(input.campaign_id, { model: input.model, start: input.start, end: input.end }));
}

const web3Link = (input) => `/campaigns/${enc(input.campaign_id)}?tab=overview${[['start', input.start], ['end', input.end]]
  .filter(([, value]) => value).map(([key, value]) => `&${key}=${enc(value)}`).join('')}`;

export async function getCampaignWeb3(input, env = process.env) {
  const result = await requestAether(`/v1/campaigns/${enc(input.campaign_id)}/web3`, {
    time_start: input.start, time_end: input.end,
  }, env);
  return pass(result, web3Link(input));
}

export async function getCampaignWeb3Finance(input, env = process.env) {
  const result = await requestAether(`/v1/campaigns/${enc(input.campaign_id)}/web3/finance`, {
    time_start: input.start, time_end: input.end, followup_days: input.followup_days,
  }, env);
  return pass(result, web3Link(input));
}

export async function getAttributionGraph(input, env = process.env) {
  const body = {
    view: 'attribution_v1',
    ...(input.conversion_id ? { conversion_id: input.conversion_id } : {}),
    ...(input.model ? { model: input.model } : {}),
    ...(input.layers ? { relationship_layers: input.layers } : {}),
    ...(input.depth ? { depth: input.depth } : {}),
    ...(input.roles ? { actor_roles: input.roles } : {}),
    ...(input.channels ? { channels: input.channels } : {}),
    ...(input.payment_states ? { payment_states: input.payment_states } : {}),
    ...(input.min_confidence !== undefined ? { min_confidence: input.min_confidence } : {}),
    ...(input.focus ? { focus: input.focus } : {}),
    ...(input.max_nodes ? { max_nodes: input.max_nodes } : {}),
    ...(input.max_edges ? { max_edges: input.max_edges } : {}),
    ...(input.start || input.end ? {
      time_range: { ...(input.start ? { start: input.start } : {}), ...(input.end ? { end: input.end } : {}) },
    } : {}),
    ...(input.cursor ? { continuation_token: input.cursor } : {}),
  };
  const result = await requestAether(`/v1/campaigns/${enc(input.campaign_id)}/graph`, undefined, env,
    { method: 'POST', body });
  // The page reads the same question from its address, so the link opens on this very view.
  const asked = { conversion: input.conversion_id, attribution_model: input.model, start: input.start, end: input.end,
    layers: input.layers?.join(','), depth: input.depth, roles: input.roles?.join(','), channels: input.channels?.join(','),
    payment: input.payment_states?.join(','), confidence: input.min_confidence, focus: input.focus };
  const link = `/graph?overlay=campaign&campaign=${enc(input.campaign_id)}`
    + Object.entries(asked).filter(([, value]) => value !== undefined).map(([key, value]) => `&${key}=${enc(value)}`).join('');
  return pass(result, link);
}
