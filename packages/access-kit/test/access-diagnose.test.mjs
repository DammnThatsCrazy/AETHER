import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { AccessApiError } from '../src/api.mjs';
import { diagnoseAccess, strictExitCode } from '../src/access-diagnose.mjs';
import { registerAccessOperationTools } from '../src/access-operation-tools.mjs';

const env = { AETHER_API_KEY: 'ak_test' };
const TENANT = 'tenant-private-7';

function sources(overrides = {}) {
  return {
    read: 'source_health', tenant_id: TENANT, generated_at: '2026-12-19T00:00:00+00:00',
    state: 'available',
    sources: [{ kind: 'provider_connection', id: 'conn-secret-1', provider: 'google_ads', state: 'healthy' }],
    not_healthy: 0, blocking_reasons: [], limitations: [], ...overrides,
  };
}

function coverage(overrides = {}) {
  return {
    read: 'coverage_gaps', tenant_id: TENANT, generated_at: '2026-12-19T00:00:01+00:00',
    state: 'empty', surfaces: [], stages: [], blocking_reasons: [], limitations: [], ...overrides,
  };
}

function invoker(map) {
  return async (operationId) => {
    const entry = map[operationId];
    if (entry instanceof Error) throw entry;
    return { data: entry, requestId: `req-${operationId}`, interaction: {} };
  };
}

test('strict exit codes: clean 0, attention 2, error 1', () => {
  assert.equal(strictExitCode('clean'), 0);
  assert.equal(strictExitCode('attention'), 2);
  assert.equal(strictExitCode('error'), 1);
});

test('healthy sources and no coverage gaps are clean', async () => {
  const report = await diagnoseAccess(env, {
    invoke: invoker({ 'governed.sources': sources(), 'governed.coverage': coverage() }),
  });
  assert.equal(report.outcome, 'clean');
  assert.deepEqual(report.findings, []);
  assert.deepEqual(report.checks.map((check) => check.operation_id), ['governed.sources', 'governed.coverage']);
  assert.deepEqual(report.checks[0].counts, { sources: 1, not_healthy: 0, blocking_reasons: 0 });
  assert.deepEqual(report.checks[1].counts, { surfaces: 0, stages: 0 });
  assert.equal(report.checks[0].request_id, 'req-governed.sources');
});

test('one unhealthy source is attention and points at governed.connection', async () => {
  const report = await diagnoseAccess(env, {
    invoke: invoker({
      'governed.sources': sources({ not_healthy: 1, blocking_reasons: ['sdk_missing'] }),
      'governed.coverage': coverage({ state: 'available', surfaces: [{ surface_id: 'campaign360' }], stages: [{}, {}] }),
    }),
  });
  assert.equal(report.outcome, 'attention');
  assert.equal(strictExitCode(report.outcome), 2);
  assert.ok(report.findings.includes('sources_not_healthy:1'));
  assert.ok(report.findings.includes('readiness_blocked:1'));
  assert.ok(report.findings.includes('coverage_surfaces:1'));
  assert.ok(report.findings.includes('coverage_stages:2'));
  assert.ok(report.follow_up.includes('governed.connection'));
});

test('an empty source list is attention', async () => {
  const report = await diagnoseAccess(env, {
    invoke: invoker({ 'governed.sources': sources({ state: 'empty', sources: [] }), 'governed.coverage': coverage() }),
  });
  assert.equal(report.outcome, 'attention');
  assert.ok(report.findings.includes('sources_empty'));
});

test('a degraded read with limitations is attention', async () => {
  const report = await diagnoseAccess(env, {
    invoke: invoker({
      'governed.sources': sources({ state: 'degraded', limitations: ['readiness_unavailable:TimeoutError'] }),
      'governed.coverage': coverage(),
    }),
  });
  assert.equal(report.outcome, 'attention');
  assert.ok(report.findings.includes('sources_degraded'));
  assert.ok(report.findings.includes('limitations:1'));
});

