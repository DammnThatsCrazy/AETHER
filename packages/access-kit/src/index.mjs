import { readConfig } from './api.mjs';
import {
  getAccessOperation,
  invokeAccessOperation,
  listAccessOperations,
} from './access-operations.mjs';
import { createContinuation, getContinuation } from './continuation.mjs';

/**
 * Create an Access Kit client. The API remains the tenant, permission,
 * billing, and data authority; this client never accepts a tenant override.
 */
export function createAccessClient({ apiUrl, apiKey, sessionToken } = {}) {
  const env = {
    ...(apiUrl ? { AETHER_API_URL: apiUrl } : {}),
    ...(apiKey ? { AETHER_API_KEY: apiKey } : {}),
    ...(sessionToken ? { AETHER_SESSION_TOKEN: sessionToken } : {}),
    AETHER_ACCESS_SURFACE: 'access_sdk',
  };
  readConfig(env);

  async function invoke(operationId, input = {}) {
    const result = await invokeAccessOperation(operationId, input, env);
    return {
      data: result.data,
      request_id: result.requestId,
      ...(result.responseRequestId ? { api_request_id: result.responseRequestId } : {}),
      interaction: result.interaction,
    };
  }

  return Object.freeze({
    operations: Object.freeze({
      list: () => listAccessOperations(),
      show: (id) => getAccessOperation(id),
      invoke,
    }),
    account: Object.freeze({ context: () => invoke('account.context') }),
    entities: Object.freeze({
      list: (input = {}) => invoke('entities.list', input),
      get: (entityId) => invoke('entities.get', { entity_id: entityId }),
      neighborhood: (entityId, input = {}) => invoke('entities.neighborhood', {
        ...input,
        entity_id: entityId,
      }),
    }),
    observedAccess: Object.freeze({
      list: (input = {}) => invoke('agent_access.observed.list', input),
      overview: () => invoke('agent_access.observed.overview'),
      get: (capabilityId) => invoke('agent_access.observed.get', { capability_id: capabilityId }),
    }),
    agents: Object.freeze({
      behavior: (agentRef) => invoke('agents.behavior', { agent_ref: agentRef }),
      decision: (agentRef, decisionId) => invoke('agents.decision', {
        agent_ref: agentRef, decision_id: decisionId,
      }),
      choices: (about, input = {}) => invoke('agents.choices', { ...input, about }),
      work: (by, ref, input = {}) => invoke('agents.work', { ...input, by, ref }),
    }),
    usage: Object.freeze({ summary: () => invoke('usage.summary') }),
    experience360: Object.freeze({
      frame: (input) => invoke('experience360.frame.get', input),
    }),
    profile360: Object.freeze({
      search: (identifier) => invoke('profile360.search', identifier),
      get: (entityId, input = {}) => invoke('profile360.get', { ...input, entity_id: entityId }),
      slots: (entityId, slots, input = {}) => invoke('profile360.slot.get', {
        ...input, entity_id: entityId, slots,
      }),
      evidence: (entityId, input = {}) => invoke('profile360.evidence.get', { ...input, entity_id: entityId }),
    }),
    governed: Object.freeze({
      sources: () => invoke('governed.sources', {}),
      connection: (connectionId) => invoke('governed.connection', { connection_id: connectionId }),
      coverage: () => invoke('governed.coverage', {}),
      lineage: (agentId) => invoke('governed.lineage', { agent_id: agentId }),
      graphChanges: (subjectId, input = {}) => invoke('governed.graph_changes', { ...input, subject_id: subjectId }),
    }),
    attribution: Object.freeze({
      timeline: (input) => invoke('attribution.timeline', input),
      taskChain: (taskRef) => invoke('attribution.task_chain', { task_ref: taskRef }),
      findings: (input = {}) => invoke('attribution.findings', input),
      finding: (findingId) => invoke('attribution.finding', { finding_id: findingId }),
    }),
    origins: Object.freeze({
      explain: (requestRef) => invoke('origins.explain', { request_ref: requestRef }),
      coverage: (input = {}) => invoke('origins.coverage', input),
    }),
    executions: Object.freeze({
      explain: (actionId, { run } = {}) => invoke('executions.explain', { action_id: actionId, run }),
    }),
    devices: Object.freeze({
      list: (input = {}) => invoke('devices.list', input),
    }),
    communications: Object.freeze({
      list: (input = {}) => invoke('communications.observations', input),
      get: (observationId) => invoke('communications.observation', { observation_id: observationId }),
      message: (observationId) => invoke('communications.message', { observation_id: observationId }),
      contacts: (agentEntityId, input = {}) => invoke('communications.contacts', { agent_entity_id: agentEntityId, ...input }),
      run: (runId, input = {}) => invoke('communications.run', { run_id: runId, ...input }),
      analysis: () => invoke('communications.analysis', {}),
      interpretations: (input = {}) => invoke('communications.interpretations', input),
    }),
    records: Object.freeze({
      entity: (entityId, input = {}) => invoke('records.entity.get', { ...input, entity_id: entityId }),
      relationship: (sourceEntityId, targetEntityId) => invoke('records.relationship.get', {
        source_entity_id: sourceEntityId, target_entity_id: targetEntityId,
      }),
    }),
    continuations: Object.freeze({
      create: async (input) => {
        const result = await createContinuation(input, env, { sourceClient: 'agent' });
        return {
          data: result.data,
          request_id: result.requestId,
          ...(result.responseRequestId ? { api_request_id: result.responseRequestId } : {}),
          interaction: result.interaction,
        };
      },
      get: async (continuationId) => {
        const result = await getContinuation(continuationId, env);
        return {
          data: result.data,
          request_id: result.requestId,
          ...(result.responseRequestId ? { api_request_id: result.responseRequestId } : {}),
          interaction: result.interaction,
        };
      },
    }),
  });
}

export { getAccessOperation, listAccessOperations };
export { findAccessOperations, pageOfferedOperations } from './access-find.mjs';
export { diagnoseAccess, strictExitCode } from './access-diagnose.mjs';
export {
  CAMPAIGN360_OFFERED_SLOTS, maskAccount, projectAdSources, projectVisibilityOverview,
} from './domain-reads.mjs';
