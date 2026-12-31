import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { AccessApiError, getAgentBehavior, getAgentDecision } from '../src/api.mjs';
import {
  accessOperationIds,
  getAccessOperation,
  invokeAccessOperation,
  listAccessOperations,
} from '../src/access-operations.mjs';
import { registerAgentBehaviorTools } from '../src/agent-behavior-tools.mjs';
import { registerAccessOperationTools } from '../src/access-operation-tools.mjs';

const readEnv = {
  AETHER_API_KEY: 'read-key-for-tests',
  AETHER_API_URL: 'https://api.example.test',
};

function jsonResponse(payload, { status = 200, headers = {} } = {}) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'content-type': 'application/json', ...headers },
  });
}

function captureFetch(t, payload, options) {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: new URL(url), init });
    return jsonResponse(payload, options);
  };
  return calls;
}

const behavior = {
  agent_ref: 'agent/1', read_model_version: '1', model: {}, source_truncated: true,
  sections: { behavior: { state: 'partial', data: { evidence: ['evt-1'] } } },
};

test('operation table keeps read as the default and declares agent:manage only for behavior reads', () => {
  assert.deepEqual(accessOperationIds, [
    'financial.footprint', 'financial.relationships', 'financial.wallet', 'financial.trace', 'financial.compare',
    'financial.delegation', 'financial.market', 'financial.gaps', 'financial.outcome', 'financial.cost',
    'financial.exposure', 'financial.reconcile',
    'financial.portfolio', 'financial.liquidation', 'financial.lifecycle', 'financial.profitability',
    'financial.capital', 'financial.control', 'financial.replay', 'financial.anomalies', 'financial.propagation',
    'financial.completeness',
    'account.context', 'entities.list', 'entities.get', 'entities.neighborhood',
    'agent_access.observed.list', 'agent_access.observed.overview', 'agent_access.observed.get',
    'agents.behavior', 'agents.decision', 'agents.choices', 'agents.work', 'experience360.frame.get',
    'profile360.get', 'profile360.slot.get', 'profile360.evidence.get', 'profile360.search',
    'records.entity.get', 'records.relationship.get',
    'governed.sources', 'governed.connection', 'governed.coverage', 'governed.lineage',
    'governed.graph_changes',
    'attribution.timeline', 'attribution.task_chain', 'attribution.findings', 'attribution.finding',
    'origins.explain', 'origins.coverage',
    'communications.observations', 'communications.observation', 'communications.message',
    'communications.contacts', 'communications.run', 'communications.analysis', 'communications.interpretations',
    'usage.summary',
    'ads.sources', 'campaigns.list', 'campaigns.show', 'campaigns.web3', 'campaigns.web3_finance', 'visibility.overview', 'visibility.gaps',
    'executions.explain', 'devices.list',
    'attribution.explain_conversion', 'attribution.conversions', 'attribution.campaign_graph', 'attribution.coverage',
    'trading.activity', 'trading.agent', 'trading.reconciliation', 'trading.coverage', 'trading.platforms', 'trading.classify',
  ]);
  const campaignReads = new Set(['ads.sources', 'attribution.explain_conversion', 'attribution.conversions',
    'attribution.campaign_graph', 'attribution.coverage', 'campaigns.web3', 'campaigns.web3_finance']);
  const permissions = Object.fromEntries(listAccessOperations()
    .map(({ id, required_server_permission }) => [id, required_server_permission]));
  for (const id of accessOperationIds) {
    const expected = id.startsWith('agents.') ? 'agent:manage'
      : id.startsWith('communications.') ? 'agent_behavior'
        : campaignReads.has(id) ? 'campaign:read'
          : id.startsWith('visibility.') ? 'analytics' : 'read';
    assert.equal(permissions[id], expected, id);
  }
  assert.deepEqual(getAccessOperation('agents.behavior'), {
    id: 'agents.behavior',
    description: getAccessOperation('agents.behavior').description,
    operation: 'query',
    required_server_permission: 'agent:manage',
    api: 'GET /v1/agent/agents/{agent_ref}/behavior',
    owner: 'agent_behavior',
    cli: 'aether agents behavior show',
    mcp: 'agents_behavior',
    delegated: true,
    mcp_invoke: 'access_invoke_read',
    authorization: 'server_decides_per_request',
  });
  const decision = getAccessOperation('agents.decision');
  assert.equal(decision.api, 'GET /v1/agent/agents/{agent_ref}/decisions/{decision_id}');
  assert.equal(decision.owner, 'agent_behavior');
  assert.equal(decision.mcp, 'agents_decision');
});

