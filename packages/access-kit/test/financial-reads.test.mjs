import assert from 'node:assert/strict';
import test from 'node:test';
import { financialReads } from '../src/financial-reads.mjs';
import { getAccessOperation, invokeAccessOperation, listOfferedOperations } from '../src/access-operations.mjs';

test('all financial recipes validate before dispatch and stay off delegated OAuth', async t => {
  const env = { AETHER_API_KEY: 'test-only', AETHER_API_URL: 'https://api.example.test' };
  const delegated = listOfferedOperations({ AETHER_MCP_OAUTH_TOKEN: 'test' });
  const prev = globalThis.fetch;
  t.after(() => { globalThis.fetch = prev; });
  const sent = [];
  globalThis.fetch = async (url, init) => {
    assert.equal(new URL(url).pathname, '/v1/observability/mcp/intelligence');
    sent.push(JSON.parse(init.body));
    return Response.json({ state: 'unknown', reports: [] });
  };
  const subject = { kind: 'agent', id: 'agent-1' };
  assert.equal(financialReads.length, 22);
  for (const { id, mcp } of financialReads) {
    assert.equal(getAccessOperation(id).mcp, mcp);
    assert.ok(!delegated.some(op => op.id === id));
    await assert.rejects(invokeAccessOperation(id, { subject, tenant_id: 'foreign' }, env));
    const recipe = id.split('.')[1];
    const input = {
      subject: recipe === 'wallet' ? { kind: 'wallet', id: 'wallet-1' } : subject,
      ...(['trace', 'outcome'].includes(recipe) && { receipt: 'a'.repeat(32) }),
      ...(recipe === 'compare' && { compare_to: { kind: 'human', id: 'person' } }),
      ...(recipe === 'propagation' && { instrument: 'ETH', shock: '-12.5' }),
    };
    const result = await invokeAccessOperation(id, input, env);
    assert.equal(result.data.state, 'unknown');
    assert.deepEqual(sent.at(-1), { ...input, recipe });
  }
  assert.equal(sent.length, financialReads.length);
});

test('history cursors are bounded and separate from explicit lineage', () => {
  const subject = { kind: 'agent', id: 'agent-1' };
  for (const { id, input } of financialReads) {
    const value = { subject: id === 'financial.wallet' ? { kind: 'wallet', id: 'w' } : subject,
      ...(id === 'financial.propagation' && { instrument: 'ETH' }),
      ...(id === 'financial.compare' && { compare_to: { kind: 'human', id: 'u' } }),
      ...(['financial.trace', 'financial.outcome'].includes(id) && { receipt: 'a'.repeat(32) }) };
    assert.equal(input.safeParse({ ...value, cursor: 'next' }).success,
      !['financial.trace', 'financial.outcome'].includes(id));
    assert.equal(input.safeParse({ ...value, cursor: 'x'.repeat(1025) }).success, false);
  }
});

test('price changes are bounded and limited to the scenario reads', () => {
  const read = name => financialReads.find(op => op.id === 'financial.' + name).input;
  const subject = { kind: 'agent', id: 'agent-1' };
  assert.ok(read('liquidation').safeParse({ subject, shock: '-20' }).success);
  for (const shock of ['-101', '1001', '1e3', 'NaN', -20]) {
    assert.equal(read('liquidation').safeParse({ subject, shock }).success, false);
  }
  assert.equal(read('portfolio').safeParse({ subject, shock: '-20' }).success, false);
  assert.ok(read('propagation').safeParse({ subject, outage: 'kraken' }).success);
  assert.equal(read('propagation').safeParse({ subject, outage: 'a b' }).success, false);
  assert.equal(read('propagation').safeParse({ subject, outage: 'kraken', instrument: 'ETH' }).success, false);
  assert.equal(read('propagation').safeParse({ subject, outage: 'kraken', shock: '-5' }).success, false);
  assert.equal(read('capital').safeParse({ subject, outage: 'kraken' }).success, false);
  assert.equal(read('propagation').safeParse({ subject }).success, false);
  assert.ok(read('completeness').safeParse({}).success);
  assert.equal(read('capital').safeParse({}).success, false);
});
