import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { CATALOG_PATH, LLMS_PATH, TS_PATH, render } from '../scripts/generate-agent-catalog.mjs';

test('the committed agent catalog and llms.txt match the live MCP server', async () => {
  const fresh = await render();
  assert.equal(readFileSync(CATALOG_PATH, 'utf8'), fresh.catalog,
    'stale: run node packages/access-kit/scripts/generate-agent-catalog.mjs');
  assert.equal(readFileSync(LLMS_PATH, 'utf8'), fresh.llms,
    'stale: run node packages/access-kit/scripts/generate-agent-catalog.mjs');
  assert.equal(readFileSync(TS_PATH, 'utf8'), fresh.ts,
    'stale: run node packages/access-kit/scripts/generate-agent-catalog.mjs');
});

test('the catalog lists every advertised tool once and never claims an unavailable transport is live', async () => {
  const catalog = JSON.parse((await render()).catalog);
  const names = catalog.tools.map((tool) => tool.name);
  assert.equal(new Set(names).size, names.length);
  for (const caller of catalog.caller_classes) for (const tool of caller.tools) assert.ok(names.includes(tool));
  assert.ok(!catalog.caller_classes.find((c) => c.id === 'delegated_oauth').tools.includes('observe'));
  assert.notEqual(catalog.transports.hosted_streamable_http.availability, undefined);
  assert.notEqual(catalog.transports.local_stdio.availability, 'live');
});
