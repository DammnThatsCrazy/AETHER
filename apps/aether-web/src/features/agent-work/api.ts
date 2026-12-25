import { z } from 'zod';
import { ownersSchema } from './gap-owners';
import { RestClientError, restClient } from '@aether-app/lib/api/rest/client';

/** What a search can start from, in the words of the page. */
export const STARTS = {
  payment: 'Payment', object: 'Order, post or incident', task: 'Task', run: 'Run', action: 'Action', event: 'Event',
  agent: 'Agent', person: 'Person', model: 'Model',
} as const;
export type Start = keyof typeof STARTS;
export const isStart = (value: string | null): value is Start => value !== null && Object.keys(STARTS).includes(value);

const word = z.string().nullable();
const words = z.array(z.string());
const party = z.object({ ref: word, state: z.string() });

const run = z.object({
  run_id: z.string(), agent_ref: word, deployment_id: word, parent_run_id: word,
  tasks: words, decisions: words, actions: words, copies: words,
  models: z.array(z.object({ model: z.string(), version: word })),
  started_at: z.string(), last_at: z.string(), person: party, on_behalf_of: party, purpose: word,
  states: z.object({ invocation: z.string(), authority: z.string(), settlement: z.string(), outcome: z.string() }),
  effects: z.array(z.object({
    action_ref: word, object: word, amount: word, currency: word, status: z.string(), at: z.string(), evidence: z.string(),
  })),
  evidence: words, matched: words, gaps: words,
});
export type AgentRun = z.infer<typeof run>;

export const workSchema = z.object({
  state: z.enum(['found', 'ambiguous', 'partial', 'not_found']), runs: z.array(run),
  gaps: z.array(z.object({ kind: z.string(), count: z.number() })), next_before: word, owners: ownersSchema,
});
export type AgentWork = z.infer<typeof workSchema>;

export interface Search { readonly by: Start; readonly from: string; readonly version?: string | null | undefined }

const query = (fields: Record<string, string | null | undefined>) =>
  new URLSearchParams(Object.entries(fields).filter((field): field is [string, string] => Boolean(field[1]))).toString();

/** The page for one search. */
export const workOf = ({ by, from, version }: Search) => `/agent-work?${query({ by, ref: from, version })}`;

/** The runs; `'not_in_plan'`; or `'not_allowed'` when this person may not read agent work or, for a person, who it was for. */
export async function fetchWork({ by, from, version }: Search, before: string | null): Promise<AgentWork | 'not_allowed' | 'not_in_plan'> {
  try {
    const answer = await restClient.get(
      `/v1/agent/agents/work?${query({ by, ref: from, version, before })}`, z.object({ data: workSchema }).passthrough());
    return answer.data;
  } catch (error) {
    if (error instanceof RestClientError && error.status === 403) {
      return error.code === 'SERVICE_NOT_AVAILABLE' ? 'not_in_plan' : 'not_allowed';
    }
    throw error;
  }
}