test('access_operations_list output schema accepts the agent:manage descriptors', async () => {
  const tools = new Map();
  registerAccessOperationTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) },
    readEnv);
  const tool = tools.get('access_operations_list');
  const result = await tool.handler({});
  assert.equal(tool.config.outputSchema.safeParse(result.structuredContent).success, true);
  assert.equal(tool.config.outputSchema.safeParse({
    catalog_kind: 'adapter_supported_operations',
    operations: [{ ...getAccessOperation('agents.behavior'), required_server_permission: 'admin' }],
  }).success, false);
});

test('behavior inputs are strict and bounded before any request', async (t) => {
  const calls = captureFetch(t, { data: behavior });
  await assert.rejects(invokeAccessOperation('agents.behavior', {}, readEnv), /Invalid input/);
  await assert.rejects(invokeAccessOperation('agents.behavior', { agent_ref: 'x'.repeat(257) }, readEnv),
    /Invalid input/);
  await assert.rejects(invokeAccessOperation('agents.behavior', {
    agent_ref: 'agent-1', tenant_id: 'tenant-override',
  }, readEnv), /Invalid input/);
  await assert.rejects(invokeAccessOperation('agents.decision', { agent_ref: 'agent-1' }, readEnv),
    /Invalid input/);
  await assert.rejects(getAgentDecision('agent-1', ' ', readEnv), /Decision IDs must contain/);
  assert.equal(calls.length, 0);
});

test('getAgentBehavior encodes the agent ref and passes the evidence-qualified model through', async (t) => {
  const calls = captureFetch(t, { data: behavior, meta: { request_id: 'api-id' } },
    { headers: { 'x-request-id': 'req-id' } });
  const result = await invokeAccessOperation('agents.behavior', { agent_ref: 'agent/1' }, readEnv);
  assert.equal(calls[0].url.pathname, '/v1/agent/agents/agent%2F1/behavior');
  assert.equal(calls[0].init.method, 'GET');
  assert.equal(calls[0].init.redirect, 'error');
  assert.deepEqual(result.data, behavior);
  assert.equal(result.requestId, 'req-id');
  assert.equal(result.responseRequestId, 'api-id');
  assert.equal(result.interaction.operation, 'query');
  assert.equal(result.interaction.status_class, 'successful');
});

test('getAgentBehavior accepts the explicit unavailable shape and rejects a mismatched agent', async (t) => {
  captureFetch(t, { data: { agent_ref: 'agent-1', source_status: 'unavailable', sections: null } });
  const unavailable = await getAgentBehavior('agent-1', readEnv);
  assert.equal(unavailable.data.source_status, 'unavailable');
  await assert.rejects(getAgentBehavior('agent-2', readEnv), (error) => (
    error instanceof AccessApiError && /unexpected agent behavior/.test(error.message)
    && error.interaction.status_class === 'failed'
  ));
});

test('getAgentDecision rejects a decision owned by another agent', async (t) => {
  const calls = captureFetch(t, { data: {
    envelope: { decision_id: 'dec-1', decision_actor: { value: 'agent-other' } },
  } });
  await assert.rejects(getAgentDecision('agent-1', 'dec-1', readEnv), /unexpected agent decision/);
  assert.equal(calls[0].url.pathname, '/v1/agent/agents/agent-1/decisions/dec-1');
});

test('permission denials keep API status, code, and the denied interaction outcome', async (t) => {
  captureFetch(t, { error: { code: 'permission_denied' } }, { status: 403 });
  await assert.rejects(getAgentBehavior('agent-1', readEnv), (error) => (
    error instanceof AccessApiError && error.status === 403 && error.code === 'permission_denied'
    && error.interaction.status_class === 'denied'
  ));
});

