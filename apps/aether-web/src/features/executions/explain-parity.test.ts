/**
 * Workstream E parity: the web schema accepts the API's real T14 output
 * (tests/fixtures/runtime/explain-v1.json, pinned by
 * services/api/tests/unit/test_execution_explain_parity.py).
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { explanationSchema } from './use-execution-explain';

const fixture = JSON.parse(
  readFileSync(resolve(__dirname, '../../../../../tests/fixtures/runtime/explain-v1.json'), 'utf8'),
);

describe('execution explain parity', () => {
  it('parses the shared T14 fixture', () => {
    const parsed = explanationSchema.parse(fixture);
    expect(parsed.attempts.map((a) => a.invocation_id)).toEqual(['inv-local', 'inv-cloud']);
    expect(parsed.cost_total).toBeNull();
    expect(parsed.total_state).toBe('partial');
    expect(parsed.attempts[1]!.grades.cost).toBe('observed');
  });
});
