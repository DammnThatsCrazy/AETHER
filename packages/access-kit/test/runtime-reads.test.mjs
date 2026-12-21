import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { getAccessOperation, invokeAccessOperation } from '../src/access-operations.mjs';
import { RUNTIME_READ_TOOL_NAMES, registerRuntimeReadTools } from '../src/runtime-read-tools.mjs';
import { createAccessMcpServer } from '../bin/aether-mcp.js';
import { createAccessClient } from '../src/index.mjs';

// Workstream E: one action's graded runtime story and the caller's own devices.
const env = { AETHER_API_KEY: 'runtime-key-for-tests', AETHER_API_URL: 'https://api.example.test' };

const EXPLAIN_BODY = {
  state: 'partial',
  tenant_id: 'tenant-a',
  action: { action_id: 'exec/1', workflow_run_id: 'run-1', grade: 'observed' },
  attempts: [{ invocation_id: 'inv-1', compute_site: 'device', grades: { compute_site: 'declared' } }],
  cost_total: null,
  total_state: 'partial',
  gaps: [],
};
const DEVICES_BODY = {
  state: 'complete',
  tenantScope: 't:tenant-a',
  devices: [{ installation_id: 'inst-1', platform: 'ios', state: 'registered' }],
  coverage: { with_evidence: 1, eligible: 1, ratio: 1 },
  next_cursor: null,
};

function installFetch(t, body) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: new URL(url), init });
    return new Response(JSON.stringify({ data: body, status: 'success', timestamp: 't' }), {
      status: 200, headers: { 'content-type': 'application/json', 'x-request-id': 'req-runtime' },
    });
  };
  t.after(() => { globalThis.fetch = original; });
  return calls;
}

test('runtime operations are read-only GETs needing only read', () => {
  for (const [id, mcp, cli, api] of [
    ['executions.explain', 'execution_explain', 'aether executions explain', 'GET /v1/executions/{action_id}/explain'],
    ['devices.list', 'devices_list', 'aether devices list', 'GET /v1/devices'],
  ]) {
    const op = getAccessOperation(id);
    assert.equal(op.operation, 'query');
    assert.equal(op.required_server_permission, 'read');
    assert.equal(op.mcp, mcp);
    assert.equal(op.cli, cli);
    assert.equal(op.api, api);
  }
  assert.deepEqual([...RUNTIME_READ_TOOL_NAMES].sort(), ['devices_list', 'execution_explain']);
});

test('executions.explain calls the route with the run, drops tenant IDs and adds a deep link', async (t) => {
  const calls = installFetch(t, EXPLAIN_BODY);
  const result = await invokeAccessOperation('executions.explain', { action_id: 'exec/1', run: 'run-1' }, env);
  assert.equal(calls[0].url.pathname, '/v1/executions/exec%2F1/explain');
  assert.equal(calls[0].url.searchParams.get('run'), 'run-1');
  assert.equal(result.data.tenant_id, undefined);
  assert.equal(result.data.total_state, 'partial');
  assert.equal(result.data.deep_link, '/executions/exec%2F1?run=run-1');
});

test('devices.list passes the window and paging, and drops tenant scope', async (t) => {
  const calls = installFetch(t, DEVICES_BODY);
  const result = await invokeAccessOperation('devices.list', {
    start: '2026-12-01T00:00:00Z', end: '2026-12-08T00:00:00Z', limit: 10, cursor: 'o:10',
  }, env);
  assert.equal(calls[0].url.pathname, '/v1/devices');
  assert.equal(calls[0].url.searchParams.get('start'), '2026-12-01T00:00:00Z');
  assert.equal(calls[0].url.searchParams.get('end'), '2026-12-08T00:00:00Z');
  assert.equal(calls[0].url.searchParams.get('limit'), '10');
  assert.equal(calls[0].url.searchParams.get('cursor'), 'o:10');
  assert.equal(result.data.tenantScope, undefined);
  assert.equal(result.data.devices[0].installation_id, 'inst-1');
  // The web app has no devices page, so there is nothing to link to.
  assert.equal('deep_link' in result.data, false);
});

test('devices.list defaults to the last seven days', async (t) => {
  const calls = installFetch(t, DEVICES_BODY);
  await invokeAccessOperation('devices.list', {}, env);
  const start = Date.parse(calls[0].url.searchParams.get('start'));
  const end = Date.parse(calls[0].url.searchParams.get('end'));
  assert.equal(end - start, 7 * 24 * 3600 * 1000);
});

