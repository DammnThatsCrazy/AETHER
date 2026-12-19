import assert from 'node:assert/strict';
import test from 'node:test';

import { getAccessOperation, invokeAccessOperation } from '../src/access-operations.mjs';
import { registerAccessOperationTools } from '../src/access-operation-tools.mjs';
import { maskAccount, projectAdSources } from '../src/domain-reads.mjs';
import { registerDomainReadTools } from '../src/domain-read-tools.mjs';

const keyEnv = { AETHER_API_KEY: 'read-key-for-tests', AETHER_API_URL: 'https://api.example.test' };
const delegatedEnv = { AETHER_MCP_OAUTH_TOKEN: 'delegated.token', AETHER_API_URL: 'https://api.example.test' };

function captureFetch(t, payload, { status = 200 } = {}) {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: new URL(url), init });
    return new Response(JSON.stringify(payload), {
      status, headers: { 'content-type': 'application/json', 'x-request-id': 'req-domain' },
    });
  };
  return calls;
}

function toolsFor(env, register) {
  const tools = new Map();
  register({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, env);
  return tools;
}

const adRow = {
  connector_id: 'conn-secret-9', platform: 'google_ads', connector_type: 'google_ads', name: 'Acme Brand Ads',
  status: 'active', enabled: true, health_status: 'healthy', health_message: 'token refreshed for acme@example.com',
  last_sync_at: '2026-12-18T00:00:00Z', last_success_at: '2026-12-18T00:00:00Z', next_sync_at: '2026-12-19T00:00:00Z',
  sync_run_count: 4, error_count: 0, is_ad_platform: true, account_field: 'customer_id', account_id: '1234567890',
  secret_configured: false, missing_secrets: ['developer_token'], secrets_total: 2, config: { refresh_token: 'rt-secret' },
};
const nonAdRow = { ...adRow, connector_id: 'conn-ga', platform: 'ga4', connector_type: 'ga4', is_ad_platform: false, account_id: null };

test('maskAccount keeps the last four characters and fully masks short values', () => {
  assert.equal(maskAccount('1234567890'), '••••7890');
  assert.equal(maskAccount('12'), '••••');
  assert.equal(maskAccount('1234'), '••••');
  assert.equal(maskAccount(null), null);
  assert.equal(maskAccount(''), null);
});

test('projectAdSources keeps ad rows only and drops identifying and secret fields', () => {
  const projected = projectAdSources({
    items: [adRow, nonAdRow],
    counts: { total: 2, active: 2, disabled: 0, ad_families: 1 },
    ad_families: ['google_ads'],
    source_status: 'available',
  });
  assert.equal(projected.items.length, 1);
  assert.deepEqual(projected.items[0], {
    family: 'google_ads', account: '••••7890', account_masked: true, state: 'active', enabled: true,
    health_status: 'healthy', last_sync_at: '2026-12-18T00:00:00Z', last_success_at: '2026-12-18T00:00:00Z',
    next_sync_at: '2026-12-19T00:00:00Z', error_count: 0,
  });
  assert.deepEqual(projected.counts, { total: 1, active: 1, disabled: 0, ad_families: 1 });
  assert.deepEqual(projected.ad_families, ['google_ads']);
  assert.equal(projected.degraded, false);
  const text = JSON.stringify(projected);
  for (const leak of ['conn-secret-9', 'Acme Brand Ads', 'acme@example.com', 'developer_token', 'rt-secret', '1234567890']) {
    assert.equal(text.includes(leak), false, leak);
  }
});

test('a failed overview read projects as degraded', () => {
  const projected = projectAdSources({ items: [], counts: {}, ad_families: [], source_status: 'missing' });
  assert.equal(projected.degraded, true);
  assert.equal(projected.source_status, 'missing');
});

test('ads.sources needs campaign:read, is CLI and MCP addressable, and calls the overview route', async (t) => {
  const op = getAccessOperation('ads.sources');
  assert.equal(op.required_server_permission, 'campaign:read');
  assert.equal(op.cli, 'aether ads sources');
  assert.equal(op.mcp, 'ads_sources');
  assert.equal(op.api, 'GET /v1/campaign-sources/overview');
  const calls = captureFetch(t, { data: { items: [adRow], counts: {}, ad_families: ['google_ads'], source_status: 'available' } });
  const result = await invokeAccessOperation('ads.sources', {}, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/campaign-sources/overview');
  assert.equal(result.data.items[0].account, '••••7890');
  await assert.rejects(invokeAccessOperation('ads.sources', { extra: 1 }, keyEnv), /Invalid input/);
});

test('the ads_sources named tool is offered to key callers and never to delegated callers', async (t) => {
  assert.ok(toolsFor(keyEnv, registerDomainReadTools).has('ads_sources'));
  assert.equal(toolsFor(delegatedEnv, registerDomainReadTools).has('ads_sources'), false);
  const calls = captureFetch(t, { data: {} });
  const refused = await toolsFor(delegatedEnv, registerAccessOperationTools)
    .get('access_invoke_read').handler({ operation_id: 'ads.sources' });
  assert.equal(refused.isError, true);
  assert.match(refused.content[0].text, /ACCESS_KIT_CAPABILITY_UNAVAILABLE/);
  assert.equal(calls.length, 0);
});