test('MCP behavior tools are read-only, strict, and return request IDs', async () => {
  const tools = new Map();
  const interaction = { version: '1', operation: 'query', status_class: 'successful', request_id: 'r',
    http_status: 200, references: {} };
  registerAgentBehaviorTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, {
    behavior: async () => ({ data: behavior, requestId: 'r', interaction }),
    decision: async () => ({ data: { envelope: { decision_id: 'd' } }, requestId: 'r', interaction }),
  });
  for (const name of ['agents_behavior', 'agents_decision']) {
    const tool = tools.get(name);
    assert.equal(tool.config.annotations.readOnlyHint, true);
    assert.equal(tool.config.inputSchema.safeParse({ agent_ref: 'a', decision_id: 'd', tenant_id: 't' })
      .success, false);
  }
  const result = await tools.get('agents_behavior').handler({ agent_ref: 'agent/1' });
  assert.deepEqual(result.structuredContent.behavior, behavior);
  assert.equal(tools.get('agents_behavior').config.outputSchema.safeParse(result.structuredContent).success, true);
  const decided = await tools.get('agents_decision').handler({ agent_ref: 'a', decision_id: 'd' });
  assert.equal(decided.structuredContent.decision.envelope.decision_id, 'd');
});

const choices = {
  window: { start: null, end: null }, source_truncated: false, trust: 'reported_not_verified', decisions: 0,
};

test('agent choices read one pattern, narrow only selection, and check the envelope', async (t) => {
  const calls = captureFetch(t, { data: choices });
  const result = await invokeAccessOperation('agents.choices', { about: 'selection', option: 'a b', from: '2026-12-01T00:00:00Z' }, readEnv);
  assert.equal(calls[0].url.pathname, '/v1/choice360/patterns/selection');
  assert.deepEqual(Object.fromEntries(calls[0].url.searchParams), { option: 'a b', from: '2026-12-01T00:00:00Z' });
  assert.equal(calls[0].init.method, 'GET');
  assert.deepEqual(result.data, choices);
  for (const input of [{}, { about: 'people' }, { about: 'corrections', agent: 'a' }, { about: 'selection', from: 'yesterday' },
    { about: 'selection', tenant_id: 't' }, { about: 'selection', used: 'glm' },
    { about: 'selection', after: 'x' }, { about: 'commitments', agent: 'x' }, { about: 'assignments', option: 'x' }]) {
    await assert.rejects(invokeAccessOperation('agents.choices', input, readEnv), Error, JSON.stringify(input));
  }
  assert.equal(calls.length, 1);
  captureFetch(t, { data: { decisions: 1 } });
  await assert.rejects(invokeAccessOperation('agents.choices', { about: 'selection' }, readEnv), /unexpected agent choices/);
});

test('the MCP choices tool passes the same strict input on and hides nothing that was withheld', async () => {
  const tools = new Map();
  const asked = [];
  registerAgentBehaviorTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, {
    choices: async (input) => {
      asked.push(input);
      return { data: choices, requestId: 'r', interaction: { version: '1', operation: 'query', status_class: 'successful', request_id: 'r', http_status: 200, references: {} } };
    },
  });
  const tool = tools.get('agents_choices');
  assert.equal(tool.config.annotations.readOnlyHint, true);
  assert.equal(tool.config.inputSchema.safeParse({ about: 'commitments', option: 'x' }).success, false);
  const result = await tool.handler({ about: 'commitments' });
  assert.deepEqual(asked, [{ about: 'commitments' }]);
  assert.deepEqual(result.structuredContent.choices, choices);
  assert.equal(tool.config.outputSchema.safeParse(result.structuredContent).success, true);
});

const cliPath = fileURLToPath(new URL('../bin/aether.js', import.meta.url));
const preloadPath = fileURLToPath(new URL('./mock-fetch.mjs', import.meta.url));

function runCli(args) {
  return spawnSync(process.execPath, ['--import', preloadPath, cliPath, ...args], {
    encoding: 'utf8',
    env: {
      ...process.env,
      AETHER_API_KEY: 'cli-test-secret',
      AETHER_API_URL: 'https://api.example.test',
      ACCESS_KIT_MOCK_TRACE: '1',
    },
  });
}

