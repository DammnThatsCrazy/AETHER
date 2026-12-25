import { z } from 'zod';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';

const refs = z.array(z.union([z.string(), z.number()]));
const factSchema = z.object({ state: z.string(), options: z.array(z.string()), evidence: refs });

export const FACTS = ['available', 'permitted', 'recommended', 'selected', 'attempted', 'replaced', 'fulfilled'] as const;

/** How the first option came to be used. Null for a session, and absent from older case files. */
const selectionSchema = z.object({
  first: z.string().nullable(), basis: z.string(), actor: z.string().nullable(), default_owner: z.string().nullable(), reason: z.string().nullable(),
  offers: z.record(z.string(), z.object({ offer: z.string(), version: z.string().nullable(), sponsored: z.boolean() })),
  attempts: z.record(z.string(), z.number()),
  switches: z.array(z.object({ from: z.string().nullable(), to: z.string().nullable(), reason: z.string().nullable() })),
});

const base = { decision_ref: z.string(), source: z.enum(['session', 'tracked_agent']) };

export const explainedSchema = z.object({
  ...base,
  state: z.literal('available'),
  decided_at: z.string().nullable(),
  trigger: z.string(),
  asked_by: z.array(z.object({
    kind: z.enum(['person', 'agent', 'child_agent']), ref: z.string().nullable(), state: z.enum(['known', 'unknown', 'withheld', 'ambiguous']),
  })),
  facts: z.object({
    available: factSchema, permitted: factSchema, recommended: factSchema, selected: factSchema,
    attempted: factSchema, replaced: factSchema, fulfilled: factSchema,
  }),
  free_choice: z.enum(['shown', 'possible', 'not_shown']),
  selection: selectionSchema.nullable().optional(),
  options: z.array(z.object({
    name: z.string(), known: z.enum(['observed', 'claimed']), result: z.string(), evidence: refs, replaced_by: z.string().optional(),
  })),
  path: z.array(z.object({ option: z.string(), state: z.string(), seq: z.number().nullable(), repeat: z.boolean() })),
  reason: z.object({
    category: z.string(), verdict: z.enum(['supported', 'contradicted', 'unproven']), evidence: refs,
  }).nullable(),
  result: z.object({ state: z.string(), tests: z.array(z.string()), pull_request: z.string().nullable(), held: z.string(),
    later: z.array(z.object({
      outcome: z.enum(['accepted', 'refunded', 'reopened']), at: z.string(), amount: z.string().nullable(), currency: z.string().nullable(), evidence: refs,
    })),
  }),
  permission: z.object({ status: z.enum(['inside', 'outside', 'unknown']), reasons: z.array(z.string()), evidence: refs }).nullable(),
  /** How the permission that the agent named stood at the time. Absent from case files sealed before it was read. */
  grant: z.string().optional(),
  /** Whom that permission was given for and what for, in the words of the person who gave it. */
  on_behalf_of: z.object({ ref: z.string().nullable(), state: z.enum(['known', 'unknown', 'withheld']) }).optional(),
  purpose: z.string().nullable().optional(),
  gaps: z.array(z.object({
    kind: z.string(), count: z.number(), from_seq: z.number().nullable(), to_seq: z.number().nullable(),
  })),
  evidence_count: z.object({ present: z.number(), expected: z.number() }),
  fingerprint: z.object({
    version: z.number(), options: z.number(), retries: z.number(), switches: z.number(), reversals: z.number(),
  }),
});

const unexplainedSchema = z.object({
  ...base,
  state: z.enum(['ambiguous', 'unknown']),
  reason: z.string().nullable(),
  candidates: z.array(z.object({ run_id: z.string().nullable(), opened_at: z.string().nullable() })),
});

/** From the least shown to the most. */
export const PEOPLE = ['groups', 'work_only', 'full'] as const;
const peopleSchema = z.enum(PEOPLE);
export type People = (typeof PEOPLE)[number];

const answerSchema = z.object({
  decision: z.discriminatedUnion('state', [
    explainedSchema,
    unexplainedSchema.extend({ state: z.literal('ambiguous') }),
    unexplainedSchema.extend({ state: z.literal('unknown') }),
  ]),
  arrivals: z.array(z.object({ at: z.string(), events: z.number() })),
  source_truncated: z.boolean(),
  people: peopleSchema,
  /** The most the tenant allows, or null where there is nothing to choose. */
  people_ceiling: peopleSchema.nullable(),
  group: z.object({ state: z.enum(['known', 'none_large_enough', 'unknown']), name: z.string().nullable() }).nullable(),
  journey: z.object({
    state: z.enum(['shown', 'withheld', 'not_linked', 'not_shared']), truncated: z.boolean(),
    events: z.array(z.object({ kind: z.string(), at: z.string() })),
  }).nullable(),
  /** Whether this person may keep the decision as a sealed case file. */
  can_seal: z.boolean().optional(),
});

export type ExplainedDecision = z.infer<typeof explainedSchema>;
export type FactName = (typeof FACTS)[number];
export type DecisionAnswer = z.infer<typeof answerSchema>;
export type Group = DecisionAnswer['group'];
export type Journey = NonNullable<DecisionAnswer['journey']>;

/** Which decision. A tracked agent's needs `agent`; without one it is from a session this person imported. */
export interface DecisionAddress {
  readonly decisionRef: string;
  readonly agent?: string | null | undefined;
  readonly run?: string | null | undefined;
}

const query = (values: Record<string, string | null | undefined>) => {
  const given = Object.entries(values).filter((pair): pair is [string, string] => Boolean(pair[1]));
  return given.length ? `?${new URLSearchParams(given)}` : '';
};

/** The decision's own page. */
export const pageOf = ({ decisionRef, agent, run }: DecisionAddress) =>
  `/choice360/${encodeURIComponent(decisionRef)}${query({ agent, run })}`;

/**
 * The decision, or `'gone'` when this person cannot read one there (deleted, expired, never theirs, or not permitted),
 * or `'not_allowed'` when the chosen people setting was refused. The default setting then says what is allowed.
 */
export async function fetchDecision(
  { decisionRef, agent, run }: DecisionAddress, asOf: string | null, people: People | null = null,
): Promise<DecisionAnswer | 'gone' | 'not_allowed'> {
  try {
    return await restClient.get(
      `/v1/choice360/decisions/${encodeURIComponent(decisionRef)}${query({ agent, run, as_of: asOf, people })}`, answerSchema);
  } catch (error) {
    if (people && error instanceof RestClientError && error.status === 403) return 'not_allowed';
    if (error instanceof RestClientError && [401, 403, 404, 422].includes(error.status)) return 'gone';
    throw error;
  }
}

const ruleSchema = z.object({ ceiling: peopleSchema, group_floor: z.number(), can_change: z.boolean() });
export type PeopleRule = z.infer<typeof ruleSchema>;

/** How far the tenant lets Choice 360 show people, or `'absent'` where it is switched off or not readable. */
export async function fetchPeopleRule(): Promise<PeopleRule | 'absent'> {
  try {
    return await restClient.get('/v1/choice360/people', ruleSchema);
  } catch (error) {
    if (error instanceof RestClientError && [401, 403, 404].includes(error.status)) return 'absent';
    throw error;
  }
}

export const savePeopleRule = (rule: Pick<PeopleRule, 'ceiling' | 'group_floor'>) =>
  restClient.put('/v1/choice360/people', ruleSchema, rule);
