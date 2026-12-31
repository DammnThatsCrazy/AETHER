import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { mapFinancialPage, type FinancialFeed } from '../../../packages/sdk/server/src/index';

// packages/sdk/python/aether_agentic/test_mcp_feed.py checks the same file.
const { base, cases } = JSON.parse(readFileSync(
  resolve(__dirname, '../../fixtures/sdk/financial-feed-parity.json'), 'utf8'));

describe('financial feed mapping matches the Python SDK', () => {
  it.each(cases)('$name', ({ feed, row, expected }: any) => {
    const map = () => mapFinancialPage({ ...base.feed, ...feed } as FinancialFeed,
      { rows: [{ ...base.row, ...row }] }, { tenantId: 'test', subjects: base.subjects });
    if (expected) expect(map()).toEqual([expected]);
    else expect(map).toThrow();
  });
});
