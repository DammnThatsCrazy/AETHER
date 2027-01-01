/**
 * Agent ↔ agent communication reads (WO-15 3.8b).
 *
 * The metadata views (`/agents/{id}/contacts`, `/runs/{id}`,
 * `/observations/{id}/detail`) need `agent_behavior` and never carry a body.
 * Opening the original or a translation goes through the audited render route
 * and needs `agent_payload`. Those calls are made only on an explicit user
 * action (see `openRender`, `requestTranslation`), never on page load.
 * Every state word is the server's.
 */

import { useQuery } from '@aether/ui';
import { useGraphContext } from '@aether/ui/exploration';
import { z } from 'zod';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';

const BASE = '/v1/agent-communications';

const evidenceRefSchema = z.object({ id: z.string() }).passthrough();

const peerSchema = z.object({
  peer: z.string(),
  peerAgentEntityId: z.string().nullable().optional(),
  peerResolved: z.boolean().default(false),
  sent: z.number().default(0),
  received: z.number().default(0),
  channels: z.record(z.string(), z.number()).default({}),
  decodeStates: z.record(z.string(), z.number()).default({}),
  firstAt: z.string().nullable().optional(),
  lastAt: z.string().nullable().optional(),
  evidenceRefs: z.array(evidenceRefSchema).default([]),
  contactAssessment: z.object({
    authority: z.string().nullable().optional(),
    coverage: z.string().nullable().optional(),
    off_roster: z.boolean().nullable().optional(),
    roster_evidence_ref: z.string().nullable().optional(),
    initiation_evidence_ref: z.string().nullable().optional(),
  }).passthrough().nullable().optional(),
}).passthrough();

const swarmSchema = z.object({
  swarm_id: z.string().nullable().optional(),
  basis: z.string(),
  members: z.array(z.string()).default([]),
  signals: z.array(z.unknown()).nullable().optional(),
  root_run_id: z.string().nullable().optional(),
}).passthrough();

export const agentContactsSchema = z.object({
  state: z.string(),
  reason: z.string().optional(),
  agentEntityId: z.string().optional(),
  counts: z.object({ sent: z.number(), received: z.number(), peers: z.number() }).partial().optional(),
  peers: z.array(peerSchema).default([]),
  channels: z.record(z.string(), z.number()).default({}),
  decodeStates: z.record(z.string(), z.number()).default({}),
  languages: z.record(z.string(), z.number()).default({}),
  toolCalls: z.record(z.string(), z.number()).default({}),
  swarms: z.array(swarmSchema).default([]),
  analysisRunId: z.string().nullable().optional(),
  truncated: z.boolean().optional(),
  contentPolicy: z.string().optional(),
}).passthrough();

const stepSchema = z.object({
  observationId: z.string(),
  occurredAt: z.string().nullable().optional(),
  channel: z.string().nullable().optional(),
  sender: z.string().nullable().optional(),
  recipients: z.array(z.string()).default([]),
  tool: z.string().nullable().optional(),
  delegationId: z.string().nullable().optional(),
  decodeState: z.string().nullable().optional(),
  language: z.string().nullable().optional(),
  resourceRef: z.string().nullable().optional(),
  resourceOperation: z.string().nullable().optional(),
}).passthrough();

export const runSequenceSchema = z.object({
  state: z.string(),
  reason: z.string().optional(),
  runId: z.string().optional(),
  steps: z.array(stepSchema).default([]),
  truncated: z.boolean().optional(),
}).passthrough();

export const messageDetailSchema = z.object({
  state: z.string(),
  observationId: z.string().optional(),
  sourceEvidence: z.record(z.string(), z.unknown()).default({}),
  bodyStored: z.boolean().default(false),
  bodyRetention: z.string().nullable().optional(),
  translationsCached: z.array(z.string()).default([]),
  interpretations: z.array(z.object({
    interpretation_id: z.string(),
    method: z.string(),
    statement: z.string().nullable().optional(),
    confidence: z.number().nullable().optional(),
    review_state: z.string().nullable().optional(),
    layer: z.string().nullable().optional(),
  }).passthrough()).default([]),
}).passthrough();

