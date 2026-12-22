import assert from 'node:assert/strict';
import test from 'node:test';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import { registerAccessOperationTools } from '../src/access-operation-tools.mjs';
import { getAccessOperation, invokeAccessOperation, listOfferedOperations } from '../src/access-operations.mjs';
import { TRADING_READ_TOOL_NAMES, registerTradingReadTools } from '../src/trading-read-tools.mjs';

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
      status, headers: { 'content-type': 'application/json', 'x-request-id': 'req-trading' },
    });
  };
  return calls;
}

function toolsFor(env) {
  const tools = new Map();
  registerTradingReadTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, env);
  return tools;
}

const OPS = {
  'trading.activity': 'trading_activity',
  'trading.agent': 'trading_agent',
  'trading.reconciliation': 'trading_reconciliation',
  'trading.coverage': 'trading_coverage',
  'trading.platforms': 'trading_platforms',
  'trading.classify': 'trading_classify',
};

const activityBody = {
  data: {
    state: 'available', tenant_id: 'tenant-private',
    items: [{ kind: 'order_submitted', mode: 'paper', market_family: 'brokerage', execution_by_aether: false }],
  },
};

test('trading operations are read-permission queries kept off delegated sessions', () => {
  for (const [id, mcp] of Object.entries(OPS)) {
    const op = getAccessOperation(id);
    assert.ok(op, id);
    assert.equal(op.operation, 'query', id);
    assert.equal(op.required_server_permission, 'read', id);
    assert.equal(op.delegated, false, id);
    assert.equal(op.owner, 'trading_observability', id);
    assert.equal(op.mcp, mcp, id);
    assert.match(op.cli, /^aether trading /);
  }
  assert.deepEqual([...TRADING_READ_TOOL_NAMES].sort(), Object.values(OPS).sort());
});

test('no trading operation submits observations or changes labels', () => {
  for (const id of Object.keys(OPS)) {
    const { api } = getAccessOperation(id);
    assert.ok(api.startsWith('GET ') || api === 'POST /v1/web3/classify/trading-platform', `${id}: ${api}`);
    assert.doesNotMatch(api, /trading-observations(\/batch)?$|registry|platform-feed/, id);
  }
});

test('trading reads are hidden from delegated callers and refused by name', async (t) => {
  const delegatedIds = listOfferedOperations(delegatedEnv).map((op) => op.id);
  for (const id of Object.keys(OPS)) assert.equal(delegatedIds.includes(id), false, id);
  assert.equal(toolsFor(delegatedEnv).size, 0);
  assert.equal(toolsFor(keyEnv).size, 6);
  for (const { config } of toolsFor(keyEnv).values()) assert.equal(config.annotations.readOnlyHint, true);
  const calls = captureFetch(t, activityBody);
  const tools = new Map();
  registerAccessOperationTools({ registerTool: (n, c, h) => tools.set(n, { c, h }) }, delegatedEnv);
  const refused = await tools.get('access_invoke_read').h({
    operation_id: 'trading.activity', input: { entity_id: 'user-1' },
  });
  assert.equal(refused.isError, true);
  assert.equal(calls.length, 0);
});

test('schemas reject unknown keys, bad windows and ambiguous classify input', async () => {
  const bad = [
    ['trading.activity', { entity_id: 'user-1', tenant_id: 'x' }],
    ['trading.activity', { entity_id: ' user-1' }],
    ['trading.reconciliation', { entity_id: 'user-1', from: '2026-12-01' }],
    ['trading.reconciliation', { entity_id: 'user-1', to: '2026-12-01T00:00:00' }],
    ['trading.reconciliation', { entity_id: 'user-1', mode: 'live' }],
    ['trading.coverage', { days: 0 }],
    ['trading.coverage', { days: 91 }],
    ['trading.platforms', { limit: 201 }],
    ['trading.classify', {}],
    ['trading.classify', { step: { hostname: 'jup.ag' }, route: [{ hostname: 'jup.ag' }] }],
    ['trading.classify', { step: { hostname: 'jup.ag', amount: '1' } }],
    ['trading.classify', { route: [{ hostname: 'jup.ag', role: 'executor' }] }],
    ['trading.classify', { route: Array.from({ length: 17 }, () => ({ hostname: 'jup.ag' })) }],
  ];
  for (const [id, input] of bad) {
    await assert.rejects(invokeAccessOperation(id, input, keyEnv), /Invalid input/, `${id} ${JSON.stringify(input)}`);
  }
});

