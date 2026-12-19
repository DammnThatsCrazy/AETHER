import * as z from 'zod/v4';

import { requestAether } from './api.mjs';

// WO-13 agent attribution reads (decision 4: a model the customer brings may
// investigate the human -> delegation -> agent -> action graph read-only). Each
// is one existing GET under /v1/observability/agent/correlation that the
// server authorizes per request; none writes, and the finding open and review
// routes are deliberately absent (the API refuses them from the CLI and MCP).

const id = (max) => z.string().trim().min(1).max(max);

export const attributionTimelineInput = z.object({
  principal_entity_id: id(256).optional(),
  agent_entity_id: id(256).optional(),
}).strict();
export const attributionTaskChainInput = z.object({ task_ref: id(256) }).strict();
export const attributionFindingsInput = z.object({ principal_entity_id: id(256).optional() }).strict();
export const attributionFindingInput = z.object({ finding_id: z.string().trim().regex(/^asaf_[0-9a-f]{16}$/) }).strict();

const BASE = '/v1/observability/agent/correlation';
// The correlation routes return their contract object directly (no data/meta
// envelope); receipts come from response headers.
const BARE = { bareResponse: true };

export function getAttributionTimeline({ principal_entity_id: principal, agent_entity_id: agent }, env = process.env) {
  if (!principal && !agent) {
    return Promise.reject(new Error('Invalid input: principal_entity_id or agent_entity_id is required.'));
  }
  return requestAether(`${BASE}/timeline`, {
    ...(principal ? { principal_entity_id: principal } : {}),
    ...(agent ? { agent_entity_id: agent } : {}),
  }, env, BARE);
}

export function getAttributionTaskChain({ task_ref: taskRef }, env = process.env) {
  return requestAether(`${BASE}/tasks/${encodeURIComponent(taskRef)}/chain`, undefined, env, BARE);
}

export function listAttributionFindings({ principal_entity_id: principal }, env = process.env) {
  return requestAether(`${BASE}/findings`, principal ? { principal_entity_id: principal } : undefined, env, BARE);
}

export function getAttributionFinding({ finding_id: findingId }, env = process.env) {
  return requestAether(`${BASE}/findings/${encodeURIComponent(findingId)}`, undefined, env, BARE);
}

// Workstream B origin reads: one request's graded origin chain (each field with
// its evidence state) and the window's origin coverage. Read-only GETs under
// /v1/observability/agent/origins; ingesting records and declaring account
// mappings are not offered here.
const ORIGINS = '/v1/observability/agent/origins';
const instant = z.string().trim().datetime({ offset: true });

export const originExplainInput = z.object({ request_ref: id(256) }).strict();
export const originCoverageInput = z.object({ from: instant.optional(), to: instant.optional() }).strict();

export function getOriginExplain({ request_ref: requestRef }, env = process.env) {
  return requestAether(`${ORIGINS}/requests/${encodeURIComponent(requestRef)}/explain`, undefined, env);
}

export function getOriginCoverage({ from, to }, env = process.env) {
  const query = { ...(from ? { from } : {}), ...(to ? { to } : {}) };
  return requestAether(`${ORIGINS}/coverage`, Object.keys(query).length ? query : undefined, env);
}