test('a denied read is error', async () => {
  const denied = new AccessApiError('denied', { status: 403, requestId: 'req-denied' });
  const report = await diagnoseAccess(env, {
    invoke: invoker({ 'governed.sources': denied, 'governed.coverage': denied }),
  });
  assert.equal(report.outcome, 'error');
  assert.equal(strictExitCode(report.outcome), 1);
  assert.ok(report.findings.includes('read_failed:governed.sources'));
  assert.equal(report.checks[0].state, 'failed');
  assert.equal(report.checks[0].status, 403);
});

test('one read succeeding and the other unauthorized is still error', async () => {
  const report = await diagnoseAccess(env, {
    invoke: invoker({
      'governed.sources': sources(),
      'governed.coverage': new AccessApiError('unauthorized', { status: 401 }),
    }),
  });
  assert.equal(report.outcome, 'error');
  assert.deepEqual(report.findings, ['read_failed:governed.coverage']);
});

test('reads reporting different tenants are error', async () => {
  const report = await diagnoseAccess(env, {
    invoke: invoker({ 'governed.sources': sources(), 'governed.coverage': coverage({ tenant_id: 'other-tenant' }) }),
  });
  assert.equal(report.outcome, 'error');
  assert.ok(report.findings.includes('tenant_mismatch'));
});

test('the report never carries source IDs, providers or the tenant ID', async () => {
  const report = await diagnoseAccess(env, {
    invoke: invoker({ 'governed.sources': sources({ not_healthy: 1 }), 'governed.coverage': coverage({ tenant_id: 'other' }) }),
  });
  const text = JSON.stringify(report);
  for (const secret of [TENANT, 'other', 'conn-secret-1', 'google_ads']) {
    assert.equal(text.includes(secret), false, secret);
  }
});

test('access_diagnose is an MCP tool with an empty strict input', async () => {
  const tools = new Map();
  registerAccessOperationTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, env);
  const tool = tools.get('access_diagnose');
  assert.ok(tool);
  assert.equal(tool.config.inputSchema.safeParse({}).success, true);
  assert.equal(tool.config.inputSchema.safeParse({ extra: 1 }).success, false);
});

const cliPath = fileURLToPath(new URL('../bin/aether.js', import.meta.url));
const preloadPath = fileURLToPath(new URL('./mock-fetch.mjs', import.meta.url));

function runDoctor(args, governed) {
  return spawnSync(process.execPath, ['--import', preloadPath, cliPath, 'doctor', ...args], {
    encoding: 'utf8',
    env: {
      ...process.env,
      AETHER_API_KEY: 'cli-test-secret',
      AETHER_API_URL: 'https://api.example.test',
      ACCESS_KIT_MOCK_GOVERNED: JSON.stringify(governed),
    },
  });
}

test('CLI doctor --strict exits 0 clean, 2 attention, 1 error with a redacted stderr', () => {
  const clean = runDoctor(['--strict', '--json'], { sources: sources(), coverage: coverage() });
  assert.equal(clean.status, 0, clean.stderr);
  assert.equal(JSON.parse(clean.stdout).outcome, 'clean');

  const attention = runDoctor(['--strict', '--json'], { sources: sources({ not_healthy: 1 }), coverage: coverage() });
  assert.equal(attention.status, 2, attention.stderr);
  assert.equal(JSON.parse(attention.stdout).outcome, 'attention');

  const loose = runDoctor(['--json'], { sources: sources({ not_healthy: 1 }), coverage: coverage() });
  assert.equal(loose.status, 0, loose.stderr);

  const error = runDoctor(['--strict', '--json'], { sources_status: 403, coverage: coverage() });
  assert.equal(error.status, 1);
  assert.equal(JSON.parse(error.stdout).outcome, 'error');
  assert.match(error.stderr, /read_failed:governed\.sources/);
  assert.equal(`${error.stdout}${error.stderr}`.includes('SECRET-DETAIL'), false);
  assert.equal(`${error.stdout}${error.stderr}`.includes('cli-test-secret'), false);

  const looseError = runDoctor([], { sources_status: 403, coverage: coverage() });
  assert.equal(looseError.status, 1);
});
