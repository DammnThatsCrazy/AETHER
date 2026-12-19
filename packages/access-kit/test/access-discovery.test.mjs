import assert from 'node:assert/strict';
import test from 'node:test';

import {
  listAccessOperations,
  listOfferedOperations,
  offeredToCaller,
  SERVER_PERMISSIONS,
} from '../src/access-operations.mjs';
import { registerAccessOperationTools } from '../src/access-operation-tools.mjs';

const keyEnv = { AETHER_API_KEY: 'ak_test' };
const delegatedEnv = { AETHER_MCP_OAUTH_TOKEN: 'delegated.token' };

test('the server permissions the kit can declare include campaign and analytics reads', () => {
  assert.deepEqual([...SERVER_PERMISSIONS], ['read', 'agent:manage', 'agent_behavior', 'campaign:read', 'analytics']);
});

test('a delegated caller is offered only read operations not marked delegated: false', () => {
  for (const permission of SERVER_PERMISSIONS) {
    const descriptor = { required_server_permission: permission, delegated: true };
    assert.equal(offeredToCaller(descriptor, keyEnv), true);
    assert.equal(offeredToCaller(descriptor, delegatedEnv), permission === 'read');
  }
  assert.equal(offeredToCaller({ required_server_permission: 'read', delegated: false }, delegatedEnv), false);
  assert.equal(offeredToCaller({ required_server_permission: 'read', delegated: false }, keyEnv), true);
});

test('listOfferedOperations filters the catalog for delegated callers only', () => {
  const all = listAccessOperations();
  assert.equal(listOfferedOperations(keyEnv).length, all.length);
  const delegated = listOfferedOperations(delegatedEnv);
  assert.ok(delegated.length < all.length);
  assert.ok(delegated.every((op) => op.required_server_permission === 'read' && op.delegated !== false));
});

import { accessFindInput, findAccessOperations, pageOfferedOperations } from '../src/access-find.mjs';

test('access find ranks the task-chain read first for "task chain"', () => {
  const { results } = findAccessOperations({ query: 'task chain' }, keyEnv);
  assert.equal(results[0].id, 'attribution.task_chain');
  assert.equal(results[0].mcp, 'attribution_task_chain');
  assert.equal(results[0].cli, 'aether attribution chain');
  assert.equal(results[0].required_server_permission, 'read');
  assert.equal(results[0].input_schema.type, 'object');
  assert.ok(results.length <= 5);
});

test('access find puts source health in the top three for "source health"', () => {
  const ids = findAccessOperations({ query: 'source health' }, keyEnv).results.slice(0, 3).map((r) => r.id);
  assert.ok(ids.includes('governed.sources'), ids.join(','));
});

test('access find never returns an operation the caller is not offered', () => {
  const key = findAccessOperations({ query: 'communications contacts messages' }, keyEnv).results;
  assert.ok(key.some((r) => r.id.startsWith('communications.')));
  const delegated = findAccessOperations({ query: 'communications contacts messages' }, delegatedEnv).results;
  assert.ok(delegated.every((r) => !r.id.startsWith('communications.')));
});

test('access find rejects empty, whitespace-only and oversized queries', () => {
  for (const query of ['', '   ', 'x', 'q'.repeat(201)]) {
    assert.equal(accessFindInput.safeParse({ query }).success, false, JSON.stringify(query));
  }
  assert.equal(accessFindInput.safeParse({ query: 'task', limit: 6 }).success, false);
  assert.equal(findAccessOperations({ query: 'zzzz qqqq' }, keyEnv).results.length, 0);
});

test('the operation list pages at most 50 and resumes from a tamper-checked cursor', () => {
  const all = listOfferedOperations(keyEnv).map((op) => op.id);
  const first = pageOfferedOperations({ limit: 10 }, keyEnv);
  assert.equal(first.operations.length, Math.min(10, all.length));
  const seen = [...first.operations.map((op) => op.id)];
  let cursor = first.next_cursor;
  while (cursor) {
    const page = pageOfferedOperations({ limit: 10, cursor }, keyEnv);
    seen.push(...page.operations.map((op) => op.id));
    cursor = page.next_cursor;
  }
  assert.deepEqual(seen, all);
  assert.ok(pageOfferedOperations({}, keyEnv).operations.length <= 50);
  assert.throws(() => pageOfferedOperations({ limit: 10, cursor: `${first.next_cursor}x` }, keyEnv));
  // A cursor minted for one caller class does not resume another's list.
  assert.throws(() => pageOfferedOperations({ limit: 10, cursor: first.next_cursor }, delegatedEnv));
});

function registeredTools(env) {
  const tools = new Map();
  registerAccessOperationTools({ registerTool: (name, config, handler) => tools.set(name, { config, handler }) }, env);
  return tools;
}

test('access_find is an MCP tool that returns ranked offered operations', async () => {
  const tools = registeredTools(keyEnv);
  const tool = tools.get('access_find');
  assert.ok(tool, 'access_find is registered');
  const result = await tool.handler({ query: 'task chain' });
  assert.equal(tool.config.outputSchema.safeParse(result.structuredContent).success, true);
  assert.equal(result.structuredContent.results[0].id, 'attribution.task_chain');
  assert.equal(tool.config.inputSchema.safeParse({ query: 'x' }).success, false);
});

test('access_operations_list pages with a next_cursor bound to the caller list', async () => {
  const tools = registeredTools(keyEnv);
  const tool = tools.get('access_operations_list');
  const first = await tool.handler({ limit: 3 });
  assert.equal(tool.config.outputSchema.safeParse(first.structuredContent).success, true);
  assert.equal(first.structuredContent.operations.length, 3);
  assert.equal(typeof first.structuredContent.next_cursor, 'string');
  const second = await tool.handler({ limit: 3, cursor: first.structuredContent.next_cursor });
  assert.notEqual(second.structuredContent.operations[0].id, first.structuredContent.operations[0].id);
  const bad = await tool.handler({ cursor: 'bogus' });
  assert.equal(bad.isError, true);
});