test('activity and agent reads encode the entity, drop tenant_id and add a deep link', async (t) => {
  const calls = captureFetch(t, activityBody);
  const activity = await invokeAccessOperation('trading.activity', { entity_id: 'user 1' }, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/profile/user%201/trading-activity');
  assert.equal(calls[0].init.method ?? 'GET', 'GET');
  assert.equal('tenant_id' in activity.data, false);
  assert.equal(activity.data.items[0].execution_by_aether, false);
  assert.equal(activity.data.deep_link, '/users/user%201?tab=trading');
  const agent = await invokeAccessOperation('trading.agent', { entity_id: 'agent/1' }, keyEnv);
  assert.equal(calls[1].url.pathname, '/v1/profile/agent%2F1/agent/trading');
  assert.equal(agent.data.deep_link, '/agents/agent%2F1#trading');
});

test('reconciliation passes its window and portfolio and deep-links to the trading tab', async (t) => {
  const calls = captureFetch(t, { data: { state: 'available', tenant_id: 'tenant-private', orders: [] } });
  const out = await invokeAccessOperation('trading.reconciliation', {
    entity_id: 'user 1', portfolio_id: 'pf-main', from: '2026-12-01T00:00:00Z', to: '2026-12-22T00:00:00+02:00',
  }, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/profile/user%201/trading-reconciliation');
  assert.equal(calls[0].url.searchParams.get('portfolio_id'), 'pf-main');
  assert.equal(calls[0].url.searchParams.get('from'), '2026-12-01T00:00:00Z');
  assert.equal(calls[0].url.searchParams.get('to'), '2026-12-22T00:00:00+02:00');
  assert.equal('tenant_id' in out.data, false);
  assert.equal(out.data.deep_link, '/users/user%201?tab=trading');
});

test('coverage and platform search pass their query parameters', async (t) => {
  const calls = captureFetch(t, { providers: [], label_feeds: [] });
  await invokeAccessOperation('trading.coverage', { days: 7 }, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/observability/external-accounts/trading-observations/coverage');
  assert.equal(calls[0].url.searchParams.get('days'), '7');
  await invokeAccessOperation('trading.platforms', { q: 'jupiter', limit: 5 }, keyEnv);
  assert.equal(calls[1].url.pathname, '/v1/web3/trading-platforms');
  assert.equal(calls[1].url.searchParams.get('q'), 'jupiter');
  assert.equal(calls[1].url.searchParams.get('limit'), '5');
});

test('classify posts exactly one of step or route', async (t) => {
  const calls = captureFetch(t, { route: [] });
  await invokeAccessOperation('trading.classify', {
    route: [{ role: 'wallet_app', hostname: 'phantom.app' }, { role: 'aggregator', platform_id: 'jupiter' }],
  }, keyEnv);
  assert.equal(calls[0].init.method, 'POST');
  assert.equal(calls[0].url.pathname, '/v1/web3/classify/trading-platform');
  assert.deepEqual(calls[0].body, {
    route: [{ role: 'wallet_app', hostname: 'phantom.app' }, { role: 'aggregator', platform_id: 'jupiter' }],
  });
  await invokeAccessOperation('trading.classify',
    { step: { chain_id: 'solana', contract_address: 'JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4' } }, keyEnv);
  assert.deepEqual(Object.keys(calls[1].body), ['step']);
});

test('the MCP tool returns the same body as the operation call', async (t) => {
  captureFetch(t, activityBody);
  const input = { entity_id: 'user-1' };
  const direct = await invokeAccessOperation('trading.activity', input, keyEnv);
  const viaMcp = await toolsFor(keyEnv).get('trading_activity').handler(input);
  assert.equal(viaMcp.isError, undefined);
  assert.deepEqual(viaMcp.structuredContent.data, direct.data);
  assert.equal(viaMcp.structuredContent.operation_id, 'trading.activity');
});

test('the CLI rejects malformed trading commands with usage', () => {
  const run = (args) => spawnSync(process.execPath, [cliPath, ...args], {
    env: { ...process.env, AETHER_API_KEY: '', AETHER_SESSION_TOKEN: '', AETHER_API_URL: 'http://127.0.0.1:9' },
    encoding: 'utf8',
  });
  for (const args of [
    ['trading', 'activity'],
    ['trading', 'agent', 'a-1', '--bogus', 'x'],
    ['trading', 'coverage', '--limit', '3'],
    ['trading', 'reconciliation'],
    ['trading', 'reconciliation', 'u-1', '--mode', 'live'],
    ['trading', 'classify'],
    ['trading', 'classify', '--route-json', '[]', '--hostname', 'jup.ag'],
    ['trading', 'import'],
  ]) {
    const out = run(args);
    assert.notEqual(out.status, 0, args.join(' '));
    assert.match(out.stderr, /Usage: aether trading/, args.join(' '));
  }
});
