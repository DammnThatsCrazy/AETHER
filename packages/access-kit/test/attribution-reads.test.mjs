import assert from 'node:assert/strict';
import test from 'node:test';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import { registerAccessOperationTools } from '../src/access-operation-tools.mjs';
import { getAccessOperation, invokeAccessOperation, listOfferedOperations } from '../src/access-operations.mjs';
import { ATTRIBUTION_READ_TOOL_NAMES, registerAttributionReadTools } from '../src/attribution-read-tools.mjs';

const keyEnv = { AETHER_API_KEY: 'read-key-for-tests', AETHER_API_URL: 'https://api.example.test' };
const delegatedEnv = { AETHER_MCP_OAUTH_TOKEN: 'delegated.token', AETHER_API_URL: 'https://api.example.test' };
const cliPath = fileURLToPath(new URL('../bin/aether.js', import.meta.url));

function captureFetch(t, payload, { status = 200 } = {}) {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: new URL(url), init, body: init?.body ? JSON.parse(init.body) : undefined });
    return new Response(JSON.stringify(payload), {
      status, headers: { 'content-type': 'application/json', 'x-request-id': 'req-attr' },
    });
  };
  return calls;
}

function toolsFor(env) {
  const tools = new Map();
  registerAttributionReadTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, env);
  return tools;
}

const OPS = {
  'attribution.explain_conversion': 'attribution_explain_conversion',
  'attribution.conversions': 'attribution_conversions',
  'attribution.campaign_graph': 'attribution_campaign_graph',
  'attribution.coverage': 'attribution_coverage',
  'campaigns.web3': 'campaigns_web3',
  'campaigns.web3_finance': 'campaigns_web3_finance',
};

const explainBody = {
  data: {
    state: 'available', reason: null, tenant_id: 'tenant-private',
    conversion: { conversion_id: 'conv-1', money: { gross: '120.00', currency: 'USD' } },
    credits: [{ credit_id: 'cr-1', this_campaign: true, weight: '0.600000' }],
    proof: { state: 'not_proven', gaps: [] }, gaps: [], snapshot: 'snap-1',
  },
};

test('attribution operations need campaign:read and are kept off delegated sessions', () => {
  for (const [id, mcp] of Object.entries(OPS)) {
    const op = getAccessOperation(id);
    assert.ok(op, id);
    assert.equal(op.required_server_permission, 'campaign:read', id);
    assert.equal(op.delegated, false, id);
    assert.equal(op.mcp, mcp, id);
    assert.match(op.cli, /^aether (attribution|campaigns) /);
  }
  assert.deepEqual([...ATTRIBUTION_READ_TOOL_NAMES].sort(), Object.values(OPS).sort());
});

test('attribution reads are hidden from delegated callers and refused by name', async (t) => {
  const delegatedIds = listOfferedOperations(delegatedEnv).map((op) => op.id);
  for (const id of Object.keys(OPS)) assert.equal(delegatedIds.includes(id), false, id);
  assert.equal(toolsFor(delegatedEnv).size, 0);
  assert.equal(toolsFor(keyEnv).size, 6);
  const calls = captureFetch(t, explainBody);
  const refused = await (() => {
    const tools = new Map();
    registerAccessOperationTools({ registerTool: (n, c, h) => tools.set(n, { c, h }) }, delegatedEnv);
    return tools.get('access_invoke_read').h({
      operation_id: 'attribution.explain_conversion', input: { campaign_id: 'cmp-1', conversion_id: 'conv-1' },
    });
  })();
  assert.equal(refused.isError, true);
  assert.equal(calls.length, 0);
});

test('schemas reject unknown keys and out-of-range limits', async () => {
  const bad = [
    ['attribution.explain_conversion', { campaign_id: 'cmp-1', conversion_id: 'conv-1', tenant_id: 'x' }],
    ['attribution.explain_conversion', { campaign_id: ' cmp-1', conversion_id: 'conv-1' }],
    ['attribution.campaign_graph', { campaign_id: 'cmp-1', depth: 4 }],
    ['attribution.campaign_graph', { campaign_id: 'cmp-1', layers: ['X2Y'] }],
    ['attribution.campaign_graph', { campaign_id: 'cmp-1', max_edges: 1501 }],
    ['attribution.coverage', { campaign_id: 'cmp-1', start: 'yesterday' }],
    ['attribution.conversions', { campaign_id: 'cmp-1', limit: 201 }],
    ['campaigns.web3', { campaign_id: 'cmp-1', followup_days: 30 }],
    ['campaigns.web3_finance', { campaign_id: 'cmp-1', followup_days: 181 }],
  ];
  for (const [id, input] of bad) {
    await assert.rejects(invokeAccessOperation(id, input, keyEnv), /Invalid input/, `${id} ${JSON.stringify(input)}`);
  }
});

