import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { GhostMarket } from '.';

const ghost = (option: string, kind: string, more = {}) => ({
  decision_ref: 'd-1', agent: 'buyer', run: 'r-1', at: '2026-03-05T09:00:00Z', option, kind, reason: null, winner: 'brightforge', rule: null,
  evidence: ['e-1'], ...more,
});
const MARKET = {
  window: { start: '2026-02-07T00:00:00Z', end: '2026-03-09T00:00:00Z' }, source_truncated: false, trust: 'reported_not_verified', asked: null,
  decisions: { read: 5, settled: 4, not_settled: 1 }, agents: ['buyer', 'payer'], options_total: 2, ghosts_total: 3,
  options: [
    { name: 'brightforge', used: 4, passed_over: 0, blocked: 0, tried: 0 },
    { name: 'copperline', used: 0, passed_over: 1, blocked: 1, tried: 1 },
  ],
  ghosts: [
    ghost('copperline', 'blocked', { rule: { policy: 'preferred-supplier', codes: ['preferred_supplier_only'] } }),
    ghost('copperline', 'passed_over', { decision_ref: 'd-2', reason: 'cost' }),
    ghost('copperline', 'tried', { decision_ref: 'd-3', reason: 'failed', winner: null }),
  ],
  empty_ground: { failed: 1, no_result: 1, groups: [{ reason: null, failed: 1, no_result: 1, tasks: [
    { task: 't-9', agent: 'buyer', run: 'r-9', at: '2026-03-06T09:00:00Z', state: 'failed', options: ['copperline'], options_total: 1, decision_ref: 'd-9' },
    { task: 't-8', agent: 'payer', run: 'r-8', at: '2026-03-05T09:00:00Z', state: 'no_result', options: ['relaybox'], options_total: 7, decision_ref: 'd-8' }] }] },
};
const SESSIONS = {
  trust: 'reported_not_verified', sessions: 2, more: false, recorded: 1, claimed: 1, ghosts_total: 2,
  ghosts: [
    { decision_ref: `${'a'.repeat(32)}-4`, at: '2026-03-05T09:00:00Z', option: 'Bash: pytest', kind: 'tried', known: 'observed', winner: 'Bash: ls', reason: null },
    { decision_ref: `${'a'.repeat(32)}-4`, at: '2026-03-05T09:00:00Z', option: 'Grep', kind: 'passed_over', known: 'claimed', winner: 'Bash: ls', reason: 'slow' },
  ],
  gaps: [{ kind: 'call_without_result', count: 3 }],
};

let market: () => Response;
let sessions: () => Response;
let asked: URLSearchParams[];
const server = setupServer(
  http.get('http://localhost:8000/v1/choice360/ghosts', ({ request }) => { asked.push(new URL(request.url).searchParams); return market(); }),
  http.get('http://localhost:8000/v1/choice360/ghosts/sessions', () => sessions()),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  asked = [];
  queryCache.clear();
  market = () => HttpResponse.json(MARKET);
  sessions = () => HttpResponse.json(SESSIONS);
});


const open = (path = '/explore?view=ghosts') => render(<MemoryRouter initialEntries={[path]}><GhostMarket /></MemoryRouter>);
const rowsOf = async (name: string) => within(await screen.findByRole('table', { name })).getAllByRole('row').slice(1);
const wide = (row: HTMLElement) => within(row).getAllByRole('cell').filter(cell => !cell.querySelector('dl'))
  .map(cell => (cell.querySelector('a') ?? cell).textContent);

