import * as z from 'zod/v4';

import { requestAether } from './api.mjs';
import { CONTROL_CHARACTERS, isRealRfc3339 } from './experience360.mjs';

// Workstream E runtime reads: one action's graded runtime story and the
// caller's own installations. Both call a tenant route, drop tenant
// identifiers from the response and add a deep link into the web app.

const WEEK_MS = 7 * 24 * 3600 * 1000;
const isRecord = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

const identifier = (label) => z.string().min(1).max(256).refine(
  (value) => value === value.trim() && !CONTROL_CHARACTERS.test(value),
  { message: `${label} must not have surrounding whitespace or control characters.` },
);
const instant = z.string().max(64).refine(isRealRfc3339, {
  message: 'Times must be RFC 3339 timestamps with a timezone.',
});

function withoutTenant(data) {
  if (!isRecord(data)) return {};
  const { tenant_id: _a, tenantId: _b, tenant_scope: _c, tenantScope: _d, ...rest } = data;
  return rest;
}

export const executionExplainInput = z.object({
  action_id: identifier('Action IDs'),
  run: identifier('Run IDs'),
}).strict();

export async function getExecutionExplain({ action_id: actionId, run }, env = process.env) {
  const id = encodeURIComponent(actionId);
  const result = await requestAether(`/v1/executions/${id}/explain`, { run }, env);
  return {
    ...result,
    data: { ...withoutTenant(result.data), deep_link: `/executions/${id}?run=${encodeURIComponent(run)}` },
  };
}

export const devicesListInput = z.object({
  start: instant.optional(),
  end: instant.optional(),
  cursor: z.string().min(1).max(64).optional(),
  limit: z.number().int().min(1).max(200).optional(),
}).strict().refine((input) => (input.start === undefined) === (input.end === undefined), {
  message: 'Pass both start and end, or neither for the last seven days.',
});

export async function listDevices(input = {}, env = process.env) {
  let { start, end } = input;
  if (start === undefined) {
    const now = Date.now();
    end = new Date(now).toISOString();
    start = new Date(now - WEEK_MS).toISOString();
  }
  const query = { start, end, ...(input.limit ? { limit: input.limit } : {}),
    ...(input.cursor ? { cursor: input.cursor } : {}) };
  const result = await requestAether('/v1/devices', query, env);
  return { ...result, data: { ...withoutTenant(result.data), deep_link: '/devices' } };
}
