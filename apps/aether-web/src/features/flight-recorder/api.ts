import { z } from 'zod';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';

const markSchema = z.object({
  seq: z.number(),
  at: z.string(),
  lane: z.string(),
  kind: z.string(),
  basis: z.enum(['observed', 'claimed']),
  call_ref: z.string().nullable(),
  label: z.string(),
  end_seq: z.number().nullable(),
  state: z.enum(['finished', 'failed', 'not_permitted', 'no_result']).nullable(),
});

const runSchema = z.object({
  session_ref: z.string(),
  repository: z.string().nullable(),
  agent_product: z.string(),
  environment: z.string(),
  started_at: z.string().nullable(),
  last_event_at: z.string().nullable(),
  ended: z.boolean(),
  lanes: z.array(z.object({ lane: z.string(), label: z.string() })),
  marks: z.array(markSchema),
  attempts: z.array(z.object({
    call_ref: z.string().nullable(),
    lane: z.string(),
    tool: z.string(),
    programs: z.array(z.string()),
    start_seq: z.number(),
    end_seq: z.number().nullable(),
    state: z.enum(['finished', 'failed', 'not_permitted', 'no_result']),
    duration_ms: z.number().nullable(),
  })),
  decisions: z.array(z.object({
    decision_ref: z.string(),
    seq: z.number(),
    lane: z.string(),
    trigger: z.enum(['switched', 'gave_up', 'failed', 'not_permitted']),
    next_seq: z.number().nullable(),
    no_next: z.enum(['stopped', 'new_request']).nullable(),
  })),
  gaps: z.array(z.object({
    kind: z.string(), count: z.number(), from_seq: z.number().nullable(), to_seq: z.number().nullable(),
  })),
  knowledge: z.object({
    as_of: z.string().nullable(),
    arrivals: z.array(z.object({ at: z.string(), events: z.number() })),
    known_events: z.number(),
    total_events: z.number(),
  }),
});

const answerSchema = z.object({ run: runSchema, trust: z.literal('reported_not_verified') });

export type Run = z.infer<typeof runSchema>;
export type Mark = z.infer<typeof markSchema>;
export type Decision = Run['decisions'][number];
export type Gap = Run['gaps'][number];

/** The run, or `'gone'` when this person has no such session (deleted, expired or never theirs) or may no longer read it. */
export async function fetchRun(sessionRef: string, asOf: string | null): Promise<Run | 'gone'> {
  const moment = asOf ? `?as_of=${encodeURIComponent(asOf)}` : '';
  try {
    return (await restClient.get(`/v1/agent-sessions/${encodeURIComponent(sessionRef)}/run${moment}`, answerSchema)).run;
  } catch (error) {
    if (error instanceof RestClientError && ([401, 403, 404, 422].includes(error.status))) return 'gone';
    throw error;
  }
}
