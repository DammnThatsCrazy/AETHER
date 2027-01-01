import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const cliPath = fileURLToPath(new URL('../bin/aether.js', import.meta.url));
const preloadPath = fileURLToPath(new URL('./mock-fetch.mjs', import.meta.url));

function runCli(args, extraEnv = {}) {
  return spawnSync(process.execPath, ['--import', preloadPath, cliPath, ...args], {
    encoding: 'utf8',
    env: {
      ...process.env,
      AETHER_API_KEY: 'cli-test-secret',
      AETHER_API_URL: 'https://api.example.test',
      ACCESS_KIT_MOCK_TRACE: '1',
      ...extraEnv,
    },
  });
}

test('CLI entities list emits the fixed projection, request IDs, and bounded existing route call', () => {
  const result = runCli([
    'entities', 'list', '--entity-type', 'organization', '--limit', '25', '--json',
  ]);
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.deepEqual(Object.keys(output.entities[0]), [
    'entity_id', 'entity_type', 'display_name', 'parent_entity_id', 'created_at', 'updated_at',
  ]);
  assert.equal(output.entities[0].entity_id, 'entity-cli');
  assert.equal(output.request_id, 'cli-request-id');
  assert.equal(output.api_request_id, 'api-envelope-id');
  assert.equal(output.interaction.status_class, 'successful');
  assert.equal(JSON.stringify(output).includes('tenant-private'), false);
  assert.equal(JSON.stringify(output).includes('private-metadata'), false);
  assert.equal(JSON.stringify(output).includes('private-field'), false);
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/entities\?entity_type=organization&limit=25 redirect=error/);
  assert.equal(`${result.stdout}${result.stderr}`.includes('cli-test-secret'), false);
});

test('CLI entities show returns only the selected fields', () => {
  const result = runCli(['entities', 'show', 'entity-cli', '--json']);
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.deepEqual(Object.keys(output), [
    'entity_id', 'entity_type', 'display_name', 'parent_entity_id', 'created_at', 'updated_at',
    'request_id', 'api_request_id', 'interaction',
  ]);
  assert.equal(output.display_name, 'CLI test entity');
  assert.equal(output.interaction.operation, 'query');
  assert.equal(JSON.stringify(output).includes('tenant-private'), false);
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/entities\/entity-cli redirect=error/);
});

test('CLI rejects entity pages over 50 before making an API request', () => {
  const result = runCli(['entities', 'list', '--limit', '51', '--json']);
  assert.equal(result.status, 1);
  assert.match(JSON.parse(result.stderr).error.message, /--limit must be an integer from 1 through 50/);
  assert.doesNotMatch(result.stderr, /MOCK_FETCH/);
});

test('CLI preserves API status, code, and both request IDs on failure', () => {
  const result = runCli(['entities', 'show', 'entity-cli', '--json'], {
    ACCESS_KIT_MOCK_MODE: 'entities-denied',
    ACCESS_KIT_MOCK_TRACE: '0',
  });
  assert.equal(result.status, 1);
  const failure = JSON.parse(result.stderr).error;
  assert.equal(failure.status, 403);
  assert.equal(failure.code, 'permission_denied');
  assert.equal(failure.request_id, 'cli-denial-id');
  assert.equal(failure.api_request_id, 'api-denied-id');
  assert.equal(failure.interaction.status_class, 'denied');
  assert.match(failure.message, /HTTP 403, permission_denied/);
  assert.equal(result.stdout, '');
});

