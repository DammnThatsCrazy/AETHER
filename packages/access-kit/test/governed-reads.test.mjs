import assert from 'node:assert/strict';
import test from 'node:test';

import { getAccessOperation, invokeAccessOperation } from '../src/access-operations.mjs';
import { GOVERNED_TOOL_NAMES, registerGovernedTools } from '../src/governed-tools.mjs';
import { createAccessClient } from '../src/index.mjs';

const env = { AETHER_API_KEY: 'governed-key-for-tests', AETHER_API_URL: 'https://api.example.test' };

function installFetch(t) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: new URL(url), init });
    return new Response(JSON.stringify({ data: { read: 'x', state: 'available', limitations: [] } }), {
      status: 200, headers: { 'content-type': 'application/json', 'x-request-id': 'req-governed' },
    });
  };
  t.after(() => { globalThis.fetch = original; });
  return calls;
}

test('five governed reads are read-only operations with named MCP tools', () => {
  const ids = ['governed.sources', 'governed.connection', 'governed.coverage', 'governed.lineage', 'governed.graph_changes'];
  for (const id of ids) {
    const op = getAccessOperation(id);
    assert.equal(op.required_server_permission, 'read', id);
    assert.equal(op.owner, 'governed_reads', id);
    assert.match(op.api, /^GET \/v1\/governed-reads\//, id);
  }
  assert.deepEqual([...GOVERNED_TOOL_NAMES].sort(), ids.map((id) => id.replace('.', '_')).sort());
});

test('each read calls its governed route, keeping scoped agent ids as path segments', async (t) => {
  const calls = installFetch(t);
  await invokeAccessOperation('governed.sources', {}, env);
  await invokeAccessOperation('governed.connection', { connection_id: 'conn 1' }, env);
  await invokeAccessOperation('governed.coverage', {}, env);
  await invokeAccessOperation('governed.lineage', { agent_id: 'orch/child-a' }, env);
  await invokeAccessOperation('governed.graph_changes', { subject_id: 'user:t:1', since_offset: 10, limit: 5 }, env);
  assert.deepEqual(calls.map((c) => c.url.pathname), [
    '/v1/governed-reads/sources',
    '/v1/governed-reads/sources/conn%201',
    '/v1/governed-reads/coverage',
    '/v1/governed-reads/lineage/agents/orch/child-a',
    '/v1/governed-reads/graph/changes',
  ]);
  const query = calls[4].url.searchParams;
  assert.deepEqual([query.get('subject_id'), query.get('since_offset'), query.get('limit')], ['user:t:1', '10', '5']);
});

test('inputs are bounded and closed', async (t) => {
  const calls = installFetch(t);
  await assert.rejects(invokeAccessOperation('governed.graph_changes', { subject_id: 'x', limit: 500 }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('governed.sources', { extra: 1 }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('governed.lineage', { agent_id: '' }, env), /Invalid input/);
  assert.equal(calls.length, 0);
});

test('named tools and the Node client delegate to the same operations', async (t) => {
  const tools = new Map();
  const invoked = [];
  registerGovernedTools({ registerTool(name, config, handler) { tools.set(name, { config, handler }); } }, env, {
    invoke: async (operation) => { invoked.push(operation); return { data: {}, requestId: 'r', interaction: { status_class: 'success' } }; },
  });
  await tools.get('governed_coverage').handler({});
  assert.deepEqual(invoked, ['governed.coverage']);
  const calls = installFetch(t);
  const client = createAccessClient({ apiUrl: env.AETHER_API_URL, apiKey: env.AETHER_API_KEY });
  await client.governed.lineage('orch/a');
  await client.governed.graphChanges('s1', { limit: 3 });
  assert.deepEqual(calls.map((c) => c.url.pathname), ['/v1/governed-reads/lineage/agents/orch/a', '/v1/governed-reads/graph/changes']);
});
