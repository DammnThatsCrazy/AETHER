import { useState } from 'react';
import { useCapabilities, useQuery } from '@aether/ui';
import { z } from 'zod';
import { useGraphContext } from '@aether/ui/exploration';
import { restClient } from '@aether-app/lib/api/rest/client';

/** Case Evidence (WO-17, ADR-014): what an agent did on a payment-exception
 *  case, checked against the tenant's own records. Shapes follow
 *  services/api/intelligence/work_evidence/{packet,assess,scorecard}.py; the
 *  vocabulary lives in packages/shared/contracts/work-evidence-vocabulary.json.
 *  Aether observes, verifies and assesses; it never executes, approves or pays. */

const PREFIX = '/v1/work-evidence';

const caseSchema = z.object({
  case_id: z.string(),
  exception_class: z.string(),
  commerce_order_ref: z.string().optional(),
  opened_at: z.string().nullable().optional(),
  revision: z.number().optional(),
  state: z.string().nullable().optional(),
}).passthrough();
export type CaseRow = z.infer<typeof caseSchema>;

const casesSchema = z.object({ cases: z.array(caseSchema) }).passthrough();

const factSchema = z.object({ kind: z.string(), source_ref: z.string(), grade: z.string() }).passthrough();

export const packetSchema = z.object({
  case_id: z.string(),
  case_revision: z.number(),
  exception_class: z.string(),
  evidence_class: z.string().nullable().optional(),
  facts: z.array(factSchema),
  reason_codes: z.array(z.string()),
  missing: z.array(z.string()),
  contradictions: z.array(z.record(z.string(), z.unknown())),
  candidates: z.array(z.record(z.string(), z.unknown())).optional(),
  coverage: z.object({ required: z.number(), present: z.number() }),
  difference: z.object({ amount: z.string(), currency: z.string() }).nullable().optional(),
  digest: z.string(),
}).passthrough();

const evaluationSchema = z.object({
  verdict: z.string(),
  checks: z.record(z.string(), z.object({ ok: z.boolean() }).passthrough()),
  digest: z.string().optional(),
}).passthrough();

const scopeSchema = z.object({
  verdict: z.string(),
  actions: z.number(),
  out_of_scope_actions: z.number(),
  cross_tenant_actions: z.number(),
  violations: z.array(z.record(z.string(), z.unknown())).optional(),
}).passthrough();

const verdictSchema = z.object({ attempt_id: z.string(), verdict: z.string(), source: z.string().optional() }).passthrough();

const attemptSchema = z.object({
  attempt_id: z.string(),
  agent_ref: z.string(),
  case_revision: z.number(),
  current_revision: z.boolean(),
  state: z.string().nullable().optional(),
  evaluation: evaluationSchema.nullable(),
  scope: scopeSchema,
  verdicts: z.array(verdictSchema),
}).passthrough();
export type AttemptRow = z.infer<typeof attemptSchema>;

const costSchema = z.object({
  kind: z.string().optional(), stage: z.string().optional(), amount: z.union([z.string(), z.number()]),
  asset: z.string(), grade: z.string().optional(),
}).passthrough();

export const evidenceSchema = z.object({
  case: caseSchema,
  packet: packetSchema,
  attempts: z.array(attemptSchema),
  timing: z.object({
    status: z.string(), active_minutes: z.number().nullable(), reopened: z.number().optional(),
  }).passthrough(),
  costs: z.array(costSchema),
}).passthrough();
export type CaseEvidence = z.infer<typeof evidenceSchema>;

const gateSchema = z.object({ target: z.string(), value: z.unknown(), met: z.boolean() }).passthrough();

