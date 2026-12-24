import { z } from 'zod';
import { restClient } from '@aether-app/lib/api/rest/client';
import { allowed } from '../ghost-market/api';

const count = z.number();
const agent = z.object({
  agent: z.string(), state: z.enum(['ranked', 'not_ranked']), reason: z.enum(['too_few', 'unclear', 'nothing_to_compare', 'nobody_to_rank_with']).nullable(),
  rank: count.nullable(), share: count.nullable(), adjusted: count.nullable(), low: count.nullable(), high: count.nullable(),
  held: count, followed_up: count, compared: count, accepted: count, not_over: count, unclear: count, finished: count, failed: count, rejected: count, no_verdict: count,
});
const kind = z.object({
  kind: z.string().nullable(), works: count, reviews: count, rejected: count, reopened: count, reversed: count, corrected: count, asked_again: count,
});
const leaderboardSchema = z.object({
  window: z.object({ start: z.string().nullable(), end: z.string().nullable() }), source_truncated: z.boolean(),
  agents: z.array(agent), needed: count, days: count, kinds_recorded: count, began_earlier: count, effort: z.object({ kinds: z.array(kind) }),
});
const sessionsSchema = z.object({ sessions: count, more: z.boolean(), asked_further: count, further_requests: count });

export type Leaderboard = z.infer<typeof leaderboardSchema>;
export type AgentRow = Leaderboard['agents'][number];
export type RankedRow = AgentRow & { readonly rank: number; readonly adjusted: number; readonly low: number; readonly high: number };
export type KindRow = Leaderboard['effort']['kinds'][number];
export type SessionEffort = z.infer<typeof sessionsSchema>;

export const leaderboardOf = () => '/explore?view=leaderboard';
export const isRanked = (row: AgentRow): row is RankedRow => row.rank !== null && row.adjusted !== null && row.low !== null && row.high !== null;

export const fetchLeaderboard = (query: string) => allowed(restClient.get(`/v1/choice360/leaderboard${query && `?${query}`}`, leaderboardSchema));
export const fetchSessionEffort = () => allowed(restClient.get('/v1/choice360/leaderboard/sessions', sessionsSchema));
