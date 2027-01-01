import { useQuery } from '@aether/ui';
import { z } from 'zod';
import { restClient } from '@aether-app/lib/api/rest/client';

/** Workstream E: one action's runtime story from
 *  GET /v1/executions/{action_id}/explain?run= (services/api/actions/agent/execution_explain.py).
 *  Every field is graded observed (server fact), declared (client report or
 *  configuration) or unavailable. */

const grade = z.string();
const role = z.object({ id: z.string().nullable(), grade }).passthrough();
const installation = z.object({
  installation_id: z.string(),
  platform: z.string().nullable().optional(),
  state: z.string(),
  grade,
}).passthrough().nullable();

/** What the client said about a call the server also recorded. Never merged into the attempt. */
const clientReported = z.object({
  requested_model: z.string().nullable().optional(),
  provider: z.string().nullable().optional(),
  model: z.string().nullable().optional(),
  model_version: z.string().nullable().optional(),
  compute_site: z.string().nullable().optional(),
  status: z.string().nullable().optional(),
  retry_of_invocation_id: z.string().nullable().optional(),
  installation_id: z.string().nullable().optional(),
  estimated_cost: z.union([z.string(), z.number()]).nullable().optional(),
  currency: z.string().nullable().optional(),
  grade,
}).passthrough().nullable();

/** What the observed-model history knew about the model name on the day of the call. */
const modelRecord = z.object({
  state: z.string(),
  listed_model: z.string().nullable().optional(),
  revision: z.string().nullable().optional(),
  license: z.string().nullable().optional(),
}).passthrough().nullable();

/** Which listed model holds the exact file that was loaded. */
const modelFile = z.object({
  state: z.string(),
  external_id: z.string().nullable().optional(),
  revision: z.string().nullable().optional(),
  file: z.string().nullable().optional(),
}).passthrough().nullable();

const attemptSchema = z.object({
  invocation_id: z.string(),
  requested_model: z.string().nullable(),
  provider: z.string().nullable(),
  model: z.string().nullable(),
  model_version: z.string().nullable(),
  compute_site: z.string().nullable(),
  routing_reason: z.string().nullable().optional(),
  status: z.string().nullable(),
  cost: z.string().nullable(),
  currency: z.string().nullable(),
  client_report: z.string(),
  client_reported: clientReported.optional(),
  model_record: modelRecord.optional(),
  wire_protocol: z.string().nullable().optional(),
  endpoint: z.string().nullable().optional(),
  provider_response_id: z.string().nullable().optional(),
  finish_reason: z.string().nullable().optional(),
  artifact_digest: z.string().nullable().optional(),
  artifact_format: z.string().nullable().optional(),
  quantization: z.string().nullable().optional(),
  adapter_digests: z.array(z.string()).nullable().optional(),
  model_file: modelFile.optional(),
  retry_of_invocation_id: z.string().nullable().optional(),
  executing_installation: installation.optional(),
  grades: z.record(z.string(), grade),
}).passthrough();
export type ExplainAttempt = z.infer<typeof attemptSchema>;

export const explanationSchema = z.object({
  state: z.string(),
  reason: z.string().nullable(),
  action: z.object({
    action_id: z.string(),
    workflow_run_id: z.string().nullable().optional(),
    status: z.string().nullable().optional(),
    grade,
  }).passthrough(),
  agent: z.object({
    agent_id: z.string().nullable(),
    instances: z.array(z.string()),
    creator: role,
    owner: role,
    operator: role,
    parent: role,
  }).passthrough(),
  request_origin: z.object({ principal_id: z.string().nullable(), installation, grade }).passthrough(),
  attempts: z.array(attemptSchema),
  cost_total: z.object({ amount: z.string(), currency: z.string() }).nullable(),
  total_state: z.string(),
  known_cost_by_currency: z.record(z.string(), z.string()),
  grant: z.object({ delegation_id: z.string().nullable().optional(), state: z.string(), grade }).passthrough(),
  outcome: z.object({ outcome_ids: z.array(z.string()), grade }).passthrough(),
  gaps: z.array(z.object({ code: z.string() }).passthrough()),
  snapshot: z.object({ read_at: z.string() }).passthrough(),
}).passthrough();
export type ExecutionExplanation = z.infer<typeof explanationSchema>;

/** The API wraps every successful answer; `restClient` validates the whole body. */
const explanationEnvelope = z.object({ data: explanationSchema }).passthrough();

export function executionExplainPath(actionId: string, run: string): string {
  return `/v1/executions/${encodeURIComponent(actionId)}/explain?run=${encodeURIComponent(run)}`;
}

export function useExecutionExplain(actionId?: string, run?: string) {
  const enabled = Boolean(actionId && run);
  return useQuery({
    key: `execution-explain:${actionId ?? ''}:${run ?? ''}`,
    fetcher: () => restClient
      .get(executionExplainPath(actionId ?? '', run ?? ''), explanationEnvelope)
      .then((response) => response.data),
    enabled,
    staleTime: 30_000,
  });
}