test('explain calls the shared reader route, drops tenant_id and adds a deep link', async (t) => {
  const calls = captureFetch(t, explainBody);
  const result = await invokeAccessOperation('attribution.explain_conversion',
    { campaign_id: 'cmp 1', conversion_id: 'conv/1', model: 'linear' }, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/campaigns/cmp%201/attribution/conversions/conv%2F1');
  assert.equal(calls[0].url.searchParams.get('model'), 'linear');
  assert.equal('tenant_id' in result.data, false);
  assert.equal(result.data.credits[0].credit_id, 'cr-1');
  assert.equal(result.data.deep_link,
    '/campaigns/cmp%201?tab=attribution&conversion=conv%2F1&attribution_model=linear');
});

test('on-chain campaign reads call their routes and link back to the page', async (t) => {
  const calls = captureFetch(t, { data: { state: 'available', tenant_id: 'tenant-private', gaps: [] } });
  const input = { campaign_id: 'cmp 1', start: '2026-10-01', end: '2026-10-31' };
  const report = await invokeAccessOperation('campaigns.web3', input, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/campaigns/cmp%201/web3');
  assert.equal(calls[0].url.searchParams.get('time_start'), '2026-10-01');
  assert.equal(calls[0].url.searchParams.get('time_end'), '2026-10-31');
  assert.equal('tenant_id' in report.data, false);
  assert.equal(report.data.deep_link, '/campaigns/cmp%201?tab=overview&start=2026-10-01&end=2026-10-31');
  await invokeAccessOperation('campaigns.web3_finance', { ...input, followup_days: 60 }, keyEnv);
  assert.equal(calls[1].url.pathname, '/v1/campaigns/cmp%201/web3/finance');
  assert.equal(calls[1].url.searchParams.get('followup_days'), '60');
});

test('graph posts the opt-in view with limits and the cursor', async (t) => {
  const calls = captureFetch(t, { data: { view: 'attribution_v1', state: 'available', nodes: [], edges: [],
    continuation_token: 'tok-2', truncated: true } });
  const result = await invokeAccessOperation('attribution.campaign_graph', {
    campaign_id: 'cmp-1', conversion_id: 'conv-1', layers: ['H2A', 'A2A'], depth: 2, max_edges: 100,
    start: '2026-10-01', end: '2026-10-31', cursor: 'tok-1',
  }, keyEnv);
  assert.equal(calls[0].init.method, 'POST');
  assert.equal(calls[0].url.pathname, '/v1/campaigns/cmp-1/graph');
  assert.deepEqual(calls[0].body, {
    view: 'attribution_v1', conversion_id: 'conv-1', relationship_layers: ['H2A', 'A2A'], depth: 2,
    max_edges: 100, time_range: { start: '2026-10-01', end: '2026-10-31' }, continuation_token: 'tok-1',
  });
  assert.equal(result.data.continuation_token, 'tok-2');
  assert.equal(result.data.deep_link, '/graph?overlay=campaign&campaign=cmp-1&conversion=conv-1'
    + '&start=2026-10-01&end=2026-10-31&layers=H2A%2CA2A&depth=2');
});

test('the question about one event reaches the server, and the link repeats it', async (t) => {
  const calls = captureFetch(t, { data: { view: 'attribution_v1', state: 'available', focus: { id: 'tp 1' } } });
  const result = await invokeAccessOperation('attribution.campaign_graph', {
    campaign_id: 'cmp-1', conversion_id: 'conv-1', model: 'linear', roles: ['human'], channels: ['x', 'email'],
    payment_states: ['refunded'], min_confidence: 0, focus: 'tp 1',
  }, keyEnv);
  assert.deepEqual(calls[0].body, {
    view: 'attribution_v1', conversion_id: 'conv-1', model: 'linear', actor_roles: ['human'], channels: ['x', 'email'],
    payment_states: ['refunded'], min_confidence: 0, focus: 'tp 1',
  });
  assert.equal(result.data.deep_link, '/graph?overlay=campaign&campaign=cmp-1&conversion=conv-1&attribution_model=linear'
    + '&roles=human&channels=x%2Cemail&payment=refunded&confidence=0&focus=tp%201');
});

test('the CLI sends the same question as the tool', async (t) => {
  const { createServer } = await import('node:http');
  const { spawn } = await import('node:child_process');
  let body = '';
  const server = createServer((req, res) => {
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => { res.setHeader('content-type', 'application/json'); res.end('{"data":{}}'); });
  });
  await new Promise((ready) => { server.listen(0, '127.0.0.1', ready); });
  t.after(() => server.close());
  const child = spawn(process.execPath, [cliPath, 'attribution', 'graph', 'cmp-1', '--roles', 'human, agent', '--channels', 'x',
    '--payment-states', 'refunded', '--min-confidence', '0.5', '--focus', 'campaign:c2', '--json'], {
    env: { ...process.env, AETHER_API_KEY: 'k-1', AETHER_SESSION_TOKEN: '', AETHER_API_URL: `http://127.0.0.1:${server.address().port}` },
  });
  await new Promise((done) => { child.on('close', done); });
  assert.deepEqual(JSON.parse(body), { view: 'attribution_v1', actor_roles: ['human', 'agent'], channels: ['x'],
    payment_states: ['refunded'], min_confidence: 0.5, focus: 'campaign:c2' });
});

test('coverage and list pass the window, model and cursor as query parameters', async (t) => {
  const calls = captureFetch(t, { data: { spend: {}, roas: { state: 'unavailable' }, conversions: {}, proof: {}, runs: {} } });
  const coverage = await invokeAccessOperation('attribution.coverage',
    { campaign_id: 'cmp-1', model: 'linear', start: '2026-10-01', end: '2026-10-31T00:00:00Z' }, keyEnv);
  // The link opens the same model and window the caller just read.
  assert.equal(coverage.data.deep_link,
    '/campaigns/cmp-1?tab=attribution&attribution_model=linear&start=2026-10-01&end=2026-10-31T00%3A00%3A00Z');
  assert.equal(calls[0].url.pathname, '/v1/campaigns/cmp-1/attribution/coverage');
  assert.equal(calls[0].url.searchParams.get('start_date'), '2026-10-01');
  assert.equal(calls[0].url.searchParams.get('end_date'), '2026-10-31T00:00:00Z');
  await invokeAccessOperation('attribution.conversions', { campaign_id: 'cmp-1', limit: 10, cursor: 'c-1' }, keyEnv);
  assert.equal(calls[1].url.pathname, '/v1/campaigns/cmp-1/attribution/conversions');
  assert.equal(calls[1].url.searchParams.get('limit'), '10');
  assert.equal(calls[1].url.searchParams.get('cursor'), 'c-1');
});

test('the MCP tool returns the same body as the operation call', async (t) => {
  captureFetch(t, explainBody);
  const input = { campaign_id: 'cmp-1', conversion_id: 'conv-1' };
  const direct = await invokeAccessOperation('attribution.explain_conversion', input, keyEnv);
  const viaMcp = await toolsFor(keyEnv).get('attribution_explain_conversion').handler(input);
  assert.equal(viaMcp.isError, undefined);
  assert.deepEqual(viaMcp.structuredContent.data, direct.data);
  assert.equal(viaMcp.structuredContent.operation_id, 'attribution.explain_conversion');
});

test('the CLI maps flags and rejects unknown ones', () => {
  const run = (args) => spawnSync(process.execPath, [cliPath, ...args], {
    env: { ...process.env, AETHER_API_KEY: '', AETHER_SESSION_TOKEN: '', AETHER_API_URL: 'http://127.0.0.1:9' },
    encoding: 'utf8',
  });
  for (const args of [
    ['attribution', 'explain', 'cmp-1'],
    ['attribution', 'graph', 'cmp-1', '--bogus', 'x'],
    ['attribution', 'coverage'],
  ]) {
    const out = run(args);
    assert.notEqual(out.status, 0, args.join(' '));
    assert.match(out.stderr, /Usage: aether attribution/, args.join(' '));
  }
});

test('T35 parity: the shared explain fixture passes through unchanged', async (t) => {
  const { readFileSync } = await import('node:fs');
  const fixture = JSON.parse(readFileSync(
    fileURLToPath(new URL('../../../tests/fixtures/attribution/explain-v1.json', import.meta.url)), 'utf8'));
  captureFetch(t, { data: fixture });
  const result = await invokeAccessOperation('attribution.explain_conversion',
    { campaign_id: 'camp-1', conversion_id: 'conv-1' }, keyEnv);
  const { deep_link: deepLink, ...rest } = result.data;
  assert.deepEqual(rest, fixture);
  assert.equal(deepLink, '/campaigns/camp-1?tab=attribution&conversion=conv-1');
});
