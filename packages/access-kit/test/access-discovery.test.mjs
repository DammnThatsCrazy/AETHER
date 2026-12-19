import assert from 'node:assert/strict';
import test from 'node:test';

import {
  listAccessOperations,
  listOfferedOperations,
  offeredToCaller,
  SERVER_PERMISSIONS,
} from '../src/access-operations.mjs';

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
