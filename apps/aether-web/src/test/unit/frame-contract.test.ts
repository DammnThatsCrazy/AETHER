/**
 * The web frame contract check against the shared cases: real frames composed
 * by the server for every surface and subject (no violation), and hand-built
 * breaches of one guarantee each (exact codes). The Access Kit runs the same file.
 */
import { describe, expect, it } from 'vitest';
import shared from '../../../../../tests/fixtures/experience360/frame-contract-cases.json';
import { frameContractViolationCodes, type FrameContractRequest } from '@aether-app/features/experience-frame';

interface ContractCase {
  readonly name: string;
  readonly request: FrameContractRequest;
  readonly frame: unknown;
  readonly expect: readonly string[];
}

const cases = (shared as unknown as { cases: ContractCase[] }).cases;

describe('frame contract (shared cases)', () => {
  it('covers real frames of every surface and each breach', () => {
    expect(cases.filter(c => c.name.startsWith('server: ')).length).toBeGreaterThan(40);
    expect(cases.some(c => c.expect.length > 0)).toBe(true);
  });

  it.each(cases.map(c => [c.name, c] as const))('%s', (_name, c) => {
    expect(frameContractViolationCodes(c.frame, c.request)).toEqual(c.expect);
  });
});
