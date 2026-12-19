import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { getAccessOperation, invokeAccessOperation } from '../src/access-operations.mjs';
import { ORIGIN_TOOL_NAMES } from '../src/agent-attribution-tools.mjs';
import { createAccessMcpServer } from '../bin/aether-mcp.js';
import { createAccessClient } from '../src/index.mjs';

// Workstream B: origin explain and coverage are governed, read-only reads.
const env = { AETHER_API_KEY: 'origin-key-for-tests', AETHER_API_URL: 'https://api.example.test' };
const BASE = '/v1/observability/agent/origins';

function installFetch(t) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: new URL(url), init });
    return new Response(JSON.stringify({ data: { hops: [], gaps: [] }, status: 'success', timestamp: 't' }), {
      status: 200, headers: { 'content-type': 'application/json', 'x-request-id': 'req-origin' },
    });
  };
  t.after(() => { globalThis.fetch = original; });
  return calls;
}

test('origin operations are read-only GETs owned by agent_correlation', () => {
  for (const [id, mcp, cli] of [['origins.explain', 'origin_explain', 'aether origins explain'],
    ['origins.coverage', 'origin_coverage', 'aether origins coverage']]) {
    const op = getAccessOperation(id);
    assert.equal(op.operation, 'query');
    assert.equal(op.required_server_permission, 'read');
    assert.equal(op.owner, 'agent_correlation');
    assert.equal(op.mcp, mcp);
    assert.equal(op.cli, cli);
    assert.match(op.api, new RegExp(`^GET ${BASE}/`));
  }
  assert.deepEqual([...ORIGIN_TOOL_NAMES].sort(), ['origin_coverage', 'origin_explain']);
});

test('origin_explain calls the explain route with the encoded ref', async (t) => {
  const calls = installFetch(t);
  const result = await invokeAccessOperation('origins.explain', { request_ref: 'req/1' }, env);
  assert.equal(calls[0].url.pathname, `${BASE}/requests/req%2F1/explain`);
  assert.deepEqual(result.data, { hops: [], gaps: [] });
});

test('origin_coverage passes from/to', async (t) => {
  const calls = installFetch(t);
  await invokeAccessOperation('origins.coverage', { from: '2026-12-12T00:00:00Z', to: '2026-12-19T00:00:00Z' }, env);
  await invokeAccessOperation('origins.coverage', {}, env);
  assert.equal(calls[0].url.pathname, `${BASE}/coverage`);
  assert.equal(calls[0].url.searchParams.get('from'), '2026-12-12T00:00:00Z');
  assert.equal(calls[0].url.searchParams.get('to'), '2026-12-19T00:00:00Z');
  assert.equal(calls[1].url.search, '');
});

test('origin inputs are bounded and closed', async (t) => {
  const calls = installFetch(t);
  await assert.rejects(invokeAccessOperation('origins.explain', { request_ref: '' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('origins.explain', { request_ref: 'r', x: 1 }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('origins.coverage', { from: 'yesterday' }, env), /Invalid input/);
  assert.equal(calls.length, 0);
});

test('delegated OAuth is offered origin_explain and origin_coverage', () => {
  const server = createAccessMcpServer({ ...env, AETHER_API_KEY: '', AETHER_MCP_OAUTH_TOKEN: 'oauth-token' });
  const names = Object.keys(server._registeredTools ?? {});
  assert.ok(names.includes('origin_explain') && names.includes('origin_coverage'));
});

test('the Node client exposes origins.explain and origins.coverage', async (t) => {
  const calls = installFetch(t);
  const client = createAccessClient({ apiUrl: env.AETHER_API_URL, apiKey: env.AETHER_API_KEY });
  await client.origins.explain('req-1');
  await client.origins.coverage();
  assert.deepEqual(calls.map((c) => c.url.pathname), [`${BASE}/requests/req-1/explain`, `${BASE}/coverage`]);
});

const cliPath = fileURLToPath(new URL('../bin/aether.js', import.meta.url));
const preloadPath = fileURLToPath(new URL('./mock-fetch.mjs', import.meta.url));
function runCli(args) {
  return spawnSync(process.execPath, ['--import', preloadPath, cliPath, ...args], {
    encoding: 'utf8',
    env: { ...process.env, AETHER_API_KEY: 'cli-test-secret', AETHER_API_URL: 'https://api.example.test',
      ACCESS_KIT_MOCK_TRACE: '1' },
  });
}

test('cli: aether origins explain REQ --json returns operation_id origins.explain', () => {
  const result = runCli(['origins', 'explain', 'req-7', '--json']);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(JSON.parse(result.stdout).operation_id, 'origins.explain');
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/observability\/agent\/origins\/requests\/req-7\/explain/);
});

test('cli: aether origins coverage passes the window and rejects unknown flags', () => {
  const ok = runCli(['origins', 'coverage', '--from', '2026-12-12T00:00:00Z', '--json']);
  assert.equal(ok.status, 0, ok.stderr);
  assert.equal(JSON.parse(ok.stdout).operation_id, 'origins.coverage');
  assert.match(ok.stderr, /MOCK_FETCH GET \/v1\/observability\/agent\/origins\/coverage\?from=2026-12-12T00%3A00%3A00Z/);
  const bad = runCli(['origins', 'coverage', '--since', 'x']);
  assert.notEqual(bad.status, 0);
  assert.match(bad.stderr, /Usage: aether origins/);
});
