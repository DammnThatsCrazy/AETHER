import { z } from 'zod';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';

const instant = z.string();
const taskSchema = z.object({
  ref: z.string(), agent: z.string(), started_at: instant, ended_at: instant.nullable(), reopened_at: instant.nullable(),
  state: z.enum(['succeeded', 'failed', 'no_result']),
});
const citySchema = z.object({
  synthetic: z.literal(true),
  company: z.string(),
  companies: z.array(z.object({ name: z.string(), sign_in: z.string(), current: z.boolean() })),
  window: z.object({ start: instant, second_week: instant, end: instant }),
  agents: z.array(z.string()),
  tasks: z.array(taskSchema),
  stories: z.array(z.object({
    key: z.string(), title: z.string(), question: z.string(), answer: z.string(),
    decision: z.object({ ref: z.string(), agent: z.string(), run: z.string() }).nullish(),
    /** Set for a story that Ghost Market explains. */
    ghosts: z.object({ option: z.string() }).nullish(),
    /** Set for a story that Agent Weather explains. */
    weather: z.object({ kind: z.enum(['provider', 'model', 'rule']), name: z.string(), version: z.string() }).nullish(),
    /** A rule to replay the company's decisions without, in Parallel Worlds. */
    worlds: z.object({ change: z.literal('rule'), rule: z.string(), version: z.string() }).nullish(),
    /** The story is about the leaderboard; `decision` is then one whose work came back. */
    leaderboard: z.boolean().optional(),
  })),
});

export type City = z.infer<typeof citySchema>;
export type Task = z.infer<typeof taskSchema>;
export type Story = City['stories'][number];

/** The caller's company, or `'none'` when the caller is not a visitor of the city. */
export async function fetchCity(): Promise<City | 'none'> {
  try {
    return await restClient.get('/v1/agent-city', citySchema);
  } catch (error) {
    if (error instanceof RestClientError && [401, 403, 404].includes(error.status)) return 'none';
    throw error;
  }
}
