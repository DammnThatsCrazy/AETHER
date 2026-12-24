import { z } from 'zod';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';

export const KINDS = ['passed_over', 'blocked', 'tried'] as const;
const kind = z.enum(KINDS);
export type Kind = (typeof KINDS)[number];

const marketSchema = z.object({
  window: z.object({ start: z.string().nullable(), end: z.string().nullable() }),
  source_truncated: z.boolean(),
  asked: z.object({ option: z.string(), agent: z.string().nullable(), state: z.enum(['observed', 'not_observed', 'unknown']), decisions: z.number() }).nullable(),
  decisions: z.object({ read: z.number(), settled: z.number(), not_settled: z.number() }),
  agents: z.array(z.string()),
  options: z.array(z.object({ name: z.string(), used: z.number(), passed_over: z.number(), blocked: z.number(), tried: z.number() })),
  options_total: z.number(),
  ghosts: z.array(z.object({
    decision_ref: z.string(), agent: z.string().nullable(), run: z.string().nullable(), at: z.string().nullable(), option: z.string(), kind,
    reason: z.string().nullable(), winner: z.string().nullable(),
    rule: z.object({ policy: z.string().nullable(), codes: z.array(z.string()) }).nullable(),
  })),
  ghosts_total: z.number(),
  empty_ground: z.object({
    failed: z.number(), no_result: z.number(),
    groups: z.array(z.object({
      reason: z.string().nullable(), failed: z.number(), no_result: z.number(),
      tasks: z.array(z.object({
        task: z.string(), agent: z.string().nullable(), run: z.string().nullable(), at: z.string().nullable(),
        state: z.enum(['failed', 'no_result']), options: z.array(z.string()), options_total: z.number(), decision_ref: z.string(),
      })),
    })),
  }),
});
const sessionsSchema = z.object({
  sessions: z.number(), more: z.boolean(), recorded: z.number(), claimed: z.number(), ghosts_total: z.number(),
  ghosts: z.array(z.object({
    decision_ref: z.string(), at: z.string().nullable(), option: z.string(), kind, known: z.string(), winner: z.string().nullable(),
    reason: z.string().nullable(),
  })),
  gaps: z.array(z.object({ kind: z.string(), count: z.number() })),
});

export type Market = z.infer<typeof marketSchema>;
export type Ghost = Market['ghosts'][number];
export type OptionRow = Market['options'][number];
export type Ground = Market['empty_ground'];
export type SessionGhosts = z.infer<typeof sessionsSchema>;

/** Ghost Market, for one option when one is given. */
/** Ghost Market, for one option when one is given, for the same agent and period as `within`. */
export function ghostsOf(option?: string, within?: URLSearchParams): string {
  const query = new URLSearchParams({ view: 'ghosts', ...(option ? { option } : {}) });
  for (const name of ['agent', 'from', 'to']) {
    const value = within?.get(name);
    if (value) query.set(name, value);
  }
  return `/explore?${query}`;
}

export async function allowed<T>(read: Promise<T>): Promise<T | 'not_allowed'> {
  try {
    return await read;
  } catch (error) {
    if (error instanceof RestClientError && [401, 403, 404].includes(error.status)) return 'not_allowed';
    throw error;
  }
}

export const fetchMarket = (query: string) => allowed(restClient.get(`/v1/choice360/ghosts?${query}`, marketSchema));
export const fetchSessionGhosts = () => allowed(restClient.get('/v1/choice360/ghosts/sessions', sessionsSchema));