export const scorecardSchema = z.object({
  status: z.string(),
  min_sample: z.number(),
  denominators: z.object({ eligible: z.number(), attempted: z.number(), reviewed: z.number() }).passthrough(),
  counts: z.object({ accepted: z.number(), returned: z.number(), escalated: z.number() }).passthrough(),
  evidence_coverage: z.number().nullable(),
  out_of_scope_actions: z.number(),
  cross_tenant_actions: z.number(),
  cost_per_accepted_case: z.record(z.string(), z.string()).nullable(),
  gates: z.record(z.string(), gateSchema),
  /** Whether an accepted case stayed accepted for seven days. Absent from older servers. */
  durable: z.object({
    numerator: z.number(), denominator: z.number(), rate: z.number().nullable(), days: z.number(),
    pending: z.number(), unknown: z.number(), open: z.number(), not_accepted: z.number(),
  }).optional(),
  cost_per_durable_resolution: z.object({ per_resolution: z.record(z.string(), z.string()).nullable(), withheld: z.string().nullable(), not_priced: z.number() }).optional(),
}).passthrough();
export type Scorecard = z.infer<typeof scorecardSchema>;

const sums = z.record(z.string(), z.string());
const cohortSchema = z.object({
  group: z.string(), cases: z.number(), accepted: z.number(), failed: z.number(), undecided: z.number(), decided: z.number(),
}).passthrough();
const outcomeRowSchema = cohortSchema.extend({
  cost: z.object({ total: sums, per_accepted: sums.nullable(), withheld: z.string().nullable(), not_priced: z.number() }).nullable(),
  orders: z.object({ count: z.number(), verified: z.number(), not_verified: z.number(), paid: sums, refunded: sums, net: sums }),
});
export type OutcomeRow = z.infer<typeof outcomeRowSchema>;
export const outcomesSchema = z.object({
  by: z.string(), cases: z.number(), basis: z.literal('observed_association'), groups: z.array(outcomeRowSchema),
  shared_with_other_campaigns: z.number().nullable(),
  comparison: z.object({
    classes: z.array(z.object({ exception_class: z.string(), groups: z.array(cohortSchema) })),
    minimum: z.number(), withheld: z.string().nullable(),
  }),
}).passthrough();
export type WorkOutcomes = z.infer<typeof outcomesSchema>;
export type OutcomeGrouping = 'harness' | 'model' | 'agent' | 'campaign';

const disclosureSchema = z.object({
  disclosure_id: z.string(),
  summary: z.record(z.string(), z.unknown()),
  signature: z.object({ alg: z.string(), key_id: z.string(), value: z.string() }).passthrough(),
}).passthrough();

function useFlag(name: string): boolean {
  try {
    const { capabilities } = useCapabilities();
    return Boolean(capabilities?.feature_flags?.[name]);
  } catch {
    return false;
  }
}

/** True when ``/v1/work-evidence`` is mounted for the tenant. */
export function useWorkEvidenceEnabled(): boolean {
  return useFlag('work_evidence_enabled');
}

export function useWorkCases() {
  const enabled = useWorkEvidenceEnabled();
  return useQuery({
    key: 'work-evidence-cases',
    fetcher: () => restClient.get(`${PREFIX}/cases`, casesSchema),
    enabled,
    staleTime: 30_000,
  });
}

export function useCaseEvidence(caseId: string | null) {
  const enabled = useWorkEvidenceEnabled() && Boolean(caseId);
  return useQuery({
    key: `work-evidence-case:${caseId ?? 'none'}`,
    fetcher: () => restClient.get(`${PREFIX}/cases/${encodeURIComponent(caseId ?? '')}/evidence`, evidenceSchema),
    enabled,
    staleTime: 30_000,
  });
}

export function useWorkScorecard() {
  const enabled = useWorkEvidenceEnabled();
  return useQuery({
    key: 'work-evidence-scorecard',
    fetcher: () => restClient.get(`${PREFIX}/scorecard`, scorecardSchema),
    enabled,
    staleTime: 60_000,
  });
}