test('CLI escapes terminal controls in observed capability labels and kinds', () => {
  const result = runCli(['agents', 'capabilities', 'list'], {
    ACCESS_KIT_MOCK_MODE: 'capabilities-terminal',
    ACCESS_KIT_MOCK_TRACE: '0',
  });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.includes('\u001b'), false);
  assert.equal(result.stdout.includes('\u202e'), false);
  assert.equal(result.stdout.split('\n').length, 6);
  assert.doesNotMatch(result.stdout, /^forged/m);
  assert.match(result.stdout, /safe\\u\{a\}forged\\u\{1b\}\[31mred\\u\{1b\}\[0m/);
  assert.match(result.stdout, /\[tool\\u\{1b\}\[2J\\u\{202e\}hidden\]/);
});

test('CLI account context returns a minimal account projection with normalized request outcome', () => {
  const result = runCli(['account', 'context', '--json']);
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.deepEqual(output.account, {
    name: 'CLI account',
    plan: { plan_id: 'starter', display_name: 'Starter', monthly_quota: 100, burst_rpm: 10 },
    billing: { subscription_status: 'active', current_period_end: '2026-11-01' },
    api_key_count: 2,
    is_admin: false,
  });
  assert.equal(output.interaction.status_class, 'successful');
  assert.equal(output.interaction.request_id, 'cli-request-id');
  assert.equal(JSON.stringify(output).includes('tenant-private'), false);
  assert.equal(JSON.stringify(output).includes('private-graph'), false);
  assert.equal(JSON.stringify(output).includes('private@example.test'), false);
  assert.equal(JSON.stringify(output).includes('cus_private'), false);
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/me redirect=error/);
  assert.match(result.stderr, /surface=cli/);
});

test('CLI usage summary returns only the Access Kit dimension for the current billing period', () => {
  const result = runCli(['usage', 'summary', '--json']);
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.deepEqual(output.usage, {
    access_interaction_count: 7,
    billing_period_start: '2026-10-01T00:00:00Z',
    billing_period_end: '2026-11-01T00:00:00Z',
    status: 'available',
  });
  assert.equal(output.request_id, 'cli-request-id');
  assert.equal(output.interaction.status_class, 'successful');
  assert.doesNotMatch(result.stdout, /tenant-private|profile_query|private-meter-id/);
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/billing\/usage\/summary redirect=error surface=cli/);
});

test('CLI auth context works with an externally supplied human session token', () => {
  const result = runCli(['auth', 'context', '--json'], {
    AETHER_API_KEY: '',
    AETHER_SESSION_TOKEN: 'sess_cli_test_secret',
  });
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.equal(output.account.name, 'CLI account');
  assert.equal(output.interaction.status_class, 'successful');
  assert.doesNotMatch(`${result.stdout}${result.stderr}`, /sess_cli_test_secret|tenant-private|private-graph/);
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/me redirect=error/);
});

test('CLI auth sessions list and revoke use the existing session APIs with bounded output', () => {
  const env = { AETHER_API_KEY: '', AETHER_SESSION_TOKEN: 'sess_cli_test_secret' };
  const listed = runCli(['auth', 'sessions', 'list', '--limit', '10', '--json'], env);
  assert.equal(listed.status, 0, listed.stderr);
  const listOutput = JSON.parse(listed.stdout);
  assert.deepEqual(listOutput.sessions, [{
    session_id: 'session-cli',
    status: 'active',
    credential_class: 'human_session',
    idle_expires_at: '2026-10-11T18:00:00Z',
    absolute_expires_at: '2026-10-12T00:00:00Z',
  }]);
  assert.equal(listOutput.interaction.operation, 'auth');
  assert.equal(listOutput.request_id, 'cli-request-id');
  assert.doesNotMatch(`${listed.stdout}${listed.stderr}`, /sess_cli_test_secret|tenant-private|private-user|private-hash|private-metadata/);
  assert.match(listed.stderr, /MOCK_FETCH GET \/v1\/me\/sessions\?limit=10&offset=0 redirect=error/);

  const revoked = runCli(['auth', 'sessions', 'revoke', 'session-cli', '--json'], env);
  assert.equal(revoked.status, 0, revoked.stderr);
  const revokeOutput = JSON.parse(revoked.stdout);
  assert.deepEqual(revokeOutput, {
    revoked: true,
    session_id: 'session-cli',
    request_id: 'cli-request-id',
    api_request_id: 'api-envelope-id',
    interaction: {
      version: '1',
      operation: 'auth',
      status_class: 'successful',
      request_id: 'cli-request-id',
      api_request_id: 'api-envelope-id',
      http_status: 200,
      references: {},
    },
  });
  assert.match(revoked.stderr, /MOCK_FETCH DELETE \/v1\/me\/sessions\/session-cli redirect=error/);
  assert.doesNotMatch(`${revoked.stdout}${revoked.stderr}`, /sess_cli_test_secret/);
});

