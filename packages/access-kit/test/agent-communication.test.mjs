import assert from 'node:assert/strict';
import test from 'node:test';

import { accessOperationIds, getAccessOperation, invokeAccessOperation } from '../src/access-operations.mjs';
import { COMMUNICATION_TOOL_NAMES, registerCommunicationTools } from '../src/agent-communication-tools.mjs';
import { createAccessMcpServer } from '../bin/aether-mcp.js';
import { createAccessClient } from '../src/index.mjs';

// WO-15: a model the customer brings reads agent communication metadata only:
// never a body, a translation, an ingest, an analysis run, a review or retention.

const env = { AETHER_API_KEY: 'communication-key-for-tests', AETHER_API_URL: 'https://api.example.test' };
const BASE = '/v1/agent-communications';
const IDS = [
  'communications.observations', 'communications.observation', 'communications.message',
  'communications.contacts', 'communications.run', 'communications.analysis', 'communications.interpretations',
];

function installFetch(t) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: new URL(url), init });
    return new Response(JSON.stringify({ state: 'available' }), {
      status: 200, headers: { 'content-type': 'application/json', 'x-request-id': 'req-comm' },
    });
  };
  t.after(() => { globalThis.fetch = original; });
  return calls;
}

test('the communication operations are read-only metadata GETs', () => {
  for (const id of IDS) {
    const op = getAccessOperation(id);
    assert.equal(op.operation, 'query', id);
    // The server authorizes these with agent_behavior, not plain read.
    assert.equal(op.required_server_permission, 'agent_behavior', id);
    assert.equal(op.owner, 'agent_communication', id);
    assert.match(op.api, new RegExp(`^GET ${BASE}/`), id);
    assert.doesNotMatch(op.api, /\/(payload|render|translate)$/, id);
  }
  assert.ok(!accessOperationIds.some((id) => id.startsWith('communications.')
    && /payload|render|translate|ingest|review|retention/.test(id)));
  assert.deepEqual([...COMMUNICATION_TOOL_NAMES].sort(), [
    'agent_communication_analysis', 'agent_communication_contacts', 'agent_communication_get',
    'agent_communication_interpretations', 'agent_communication_message', 'agent_communication_run',
    'agent_communications_list',
  ]);
});

test('each read calls its route with only the inputs given', async (t) => {
  const calls = installFetch(t);
  await invokeAccessOperation('communications.observations', {}, env);
  await invokeAccessOperation('communications.observations', { run_id: 'run 1', channel: 'tool_call', limit: 5 }, env);
  await invokeAccessOperation('communications.observation', { observation_id: 'obs/1' }, env);
  await invokeAccessOperation('communications.message', { observation_id: 'obs-1' }, env);
  await invokeAccessOperation('communications.contacts', { agent_entity_id: 'agent:1' }, env);
  await invokeAccessOperation('communications.run', { run_id: 'run-1', limit: 50 }, env);
  await invokeAccessOperation('communications.analysis', {}, env);
  await invokeAccessOperation('communications.interpretations', { method: 'swarm_inference', review_state: 'unreviewed' }, env);
  assert.deepEqual(calls.map((c) => c.url.pathname), [
    `${BASE}/observations`, `${BASE}/observations`, `${BASE}/observations/obs%2F1`,
    `${BASE}/observations/obs-1/detail`, `${BASE}/agents/agent%3A1/contacts`, `${BASE}/runs/run-1`,
    `${BASE}/analysis`, `${BASE}/interpretations`,
  ]);
  assert.equal(calls[0].url.search, '');
  assert.equal(calls[1].url.searchParams.get('run_id'), 'run 1');
  assert.equal(calls[1].url.searchParams.get('channel'), 'tool_call');
  assert.equal(calls[1].url.searchParams.get('limit'), '5');
  assert.equal(calls[4].url.search, '');
  assert.equal(calls[5].url.search, '?limit=50');
  assert.equal(calls[7].url.searchParams.get('method'), 'swarm_inference');
  assert.ok(calls.every((c) => (c.init?.method ?? 'GET') === 'GET'));
});

test('inputs are bounded and closed', async (t) => {
  const calls = installFetch(t);
  await assert.rejects(invokeAccessOperation('communications.observations', { channel: 'telepathy' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('communications.observations', { limit: 501 }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('communications.observation', { observation_id: '' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('communications.contacts', { agent_entity_id: 'a', extra: 1 }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('communications.analysis', { run: true }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('communications.interpretations', { review_state: 'approved' }, env), /Invalid input/);
  assert.equal(calls.length, 0);
});

test('tools and the Node client delegate to the same operations', async (t) => {
  const tools = new Map();
  const invoked = [];
  registerCommunicationTools({ registerTool(name, config, handler) { tools.set(name, { config, handler }); } }, env, {
    invoke: async (operation) => { invoked.push(operation); return { data: {}, requestId: 'r', interaction: { status_class: 'success' } }; },
  });
  for (const [, { config }] of tools) {
    assert.deepEqual(config.annotations, { readOnlyHint: true, destructiveHint: false, openWorldHint: false });
  }
  await tools.get('agent_communication_contacts').handler({ agent_entity_id: 'agent-1' });
  assert.deepEqual(invoked, ['communications.contacts']);
  const calls = installFetch(t);
  const client = createAccessClient({ apiUrl: env.AETHER_API_URL, apiKey: env.AETHER_API_KEY });
  await client.communications.contacts('agent-1');
  await client.communications.message('obs-1');
  await client.communications.analysis();
  assert.deepEqual(calls.map((c) => c.url.pathname),
    [`${BASE}/agents/agent-1/contacts`, `${BASE}/observations/obs-1/detail`, `${BASE}/analysis`]);
});

test('the read-only delegated OAuth MCP caller is not offered communication reads', () => {
  // Delegated OAuth carries only `read`; the API always refuses these routes
  // to it, so advertising them leads a caller straight to a denial.
  const server = createAccessMcpServer({ ...env, AETHER_API_KEY: '', AETHER_MCP_OAUTH_TOKEN: 'oauth-token' });
  const names = Object.keys(server._registeredTools ?? {});
  for (const name of COMMUNICATION_TOOL_NAMES) assert.ok(!names.includes(name), name);
});

test('an API key MCP caller is still offered every communication read', () => {
  const server = createAccessMcpServer(env);
  const names = Object.keys(server._registeredTools ?? {});
  for (const name of COMMUNICATION_TOOL_NAMES) assert.ok(names.includes(name), name);
});

test('delegated generic list and invoke offer only read operations', async (t) => {
  const calls = installFetch(t);
  const server = createAccessMcpServer({ ...env, AETHER_API_KEY: '', AETHER_MCP_OAUTH_TOKEN: 'oauth-token' });
  const tools = server._registeredTools;
  const listed = await tools.access_operations_list.handler({}, {});
  const ids = listed.structuredContent.operations.map((op) => op.id);
  for (const id of IDS) assert.ok(!ids.includes(id), id);
  assert.ok(!ids.includes('agents.behavior'));
  assert.ok(listed.structuredContent.operations.every((op) => op.required_server_permission === 'read'));
  const invoked = await tools.access_invoke_read.handler(
    { operation_id: 'communications.observations', input: {} }, {},
  );
  assert.equal(invoked.isError, true);
  assert.match(invoked.content[0].text, /ACCESS_KIT_CAPABILITY_UNAVAILABLE/);
  assert.equal(calls.length, 0);
});
