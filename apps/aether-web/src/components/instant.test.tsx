import { render } from '@testing-library/react';
import { TimeProvider } from '@aether/ui';
import { expect, it } from 'vitest';
import { Instant } from './instant';

const shown = (zone: string, at: string, dayOnly = false) => render(
  <TimeProvider preferences={{ mode: 'manual', manualTimeZone: zone, locale: 'en-US' }}><Instant at={at} dayOnly={dayOnly} /></TimeProvider>,
).container;

it('follows the clock the person chose, not the one of the browser', () => {
  expect(shown('Asia/Tokyo', '2026-11-05T20:00:00Z').textContent).toContain('Nov 6, 2026');
  expect(shown('America/New_York', '2026-11-05T20:00:00Z').textContent).toContain('Nov 5, 2026');
  expect(shown('Asia/Tokyo', '2026-11-05T20:00:00Z', true).textContent).toBe('Nov 6, 2026');
  expect(shown('Asia/Tokyo', '2026-11-05T20:00:00Z').querySelector('time')?.dateTime).toBe('2026-11-05T20:00:00Z');
});

it('shows a value that is no time instead of failing the page', () => {
  expect(shown('UTC', 'not recorded').textContent).toBe('not recorded');
});
