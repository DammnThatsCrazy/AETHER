import { useState } from 'react';
import { useCapabilities, useQuery } from '@aether/ui';
import { z } from 'zod';
import { restClient } from '@aether-app/lib/api/rest/client';

/** Visibility 360 (WO-16, ADR-013): how answer engines see the tenant.
 *  Shapes follow services/api/intelligence/ai_visibility/overview.py; the
 *  vocabulary lives in packages/shared/contracts/ai-visibility-vocabulary.json. */

const PREFIX = '/v1/ai-visibility';

function section<T extends z.ZodTypeAny>(data: T) {
  return z.object({ state: z.enum(['available', 'no_data']), data: data.nullable().optional() }).passthrough();
}

const rate = z.number().nullable().optional();

export const overallSchema = z.object({
  answers: z.number(),
  discovery_score: rate,
  mention_rate: rate,
  recommendation_rate: rate,
  citation_rate: rate,
  average_rank: rate,
}).passthrough();

const sovSchema = z.object({
  brand: z.string(), own: z.boolean(), recommendation_share: rate, mention_share: rate,
}).passthrough();

const changeSchema = z.object({
  question_id: z.string(), engine: z.string(), country: z.string().optional(), text: z.string().nullable().optional(),
  before: z.string(), after: z.string(),
}).passthrough();

const scoresSchema = z.object({
  answers: z.number().optional(),
  overall: overallSchema.optional(),
  share_of_voice: z.array(sovSchema).optional(),
  nobody_recommended: z.array(z.record(z.string(), z.unknown())).optional(),
  discovered_competitors: z.array(z.record(z.string(), z.unknown())).optional(),
}).passthrough();

const setSchema = z.object({
  set_id: z.string(),
  name: z.string().nullable().optional(),
  category: z.string().nullable().optional(),
  questions: z.number(),
  engines: z.array(z.string()),
  latest_run: z.object({
    run_id: z.string(), state: z.string(), finished_at: z.string().nullable().optional(),
    answers_used: z.number().nullable().optional(), spend_usd: z.number().nullable().optional(),
  }).passthrough().nullable(),
  scores: scoresSchema.nullable().optional(),
  changes: z.object({
    gained: z.array(changeSchema).optional(), lost: z.array(changeSchema).optional(),
  }).passthrough().nullable().optional(),
}).passthrough();
export type QuestionSetRow = z.infer<typeof setSchema>;

const domainSchema = z.object({
  domain: z.string(), kind: z.string(), citations: z.number(), share: rate,
  reasons: z.array(z.string()).optional(),
}).passthrough();

const wrongFactSchema = z.object({
  fact_id: z.string(), kind: z.string(), expected: z.unknown(), answers: z.number(),
  engines: z.array(z.string()), examples: z.array(z.string()), traced_to: z.array(z.string()),
}).passthrough();

const findingSchema = z.object({
  kind: z.string(), severity: z.string(), url: z.string().nullable().optional(), detail: z.string(),
}).passthrough();

const gapSchema = z.object({
  gap_id: z.string(), kind: z.string(), fix_kind: z.string(), title: z.string(), impact: z.number(),
  fix: z.object({ fix_id: z.string(), state: z.string(), title: z.string().nullable().optional() })
    .passthrough().nullable().optional(),
}).passthrough();
export type GapRow = z.infer<typeof gapSchema>;

export const fixSchema = z.object({
  fix_id: z.string(), gap_id: z.string(), fix_kind: z.string(), title: z.string(), body: z.string(),
  state: z.string(), method: z.string().optional(), impact: z.number().optional(),
  drafted_at: z.string().nullable().optional(),
}).passthrough();
export type FixRow = z.infer<typeof fixSchema>;

const harnessSchema = z.object({
  agent: z.string(), certified: z.boolean(), docs_ready: z.boolean().optional(), furthest_step: z.string().optional(),
  failures: z.array(z.object({ step: z.string(), kind: z.string().nullable().optional(), detail: z.string().nullable().optional() }).passthrough()),
}).passthrough();

const budgetSchema = z.object({
  month: z.string(), answers_used: z.number(), answer_cap: z.number(), spend_used_usd: z.number(),
  spend_cap_usd: z.number(), answers_left: z.number(), spend_left_usd: z.number(),
}).passthrough();

const referralsSchema = z.object({
  days: z.number().optional(),
  first_party: z.object({
    totals: z.object({ visitors: z.number().optional(), conversions: z.number().optional(), revenue_usd: z.number().optional() })
      .passthrough().optional(),
    by_engine: z.array(z.record(z.string(), z.unknown())).optional(),
  }).passthrough().nullable().optional(),
  conversion_rate: rate,
  value_per_visitor_usd: rate,
}).passthrough();

