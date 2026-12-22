import assert from 'node:assert/strict';
import test from 'node:test';

import { accessOperationIds, getAccessOperation, invokeAccessOperation } from '../src/access-operations.mjs';
import { ATTRIBUTION_TOOL_NAMES, registerAttributionTools } from '../src/agent-attribution-tools.mjs';
import { createAccessMcpServer } from '../bin/aether-mcp.js';
import { createAccessClient } from '../src/index.mjs';

// WO-13 decision 4: a model the customer brings investigates the human ->
// delegation -> agent -> action graph through governed reads only.

const env = { AETHER_API_KEY: 'attribution-key-for-tests', AETHER_API_URL: 'https://api.example.test' };
const BASE = '/v1/observability/agent/correlation';
const IDS = ['attribution.timeline', 'attribution.task_chain', 'attribution.findings', 'attribution.finding'];
const FINDING = 'asaf_0123456789abcdef';

function installFetch(t) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: new URL(url), init });
    return new Response(JSON.stringify({ rows: [], gaps: [] }), {
      status: 200, headers: { 'content-type': 'application/json', 'x-request-id': 'req-attr' },
    });
  };
  t.after(() => { globalThis.fetch = original; });
  return calls;
}

test('the attribution operations are read-only GETs on the correlation routes', () => {
  for (const id of IDS) {
    const op = getAccessOperation(id);
    assert.equal(op.operation, 'query', id);
    assert.equal(op.required_server_permission, 'read', id);
    assert.equal(op.owner, 'agent_correlation', id);
    assert.match(op.api, new RegExp(`^GET ${BASE}/`), id);
  }
  // Nothing that writes to the graph is offered: no finding open or review,
  // task registration, observation report or the agents' own MCP endpoint.
  const apis = IDS.map((id) => getAccessOperation(id).api);
  assert.ok(apis.every((api) => api.startsWith('GET ')));
  assert.ok(!accessOperationIds.some((id) => /review|register|report|open/.test(id)));
  assert.deepEqual([...ATTRIBUTION_TOOL_NAMES].sort(),
    ['attribution_finding_get', 'attribution_findings_list', 'attribution_task_chain', 'attribution_timeline']);
});

test('each read calls its route with only the subject given', async (t) => {
  const calls = installFetch(t);
  await invokeAccessOperation('attribution.timeline', { principal_entity_id: 'person-1' }, env);
  await invokeAccessOperation('attribution.timeline', { agent_entity_id: 'agent 1' }, env);
  await invokeAccessOperation('attribution.task_chain', { task_ref: 'task/1' }, env);
  await invokeAccessOperation('attribution.findings', {}, env);
  await invokeAccessOperation('attribution.findings', { principal_entity_id: 'person-1' }, env);
  await invokeAccessOperation('attribution.finding', { finding_id: FINDING }, env);
  assert.deepEqual(calls.map((c) => c.url.pathname), [
    `${BASE}/timeline`, `${BASE}/timeline`, `${BASE}/tasks/task%2F1/chain`,
    `${BASE}/findings`, `${BASE}/findings`, `${BASE}/findings/${FINDING}`,
  ]);
  assert.equal(calls[0].url.search, '?principal_entity_id=person-1');
  assert.equal(calls[1].url.search, '?agent_entity_id=agent+1');
  assert.equal(calls[3].url.search, '');
  assert.ok(calls.every((c) => (c.init?.method ?? 'GET') === 'GET'));
});

test('inputs are bounded and closed', async (t) => {
  const calls = installFetch(t);
  await assert.rejects(invokeAccessOperation('attribution.timeline', {}, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('attribution.timeline', { principal_entity_id: 'p', extra: 1 }, env),
    /Invalid input/);
  await assert.rejects(invokeAccessOperation('attribution.finding', { finding_id: '../admin' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('attribution.task_chain', { task_ref: '' }, env), /Invalid input/);
  assert.equal(calls.length, 0);
});

test('tools and the Node client delegate to the same operations', async (t) => {
  const tools = new Map();
  const invoked = [];
  registerAttributionTools({ registerTool(name, config, handler) { tools.set(name, { config, handler }); } }, env, {
    invoke: async (operation) => { invoked.push(operation); return { data: {}, requestId: 'r', interaction: { status_class: 'success' } }; },
  });
  for (const [, { config }] of tools) {
    assert.deepEqual(config.annotations, { readOnlyHint: true, destructiveHint: false, openWorldHint: false });
  }
  await tools.get('attribution_finding_get').handler({ finding_id: FINDING });
  assert.deepEqual(invoked, ['attribution.finding']);
  const calls = installFetch(t);
  const client = createAccessClient({ apiUrl: env.AETHER_API_URL, apiKey: env.AETHER_API_KEY });
  await client.attribution.timeline({ principal_entity_id: 'person-1' });
  await client.attribution.findings();
  assert.deepEqual(calls.map((c) => c.url.pathname), [`${BASE}/timeline`, `${BASE}/findings`]);
});

test('the read-only delegated OAuth MCP caller is offered the attribution reads', () => {
  const server = createAccessMcpServer({ ...env, AETHER_API_KEY: '', AETHER_MCP_OAUTH_TOKEN: 'oauth-token' });
  const names = Object.keys(server._registeredTools ?? {});
  for (const name of ATTRIBUTION_TOOL_NAMES) assert.ok(names.includes(name), name);
});