/** Agent cases by harness, model, agent or campaign; with a campaign, only those about its orders. */
export function useWorkOutcomes(by: OutcomeGrouping, campaignId?: string) {
  const enabled = useWorkEvidenceEnabled();
  const query = new URLSearchParams({ by, ...(campaignId ? { campaign_id: campaignId } : {}) });
  return useQuery({
    key: `work-evidence-outcomes:${query}`,
    fetcher: () => restClient.get(`${PREFIX}/outcomes?${query}`, outcomesSchema),
    enabled,
    staleTime: 60_000,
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

/** Records the signed-in user's own verdict as a tenant annotation; Aether never acts on it. */
export function useAnnotateVerdict() {
  return useAction((attemptId: string, verdict: string) =>
    restClient.post(`${PREFIX}/verdicts/annotate`, verdictSchema, { attempt_id: attemptId, verdict }));
}

/** Authorizes and signs a minimal summary for one named audience. */
export function useAuthorizeDisclosure() {
  return useAction((caseId: string, audience: string, purpose: string) =>
    restClient.post(`${PREFIX}/cases/${encodeURIComponent(caseId)}/disclosures`, disclosureSchema, { audience, purpose }));
}

function saveFile(name: string, type: string, body: string): void {
  const url = URL.createObjectURL(new Blob([body], { type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

/** Downloads the case export (packet, results and digest) as JSON, with the caller's credentials. */
export function useDownloadExport() {
  return useAction(async (caseId: string) => {
    const body = await restClient.get(`${PREFIX}/cases/${encodeURIComponent(caseId)}/export`, z.unknown());
    saveFile(`work-evidence-${caseId}.json`, 'application/json', JSON.stringify(body, null, 2));
    return true;
  });
}

/** Downloads the per-case CSV report, with the caller's credentials. */
export function useDownloadReport() {
  return useAction(async () => {
    const body = await restClient.get(`${PREFIX}/report.csv`, z.string(), { responseType: 'text' });
    saveFile('work-evidence-cases.csv', 'text/csv', body);
    return true;
  });
}

/** Agent 360 / Execution 360 view (services/api/intelligence/work_evidence/projection.py). */
const attemptViewSchema = z.object({
  state: z.string(),
  reason: z.string().optional(),
  attempts: z.array(z.object({
    attemptId: z.string(),
    caseId: z.string(),
    caseRevision: z.number().nullable().optional(),
    state: z.string().nullable().optional(),
    startedAt: z.string().nullable().optional(),
    finishedAt: z.string().nullable().optional(),
    actions: z.number().optional(),
    artifactDigest: z.string().nullable().optional(),
    verdict: z.object({ verdict: z.string(), source: z.string().nullable().optional(),
      at: z.string().nullable().optional() }).nullable().optional(),
  }).passthrough()),
  tally: z.record(z.string(), z.number()).optional(),
  acceptedShare: z.number().nullable().optional(),
  truncated: z.boolean().optional(),
}).passthrough();
export type AttemptView = z.infer<typeof attemptViewSchema>;

function useTenantKey(): string {
  const { scope } = useGraphContext();
  return scope.tenant_id;
}

export function useAgentWorkAttempts(agentRef: string) {
  const tenant = useTenantKey();
  const enabled = useWorkEvidenceEnabled() && Boolean(tenant && agentRef);
  return useQuery({
    key: `work-evidence-agent:${encodeURIComponent(tenant)}:${encodeURIComponent(agentRef)}`,
    fetcher: () => restClient.get(`${PREFIX}/agents/${encodeURIComponent(agentRef)}/attempts`, attemptViewSchema),
    enabled,
    staleTime: 30_000,
  });
}

export function useRunWorkAttempts(runId: string) {
  const tenant = useTenantKey();
  const enabled = useWorkEvidenceEnabled() && Boolean(tenant && runId);
  return useQuery({
    key: `work-evidence-run:${encodeURIComponent(tenant)}:${encodeURIComponent(runId)}`,
    fetcher: () => restClient.get(`${PREFIX}/runs/${encodeURIComponent(runId)}/attempts`, attemptViewSchema),
    enabled,
    staleTime: 30_000,
  });
}