test('CLI observe returns server decisions, reference fields, and the shared interaction envelope', () => {
  const result = runCli([
    'ingest', 'onboarding_step_completed', '--event-id', 'evt-cli', '--session-id', 'sess-cli',
    '--anonymous-id', 'anon-cli', '--sequence', '0', '--json',
  ], {
    AETHER_API_KEY: '',
    AETHER_PUBLISHABLE_KEY: 'pk_cli-test',
    AETHER_SITE_ID: 'site-cli',
  });
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.equal(output.accepted, 1);
  assert.equal(output.events[0].status, 'accepted');
  assert.equal(output.batchId, 'batch-cli');
  assert.equal(output.interaction.operation, 'observe');
  assert.equal(output.interaction.status_class, 'successful');
  assert.equal(output.interaction.references.batchId, 'batch-cli');
  assert.match(result.stderr, /MOCK_FETCH POST \/v1\/batch redirect=error/);
});

test('aether --version, -V and version print the package version', async () => {
  const { readFileSync } = await import('node:fs');
  const expected = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8')).version;
  for (const args of [['--version'], ['-V'], ['version']]) {
    const result = runCli(args);
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout.trim(), expected);
  }
  const json = runCli(['version', '--json']);
  assert.equal(json.status, 0, json.stderr);
  assert.deepEqual(JSON.parse(json.stdout), { version: expected });
});

test('CLI access find ranks offered operations locally without calling the API', () => {
  const result = runCli(['access', 'find', 'task', 'chain', '--json']);
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.equal(output.query, 'task chain');
  assert.equal(output.results[0].id, 'attribution.task_chain');
  assert.equal(output.results[0].cli, 'aether attribution chain');
  assert.doesNotMatch(result.stderr, /MOCK_FETCH/);

  const text = runCli(['access', 'find', 'source', 'health']);
  assert.equal(text.status, 0, text.stderr);
  assert.match(text.stdout, /governed\.sources/);

  const rejected = runCli(['access', 'find', 'x']);
  assert.notEqual(rejected.status, 0);
  assert.match(rejected.stderr, /needs a query of 2 to 200 characters/);
  assert.doesNotMatch(rejected.stderr, /too_small/);
});

test('CLI ads sources prints the masked projection through the overview route', () => {
  const result = runCli(['ads', 'sources', '--json'], { ACCESS_KIT_MOCK_MODE: 'ads-sources' });
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.equal(output.operation_id, 'ads.sources');
  assert.equal(output.data.items[0].account, '••••4321');
  assert.equal(JSON.stringify(output).includes('conn-cli-secret'), false);
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/campaign-sources\/overview /);
  assert.notEqual(runCli(['ads', 'sources', 'extra']).status, 0);
});

test('CLI campaigns list maps flags to the bounded campaign list query', () => {
  const result = runCli(['campaigns', 'list', '--limit', '10', '--status', 'active', '--json'],
    { ACCESS_KIT_MOCK_MODE: 'campaigns-list' });
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.equal(output.operation_id, 'campaigns.list');
  assert.equal(output.data.campaigns[0].campaign_id, 'cmp-cli');
  assert.equal(output.data.next_cursor, null);
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/campaigns\?limit=10&status=active /);
  assert.notEqual(runCli(['campaigns', 'show', 'cmp-1', '--slots', 'attribution']).status, 0);
});

test('CLI visibility gaps needs --set-id and reports a disabled workspace on stderr', () => {
  assert.notEqual(runCli(['visibility', 'gaps']).status, 0);
  const result = runCli(['visibility', 'gaps', '--set-id', 'qs-1', '--json'], { ACCESS_KIT_MOCK_MODE: 'visibility-off' });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /MOCK_FETCH GET \/v1\/ai-visibility\/gaps\?set_id=qs-1 /);
  assert.match(result.stderr, /not enabled for this workspace/);
  assert.equal(`${result.stdout}${result.stderr}`.includes('cli-test-secret'), false);
});