const translationSchema = z.object({
  target_language: z.string(),
  method: z.string().nullable().optional(),
  uncertain: z.boolean().nullable().optional(),
  layer: z.string().nullable().optional(),
  text: z.string().nullable().optional(),
  cached: z.boolean().optional(),
}).passthrough();

export const renderSchema = z.object({
  source_evidence: z.record(z.string(), z.unknown()).default({}),
  decoded_content: z.object({
    state: z.string(),
    stop_reason: z.string().nullable().optional(),
    decoder_chain: z.array(z.string()).default([]),
    text: z.string().nullable().optional(),
    language: z.string().nullable().optional(),
    translation: translationSchema.nullable().optional(),
  }).passthrough(),
}).passthrough();

export type AgentContacts = z.infer<typeof agentContactsSchema>;
export type RunSequence = z.infer<typeof runSequenceSchema>;
export type MessageDetail = z.infer<typeof messageDetailSchema>;
export type RenderResult = z.infer<typeof renderSchema>;
export type Translation = z.infer<typeof translationSchema>;

function useTenantKey(): string {
  const { scope } = useGraphContext();
  return scope.tenant_id;
}

const contactsResponse = agentContactsSchema as unknown as z.ZodType<AgentContacts>;
const runResponse = runSequenceSchema as unknown as z.ZodType<RunSequence>;
const detailResponse = messageDetailSchema as unknown as z.ZodType<MessageDetail>;
const renderResponse = renderSchema as unknown as z.ZodType<RenderResult>;
const translationResponse = translationSchema as unknown as z.ZodType<Translation>;

export function useAgentContacts(agentEntityId: string) {
  const tenant = useTenantKey();
  return useQuery({
    key: `agent-comm-contacts:${encodeURIComponent(tenant)}:${encodeURIComponent(agentEntityId)}`,
    fetcher: () => restClient.get(`${BASE}/agents/${encodeURIComponent(agentEntityId)}/contacts`, contactsResponse),
    enabled: Boolean(tenant && agentEntityId),
  });
}

export function useRunSequence(runId: string) {
  const tenant = useTenantKey();
  return useQuery({
    key: `agent-comm-run:${encodeURIComponent(tenant)}:${encodeURIComponent(runId)}`,
    fetcher: () => restClient.get(`${BASE}/runs/${encodeURIComponent(runId)}`, runResponse),
    enabled: Boolean(tenant && runId),
  });
}

export function useMessageDetail(observationId: string) {
  const tenant = useTenantKey();
  return useQuery({
    key: `agent-comm-detail:${encodeURIComponent(tenant)}:${encodeURIComponent(observationId)}`,
    fetcher: () => restClient.get(`${BASE}/observations/${encodeURIComponent(observationId)}/detail`, detailResponse),
    enabled: Boolean(tenant && observationId),
  });
}

/** A refusal the person can act on, instead of a generic failure. */
export function describeOpenError(error: unknown): string {
  if (error instanceof RestClientError) {
    if (error.status === 403) return 'Opening message content needs the agent_payload permission. The attempt was recorded.';
    if (error.status === 404) return 'No body is stored for this message (metadata only or expired by retention).';
    if (error.status === 429) return 'The model token budget for translation is used up.';
    if (error.status === 409) return 'Nothing in this message decodes to text, so there is nothing to translate.';
  }
  return error instanceof Error ? error.message : 'The request failed.';
}

/** Audited open of the decoded original, plus the cached translation for `targetLanguage` if one exists. */
export function openRender(observationId: string, targetLanguage?: string): Promise<RenderResult> {
  const query = targetLanguage ? `?target_language=${encodeURIComponent(targetLanguage)}` : '';
  return restClient.get(`${BASE}/observations/${encodeURIComponent(observationId)}/render${query}`, renderResponse);
}

/** Audited, budgeted translation; the server caches it per payload and language. */
export function requestTranslation(observationId: string, targetLanguage: string): Promise<Translation> {
  return restClient.post(`${BASE}/observations/${encodeURIComponent(observationId)}/translate`, translationResponse,
    { target_language: targetLanguage });
}