test('CLI agents behavior and decisions show call the owning routes', () => {
  const shown = runCli(['agents', 'behavior', 'show', 'agent-cli', '--json']);
  assert.equal(shown.status, 0, shown.stderr);
  const output = JSON.parse(shown.stdout);
  assert.equal(output.agent_ref, 'agent-cli');
  assert.equal(output.request_id, 'cli-request-id');
  assert.match(shown.stderr, /MOCK_FETCH GET \/v1\/agent\/agents\/agent-cli\/behavior redirect=error/);

  const decision = runCli(['agents', 'decisions', 'show', 'agent-cli', 'dec-cli', '--json']);
  assert.equal(decision.status, 0, decision.stderr);
  assert.equal(JSON.parse(decision.stdout).envelope.decision_id, 'dec-cli');

  const extra = runCli(['agents', 'behavior', 'show', 'agent-cli', 'extra', '--json']);
  assert.equal(extra.status, 1);
  assert.doesNotMatch(extra.stderr, /MOCK_FETCH/);
});

test('CLI agents choices show passes its options on and refuses others', () => {
  const shown = runCli(['agents', 'choices', 'show', 'selection', '--option', 'relay', '--json']);
  assert.equal(shown.status, 0, shown.stderr);
  assert.equal(JSON.parse(shown.stdout).option, 'relay');
  for (const args of [['corrections', '--option', 'relay'], ['selection', '--limit', '3'], ['people'], []]) {
    const refused = runCli(['agents', 'choices', 'show', ...args, '--json']);
    assert.equal(refused.status, 1);
    assert.doesNotMatch(refused.stderr, /MOCK_FETCH/);
  }
});

const work = { found_by: { by: 'payment', ref: 'pi 1' }, state: 'ambiguous', runs: [{ run_id: 'r1' }, { run_id: 'r2' }], gaps: [], next_before: null };

test('one payment gives the same runs through the operation, the Node client, MCP and the CLI', async (t) => {
  const calls = captureFetch(t, { data: work });
  const result = await invokeAccessOperation('agents.work', { by: 'payment', ref: 'pi 1' }, readEnv);
  assert.equal(calls[0].url.pathname, '/v1/agent/agents/work');
  assert.deepEqual(Object.fromEntries(calls[0].url.searchParams), { by: 'payment', ref: 'pi 1' });
  assert.deepEqual(result.data, work);

  const tools = new Map();
  registerAgentBehaviorTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, {
    work: (input) => invokeAccessOperation('agents.work', input, readEnv),
  });
  const answer = await tools.get('agents_work').handler({ by: 'payment', ref: 'pi 1' });
  assert.deepEqual(answer.structuredContent.work, result.data);
  assert.equal(tools.get('agents_work').config.annotations.readOnlyHint, true);

  const sent = calls.length;
  for (const input of [{}, { by: 'name', ref: 'x' }, { by: 'run', ref: 'x', version: '2' }, { by: 'run', ref: ' ' }, { by: 'run', ref: 'x', tenant_id: 't' }]) {
    await assert.rejects(invokeAccessOperation('agents.work', input, readEnv), Error, JSON.stringify(input));
  }
  assert.equal(calls.length, sent);
  await assert.rejects(invokeAccessOperation('agents.work', { by: 'payment', ref: 'another' }, readEnv), /unexpected agent work/);

  const shown = runCli(['agents', 'work', 'find', 'model', 'm-1', '--model-version', '2', '--json']);
  assert.equal(shown.status, 0, shown.stderr);
  assert.deepEqual(JSON.parse(shown.stdout).found_by, { by: 'model', ref: 'm-1', version: '2' });
  for (const args of [['payment'], ['run', 'x', '--model-version', '2'], ['person', 'sam', '--option', 'x']]) {
    const refused = runCli(['agents', 'work', 'find', ...args, '--json']);
    assert.equal(refused.status, 1);
    assert.doesNotMatch(refused.stderr, /MOCK_FETCH/);
  }
});

test('shared dependencies can be searched by name and version', async (t) => {
  const calls = captureFetch(t, { data: choices });
  await invokeAccessOperation('agents.choices', { about: 'dependencies', used: 'glm-5 0711' }, readEnv);
  assert.deepEqual(Object.fromEntries(calls[0].url.searchParams), { used: 'glm-5 0711' });
  await invokeAccessOperation('agents.choices', { about: 'assignments', agent: 'bot', after: 'c1' }, readEnv);
  assert.deepEqual(Object.fromEntries(calls[1].url.searchParams), { agent: 'bot', after: 'c1' });
});
