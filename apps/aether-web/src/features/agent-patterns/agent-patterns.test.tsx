import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { AgentPatterns, patternsOf } from '.';

const base = { window: { start: '2026-12-01T00:00:00Z', end: '2026-12-31T00:00:00Z' }, source_truncated: false, trust: 'reported_not_verified' };
const rate = (numerator: number, denominator: number | null, more = {}) => ({
  numerator, denominator, withheld: null, rate: denominator ? numerator / denominator : null, excluded: {}, ...more,
});
const ANSWERS: Record<string, object> = {
  selection: {
    ...base, scope: 'observed_records_only', option: 'relay', decisions: 12, options: ['relay', 'sendwell'], bases: { discretionary: 8, default: 4 },
    coverage: rate(3, null, { withheld: 'no_independent_log' }), selection: rate(3, 6, { excluded: { default: 4, basis_not_recorded: 2 } }),
    substitution: rate(1, 3, { reasons: { failed: 1 }, replaced_by: { sendwell: 1 }, recovered: 1 }), fulfilled: 2,
  },
  instructions: {
    ...base, instructions_total: 1, unlinked: 4, began_earlier: 2, repeat: rate(1, 2, { days: 30, excluded: { follow_up_not_over: 1 } }),
    instructions: [{ name: 'weekly-refunds', state: 'paused', versions: ['1'], triggers: 10, runs: 11, grants: { applied: 9, not_in_force: 2 }, after_stop: 2,
      first: '2026-12-10T10:00:00Z', last: '2026-12-19T10:00:00Z',
      list: [{ agent: 'bot', run: 'r9', at: '2026-12-19T10:00:00Z', task: 't9', version: '1', grant: 'not_in_force', end: 'finished', after_stop: true }] }],
  },
  corrections: {
    ...base, sources_total: 1, not_named: 1, sources: [{ source: 'price-list', agents: 3, agents_on_old: ['a'], agents_on_old_total: 1,
      reach: rate(0, 0, { rate: null, withheld: 'no_task_qualifies', excluded: { no_follow_up: 1 } }),
      versions: [{ version: '1', used: 1, retrieved: 2, available: 3, first_seen: '2026-12-10T10:00:00Z', superseded_by: '2', superseded_at: '2026-12-12T10:00:00Z', used_after: 1,
        list: [{ agent: 'a', task: 't-a', run: 'run-a', at: '2026-12-10T10:00:00Z', level: 'used', decision_ref: null }] }] }],
  },
  dependencies: {
    ...base, dependencies_total: 1, ends: [], tasks: { all: 11, known: 10, unknown: 1, began_earlier: 0 },
    dependencies: [{ kind: 'provider', name: 'relay', version: '2', agents: 10, ends: {}, share: rate(10, 10),
      paths: [{ from: 'w1', to: 'w2', state: 'both_sides', evidence: ['hand'] }], paths_total: 1,
      work: [{ agent: 'w9', task: 't9', run: 'r9', at: '2026-12-11T10:00:00Z', end: 'completed' }, { agent: 'w1', task: null, run: 'r1', at: '2026-12-10T10:00:00Z', end: null }] }],
  },
  commitments: {
    ...base, commitments_total: 1, commitments: [{ name: 'job-1', first: '2026-12-10T10:00:00Z', last: '2026-12-15T10:00:00Z', bids: 2, revised: 1,
      accepted_offer: { offer: 'south', version: '2' }, conflict: false, delivery: { state: 'claimed', at: null, evidence: [] },
      acceptance: { state: 'not_recorded', at: null, evidence: [] }, dispute: { state: 'open', at: null, evidence: [] },
      settlement: { state: 'claimed', at: null, evidence: [] }, roles: { creator: 'not_recorded', worker: 'recorded', signer: 'not_recorded', payer: 'recorded', beneficiary: 'not_recorded' } }],
  },
  assignments: {
    ...base, people: 2, agents_total: 120, shared: 80, at_once: 3, next: 'c1', copies: { seen: 4, tasks_without: 6 }, messages: { sent: 1, reached: 3 },
    tasks: { all: 200, bound: 197, ambiguous: 1, unassigned: 2, began_earlier: 1 }, kinds: { exclusive: 0, several: 80, one_seen: 40, unknown: 0 },
    agents: [{ agent: 'bot', kind: 'several', people: 2, copies: { seen: 2, tasks_without: 1 }, at_once: 3, more: true, active_total: 1,
      tasks: { all: 5, bound: 3, ambiguous: 1, unassigned: 1 }, active: [{ start: '2026-12-10T10:00:00Z', end: '2026-12-11T10:00:00Z' }],
      work: [{ task: 't1', run: 'r1', at: '2026-12-10T10:00:00Z', until: '2026-12-10T11:00:00Z', end: 'completed', person: 'ambiguous' }] }],
  },
};

