// The agent operation catalog: what an AI harness can do through Aether.
//
// It is built from the real MCP server factory (a tools/list against
// createAccessMcpServer for each caller class), plus the Access Kit operation
// dispatch table, plus the harness matrix. Nothing here is hand-listed twice,
// so the published catalog cannot drift from what the server advertises.
//
// The catalog is discovery metadata. It is not a grant. Every call is
// authorized by the owning Aether API on each request.

import { createMcpHandler } from '@modelcontextprotocol/server';

import { createAccessMcpServer } from '../bin/aether-mcp.js';
import { listAccessOperations } from './access-operations.mjs';
import { DEFAULT_REMOTE_MCP_PATH } from './mcp-http.mjs';
import { HARNESSES, HOSTED_PROTOCOL_VERSIONS, STDIO_COMMAND, harnessSummary } from './harness-matrix.mjs';

export const AGENT_CATALOG_SCHEMA_VERSION = '1';

// Caller classes see different tool sets; each is listed separately.
const CALLER_CLASSES = [
  {
    id: 'api_key',
    description: 'Tenant API key or human session bearer. Reads, continuations and agent behavior reads (agent:manage is checked by the API).',
    env: { AETHER_API_KEY: 'ak_000000000000000000000000' },
    options: { includeObserve: false },
  },
  {
    id: 'api_key_with_intake',
    description: 'As api_key, plus a site-bound publishable intake key in X-Aether-Observe-Key and X-Aether-Site-Id, which adds the observe tool.',
    env: { AETHER_API_KEY: 'ak_000000000000000000000000' },
    options: { includeObserve: true },
  },
  {
    id: 'delegated_oauth',
    description: 'Delegated OAuth token for the MCP resource with the access_kit:read scope. Named read routes only; no continuations, agent behavior or observe.',
    env: { AETHER_MCP_OAUTH_TOKEN: 'catalog.build.only' },
    options: { includeObserve: false },
  },
];

async function rpc(handler, id, method, params) {
  const response = await handler.fetch(new Request(`https://catalog.invalid${DEFAULT_REMOTE_MCP_PATH}`, {
    method: 'POST',
    headers: {
      accept: 'application/json, text/event-stream',
      'content-type': 'application/json',
      ...(method === 'initialize' ? {} : { 'mcp-protocol-version': '2025-06-18' }),
    },
    body: JSON.stringify({ jsonrpc: '2.0', id, method, params }),
  }));
  const text = await response.text();
  const payload = (response.headers.get('content-type') ?? '').includes('text/event-stream')
    ? text.split('\n').filter((line) => line.startsWith('data:')).map((line) => line.slice(5).trim()).at(-1)
    : text;
  const body = JSON.parse(payload);
  if (body.error) throw new Error(`catalog ${method} failed: ${body.error.message}`);
  return body.result;
}

export async function listToolsFor(callerClass) {
  const env = { AETHER_API_URL: 'https://api.catalog.invalid', ...callerClass.env };
  const handler = createMcpHandler(
    () => createAccessMcpServer(env, { ...callerClass.options, surface: 'mcp_http' }),
    { legacy: 'stateless', keepAliveMs: 0 },
  );
  try {
    await rpc(handler, 1, 'initialize', {
      protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'aether-catalog', version: '1' },
    });
    const { tools } = await rpc(handler, 2, 'tools/list', {});
    return tools
      .map((tool) => ({
        name: tool.name,
        title: tool.title ?? null,
        description: tool.description ?? '',
        read_only: tool.annotations?.readOnlyHint === true,
        destructive: tool.annotations?.destructiveHint === true,
        input_schema: tool.inputSchema,
      }))
      .sort((a, b) => a.name.localeCompare(b.name));
  } finally {
    await handler.close();
  }
}

export async function buildAgentCatalog({ endpoints } = {}) {
  const callers = [];
  const tools = new Map();
  for (const callerClass of CALLER_CLASSES) {
    const listed = await listToolsFor(callerClass);
    callers.push({ id: callerClass.id, description: callerClass.description, tools: listed.map((t) => t.name) });
    for (const tool of listed) if (!tools.has(tool.name)) tools.set(tool.name, tool);
  }
  return {
    schema_version: AGENT_CATALOG_SCHEMA_VERSION,
    catalog_kind: 'aether_agent_operation_catalog',
    authorization: 'server_decides_per_request',
    endpoints: endpoints ?? null,
    transports: {
      hosted_streamable_http: {
        path: DEFAULT_REMOTE_MCP_PATH,
        protocol_versions: HOSTED_PROTOCOL_VERSIONS,
        auth: ['bearer_api_key', 'bearer_human_session', 'oauth_access_kit_read'],
        stateful_sessions: false,
        // Disabled by default in Terraform; enabled per environment by a reviewed plan.
        availability: 'pending_enablement',
      },
      local_stdio: {
        command: STDIO_COMMAND.command,
        args: STDIO_COMMAND.args,
        env: ['AETHER_API_URL', 'AETHER_API_KEY'],
        availability: STDIO_COMMAND.availability,
      },
      rest: { availability: 'live' },
    },
    caller_classes: callers,
    tools: [...tools.values()].sort((a, b) => a.name.localeCompare(b.name)),
    operations: listAccessOperations(),
    harnesses: HARNESSES.map(harnessSummary),
  };
}