test('runtime inputs are closed and bounded', async (t) => {
  const calls = installFetch(t, EXPLAIN_BODY);
  await assert.rejects(invokeAccessOperation('executions.explain', { action_id: 'a' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('executions.explain', { action_id: 'a', run: 'r', x: 1 }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('executions.explain', { action_id: ' a', run: 'r' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('devices.list', { tenant: 't' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('devices.list', { start: 'yesterday', end: '2026-12-08T00:00:00Z' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('devices.list', { start: '2026-12-01T00:00:00Z' }, env), /Invalid input/);
  await assert.rejects(invokeAccessOperation('devices.list', { limit: 500 }, env), /Invalid input/);
  assert.equal(calls.length, 0);
});

test('MCP tools return the same body as the operation', async (t) => {
  installFetch(t, EXPLAIN_BODY);
  const tools = new Map();
  registerRuntimeReadTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, env);
  assert.deepEqual([...tools.keys()].sort(), ['devices_list', 'execution_explain']);
  const viaTool = await tools.get('execution_explain').handler({ action_id: 'exec/1', run: 'run-1' });
  const viaOp = await invokeAccessOperation('executions.explain', { action_id: 'exec/1', run: 'run-1' }, env);
  assert.deepEqual(viaTool.structuredContent.data, viaOp.data);
  assert.equal(viaTool.structuredContent.operation_id, 'executions.explain');
  assert.equal(tools.get('devices_list').config.annotations.readOnlyHint, true);
});

test('delegated OAuth sessions are offered both runtime tools', () => {
  const server = createAccessMcpServer({ ...env, AETHER_API_KEY: '', AETHER_MCP_OAUTH_TOKEN: 'oauth-token' });
  const names = Object.keys(server._registeredTools ?? {});
  assert.ok(names.includes('execution_explain') && names.includes('devices_list'));
});

test('the Node client exposes executions.explain and devices.list', async (t) => {
  const calls = installFetch(t, DEVICES_BODY);
  const client = createAccessClient({ apiUrl: env.AETHER_API_URL, apiKey: env.AETHER_API_KEY });
  await client.executions.explain('exec-1', { run: 'run-1' });
  await client.devices.list({ start: '2026-12-01T00:00:00Z', end: '2026-12-08T00:00:00Z' });
  assert.deepEqual(calls.map((c) => c.url.pathname), ['/v1/executions/exec-1/explain', '/v1/devices']);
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

test('cli: aether executions explain ID --run RUN', () => {
  const result = runCli(['executions', 'explain', 'exec-7', '--run', 'run-3', '--json']);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(JSON.parse(result.stdout).operation_id, 'executions.explain');
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/executions\/exec-7\/explain\?run=run-3/);
  const missingRun = runCli(['executions', 'explain', 'exec-7']);
  assert.notEqual(missingRun.status, 0);
  assert.match(missingRun.stderr, /Usage: aether executions/);
});

test('cli: aether devices list', () => {
  const result = runCli(['devices', 'list', '--start', '2026-12-01T00:00:00Z', '--end', '2026-12-08T00:00:00Z', '--json']);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(JSON.parse(result.stdout).operation_id, 'devices.list');
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/devices\?start=2026-12-01T00%3A00%3A00Z&end=2026-12-08T00%3A00%3A00Z/);
  const bad = runCli(['devices', 'list', '--principal', 'someone']);
  assert.notEqual(bad.status, 0);
  assert.match(bad.stderr, /Usage: aether devices/);
});

test('parity: the shared T14 fixture passes through with only a deep link added', async (t) => {
  const { readFileSync } = await import('node:fs');
  const fixture = JSON.parse(readFileSync(new URL('../../../tests/fixtures/runtime/explain-v1.json', import.meta.url), 'utf8'));
  installFetch(t, fixture);
  const result = await invokeAccessOperation('executions.explain', { action_id: 'exec-1', run: 'run-1' }, env);
  assert.deepEqual(result.data, { ...fixture, deep_link: '/executions/exec-1?run=run-1' });
  assert.equal(result.data.total_state, 'partial');
  assert.equal(result.data.cost_total, null);
});
