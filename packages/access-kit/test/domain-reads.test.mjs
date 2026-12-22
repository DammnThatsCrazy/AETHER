import assert from 'node:assert/strict';
import test from 'node:test';

import { getAccessOperation, invokeAccessOperation } from '../src/access-operations.mjs';
import { registerAccessOperationTools } from '../src/access-operation-tools.mjs';
import { listOfferedOperations } from '../src/access-operations.mjs';
import { findAccessOperations } from '../src/access-find.mjs';
import { CAMPAIGN360_OFFERED_SLOTS, maskAccount, projectAdSources } from '../src/domain-reads.mjs';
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

test('campaigns.list passes filters and cursor through and returns a projected page', async (t) => {
  const op = getAccessOperation('campaigns.list');
  // The list route checks only `read`; the op stays off delegated sessions.
  assert.equal(op.required_server_permission, 'read');
  assert.equal(op.delegated, false);
  assert.equal(op.cli, 'aether campaigns list');
  assert.equal(op.mcp, 'campaigns_list');
  const calls = captureFetch(t, {
    data: [{ campaign_id: 'cmp-1', tenant_id: 'tenant-private', name: 'Spring', channel: 'search', status: 'active',
      origin: 'google_ads', start_date: '2026-03-01', end_date: null, budget_usd: 1200, utm_params: { utm_source: 'g' },
      properties: { owner_email: 'owner@example.com' }, owner_email: 'owner@example.com',
      created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-02T00:00:00Z' }],
    pagination: { limit: 25, next_cursor: 'cur-2', has_more: true },
  });
  const result = await invokeAccessOperation('campaigns.list',
    { limit: 25, cursor: 'cur-1', status: 'active', channel: 'search' }, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/campaigns');
  assert.equal(calls[0].url.searchParams.get('limit'), '25');
  assert.equal(calls[0].url.searchParams.get('cursor'), 'cur-1');
  assert.equal(calls[0].url.searchParams.get('status'), 'active');
  assert.equal(calls[0].url.searchParams.get('channel'), 'search');
  assert.equal(result.data.next_cursor, 'cur-2');
  assert.equal(result.data.has_more, true);
  assert.deepEqual(Object.keys(result.data.campaigns[0]), [
    'campaign_id', 'name', 'channel', 'status', 'origin', 'start_date', 'end_date', 'budget_usd', 'utm_params',
    'created_at', 'updated_at',
  ]);
  const text = JSON.stringify(result.data);
  assert.equal(text.includes('tenant-private'), false);
  assert.equal(text.includes('owner@example.com'), false);
  for (const bad of [{ limit: 0 }, { limit: 201 }, { cursor: 'x'.repeat(513) }, { status: 's'.repeat(65) }]) {
    await assert.rejects(invokeAccessOperation('campaigns.list', bad, keyEnv), /Invalid input/);
  }
});

function campaignFrame(body) {
  const stateContent = {
    temporalScope: { mode: 'window' },
    slots: [{ id: 'campaign_identity', state: 'available' }, { id: 'conversions', state: 'available' }],
    domainContexts: {
      source_classification: { state: 'unknown' },
      signal_sources: { state: 'unknown' },
      conversions: { items: [{ conversion: { grossValue: 999 } }] },
      journeys: { items: [{ journeyId: 'jrn-1' }] },
    },
  };
  return {
    surfaceId: body.surfaceId, tenantId: 'tenant-private', subject: body.subject,
    surfaceCatalogVersion: '0.2.0', contractVersion: '1.0.0', generatedAt: '2026-12-19T00:00:00Z', state: 'partial',
    slots: body.requestedSlotIds.map((id) => ({
      id, requirement: 'required', state: 'available',
      content: {
        sections: [
          { projectionId: 'campaign360', sectionId: 'state', state: 'available', content: stateContent },
          { projectionId: 'campaign360', sectionId: 'summary', state: 'available',
            content: { campaign: { campaignId: 'cmp-1' }, tenantScope: { tenantId: 'tenant-private' } } },
          { projectionId: 'campaign360', sectionId: 'evidence', state: 'available',
            content: { items: [{ id: 'ev-1' }], touchpoints: [{ touchpoint: { touchpointId: 'tp-1' } }] } },
        ],
        claims: [],
      },
      provenance: [{ projectionId: 'campaign360', tenantId: 'tenant-private', evidenceRefs: [] }],
      evidenceRefs: [], policyDisposition: { state: 'allowed' }, limitations: [], reasonCodes: [],
    })),
    degradation: { degraded: false }, warnings: [], ownsCanonicalTruth: false,
  };
}

function captureFrame(t) {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  const calls = [];
  globalThis.fetch = async (url, init) => {
    const body = JSON.parse(init.body);
    calls.push({ url: new URL(url), body });
    return new Response(JSON.stringify(campaignFrame(body)), {
      status: 200, headers: { 'content-type': 'application/json', 'x-request-id': 'req-frame' },
    });
  };
  return calls;
}

test('campaigns.show requests only the offered Campaign 360 slots and trims everything else', async (t) => {
  assert.deepEqual([...CAMPAIGN360_OFFERED_SLOTS], ['campaign_identity', 'source_classification', 'signal_sources']);
  const op = getAccessOperation('campaigns.show');
  assert.equal(op.required_server_permission, 'read');
  assert.equal(op.delegated, false);
  const calls = captureFrame(t);
  const result = await invokeAccessOperation('campaigns.show', { campaign_id: 'cmp-1' }, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/experience360/frames');
  assert.equal(calls[0].body.surfaceId, 'campaign360');
  assert.deepEqual(calls[0].body.subject, { kind: 'campaign', id: 'cmp-1' });
  assert.deepEqual(calls[0].body.requestedSlotIds, [...CAMPAIGN360_OFFERED_SLOTS]);
  const text = JSON.stringify(result.data);
  for (const leak of ['tenant-private', 'grossValue', 'jrn-1', 'tp-1', '"conversions"']) {
    assert.equal(text.includes(leak), false, leak);
  }
  const state = result.data.slots[0].content.sections.find((section) => section.sectionId === 'state').content;
  assert.deepEqual(Object.keys(state.domainContexts), ['source_classification', 'signal_sources']);
  assert.deepEqual(state.slots.map((slot) => slot.id), ['campaign_identity']);
  await assert.rejects(invokeAccessOperation('campaigns.show', { campaign_id: 'cmp-1', slots: ['attribution'] }, keyEnv),
    /Invalid input/);
  await invokeAccessOperation('campaigns.show', { campaign_id: 'cmp-1', slots: ['signal_sources'] }, keyEnv);
  assert.deepEqual(calls[1].body.requestedSlotIds, ['signal_sources']);
});

test('campaign reads are hidden from delegated discovery and refused by name', async (t) => {
  const delegatedIds = listOfferedOperations(delegatedEnv).map((op) => op.id);
  for (const id of ['campaigns.list', 'campaigns.show', 'ads.sources']) {
    assert.equal(delegatedIds.includes(id), false, id);
  }
  assert.equal(findAccessOperations({ query: 'campaigns' }, delegatedEnv).results
    .some((match) => match.id.startsWith('campaigns.')), false);
  const named = toolsFor(delegatedEnv, registerDomainReadTools);
  assert.equal(named.has('campaigns_list') || named.has('campaigns_show'), false);
  assert.ok(toolsFor(keyEnv, registerDomainReadTools).has('campaigns_show'));
  const calls = captureFetch(t, { data: {} });
  const refused = await toolsFor(delegatedEnv, registerAccessOperationTools)
    .get('access_invoke_read').handler({ operation_id: 'campaigns.show', input: { campaign_id: 'cmp-1' } });
  assert.equal(refused.isError, true);
  assert.equal(calls.length, 0);
});

test('the generic experience360 frame operation still rejects campaign360', async () => {
  await assert.rejects(invokeAccessOperation('experience360.frame.get', {
    surface: 'campaign360', subject: { kind: 'campaign', id: 'cmp-1' },
  }, keyEnv), /Invalid input/);
});

const visibilityOverview = {
  tenant_id: 'tenant-private',
  own_brand: { name: 'Acme', domains: ['acme.example'] },
  question_sets: { state: 'available', data: [{ set_id: 'qs-1', questions: 12 }] },
  sources_cited: { state: 'available', data: { domains: [{ domain: 'review.example', count: 3 }] } },
  claims: { state: 'no_data', data: [] },
  site: { state: 'available', data: { score: 71 } },
  referrals: { state: 'available', data: { first_party: { visits: 40 } } },
  agents: { state: 'no_data', data: [] },
  gaps: { state: 'available', data: [{ gap_id: 'gap-1', kind: 'missing_listing' }] },
  fixes: { state: 'available', data: [{ fix_id: 'fix-1' }] },
  readiness: { engines: {}, budget: { remaining_usd: 12 }, entitled: true },
};

test('visibility.overview groups probe-based sections apart from first-party ones and labels each basis', async (t) => {
  const op = getAccessOperation('visibility.overview');
  assert.equal(op.required_server_permission, 'analytics');
  assert.equal(op.cli, 'aether visibility overview');
  assert.equal(op.mcp, 'visibility_overview');
  const calls = captureFetch(t, visibilityOverview);
  const result = await invokeAccessOperation('visibility.overview', { set_id: 'qs-1', days: 14 }, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/ai-visibility/overview');
  assert.equal(calls[0].url.searchParams.get('set_id'), 'qs-1');
  assert.equal(calls[0].url.searchParams.get('days'), '14');
  assert.deepEqual(Object.keys(result.data), ['synthetic_probes', 'first_party_referrals', 'site_checks', 'gaps', 'basis']);
  assert.deepEqual(Object.keys(result.data.synthetic_probes), ['question_sets', 'claims', 'sources_cited', 'agents']);
  assert.deepEqual(result.data.synthetic_probes.claims, { state: 'no_data', data: [] });
  assert.deepEqual(result.data.first_party_referrals, visibilityOverview.referrals);
  assert.deepEqual(result.data.site_checks, visibilityOverview.site);
  assert.deepEqual(Object.keys(result.data.basis), ['synthetic_probes', 'first_party_referrals', 'site_checks', 'gaps']);
  const text = JSON.stringify(result.data);
  for (const leak of ['tenant-private', 'remaining_usd', 'fix-1']) assert.equal(text.includes(leak), false, leak);
  for (const bad of [{ days: 0 }, { days: 366 }, { set_id: 'x'.repeat(129) }, { extra: 1 }]) {
    await assert.rejects(invokeAccessOperation('visibility.overview', bad, keyEnv), /Invalid input/);
  }
});

test('visibility.gaps requires a question set and passes the gap list through', async (t) => {
  assert.equal(getAccessOperation('visibility.gaps').required_server_permission, 'analytics');
  await assert.rejects(invokeAccessOperation('visibility.gaps', {}, keyEnv), /Invalid input/);
  const calls = captureFetch(t, { run_id: 'run-1', gaps: [{ gap_id: 'gap-1' }] });
  const result = await invokeAccessOperation('visibility.gaps', { set_id: 'qs-1' }, keyEnv);
  assert.equal(calls[0].url.pathname, '/v1/ai-visibility/gaps');
  assert.equal(calls[0].url.searchParams.get('set_id'), 'qs-1');
  assert.deepEqual(result.data, { run_id: 'run-1', gaps: [{ gap_id: 'gap-1' }] });
});

test('a 404 from AI visibility explains that it may not be enabled for the workspace', async (t) => {
  captureFetch(t, { detail: 'Not Found' }, { status: 404 });
  await assert.rejects(invokeAccessOperation('visibility.overview', {}, keyEnv), (error) => {
    assert.equal(error.status, 404);
    assert.equal(error.code, 'AI_VISIBILITY_UNAVAILABLE');
    assert.match(error.message, /AI visibility is not enabled for this workspace/);
    return true;
  });
  await assert.rejects(invokeAccessOperation('visibility.gaps', { set_id: 'qs-x' }, keyEnv),
    /not enabled for this workspace, or the question set does not exist/);
});

test('visibility reads are never offered to delegated callers', async (t) => {
  const delegatedIds = listOfferedOperations(delegatedEnv).map((op) => op.id);
  assert.equal(delegatedIds.some((id) => id.startsWith('visibility.')), false);
  const named = toolsFor(delegatedEnv, registerDomainReadTools);
  assert.equal(named.has('visibility_overview') || named.has('visibility_gaps'), false);
  assert.ok(toolsFor(keyEnv, registerDomainReadTools).has('visibility_gaps'));
  const calls = captureFetch(t, {});
  const refused = await toolsFor(delegatedEnv, registerAccessOperationTools)
    .get('access_invoke_read').handler({ operation_id: 'visibility.overview' });
  assert.equal(refused.isError, true);
  assert.equal(calls.length, 0);
});
