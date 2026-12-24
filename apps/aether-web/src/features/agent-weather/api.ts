import { z } from 'zod';
import { restClient } from '@aether-app/lib/api/rest/client';
import { allowed } from '../ghost-market/api';

export const ENDS = ['finished', 'recovered', 'failed', 'stalled', 'open'] as const;
export type End = (typeof ENDS)[number];
const kind = z.enum(['provider', 'model', 'rule', 'instruction']);
const dependency = z.object({ kind, name: z.string(), version: z.string().nullable() });
const ends = z.object({ finished: z.number(), recovered: z.number(), failed: z.number(), stalled: z.number(), open: z.number() });
const gaps = z.array(z.object({ kind: z.string(), count: z.number() }));

const weatherSchema = z.object({
  window: z.object({ start: z.string().nullable(), end: z.string().nullable() }),
  source_truncated: z.boolean(),
  changes: z.array(dependency.extend({ previous: z.string().nullable(), first_seen: z.string(), last_seen: z.string(), tasks: z.number(), agents: z.number() })),
  changes_total: z.number(),
  now: z.array(dependency.extend({
    agents: z.array(z.string()), agents_total: z.number(), tasks: z.number(), last_seen: z.string(), later_version: z.boolean().nullable(),
  })),
  now_total: z.number(),
  front: z.discriminatedUnion('state', [
    z.object({ state: z.literal('not_observed') }),
    z.object({ state: z.literal('unknown') }),
    dependency.extend({
      state: z.literal('observed'), previous: z.string().nullable(), first_seen: z.string(), until: z.string(),
      before: z.enum(['yes', 'no', 'unknown']), compared_from: z.string(),
      exposed: z.object({
        tasks: z.number(), agents: z.number(), compared: z.number(), ends,
        list: z.array(z.object({
          task: z.string().nullable(), agent: z.string(), run: z.string().nullable(), started_at: z.string(), met_at: z.string(),
          ended_at: z.string().nullable(), last_at: z.string(), end: z.enum(ENDS), problem_with_it: z.boolean(),
          switched_to: z.string().nullable(), decision_ref: z.string().nullable(),
        })),
      }),
      not_exposed: z.object({ tasks: z.number(), ends }),
      unknown: z.object({ tasks: z.number(), version_not_recorded: z.number(), nothing_recorded: z.number(), start_not_read: z.number() }),
    }),
  ]).nullable(),
});
const sessionsSchema = z.object({
  sessions: z.number(), more: z.boolean(), gaps, instructions_not_recorded: z.number(),
  dependencies: z.array(z.object({
    kind: z.enum(['program', 'model', 'instruction']), name: z.string(), version: z.string().nullable(), sessions: z.number(), not_ended: z.number(),
    calls: z.number(), failed_calls: z.number(), first_seen: z.string(), last_seen: z.string(),
  })),
});

export type Weather = z.infer<typeof weatherSchema>;
export type Dependency = z.infer<typeof dependency>;
export type Front = Extract<NonNullable<Weather['front']>, { state: 'observed' }>;
export type Task = Front['exposed']['list'][number];
export type Ends = z.infer<typeof ends>;
export type SessionWeather = z.infer<typeof sessionsSchema>;

/** Agent Weather, for one change when one is given, over the same period as `within`. */
export function weatherOf(change?: Dependency, within?: URLSearchParams): string {
  const query = new URLSearchParams({ view: 'weather' });
  if (change) {
    query.set('kind', change.kind);
    query.set('name', change.name);
    if (change.version !== null) query.set('version', change.version);
  }
  for (const edge of ['from', 'to']) {
    const value = within?.get(edge);
    if (value) query.set(edge, value);
  }
  return `/explore?${query}`;
}

export const fetchWeather = (query: string) => allowed(restClient.get(`/v1/choice360/weather?${query}`, weatherSchema));
export const fetchSessionWeather = () => allowed(restClient.get('/v1/choice360/weather/sessions', sessionsSchema));
