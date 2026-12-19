import * as z from 'zod/v4';

import { AccessApiError } from './api.mjs';
import { diagnoseAccess } from './access-diagnose.mjs';
import {
  accessFindInput,
  accessOperationsPageInput,
  findAccessOperations,
  MAX_FIND_RESULTS,
  MAX_OPERATIONS_PAGE,
  pageOfferedOperations,
} from './access-find.mjs';
import {
  accessOperationIds,
  getAccessOperation,
  invokeAccessOperation,
  offeredToCaller,
  SERVER_PERMISSIONS,
} from './access-operations.mjs';
import { interactionSchema } from './interaction-schema.mjs';

const operationDescriptor = z.object({
  id: z.string(),
  description: z.string(),
  operation: z.literal('query'),
  required_server_permission: z.enum(SERVER_PERMISSIONS),
  api: z.string(),
  owner: z.string(),
  cli: z.string(),
  mcp: z.string().nullable(),
  delegated: z.boolean(),
  mcp_invoke: z.literal('access_invoke_read'),
  authorization: z.literal('server_decides_per_request'),
});

function errorResult(error) {
  const details = error instanceof AccessApiError
    ? {
      message: error.message,
      ...(Number.isInteger(error.status) ? { status: error.status } : {}),
      ...(error.code ? { code: error.code } : {}),
      ...(error.category ? { category: error.category } : {}),
      ...(Number.isInteger(error.retryAfterSeconds) ? { retry_after_seconds: error.retryAfterSeconds } : {}),
      ...(error.requestId ? { request_id: error.requestId } : {}),
      ...(error.apiRequestId ? { api_request_id: error.apiRequestId } : {}),
      ...(error.interaction ? { interaction: error.interaction } : {}),
    }
    : { message: 'The Access Kit operation could not be completed.' };
  return { content: [{ type: 'text', text: JSON.stringify({ error: details }) }], isError: true };
}

function toolResult(output) {
  return {
    content: [{ type: 'text', text: JSON.stringify(output) }],
    structuredContent: output,
  };
}

const findResult = z.object({
  id: z.string(),
  score: z.number(),
  description: z.string(),
  required_server_permission: z.enum(SERVER_PERMISSIONS),
  cli: z.string(),
  mcp: z.string().nullable(),
  mcp_invoke: z.literal('access_invoke_read'),
  input_schema: z.record(z.string(), z.unknown()),
});

function unavailableResult() {
  return errorResult(new AccessApiError(
    'This operation needs a permission the delegated OAuth scope does not carry.',
    { code: 'ACCESS_KIT_CAPABILITY_UNAVAILABLE' },
  ));
}

export function registerAccessOperationTools(server, env = process.env) {
  server.registerTool(
    'access_operations_list',
    {
      title: 'List supported Access Kit read operations',
      description: 'List this adapter’s closed set of supported read operations. This static list is not a tenant grant or an Aether server capability registry; the owning API authorizes every invocation.',
      inputSchema: accessOperationsPageInput,
      outputSchema: z.object({
        catalog_kind: z.literal('adapter_supported_operations'),
        operations: z.array(operationDescriptor).max(MAX_OPERATIONS_PAGE),
        next_cursor: z.string().nullable(),
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    },
    async (input) => {
      try {
        const page = pageOfferedOperations(input ?? {}, env);
        return toolResult({ catalog_kind: 'adapter_supported_operations', ...page });
      } catch (error) {
        return errorResult(new AccessApiError(error.message, { code: 'ACCESS_KIT_INVALID_CURSOR' }));
      }
    },
  );

  server.registerTool(
    'access_diagnose',
    {
      title: 'Diagnose Access Kit readiness',
      description: 'Run the governed source-health and coverage reads once and reduce them to an outcome (clean, attention or error), counts, findings and the read to call next. Carries no source IDs or tenant ID; both reads are authorized by the API as usual.',
      inputSchema: z.object({}).strict(),
      outputSchema: z.object({
        outcome: z.enum(['clean', 'attention', 'error']),
        checks: z.array(z.object({
          operation_id: z.string(),
          request_id: z.string().nullable(),
          generated_at: z.string().nullable(),
          state: z.string(),
          counts: z.record(z.string(), z.number().int()).nullable(),
          status: z.number().int().optional(),
          code: z.string().optional(),
        })).max(2),
        findings: z.array(z.string()).max(20),
        follow_up: z.array(z.string()).max(5),
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: true },
    },
    async () => toolResult(await diagnoseAccess(env)),
  );

  server.registerTool(
    'access_find',
    {
      title: 'Find the Access Kit read for a question',
      description: 'Rank the supported read operations this caller is offered against a short plain-language query, with each match’s CLI command, MCP tool and input schema. Local search only: it calls no API and grants nothing; the owning API authorizes every invocation.',
      inputSchema: accessFindInput,
      outputSchema: z.object({
        query: z.string(),
        results: z.array(findResult).max(MAX_FIND_RESULTS),
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    },
    async (input) => toolResult(findAccessOperations(input, env)),
  );

  server.registerTool(
    'access_invoke_read',
    {
      title: 'Invoke a supported Access Kit read',
      description: 'Invoke one closed-list read operation through its owning Aether tenant API. Operation metadata is adapter support only; it does not grant access. The server resolves tenant and actor, checks the operation’s declared required_server_permission, and returns the authoritative result and interaction references.',
      inputSchema: z.object({
        operation_id: z.enum(accessOperationIds),
        input: z.record(z.string(), z.unknown()).optional(),
      }).strict(),
      outputSchema: z.object({
        operation_id: z.enum(accessOperationIds),
        data: z.record(z.string(), z.unknown()),
        request_id: z.string(),
        api_request_id: z.string().optional(),
        interaction: interactionSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    },
    async ({ operation_id, input }) => {
      const descriptor = getAccessOperation(operation_id);
      if (!offeredToCaller(descriptor, env)) return unavailableResult();
      try {
        const result = await invokeAccessOperation(operation_id, input ?? {}, env);
        return toolResult({
          operation_id,
          data: result.data,
          request_id: result.requestId,
          ...(result.responseRequestId ? { api_request_id: result.responseRequestId } : {}),
          interaction: result.interaction,
        });
      } catch (error) {
        return errorResult(error);
      }
    },
  );
}
