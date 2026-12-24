import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { AgentLeaderboard, leaderboardOf } from '.';

const agent = (name: string, more = {}) => ({
  agent: name, state: 'ranked', reason: null, rank: 1, share: 0.9, adjusted: 0.88, low: 0.7, high: 0.95, held: 22, followed_up: 24, compared: 24,
  accepted: 30, not_over: 6, unclear: 0, finished: 34, failed: 2, rejected: 1, no_verdict: 4, ...more,
});
const none = { state: 'not_ranked', rank: null, adjusted: null, low: null, high: null };
const BOARD = {
  window: { start: '2026-02-12T00:00:00Z', end: '2026-03-14T00:00:00Z' }, source_truncated: false, trust: 'reported_not_verified',
  needed: 20, days: 7, kinds_recorded: 2, began_earlier: 0,
  agents: [agent('support'), agent('billing', { adjusted: 0.8, low: 0.62, high: 0.91 }), agent('returns', { rank: 3, adjusted: 0.45, low: 0.27, high: 0.6, held: 11, share: 0.4583 }),
    agent('buyer', { ...none, reason: 'too_few', held: 3, followed_up: 4, share: 0.75 }), agent('idle', { ...none, reason: 'too_few', held: 0, followed_up: 0, share: null }),
    agent('lonely', { ...none, reason: 'nothing_to_compare' }), agent('foggy', { ...none, reason: 'unclear', held: 0, followed_up: 0, share: null, unclear: 25, rejected: 60 })],
  effort: { kinds: [{ kind: 'refund-request', works: 48, reviews: 48, rejected: 1, reopened: 15, reversed: 0, corrected: 2, asked_again: 3 },
    { kind: null, works: 300, reviews: 90, rejected: 0, reopened: 4, reversed: 1, corrected: 0, asked_again: 0 }] },
};
const SESSIONS = { trust: 'reported_not_verified', sessions: 5, more: false, asked_further: 2, further_requests: 6 };

let board: () => Response;
let sessions: () => Response;
let asked: URLSearchParams[];
const server = setupServer(
  http.get('http://localhost:8000/v1/choice360/leaderboard', ({ request }) => { asked.push(new URL(request.url).searchParams); return board(); }),
  http.get('http://localhost:8000/v1/choice360/leaderboard/sessions', () => sessions()),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  asked = [];
  queryCache.clear();
  board = () => HttpResponse.json(BOARD);
  sessions = () => HttpResponse.json(SESSIONS);
});

const open = (path = leaderboardOf()) => render(<MemoryRouter initialEntries={[path]}><AgentLeaderboard /></MemoryRouter>);
const rowsOf = async (name: string) => within(await screen.findByRole('table', { name })).getAllByRole('row').slice(1);

describe('the agent leaderboard', () => {
  it('ranks by work that held, shows each range, and lets agents share a rank', async () => {
    const { container } = open();
    const rows = await rowsOf('Ranked agents');
    expect(rows.map(row => within(row).getAllByRole('cell')[0]!.textContent)).toEqual(['1, shared', '1, shared', '3']);
    expect(rows[0]).toHaveTextContent('22 of 24');
    expect(rows[0]).toHaveTextContent('88%');
    expect(rows[0]).toHaveTextContent('70% to 95%');
    expect(container.querySelectorAll('[data-range]')).toHaveLength(3);
    expect(rows[0]).toHaveTextContent('Rejected: 1');
    expect(screen.getByText(/accepted and nobody took it back within 7 days/)).toBeInTheDocument();
  });

  it('does not rank an agent with too little work, and says how much it has', async () => {
    open();
    const rows = await rowsOf('Agents without a rank');
    expect(rows[0]).toHaveTextContent('3 of 4');
    expect(rows[0]).toHaveTextContent('Fewer than 20 pieces of accepted work whose 7 days are over');
    expect(rows[1]).toHaveTextContent('None yet');
    expect(rows[2]).toHaveTextContent('Too little of its work is of a kind that others did at least 20 times');
    expect(rows[3]).toHaveTextContent('Unclear for too much of its work');
    expect(rows[3]).toHaveTextContent('Unclear: 25');
    expect(rows[3]).toHaveTextContent('Rejected: 60');
  });

  it('counts what each kind of work returned to people, and never a time or a person', async () => {
    const { container } = open();
    const rows = await rowsOf('What came back to people');
    expect(rows[0]).toHaveTextContent('refund-request');
    expect(rows[0]).toHaveTextContent('15');
    expect(rows[1]).toHaveTextContent('Kind not recorded');
    expect(container.textContent).not.toMatch(/minutes|hours/);
  });

  it('keeps own sessions apart and says why they are not ranked', async () => {
    open();
    const own = await screen.findByRole('region', { name: 'Your imported sessions' });
    expect(await within(own).findByText(/2 of 5 sessions/)).toHaveTextContent('6 more requests');
    expect(own).toHaveTextContent('do not say whether the work was accepted');
    expect(own).toHaveTextContent('Sessions that were not imported cannot be counted');
  });

  it('says that other sessions cannot be counted when none is imported, and never rounds up to all', async () => {
    sessions = () => HttpResponse.json({ ...SESSIONS, sessions: 0 });
    board = () => HttpResponse.json({ ...BOARD, agents: [agent('near', { adjusted: 0.996, high: 0.999, low: 0.002 }), agent('all', { adjusted: 1, high: 1 })] });
    open();
    const own = await screen.findByRole('region', { name: 'Your imported sessions' });
    expect(await within(own).findByText(/Sessions that were not imported cannot be counted/)).toBeInTheDocument();
    const rows = await rowsOf('Ranked agents');
    expect(rows[0]).toHaveTextContent('99%1% to 99%');
    expect(rows[1]).toHaveTextContent('100%');
  });

  it('says so when nobody can be ranked, when nothing is there, and when it may not be seen', async () => {
    board = () => HttpResponse.json({ ...BOARD, agents: BOARD.agents.slice(3) });
    const { unmount } = open();
    expect(await screen.findByText(/No agent can be ranked yet/)).toBeInTheDocument();
    unmount(); queryCache.clear();
    board = () => HttpResponse.json({ ...BOARD, window: { start: null, end: null }, agents: [], effort: { kinds: [] } });
    const empty = open();
    expect(await screen.findByText('No finished work in this period')).toBeInTheDocument();
    empty.unmount(); queryCache.clear();
    board = () => HttpResponse.json({}, { status: 403 });
    open();
    expect(await screen.findByText('Nothing here for this account')).toBeInTheDocument();
  });

  it('offers to try again after a failure, and passes the period on', async () => {
    board = () => HttpResponse.json({}, { status: 503 });
    open(`${leaderboardOf()}&from=2026-03-01T00:00:00Z`);
    expect(await screen.findByText('The leaderboard could not be loaded', {}, { timeout: 5000 })).toBeInTheDocument();
    expect(asked[0]!.get('from')).toBe('2026-03-01T00:00:00Z');
    expect(asked[0]!.has('view')).toBe(false);
  });

  it('says how much work began too early to be counted', async () => {
    board = () => HttpResponse.json({ ...BOARD, began_earlier: 3 });
    open();
    expect(await screen.findByText(/3 pieces of work that ended or came back in this period/)).toBeVisible();
  });
});
