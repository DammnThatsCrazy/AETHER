import * as z from 'zod/v4';

import { requestAether } from './api.mjs';

// Governed intelligence reads (WO-09). Each is one tenant route under
// /v1/governed-reads; the server authorizes it, applies the rights gate and
// reports the read's own state and limitations (never a silent empty list).

const id = (max) => z.string().trim().min(1).max(max);

export const governedSourcesInput = z.object({}).strict();
export const governedConnectionInput = z.object({ connection_id: id(256) }).strict();
export const governedCoverageInput = z.object({}).strict();
export const governedLineageInput = z.object({ agent_id: id(512) }).strict();
export const governedGraphChangesInput = z.object({
  subject_id: id(512),
  since_offset: z.number().int().min(0).optional(),
  limit: z.number().int().min(1).max(200).optional(),
}).strict();

const BASE = '/v1/governed-reads';

export function getGovernedSources(_input, env = process.env) {
  return requestAether(`${BASE}/sources`, undefined, env);
}

export function getGovernedConnection({ connection_id: connectionId }, env = process.env) {
  return requestAether(`${BASE}/sources/${encodeURIComponent(connectionId)}`, undefined, env);
}

export function getGovernedCoverage(_input, env = process.env) {
  return requestAether(`${BASE}/coverage`, undefined, env);
}

export function getGovernedLineage({ agent_id: agentId }, env = process.env) {
  // Agent ids are scoped ``<orchestrator>/<child>``; keep the slash as a path separator.
  const path = agentId.split('/').map(encodeURIComponent).join('/');
  return requestAether(`${BASE}/lineage/agents/${path}`, undefined, env);
}

export function getGovernedGraphChanges({ subject_id: subjectId, since_offset: since, limit }, env = process.env) {
  return requestAether(`${BASE}/graph/changes`, {
    subject_id: subjectId,
    ...(since !== undefined ? { since_offset: String(since) } : {}),
    ...(limit !== undefined ? { limit: String(limit) } : {}),
  }, env);
}