export const overviewSchema = z.object({
  tenant_id: z.string(),
  own_brand: z.object({ name: z.string(), domains: z.array(z.string()).optional() }).passthrough().nullable(),
  question_sets: section(z.array(setSchema)),
  sources_cited: section(z.object({
    domains: z.array(domainSchema), listicles: z.array(z.record(z.string(), z.unknown())), community: z.array(z.record(z.string(), z.unknown())),
  }).passthrough()),
  claims: section(z.array(z.object({ wrong_facts: z.array(wrongFactSchema) }).passthrough())),
  site: section(z.object({ site: z.string().optional(), findings: z.array(findingSchema) }).passthrough()),
  referrals: section(referralsSchema),
  agents: section(z.array(harnessSchema)),
  gaps: section(z.array(gapSchema)),
  fixes: section(z.array(fixSchema)),
  readiness: z.object({
    engines: z.unknown().optional(),
    sources: z.unknown().optional(),
    entitled: z.boolean().nullable().optional(),
    budget: budgetSchema.nullable().optional(),
  }).passthrough(),
}).passthrough();
export type Visibility360 = z.infer<typeof overviewSchema>;

const estimateSchema = z.object({
  run_id: z.string(),
  state: z.string(),
  estimate: z.object({
    answers: z.number(), cost_usd: z.number(), unconfigured_engines: z.array(z.string()),
  }).passthrough(),
  budget_at_start: budgetSchema,
}).passthrough();
export type RunEstimate = z.infer<typeof estimateSchema>;

/** Fix states a person may move to; ``verified``/``regressed`` are recorded by the next run. */
export const MANUAL_TRANSITIONS: Record<string, readonly string[]> = {
  draft: ['approved', 'rejected'],
  approved: ['shipped', 'rejected', 'draft'],
  shipped: [],
  verified: [],
  regressed: ['draft'],
  rejected: [],
};

function useFlag(name: string): boolean {
  try {
    const { capabilities } = useCapabilities();
    return Boolean(capabilities?.feature_flags?.[name]);
  } catch {
    return false;
  }
}

/** True when ``/v1/ai-visibility`` is mounted for the tenant. */
export function useAiVisibilityEnabled(): boolean {
  return useFlag('ai_visibility_enabled');
}

/** True when live probe runs may be started (staging on, production off). */
export function useAiVisibilityProbesEnabled(): boolean {
  return useFlag('ai_visibility_probes_enabled');
}

export function useVisibility360(setId?: string) {
  const enabled = useAiVisibilityEnabled();
  const qs = setId ? `?set_id=${encodeURIComponent(setId)}` : '';
  return useQuery({
    key: `ai-visibility-overview:${setId ?? ''}`,
    fetcher: () => restClient.get(`${PREFIX}/overview${qs}`, overviewSchema),
    enabled,
    staleTime: 30_000,
  });
}

function useAction<A extends unknown[], T>(run: (...args: A) => Promise<T>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const call = async (...args: A): Promise<T | null> => {
    setBusy(true);
    setError(null);
    try {
      return await run(...args);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { call, busy, error };
}

/** Dry-run price of a run against the tenant's monthly caps; nothing is executed. */
export function useRunEstimate() {
  return useAction((setId: string) =>
    restClient.post(`${PREFIX}/runs/estimate`, estimateSchema, { set_id: setId }));
}

const runStateSchema = z.object({ run_id: z.string(), state: z.string() }).passthrough();
export type RunState = z.infer<typeof runStateSchema>;

/** States after which a run no longer changes. */
export const TERMINAL_RUN_STATES: readonly string[] = ['completed', 'partial', 'failed', 'refused'];

/** Polls a started run every 5s until it reaches a terminal state. */
export function useRunProgress(runId: string | null) {
  const enabled = useAiVisibilityEnabled() && Boolean(runId);
  return useQuery({
    key: `ai-visibility-run:${runId ?? 'none'}`,
    fetcher: () => restClient.get(`${PREFIX}/runs/${encodeURIComponent(runId ?? '')}`, runStateSchema),
    enabled,
    staleTime: 0,
    pollInterval: 5_000,
  });
}

export function useStartRun() {
  return useAction((setId: string) =>
    restClient.post(`${PREFIX}/runs`, runStateSchema, { set_id: setId }));
}

/** Drafts a fix for review. Drafts are never published or sent by Aether. */
export function useDraftFix() {
  return useAction((setId: string, gapId: string) =>
    restClient.post(`${PREFIX}/fixes`, fixSchema, { set_id: setId, gap_id: gapId }));
}

export function useTransitionFix() {
  return useAction((fixId: string, toState: string, note?: string) =>
    restClient.post(`${PREFIX}/fixes/${encodeURIComponent(fixId)}/transition`, fixSchema,
      note ? { to_state: toState, note } : { to_state: toState }));
}