describe('Ghost Market', () => {
  it('counts what was used and what was not, and names the window', async () => {
    open();
    const rows = await rowsOf('Options');
    expect(rows.map(wide)).toEqual([['brightforge', 'Used: 4', '4', '0', '0', '0'], ['copperline', 'Passed over: 1Blocked by a rule: 1Tried: 1', '0', '1', '1', '1']]);
    expect(within(rows[1]!).getAllByRole('cell')[1]!.querySelectorAll('[data-part]')).toHaveLength(3);
    expect(rows[0]!.querySelector('[data-part]')).toHaveAttribute('data-part', 'used');
    expect(screen.getByText(/5 decisions/)).toHaveTextContent('5 decisions with a recorded option, 1 of them not settled');
    expect(screen.getByText(/reported by the agents/i)).toBeVisible();
  });

  it('replays without a rule over the same period', async () => {
    open('/explore?view=ghosts&from=2026-03-01T00%3A00%3A00Z');
    expect((await screen.findAllByRole('link', { name: 'Replay without this rule' }))[0]).toHaveAttribute('href', expect.stringContaining('from=2026-03-01T00%3A00%3A00Z'));
  });

  it('shows each dropped option beside the one that was used, with its reason', async () => {
    open();
    const rows = await rowsOf('Options that were not used');
    expect(rows[0]).toHaveTextContent('Blocked by the rule preferred-supplier: preferred supplier only');
    expect(within(rows[0]!).getAllByRole('link', { name: 'Replay without this rule' })[0]).toHaveAttribute('href', '/explore?view=worlds&change=rule&rule=preferred-supplier');
    expect(rows[1]).toHaveTextContent('Passed over: too costly');
    expect(rows[2]).toHaveTextContent('Tried: it failed');
    expect(rows[2]).toHaveTextContent('None');
    expect(within(rows[0]!).getAllByRole('link')[0]).toHaveAttribute('href', '/choice360/d-1?agent=buyer&run=r-1');
  });

  it('says so when a reason is not recorded', async () => {
    market = () => HttpResponse.json({ ...MARKET, ghosts: [ghost('copperline', 'passed_over')], ghosts_total: 1 });
    open();
    expect((await rowsOf('Options that were not used'))[0]).toHaveTextContent('Passed over: reason unknown');
  });

  it('marks the tasks that nothing completed, and says that some may still be running', async () => {
    open();
    const ground = await screen.findByRole('region', { name: 'Empty ground' });
    expect(ground).toHaveTextContent('1 task failed');
    expect(ground).toHaveTextContent('1 has no recorded end and may still be running');
    expect(ground).toHaveTextContent('Reason unknown');
    expect(ground).toHaveTextContent('relaybox and 6 more');
    expect(within(ground).getAllByRole('link')[0]).toHaveAttribute('href', '/choice360/d-9?agent=buyer&run=r-9');
  });

  it.each([
    ['observed', 3, 'Agents here had copperline on the list in 3 decisions.'],
    ['not_observed', 0, 'Not observed. No agent here had copperline on its list in this period.'],
    ['unknown', 0, 'Unknown. copperline is not in the part of the record that was read.'],
  ])('answers for one option: %s', async (state, decisions, words) => {
    market = () => HttpResponse.json({ ...MARKET, asked: { option: 'copperline', agent: null, state, decisions }, decisions: { ...MARKET.decisions, read: decisions } });
    open('/explore?view=ghosts&option=copperline');
    expect(await screen.findByText(words, { exact: false })).toBeVisible();
    expect(asked[0]!.get('option')).toBe('copperline');
    expect(screen.queryAllByRole('table', { name: 'Options that were not used' })).toHaveLength(decisions ? 1 : 0);
    if (state === 'not_observed') expect(screen.getByText(/another company/)).toBeVisible();
  });

  it('asks again for the option, the kind and the agent that a person picks', async () => {
    const user = userEvent.setup();
    open();
    await rowsOf('Options');
    await user.type(screen.getByRole('combobox', { name: 'Option' }), 'copperline{Enter}');
    await user.selectOptions(screen.getByRole('combobox', { name: 'What happened' }), 'blocked');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Agent' }), 'payer');
    await rowsOf('Options');
    expect(Object.fromEntries(asked.at(-1)!)).toEqual({ option: 'copperline', kind: 'blocked', agent: 'payer', limit: '50' });
    await user.click(screen.getByRole('button', { name: 'Clear' }));
    await rowsOf('Options');
    expect(screen.getByRole('combobox', { name: 'Option' })).toHaveValue('');
  });

  it('names the agent when the answer is about one agent', async () => {
    market = () => HttpResponse.json({ ...MARKET, asked: { option: 'copperline', agent: 'payer', state: 'not_observed', decisions: 0 } });
    open('/explore?view=ghosts&option=copperline&agent=payer');
    expect(await screen.findByText('Not observed. payer did not have copperline on its list in this period.')).toBeVisible();
  });

  it('does not say that nothing is recorded when only the period is empty', async () => {
    market = () => HttpResponse.json({ ...MARKET, decisions: { read: 0, settled: 0, not_settled: 0 }, options: [], options_total: 0, ghosts: [], ghosts_total: 0, empty_ground: { failed: 0, no_result: 0, groups: [] } });
    const { unmount } = open('/explore?view=ghosts&from=2026-01-01T00:00:00Z');
    expect(await screen.findByText(/0 decisions/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Clear' })).toBeVisible();
    unmount();
    queryCache.clear();
    market = () => HttpResponse.json({ detail: [] }, { status: 422 });
    open('/explore?view=ghosts&from=yesterday');
    await userEvent.click(await screen.findByRole('button', { name: 'Clear the filters' }));
    expect(asked.at(-1)!.get('from')).toBeNull();
  });

  it('keeps the keyboard on the filter while the next answer loads', async () => {
    open();
    await rowsOf('Options');
    let answer = () => {};
    const wait = new Promise<void>(done => { answer = done; });
    server.use(http.get('http://localhost:8000/v1/choice360/ghosts', async () => { await wait; return HttpResponse.json({ ...MARKET, ghosts: [], ghosts_total: 0 }); }));
    const agent = screen.getByRole('combobox', { name: 'Agent' });
    agent.focus();
    await userEvent.selectOptions(agent, 'payer');
    expect(await screen.findByText('Loading the next answer')).toBeInTheDocument();
    expect(agent).toHaveFocus();
    answer();
    expect(await screen.findByText('Nothing was dropped in these decisions.')).toBeVisible();
    expect(agent).toHaveFocus();
    server.resetHandlers();
  });

  it('says what it leaves out and can show more', async () => {
    market = () => HttpResponse.json({ ...MARKET, ghosts_total: 80, source_truncated: true });
    open();
    expect(await screen.findByText(/older work was not read/i)).toBeVisible();
    expect(screen.getByText('3 of 80 shown.')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Show more' }));
    await rowsOf('Options');
    expect(asked.at(-1)!.get('limit')).toBe('500');
  });

  it('keeps own sessions apart, marks what was only claimed and counts the gaps', async () => {
    open();
    const own = await screen.findByRole('region', { name: 'Your imported sessions' });
    const rows = within(await within(own).findByRole('table')).getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('Bash: pytest');
    expect(rows[0]).not.toHaveTextContent('Claimed');
    expect(rows[1]).toHaveTextContent('Claimed by the agent');
    expect(own).toHaveTextContent('1 recorded and 1 only claimed');
    expect(own).toHaveTextContent('3 tool calls have no recorded result.');
    expect((await rowsOf('Options')).some(row => row.textContent!.includes('pytest'))).toBe(false);
  });

  it('shows own sessions to a person who may not see the agents, and the reverse', async () => {
    market = () => HttpResponse.json({ detail: 'no' }, { status: 403 });
    const { unmount } = open();
    expect(await screen.findByText(/may not see the agents/i)).toBeVisible();
    expect(await screen.findByText('Bash: pytest')).toBeInTheDocument();
    unmount();
    queryCache.clear();
    market = () => HttpResponse.json(MARKET);
    sessions = () => HttpResponse.json({ detail: { code: 'person_required' } }, { status: 403 });
    open();
    await rowsOf('Options');
    expect(screen.queryByRole('region', { name: 'Your imported sessions' })).not.toBeInTheDocument();
  });

  it('does not take a failure for an empty market', async () => {
    market = () => HttpResponse.json({ detail: { code: 'facts_unavailable' } }, { status: 503 });
    open();
    expect(await screen.findByText('Ghost Market could not be loaded')).toBeVisible();
    market = () => HttpResponse.json({ ...MARKET, window: { start: null, end: null }, decisions: { read: 0, settled: 0, not_settled: 0 },
      agents: [], options: [], options_total: 0, ghosts: [], ghosts_total: 0, empty_ground: { failed: 0, no_result: 0, groups: [] } });
    await userEvent.click(screen.getByRole('button', { name: /retry|try again/i }));
    expect(await screen.findByText('No agent decision is recorded yet')).toBeVisible();
  });

  it('keeps the agent and the period when an option is opened', async () => {
    open('/explore?view=ghosts&agent=buyer&from=2026-03-01T00%3A00%3A00Z&kind=blocked');
    expect(within((await rowsOf('Options'))[0]!).getAllByRole('link')[0]).toHaveAttribute('href', '/explore?view=ghosts&option=brightforge&agent=buyer&from=2026-03-01T00%3A00%3A00Z');
  });
});
