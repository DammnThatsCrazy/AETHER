/**
 * The platform agent: its key, and the changes it asks the owner to approve.
 *
 * `title`, `summary` and `reason` are the agent's own words. `request`,
 * `external` and `evidence` are what Aether recorded and will hold it to, and
 * `digest` ties a decision to exactly that.
 */

import { z } from 'zod';
import { requestJson } from '@kyber/lib/auth';

const BASE = '/v1/kyber/agent';

const keySchema = z.object({
  key_id: z.string(),
  name: z.string(),
  created_at: z.string(),
  last_used_at: z.string().nullish(),
  revoked_at: z.string().nullish(),
});

const actionSchema = z.object({
  action_id: z.string(),
  kind: z.enum(['request', 'external']),
  title: z.string(),
  summary: z.string(),
  reason: z.string(),
  request: z
    .object({ method: z.string(), path: z.string(), tenant_id: z.string().nullish(), body: z.unknown() })
    .nullish(),
  external: z
    .object({ operation: z.string(), target: z.string(), params: z.record(z.string(), z.unknown()) })
    .nullish(),
  evidence: z.record(z.string(), z.unknown()),
  digest: z.string(),
  needs_confirmation: z.boolean(),
  status: z.string(),
  created_at: z.string(),
  decided_at: z.string().nullish(),
  finished_at: z.string().nullish(),
  outcome: z.record(z.string(), z.unknown()),
  grant_id: z.string().nullish(),
});

const recordSchema = z.object({
  types: z.array(z.object({
    key_id: z.string(),
    change_type: z.string(),
    counts: z.record(z.string(), z.number()),
    confirmed_by: z.string().nullish(),
    grant: z.object({ grant_id: z.string(), created_at: z.string() }).nullable(),
  })),
  counted: z.number(),
  complete: z.boolean(),
});

export type AgentKey = z.infer<typeof keySchema>;
export type AgentAction = z.infer<typeof actionSchema>;
export type AgentRecord = z.infer<typeof recordSchema>;
export type AgentChangeType = AgentRecord['types'][number];

const data = <T>(schema: z.ZodType<T>) => (raw: unknown): T => z.object({ data: schema }).parse(raw).data as T;

export const fetchAgentKeys = (signal?: AbortSignal): Promise<AgentKey[]> =>
  requestJson(`${BASE}/keys`, data(z.array(keySchema)), { signal });

/** The most waiting requests Aether returns at once, oldest first. */
export const PENDING_PAGE = 500;

/**
 * What waits for the owner, and the recent history. They are asked for
 * separately so that newer requests can never push a waiting one off the page.
 */
export const fetchAgentActions = async (
  signal?: AbortSignal,
): Promise<{ waiting: AgentAction[]; past: AgentAction[] }> => {
  const list = data(z.array(actionSchema));
  const [waiting, recent] = await Promise.all([
    requestJson(`${BASE}/actions?status=pending&limit=${PENDING_PAGE}`, list, { signal }),
    requestJson(`${BASE}/actions`, list, { signal }),
  ]);
  return { waiting, past: recent.filter((a) => a.status !== 'pending') };
};

/** The returned key is shown once; Aether keeps only a fingerprint of it. */
export const createAgentKey = (): Promise<string> =>
  requestJson(`${BASE}/keys`, (raw) => data(z.object({ key: z.string() }))(raw).key, { method: 'POST', body: {} });

export const revokeAgentKey = (keyId: string): Promise<AgentKey> =>
  requestJson(`${BASE}/keys/${encodeURIComponent(keyId)}/revoke`, data(keySchema), { method: 'POST', body: {} });

export const decideAgentAction = (action: AgentAction, verdict: 'approve' | 'reject'): Promise<AgentAction> =>
  requestJson(`${BASE}/actions/${encodeURIComponent(action.action_id)}/${verdict}`, data(actionSchema), {
    method: 'POST',
    body: { digest: action.digest },
  });

/** How each type of change has gone, and which ones no longer need asking. */
export const fetchAgentRecord = (signal?: AbortSignal): Promise<AgentRecord> =>
  requestJson(`${BASE}/record`, data(recordSchema), { signal });

export const allowChangeType = (type: AgentChangeType): Promise<unknown> =>
  requestJson(`${BASE}/permissions`, (raw) => raw, {
    method: 'POST',
    body: { key_id: type.key_id, change_type: type.change_type },
  });

export const withdrawPermission = (grantId: string): Promise<unknown> =>
  requestJson(`${BASE}/permissions/${encodeURIComponent(grantId)}/withdraw`, (raw) => raw, { method: 'POST', body: {} });
