import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ThemeProvider, ToastProvider, queryCache } from '@aether/ui';

const propagation = vi.hoisted(() => ({ listRuns: vi.fn(), getRun: vi.fn(), run: vi.fn(), recompute: vi.fn() }));
vi.mock('@aether-app/lib/api/endpoints', () => ({ api: { propagation } }));

import { PropagationPage } from './propagation-page';

const episode = {
  episode_id: 'pe_1', instrument_key: 'hyperliquid:mainnet:HYPE', side: 'long', seed_subject: 'ana',
  adopters: [{}, {}, {}, {}], metrics: { exposed_adopters: 3 }, classification: 'insufficient_data',
};
const parent = (from: string, exposures: number, on_path: boolean) => ({
  from_subject: from, exposures, on_path, channel: 'social', predicate: 'FOLLOWS', exposure_id: from, lag_seconds: 5400,
});

async function open(run: object) {
  propagation.listRuns.mockResolvedValue({ items: [{ run_id: 'pr_1', saved_at: '2026-11-01T12:00:00Z', query: {} }] });
  propagation.getRun.mockResolvedValue({ stale: false, stale_reasons: [], run: { run_id: 'pr_1', limitations: [], ...run } });
  render(<ThemeProvider><ToastProvider><PropagationPage /></ToastProvider></ThemeProvider>);
  await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
}

beforeEach(() => queryCache.clear());
afterEach(cleanup);

it('lists every member somebody could have followed, and marks the one the path uses', async () => {
  await open({ episodes: [{ ...episode, exposed_by: [
    { subject_id: 'dee', parents: [parent('cat', 3, true), parent('bob', 1, false)], parents_total: 14 }] }] });
  const list = within(await screen.findByRole('list', { name: 'Who each member could have followed' }));
  expect(list.getByText(/^cat/).textContent).toBe('cat, 1 h 30 min earlier, seen 3 times (nearest)');
  expect(list.getByText(/^bob/).textContent).toBe('bob, 1 h 30 min earlier');
  expect(list.getByText('and 12 more')).toBeTruthy();
  expect(screen.getByText(/could have seen.*not whom they followed/)).toBeTruthy();
});

it('says so when an older run did not list them', async () => {
  await open({ episodes: [episode] });
  expect(await screen.findByText('This run was made before possible sources were listed. Recompute it to see them.')).toBeTruthy();
});
