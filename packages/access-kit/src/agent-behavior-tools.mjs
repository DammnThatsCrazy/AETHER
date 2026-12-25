import * as z from 'zod/v4';

import { AccessApiError, getAgentBehavior, getAgentChoices, getAgentDecision, getAgentWork } from './api.mjs';
import { interactionSchema } from './interaction-schema.mjs';

const agentRefSchema = z.string().trim().min(1).max(256);

/** Which pattern to read. ``option`` narrows ``selection`` only, ``agent`` that and ``assignments``, ``used`` only ``dependencies``, and ``after`` is the next page of ``assignments``. Any other use of them is refused. */
export const agentChoicesInput = z.object({
  about: z.enum(['selection', 'instructions', 'corrections', 'dependencies', 'commitments', 'assignments']),
  option: z.string().trim().min(1).max(256).optional(),
  agent: agentRefSchema.optional(),
  used: z.string().trim().min(1).max(256).optional(),
  after: z.string().trim().min(1).max(2048).optional(),
  from: z.iso.datetime({ offset: true }).optional(),
  to: z.iso.datetime({ offset: true }).optional(),
}).strict().refine((input) => input.about === 'selection' || input.option === undefined,
  { message: 'option applies to selection only' }).refine((input) => ['selection', 'assignments'].includes(input.about) || input.agent === undefined,
  { message: 'agent applies to selection and assignments only' }).refine((input) => input.about === 'assignments' || input.after === undefined,
  { message: 'after applies to assignments only' }).refine((input) => input.about === 'dependencies' || input.used === undefined,
  { message: 'used applies to dependencies only' });

/** Where to start and the exact reference. ``version`` narrows a model only. */
export const agentWorkInput = z.object({
  by: z.enum(['run', 'task', 'action', 'event', 'object', 'payment', 'agent', 'model', 'person']),
  ref: z.string().trim().min(1).max(256),
  version: z.string().trim().min(1).max(256).optional(),
  before: z.iso.datetime({ offset: true }).optional(),
}).strict().refine((input) => input.by === 'model' || input.version === undefined, { message: 'version applies to a model only' });

const requestIdsSchema = {
  request_id: z.string(),
  api_request_id: z.string().optional(),
  interaction: interactionSchema,
};

function requestIds(result) {
  return {
    request_id: result.requestId,
    ...(result.responseRequestId ? { api_request_id: result.responseRequestId } : {}),
    interaction: result.interaction,
  };
}

function toolResult(output) {
  return { content: [{ type: 'text', text: JSON.stringify(output) }], structuredContent: output };
}

function toolError(error) {
  const details = error instanceof AccessApiError
    ? {
      message: error.message,
      ...(Number.isInteger(error.status) ? { status: error.status } : {}),
      ...(error.code ? { code: error.code } : {}),
      ...(error.requestId ? { request_id: error.requestId } : {}),
      ...(error.apiRequestId ? { api_request_id: error.apiRequestId } : {}),
      ...(error.interaction ? { interaction: error.interaction } : {}),
    }
    : { message: 'The Aether API operation could not be completed.' };
  return { content: [{ type: 'text', text: JSON.stringify({ error: details }) }], isError: true };
}

/**
 * Agent behavior reads (WO-123). Both routes require the server-side
 * ``agent:manage`` permission; the read models are backend-owned and carry
 * their own evidence and epistemic state, which these tools pass through.
 */
export function registerAgentBehaviorTools(
  server,
  { behavior = getAgentBehavior, decision = getAgentDecision, choices = getAgentChoices, work = getAgentWork } = {},
) {
  server.registerTool(
    'agents_behavior',
    {
      title: 'Read an agent behavior read model',
      description: 'Read the Agent360 behavior read model for one source-reported agent ref through GET /v1/agent/agents/{agent_ref}/behavior. Every section states available, partial, or unavailable and keeps its evidence; inferred behavior is never verified fact and the agent ref is not an identity resolution. The API requires agent:manage and decides tenant scope.',
      inputSchema: z.object({ agent_ref: agentRefSchema }).strict(),
      outputSchema: z.object({
        behavior: z.record(z.string(), z.unknown()),
        ...requestIdsSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    },
    async ({ agent_ref }) => {
      try {
        const result = await behavior(agent_ref);
        return toolResult({ behavior: result.data, ...requestIds(result) });
      } catch (error) {
        return toolError(error);
      }
    },
  );

  server.registerTool(
    'agents_decision',
    {
      title: 'Read one reconstructed agent decision',
      description: 'Read one reconstructed decision envelope with attribution, responsibility roles, and a labelled counterfactual through GET /v1/agent/agents/{agent_ref}/decisions/{decision_id}. A decision owned by another agent or tenant is not found. The API requires agent:manage.',
      inputSchema: z.object({
        agent_ref: agentRefSchema,
        decision_id: z.string().trim().min(1).max(256),
      }).strict(),
      outputSchema: z.object({
        decision: z.record(z.string(), z.unknown()),
        ...requestIdsSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    },
    async ({ agent_ref, decision_id }) => {
      try {
        const result = await decision(agent_ref, decision_id);
        return toolResult({ decision: result.data, ...requestIds(result) });
      } catch (error) {
        return toolError(error);
      }
    },
  );

  server.registerTool(
    'agents_choices',
    {
      title: 'Read a pattern across the workspace’s agents',
      description: 'Read how the tenant’s own tracked agents selected options, ran standing instructions, met corrected sources, shared dependencies, kept outside commitments, or worked for several people (assignments), through GET /v1/choice360/patterns/{about}. Everything is reported by agents and not verified; a rate without its denominator is withheld with the reason, and no person is named. The API requires agent:manage and decides tenant scope.',
      inputSchema: agentChoicesInput,
      outputSchema: z.object({
        choices: z.record(z.string(), z.unknown()),
        ...requestIdsSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    },
    async (input) => {
      try {
        const result = await choices(input);
        return toolResult({ choices: result.data, ...requestIds(result) });
      } catch (error) {
        return toolError(error);
      }
    },
  );

  server.registerTool(
    'agents_work',
    {
      title: 'Find the agent runs behind a payment, order, task or person',
      description: 'Find agent runs from one exact reference (run, task, action, event, object, payment, agent, model or person) through GET /v1/agent/agents/work. Each run shows separately that it ran, that it was allowed, that money moved and that the result was accepted, with the IDs of the facts that say so. Several runs for one payment are ambiguous and nothing is matched by name or time. A person is withheld unless the caller may read people. The API requires agent:manage and decides tenant scope.',
      inputSchema: agentWorkInput,
      outputSchema: z.object({
        work: z.record(z.string(), z.unknown()),
        ...requestIdsSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    },
    async (input) => {
      try {
        const result = await work(input);
        return toolResult({ work: result.data, ...requestIds(result) });
      } catch (error) {
        return toolError(error);
      }
    },
  );
}
