import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { getAccessOperation, invokeAccessOperation } from '../src/access-operations.mjs';
import { RECORD_TOOL_NAMES, registerRecordTools } from '../src/records-tools.mjs';
import { createAccessClient } from '../src/index.mjs';

const env = { AETHER_API_KEY: 'records-key-for-tests', AETHER_API_URL: 'https://api.example.test' };
const cliPath = fileURLToPath(new URL('../bin/aether.js', import.meta.url));
const preloadPath = fileURLToPath(new URL('./mock-fetch.mjs', import.meta.url));

function installFetch(t) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    const call = { url: new URL(url), init };
    calls.push(call);
    return new Response(JSON.stringify({ data: { sections: [], activity: { direct: [] } } }), {
      status: 200, headers: { 'content-type': 'application/json', 'x-request-id': 'req-record' },
    });
  };
  t.after(() => { globalThis.fetch = original; });
  return calls;
}

test('the two Records are read-only operations with named MCP tools and CLI commands', () => {
  const expected = {
    'records.entity.get': ['GET /v1/profile/{entity_id}/record', 'record_entity_get', 'aether records entity'],
    'records.relationship.get': ['GET /v1/relationships/{source_entity_id}/{target_entity_id}/record',
      'record_relationship_get', 'aether records relationship'],
  };
  for (const [id, [api, mcp, cli]] of Object.entries(expected)) {
    const op = getAccessOperation(id);
    assert.equal(op.required_server_permission, 'read', id);
    assert.deepEqual([op.api, op.mcp, op.cli], [api, mcp, cli], id);
  }
  assert.deepEqual([...RECORD_TOOL_NAMES].sort(), ['record_entity_get', 'record_relationship_get']);
});

test('records.entity.get reads the governed record route, keeping scoped agent ids as path segments', async (t) => {
  const calls = installFetch(t);
  const result = await invokeAccessOperation('records.entity.get', { entity_id: 'orch/worker 1', subject_kind: 'agent' }, env);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url.pathname, '/v1/profile/orch/worker%201/record');
  assert.equal(calls[0].url.searchParams.get('subject_kind'), 'agent');
  assert.equal((calls[0].init.method ?? 'GET'), 'GET');
  assert.deepEqual(result.data, { sections: [], activity: { direct: [] } });
});

test('records.relationship.get reads a directed pair and refuses a self pair', async (t) => {
  const calls = installFetch(t);
  await invokeAccessOperation('records.relationship.get', { source_entity_id: 'a', target_entity_id: 'b' }, env);
  assert.equal(calls[0].url.pathname, '/v1/relationships/a/b/record');
  await assert.rejects(
    invokeAccessOperation('records.relationship.get', { source_entity_id: 'a', target_entity_id: 'a' }, env),
    /Invalid input/,
  );
  await assert.rejects(invokeAccessOperation('records.entity.get', { entity_id: '' }, env), /Invalid input/);
  assert.equal(calls.length, 1);
});

test('named MCP tools delegate to the operation table and report failures as tool errors', async () => {
  const tools = new Map();
  const invoked = [];
  registerRecordTools({ registerTool(name, config, handler) { tools.set(name, { config, handler }); } }, env, {
    invoke: async (operation, input) => {
      invoked.push([operation, input]);
      if (input.entity_id === 'boom') throw new Error('network down');
      return { data: { ok: true }, requestId: 'r1', interaction: { status_class: 'success' } };
    },
  });
  assert.equal(tools.get('record_entity_get').config.annotations.readOnlyHint, true);
  const ok = await tools.get('record_relationship_get').handler({ source_entity_id: 'a', target_entity_id: 'b' });
  assert.equal(ok.structuredContent.operation_id, 'records.relationship.get');
  const failed = await tools.get('record_entity_get').handler({ entity_id: 'boom' });
  assert.equal(failed.isError, true);
  assert.match(failed.content[0].text, /Entity Record read could not be completed/);
  assert.deepEqual(invoked.map(([op]) => op), ['records.relationship.get', 'records.entity.get']);
});

test('the Node client exposes records.entity and records.relationship', async (t) => {
  const calls = installFetch(t);
  const client = createAccessClient({ apiUrl: env.AETHER_API_URL, apiKey: env.AETHER_API_KEY });
  await client.records.entity('e1');
  await client.records.relationship('e1', 'e2');
  assert.deepEqual(calls.map((c) => c.url.pathname), ['/v1/profile/e1/record', '/v1/relationships/e1/e2/record']);
});

test('the CLI reads records and rejects malformed commands', () => {
  const run = (args) => spawnSync(process.execPath, ['--import', preloadPath, cliPath, ...args], {
    encoding: 'utf8', env: { ...process.env, ...env, ACCESS_KIT_MOCK_TRACE: '1' },
  });
  const entity = run(['records', 'entity', 'e1', '--subject-kind', 'agent', '--json']);
  assert.equal(entity.status, 0, entity.stderr);
  assert.equal(JSON.parse(entity.stdout).operation_id, 'records.entity.get');
  assert.match(entity.stderr, /MOCK_FETCH GET \/v1\/profile\/e1\/record\?subject_kind=agent/);
  const pair = run(['records', 'relationship', 'e1', 'e2', '--json']);
  assert.equal(pair.status, 0, pair.stderr);
  assert.equal(JSON.parse(pair.stdout).data.path, '/v1/relationships/e1/e2/record');
  assert.notEqual(run(['records', 'relationship', 'e1']).status, 0);
  assert.notEqual(run(['records', 'entity', 'e1', '--slots', 'x']).status, 0);
});