let reply: (about: string) => Response;
let asked: URL[];
const server = setupServer(http.get('http://localhost:8000/v1/choice360/patterns/:about', ({ request, params }) => {
  asked.push(new URL(request.url));
  return reply(String(params.about));
}));
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  asked = [];
  queryCache.clear();
  reply = about => HttpResponse.json(ANSWERS[about]!);
});

const open = (path: string) => render(<MemoryRouter initialEntries={[path]}><AgentPatterns /></MemoryRouter>);
const table = async (name: string) => within(await screen.findByRole('table', { name }));

describe('agent patterns', () => {
  it('says once who can fill the gaps', async () => {
    const step = { owner: 'agent_team', next_step: 'Whoever runs the agent: send it.' };
    reply = about => HttpResponse.json({ ...ANSWERS[about]!, owners: { no_independent_log: step, basis_not_recorded: step } });
    open(patternsOf('selection'));
    expect(within(await screen.findByRole('region', { name: 'Who can fill the gaps' })).getAllByRole('listitem').map(item => item.textContent)).toEqual([step.next_step]);
  });

  it('shows each rate with its count and what was left out, and says why one is withheld', async () => {
    open(patternsOf('selection', { option: 'relay' }));
    const rows = (await table('How relay was used')).getAllByRole('row');
    expect(rows[1]).toHaveTextContent('3 of 6');
    expect(rows[1]).toHaveTextContent('50%');
    expect(rows[1]).toHaveTextContent('4 used by default');
    expect(rows[2]).toHaveTextContent('1 of 3');
    expect(screen.getByText(/Aether has no list from the agents themselves to compare with/)).toBeInTheDocument();
    expect(asked[0]!.searchParams.get('option')).toBe('relay');
  });

  it('asks about another option when one is picked', async () => {
    open(patternsOf('selection', { option: 'relay' }));
    await userEvent.selectOptions(await screen.findByLabelText('Option'), 'sendwell');
    await waitFor(() => expect(asked.at(-1)!.searchParams.get('option')).toBe('sendwell'));
  });

  it('keeps triggers apart from instructions and shows runs without a permission', async () => {
    open(patternsOf('instructions'));
    const row = (await table('Standing instructions')).getAllByRole('row')[1]!;
    expect(row).toHaveTextContent('weekly-refunds');
    expect(row).toHaveTextContent('Paused');
    expect(row).toHaveTextContent('2 runs began after that');
    expect(row).toHaveTextContent('9 with a permission in force');
    expect(row).toHaveTextContent('2 with a permission that was not in force');
    expect(screen.getByText(/4 runs name no instruction/)).toBeInTheDocument();
    expect(screen.getByText(/1 of 2/)).toBeInTheDocument();
  });

  it('tells use, reading and access apart and never says that a correction was learned', async () => {
    const { container } = open(patternsOf('corrections'));
    const row = (await table('Versions of price-list')).getAllByRole('row')[1]!;
    expect(row).toHaveTextContent('Replaced by 2');
    expect(within(row).getAllByRole('cell').map(cell => cell.textContent)).toEqual(expect.arrayContaining(['1', '2', '3']));
    expect(screen.getByText(/1 source is not listed/)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/learn/i);
  });

  it('shows a shared cause and only the evidenced path', async () => {
    open(patternsOf('dependencies'));
    const row = (await table('What tasks shared')).getAllByRole('row')[1]!;
    expect(row).toHaveTextContent('10 of 10');
    expect(row).toHaveTextContent('w1 to w2, on both records');
    expect(screen.getByText(/1 task names nothing that it used/)).toBeInTheDocument();
    expect(screen.queryByText(/began before the period/)).not.toBeInTheDocument();
  });

  it('says how much older work went on in the period', async () => {
    open(patternsOf('instructions'));
    expect(await screen.findByText(/2 runs that began before the period are not counted/)).toBeInTheDocument();
  });

  it('lists the newest work that used one, and finds one by name and version', async () => {
    open(patternsOf('dependencies', { from: '2026-12-01T00:00:00Z' }));
    const row = within((await table('What tasks shared')).getAllByRole('row')[1]!);
    await userEvent.click(row.getByText('Newest tasks'));
    expect(row.getByText(/^w9, t9/)).toHaveTextContent('finished');
    expect(row.getByText(/^w1, r1/)).toHaveTextContent('no result recorded');
    expect(row.getByText('8 more')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Provider, model or rule'), 'glm-5 0711');
    await userEvent.click(screen.getByRole('button', { name: 'Find' }));
    await waitFor(() => expect(asked.at(-1)!.searchParams.get('used')).toBe('glm-5 0711'));
    expect(asked.at(-1)!.searchParams.get('from')).toBe('2026-12-01T00:00:00Z');
  });

  it('says when nothing matches what was looked for', async () => {
    reply = () => HttpResponse.json({ ...ANSWERS.dependencies!, dependencies: [], dependencies_total: 0 });
    open(patternsOf('dependencies', { used: 'other' }));
    expect(await screen.findByText('No task named “other” in this period.')).toBeInTheDocument();
    expect(screen.getByLabelText('Provider, model or rule')).toHaveValue('other');
  });

  it('keeps delivery, acceptance, dispute and payment apart', async () => {
    open(patternsOf('commitments'));
    const row = (await table('Outside commitments')).getAllByRole('row')[1]!;
    expect(row).toHaveTextContent('south, version 2');
    expect(row).toHaveTextContent('Claimed');
    expect(row).toHaveTextContent('Open');
    expect(row).toHaveTextContent('Not recorded');
  });

  it('counts people, tasks and agents apart, and keeps the period in every link', async () => {
    open(patternsOf('assignments'));
    expect(await screen.findByText('2 people, 200 tasks, 120 agents')).toBeInTheDocument();
    expect(screen.getByText(/80 agents worked for more than one person/)).toBeInTheDocument();
    expect(screen.getByText(/1 message reached agents 3 times/)).toBeInTheDocument();
    const row = (await table('Agents and how many people they worked for')).getAllByRole('row')[1]!;
    expect(row).toHaveTextContent('Several people');
    expect(row).toHaveTextContent('1 names two people');
    await userEvent.click(screen.getByRole('link', { name: 'Next agents' }));
    await waitFor(() => expect(asked.at(-1)!.searchParams.get('after')).toBe('c1'));
    expect(asked.at(-1)!.searchParams.get('to')).toBe('2026-12-31T00:00:00Z');
    await userEvent.click(await screen.findByRole('link', { name: 'bot' }));
    expect((await table('Tasks of bot')).getAllByRole('row')[1]).toHaveTextContent('names two people, so it counts for neither');
    expect(asked.at(-1)!.searchParams.get('agent')).toBe('bot');
    expect(asked.at(-1)!.searchParams.get('after')).toBeNull();
  });

  it('offers the first page when the list changed under a later one', async () => {
    reply = () => HttpResponse.json({ detail: { code: 'evidence_changed' } }, { status: 409 });
    open(patternsOf('assignments', { after: 'old', from: '2026-12-01T00:00:00Z' }));
    expect(await screen.findByRole('link', { name: 'Start from the first page' })).toHaveAttribute('href', patternsOf('assignments', { from: '2026-12-01T00:00:00Z' }));
  });

  it('says so when this account may not see it, and when nothing is recorded', async () => {
    reply = () => HttpResponse.json({}, { status: 403 });
    const { unmount } = open(patternsOf('commitments'));
    expect(await screen.findByText('Nothing here for this account')).toBeInTheDocument();
    unmount();
    queryCache.clear();
    reply = () => HttpResponse.json({ ...base, commitments: [], commitments_total: 0 });
    open(patternsOf('commitments'));
    expect(await screen.findByText('Nothing recorded in this period')).toBeInTheDocument();
  });

  it('marks the reading that is open, and falls back to the first for an unknown one', async () => {
    open('/explore?view=choices&about=nonsense');
    expect(await screen.findByRole('link', { name: 'Selection' })).toHaveAttribute('aria-current', 'page');
  });
});
