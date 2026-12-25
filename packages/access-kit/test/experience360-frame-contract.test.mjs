// The frame contract check against the shared cases: real frames composed by
// the server for every surface and subject (no violation), and hand-built
// breaches of one guarantee each (exact codes). The web app runs the same file.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { frameContractViolationCodes, isFrameForRequest } from '../src/experience360.mjs';

const { cases } = JSON.parse(readFileSync(
  fileURLToPath(new URL('../../../tests/fixtures/experience360/frame-contract-cases.json', import.meta.url)), 'utf8'));

test('the shared cases cover real frames of every surface and each breach', () => {
  assert.ok(cases.filter((c) => c.name.startsWith('server: ')).length > 40);
  assert.ok(cases.some((c) => c.expect.length > 0));
});

for (const { name, request, frame, expect } of cases) {
  test(`frame contract: ${name}`, () => {
    assert.deepEqual(frameContractViolationCodes(frame, request), expect);
    assert.equal(isFrameForRequest(frame, request), expect.length === 0);
  });
}
