import { describe, expect, it } from 'vitest';
import { isRfc3339Instant } from './validation';

describe('isRfc3339Instant', () => {
  it.each([
    '2026-10-18T12:00:00Z',
    '2026-10-18T07:00:00-05:00',
    '2026-10-18T12:00:00.123456+00:00',
    '2024-02-29T00:00:00Z',
  ])('accepts %s', (value) => expect(isRfc3339Instant(value)).toBe(true));

  it.each([
    '2026-10-18 12:00:00',
    '2026-10-18T12:00Z',
    '2026-10-18T12:00:00',
    '2026-02-30T00:00:00Z',
    '2026-10-18T24:00:00Z',
    '2026-10-18T12:00:00+24:00',
    '',
    null,
    1_700_000_000_000,
  ])('rejects %s', (value) => expect(isRfc3339Instant(value)).toBe(false));
});
