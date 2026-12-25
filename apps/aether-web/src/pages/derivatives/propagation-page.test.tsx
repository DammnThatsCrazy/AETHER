import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ThemeProvider, ToastProvider, queryCache } from '@aether/ui';

const propagation = vi.hoisted(() => ({ listRuns: vi.fn(), getRun: vi.fn(), run: vi.fn(), recompute: vi.fn(), relationship: vi.fn() }));
const experiments = vi.hoisted(() => ({ finished: vi.fn() }));
vi.mock('@aether-app/lib/api/endpoints', () => ({ api: { propagation, experiments } }));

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

beforeEach(() => {
  queryCache.clear();
  experiments.finished.mockReset().mockResolvedValue([]);
});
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

const diamond = {
  ...episode, adopters: ['ana', 'bob', 'cat', 'dee'].map((subject_id, i) => ({ subject_id, adopted_at: `2026-11-01T1${i}:00:00Z` })),
  exposed_by: [
    { subject_id: 'bob', parents: [parent('ana', 1, true)], parents_total: 1 }, { subject_id: 'cat', parents: [parent('ana', 1, true)], parents_total: 1 },
    { subject_id: 'dee', parents: [parent('cat', 1, true), parent('bob', 1, false)], parents_total: 2 }],
};

it('draws both routes to a member who could have seen two others', async () => {
  await open({ query: { window_end: '2026-11-02T00:00:00Z' }, episodes: [diamond] });
  const graph = await screen.findByRole('img', { name: /4 members .* 4 possible routes/ });
  const line = (route: string) => graph.querySelector(`[data-route="${route}"]`)!;
  expect(line('cat>dee').getAttribute('stroke-dasharray')).toBeNull();
  expect(line('bob>dee').getAttribute('stroke-dasharray')).toBe('4 4');
  // A route past somebody hangs lower than one between neighbours, so that the two do not lie on each other.
  const lowest = (route: string) => Number(line(route).getAttribute('d')!.match(/C\S+ (\S+)/)![1]);
  expect(lowest('ana>cat')).toBeGreaterThan(lowest('ana>bob') + 10);
  expect(Number(graph.getAttribute('height'))).toBeGreaterThan(lowest('ana>cat'));
});

it('compares one relationship over equal periods and claims no cause', async () => {
  propagation.relationship.mockResolvedValue({
    state: 'new', reach: { source: 3, recipient: 2, both: 1, together: 4 }, reasons: ['too_few_opportunities'],
    periods: [
      { name: 'before', opportunities: 10, responses: 1, response_rate: 0.1, opportunities_back: 0, responses_back: 0, others_seen: 0 },
      { name: 'during', opportunities: 2, responses: 1, response_rate: null, opportunities_back: 1, responses_back: 0, others_seen: 1 }],
  });
  await open({ query: { window_end: '2026-11-02T00:00:00Z' }, episodes: [diamond] });
  await userEvent.click(await screen.findByRole('button', { name: 'Compare dee after bob' }));
  const shown = within(await screen.findByRole('region', { name: 'Comparison' }));
  expect(shown.getByText('1 of 10 (10%)')).toBeTruthy();
  expect(shown.getByText('1 of 2')).toBeTruthy();
  expect(shown.getByText(/does not show that one entry caused.*too few first entries/)).toBeTruthy();
  expect(propagation.relationship).toHaveBeenCalledWith(expect.objectContaining({
    source: 'bob', recipient: 'dee', window_end: '2026-11-02T00:00:00.000Z', window_start: '2026-08-04T00:00:00.000Z' }));
});

it('names an effect only for a test that supports one', async () => {
  experiments.finished.mockResolvedValue([
    { experiment_id: 'e1', name: 'Invite', analysis: { claim: 'effect_in_this_test', blocked_by: [], difference: 0.3, interval_95: [0.1, 0.5] } },
    { experiment_id: 'e2', name: 'Badge', analysis: { claim: 'association_only', blocked_by: ['control_group_was_exposed'], difference: 0.2, interval_95: [0.1, 0.3] } }]);
  await open({ episodes: [] });
  expect(await screen.findByText('An effect in this test')).toBeTruthy();
  expect(screen.getByText('No effect shown: the control group met it too')).toBeTruthy();
  expect(screen.getByText('+30.0 (+10.0 to +50.0)')).toBeTruthy();
});

it('shows nothing of a run that used an account it may no longer read', async () => {
  propagation.listRuns.mockResolvedValue({ items: [{ run_id: 'pr_1', saved_at: '2026-11-01T12:00:00Z', query: {} }] });
  propagation.getRun.mockResolvedValue({ stale: true, stale_reasons: ['source_grant_revoked'], withheld: ['source_grant_revoked'], run: { run_id: 'pr_1', episodes: [], limitations: [] } });
  render(<ThemeProvider><ToastProvider><PropagationPage /></ToastProvider></ThemeProvider>);
  await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
  expect(await screen.findByText('This result is no longer shown')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Recompute' })).toBeTruthy();
});
