import * as z from 'zod/v4';

import { requestAether } from './api.mjs';

// Entity / agent and Relationship Records (WO-06). Each is one governed read
// composed by the server from existing 360 frames; every slot keeps the state,
// evidence and limitations the server reported, and activity is split direct /
// delegated / downstream. The tenant and actor come from the credential.

const entityId = z.string().trim().min(1).max(512);

export const entityRecordInput = z.object({
  entity_id: entityId,
  subject_kind: z.enum(['entity', 'agent']).optional(),
}).strict();

export const relationshipRecordInput = z.object({
  source_entity_id: entityId,
  target_entity_id: entityId,
}).strict().refine((input) => input.source_entity_id !== input.target_entity_id, {
  message: 'A relationship needs two different entities.',
});

/** Read the Entity (or Agent) Record for one subject. */
export async function getEntityRecord(input, env = process.env) {
  const parsed = entityRecordInput.safeParse(input);
  if (!parsed.success) throw new Error('Invalid input for Access Kit operation records.entity.get.');
  const { entity_id: id, subject_kind: kind } = parsed.data;
  // Deployment-scoped agent ids (``orch/worker``) keep "/" as a path separator.
  const path = id.split('/').map(encodeURIComponent).join('/');
  return requestAether(`/v1/profile/${path}/record`,
    kind ? { subject_kind: kind } : undefined, env);
}

/** Read the Relationship Record for a directed pair of entities. */
export async function getRelationshipRecord(input, env = process.env) {
  const parsed = relationshipRecordInput.safeParse(input);
  if (!parsed.success) throw new Error('Invalid input for Access Kit operation records.relationship.get.');
  const { source_entity_id: a, target_entity_id: b } = parsed.data;
  return requestAether(`/v1/relationships/${encodeURIComponent(a)}/${encodeURIComponent(b)}/record`,
    undefined, env);
}
