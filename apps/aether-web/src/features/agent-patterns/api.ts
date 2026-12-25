import { z } from 'zod';
import { ownersSchema } from '../agent-work/gap-owners';
import { useCapabilities } from '@aether/ui';
import { RestClientError, restClient } from '@aether-app/lib/api/rest/client';
import { allowed } from '../ghost-market/api';

export const ABOUT = ['selection', 'instructions', 'corrections', 'dependencies', 'commitments', 'assignments'] as const;
export type About = (typeof ABOUT)[number];

const count = z.number();
const counts = z.record(z.string(), count);
const word = z.string().nullable();
const rate = z.object({ numerator: count, denominator: count.nullable(), withheld: word, rate: count.nullable(), excluded: counts });
const base = { window: z.object({ start: word, end: word }), source_truncated: z.boolean(), owners: ownersSchema };
const part = z.object({ state: z.string(), at: word });

const tasks = z.object({ all: count, bound: count, ambiguous: count, unassigned: count });
const copies = z.object({ seen: count, tasks_without: count });

const schemas = {
  selection: z.object({
    ...base, option: word, decisions: count, options: z.array(z.string()), bases: counts, coverage: rate, selection: rate.nullable(),
    substitution: rate.extend({ reasons: counts, replaced_by: counts, recovered: count }).nullable(), fulfilled: count.nullable(),
  }),
  instructions: z.object({
    ...base, instructions_total: count, unlinked: count, began_earlier: count, repeat: rate.extend({ days: count }),
    instructions: z.array(z.object({
      name: z.string(), state: z.string(), versions: z.array(z.string()), triggers: count, runs: count, grants: counts, after_stop: count, last: word,
      list: z.array(z.object({ agent: word, run: z.string(), at: z.string(), task: word, version: word, grant: z.string(), end: word, after_stop: z.boolean() })),
    })),
  }),
  corrections: z.object({
    ...base, sources_total: count, not_named: count,
    sources: z.array(z.object({
      source: z.string(), agents: count, agents_on_old: z.array(z.string()), agents_on_old_total: count, reach: rate,
      versions: z.array(z.object({
        version: word, used: count, retrieved: count, available: count, first_seen: z.string(), superseded_by: word, superseded_at: word, used_after: count,
        list: z.array(z.object({ agent: word, task: word, run: word, at: z.string(), level: z.string(), decision_ref: word })),
      })),
    })),
  }),
  dependencies: z.object({
    ...base, dependencies_total: count, tasks: z.object({ all: count, known: count, unknown: count, began_earlier: count }),
    dependencies: z.array(z.object({
      kind: z.string(), name: z.string(), version: word, agents: count, share: rate, paths_total: count,
      work: z.array(z.object({ agent: z.string(), task: word, run: word, at: z.string(), end: word })),
      paths: z.array(z.object({ from: z.string(), to: z.string(), state: z.enum(['both_sides', 'one_side']) })),
    })),
  }),
  commitments: z.object({
    ...base, commitments_total: count,
    commitments: z.array(z.object({
      name: z.string(), first: z.string(), last: z.string(), bids: count, revised: count, conflict: z.boolean(),
      accepted_offer: z.object({ offer: z.string(), version: word }).nullable(),
      delivery: part, acceptance: part, dispute: part, settlement: part, roles: z.record(z.string(), z.string()),
    })),
  }),
  assignments: z.object({
    ...base, people: count, agents_total: count, shared: count, at_once: count, next: word, copies, messages: z.object({ sent: count, reached: count }),
    tasks: tasks.extend({ began_earlier: count }), kinds: counts,
    agents: z.array(z.object({
      agent: z.string(), kind: z.string(), people: count, copies, at_once: count, tasks, more: z.boolean(), active_total: count,
      active: z.array(z.object({ start: z.string(), end: z.string() })),
      work: z.array(z.object({ task: z.string(), run: word, at: z.string(), until: z.string(), end: word, person: z.string() })),
    })),
  }),
} satisfies Record<About, z.ZodType>;

export type Answers = { readonly [K in About]: z.infer<(typeof schemas)[K]> };
export function useChoice360Enabled(): boolean {
  return Boolean(useCapabilities().capabilities?.feature_flags?.choice360_enabled);
}

export type Rate = z.infer<typeof rate>;

/** One reading of the workspace's agents. */
export const patternsOf = (about: About = 'selection', narrowed: Readonly<Record<string, string>> = {}) =>
  `/explore?${new URLSearchParams({ view: 'choices', about, ...narrowed })}`;

export function fetchPattern<K extends About>(about: K, query: string): Promise<Answers[K] | 'not_allowed' | 'outdated'> {
  const schema = schemas[about] as unknown as z.ZodType<Answers[K]>;
  return allowed(restClient.get(`/v1/choice360/patterns/${about}${query && `?${query}`}`, schema)).catch((error: unknown) => {
    if (error instanceof RestClientError && error.status === 409) return 'outdated' as const;   // the list changed under a later page
    throw error;
  });
}
