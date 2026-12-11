import * as z from 'zod/v4';

import { requestAether } from './api.mjs';

// WO-15 agent ↔ agent communication metadata reads. Each is one existing GET
// under /v1/agent-communications that the server authorizes per request with
// `agent_behavior`. None returns a message body: the payload, render and
// translate routes are deliberately absent (bodies open only through the
// audited render route in the Aether app), and no ingest, analysis run,
// review or retention write is offered. The API refuses those from the CLI
// and MCP with ACCESS_KIT_CAPABILITY_UNAVAILABLE.

const id = (max) => z.string().trim().min(1).max(max);
const limit = z.number().int().min(1).max(500).optional();

// Mirrors services/api/shared/agent_communication/contracts.py.
export const COMMUNICATION_CHANNELS = Object.freeze([
  'direct_message', 'tool_call', 'shared_resource', 'queue', 'inbound_surface', 'discovery',
]);
export const COMMUNICATION_TRANSPORTS = Object.freeze(['mcp', 'a2a', 'http', 'provider', 'otel_genai']);
export const INTERPRETATION_METHODS = Object.freeze([
  'translation_model', 'behavioural_correlation', 'structural_cluster', 'model_family_fingerprint',
  'swarm_inference', 'covert_text_heuristic',
]);
export const REVIEW_STATES = Object.freeze(['correct', 'wrong', 'partly', 'unreviewed']);

export const communicationObservationsInput = z.object({
  run_id: id(256).optional(),
  sender: id(256).optional(),
  channel: z.enum(COMMUNICATION_CHANNELS).optional(),
  transport: z.enum(COMMUNICATION_TRANSPORTS).optional(),
  limit,
  offset: z.number().int().min(0).max(100_000).optional(),
}).strict();
export const communicationObservationInput = z.object({ observation_id: id(256) }).strict();
export const communicationContactsInput = z.object({ agent_entity_id: id(256), limit }).strict();
export const communicationRunInput = z.object({ run_id: id(256), limit }).strict();
export const communicationAnalysisInput = z.object({}).strict();
export const communicationInterpretationsInput = z.object({
  method: z.enum(INTERPRETATION_METHODS).optional(),
  review_state: z.enum(REVIEW_STATES).optional(),
  limit,
}).strict();

const BASE = '/v1/agent-communications';
// These routes return their object directly (no data/meta envelope).
const BARE = { bareResponse: true };
const defined = (query) => {
  const entries = Object.entries(query).filter(([, value]) => value !== undefined);
  return entries.length ? Object.fromEntries(entries) : undefined;
};
const path = (value) => encodeURIComponent(value);

export function listCommunicationObservations(input = {}, env = process.env) {
  return requestAether(`${BASE}/observations`, defined(input), env, BARE);
}

export function getCommunicationObservation({ observation_id: observationId }, env = process.env) {
  return requestAether(`${BASE}/observations/${path(observationId)}`, undefined, env, BARE);
}

export function getCommunicationMessage({ observation_id: observationId }, env = process.env) {
  return requestAether(`${BASE}/observations/${path(observationId)}/detail`, undefined, env, BARE);
}

export function getAgentCommunicationContacts({ agent_entity_id: agent, limit: max }, env = process.env) {
  return requestAether(`${BASE}/agents/${path(agent)}/contacts`, defined({ limit: max }), env, BARE);
}

export function getRunCommunications({ run_id: runId, limit: max }, env = process.env) {
  return requestAether(`${BASE}/runs/${path(runId)}`, defined({ limit: max }), env, BARE);
}

export function getLatestCommunicationAnalysis(_input = {}, env = process.env) {
  return requestAether(`${BASE}/analysis`, undefined, env, BARE);
}

export function listCommunicationInterpretations(input = {}, env = process.env) {
  return requestAether(`${BASE}/interpretations`, defined(input), env, BARE);
}
