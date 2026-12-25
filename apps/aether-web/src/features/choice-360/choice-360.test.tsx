import { StrictMode } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { explainedSchema } from './api';
import { choiceWords, selectionWords } from './words';
import { queryCache } from '@aether/ui';
import { Choice360 } from '@aether-app/features/choice-360';
import { Choice360Page } from '@aether-app/pages/choice360';
import { FlightWorkspace } from '@aether-app/pages/explore/flight-workspace';
import type { ExplainedDecision } from './api';

const SESSION = 'a'.repeat(32);
const REF = `${SESSION}-3`;
const FIRST = '2026-12-22T10:00:00.000Z';
const SECOND = '2026-12-22T11:00:00.000Z';
const none = (state = 'not_recorded') => ({ state, options: [], evidence: [] });
const fact = (state: string, options: string[], evidence: (string | number)[] = [2]) => ({ state, options, evidence });

/** A failed Bash call, tried twice, that the agent says it switched away from. */
const DECISION = {
  decision_ref: REF, source: 'session', state: 'available', decided_at: '2026-12-22T09:03:20.000Z', trigger: 'switched',
  asked_by: [{ kind: 'person', ref: null, state: 'unknown' }, { kind: 'agent', ref: 'claude_code', state: 'known' }],
  facts: {
    available: fact('partial', ['Bash', 'WebFetch']), permitted: fact('partial', ['Bash', 'WebFetch']), recommended: none(),
    selected: fact('observed', ['WebFetch'], [6]), attempted: fact('observed', ['Bash', 'WebFetch']),
    replaced: fact('claimed', ['Bash'], [2, 6, 3]), fulfilled: none(),
  },
  free_choice: 'not_shown',
  options: [
    { name: 'Bash', known: 'observed', result: 'failed', evidence: [1, 2], replaced_by: 'WebFetch' },
    { name: 'WebFetch', known: 'observed', result: 'finished', evidence: [6] },
    { name: 'Grep', known: 'claimed', result: 'not_attempted', evidence: [3] },
  ],
  path: [
    { option: 'Bash', state: 'failed', seq: 1, repeat: false },
    { option: 'Bash', state: 'failed', seq: 2, repeat: true },
    { option: 'WebFetch', state: 'finished', seq: 6, repeat: false },
  ],
  reason: { category: 'slow', verdict: 'unproven', evidence: [3] },
  result: { state: 'finished', tests: ['pytest passed'], pull_request: null, held: 'not_recorded', later: [] },
  permission: null,
  gaps: [{ kind: 'acceptance_not_recorded', count: 1, from_seq: null, to_seq: null }],
  evidence_count: { present: 2, expected: 9 },
  fingerprint: { version: 1, options: 3, retries: 1, switches: 1, reversals: 0 },
} as const satisfies ExplainedDecision;

type Body = Record<string, unknown>;
let now: Body | null;
let then: Body | null;
const asked: URL[] = [];
const answer = (decision: Body | null, arrivals: Body[] = [{ at: FIRST, events: 4 }, { at: SECOND, events: 7 }]) => (decision
  ? HttpResponse.json({ decision, arrivals, source_truncated: false, people: 'work_only', people_ceiling: null, group: null, journey: null, trust: 'reported_not_verified' })
  : HttpResponse.json({ detail: { code: 'not_found' } }, { status: 404 }));

const run = {
  session_ref: SESSION, repository: 'acme/shop', agent_product: 'claude_code', environment: 'cloud',
  started_at: '2026-12-22T09:00:00.000Z', last_event_at: '2026-12-22T09:10:00.000Z', ended: false,
  lanes: [{ lane: 'main', label: 'Main agent' }],
  marks: [{ seq: 3, at: '2026-12-22T09:03:20.000Z', lane: 'main', kind: 'fork_reported', basis: 'claimed', call_ref: null, label: 'switched, slow', end_seq: null, state: null }],
  attempts: [], decisions: [{ decision_ref: REF, seq: 3, lane: 'main', trigger: 'switched', next_seq: null, no_next: null }], gaps: [],
  knowledge: { as_of: null, arrivals: [{ at: FIRST, events: 1 }], known_events: 1, total_events: 1 },
};
const server = setupServer(
  http.get('http://localhost:8000/v1/choice360/decisions/:ref', ({ request }) => {
    const url = new URL(request.url);
    asked.push(url);
    return url.searchParams.has('as_of') ? answer(then) : answer(now, url.searchParams.has('agent') ? [] : undefined);
  }),
  http.get(`http://localhost:8000/v1/agent-sessions/${SESSION}/run`, () => HttpResponse.json({ run, trust: 'reported_not_verified' })),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => { now = DECISION; then = DECISION; asked.length = 0; queryCache.clear(); vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { server.resetHandlers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const open = async (changes: Body = {}) => {
  now = { ...DECISION, ...changes };
  render(<MemoryRouter><Choice360 decisionRef={REF} /></MemoryRouter>);
  return screen.findByRole('img', { name: /^Decision over time/ });
};
const page = (address: string) => render(
  <MemoryRouter initialEntries={[address]}><Routes><Route path="/choice360/:decisionRef" element={<Choice360Page />} /></Routes></MemoryRouter>,
);
const factOf = (name: string) => within(screen.getByRole('table', { name: 'What is known about this decision' })).getByRole('row', { name: new RegExp(`^${name}`) });

describe('Choice360', () => {
  it('opens on the whole timeline with nothing singled out', async () => {
    const timeline = await open();
    expect(timeline).toHaveAccessibleName(
      'Decision over time, in order: asked, Bash failed, Bash failed (the same option), WebFetch finished, result: WebFetch finished, pytest passed',
    );
    expect([...timeline.querySelectorAll('[data-option]')].map(lane => lane.getAttribute('data-option'))).toEqual(['Bash', 'WebFetch', 'Grep']);
    expect(timeline.querySelectorAll('[data-try]')).toHaveLength(3);
    expect(timeline.querySelector('[aria-pressed], [aria-current], [data-selected]')).toBeNull();
    expect(screen.queryByRole('table', { name: 'Options' })).not.toBeInTheDocument();
  });

  it('has no heading for missing facts when none is missing', async () => {
    await open({ gaps: [], result: { ...DECISION.result, held: 'reopened', later: [{ outcome: 'reopened', at: SECOND, amount: null, currency: null, evidence: [] }] } });
    expect(screen.queryByRole('heading', { name: 'Not recorded' })).not.toBeInTheDocument();
  });

  it('shows the options table one step away', async () => {
    await open();
    await userEvent.click(screen.getByRole('button', { name: 'Options table' }));
    const rows = within(screen.getByRole('table', { name: 'Options' })).getAllByRole('row').slice(1).map(row => row.textContent);
    expect(rows).toEqual([
      expect.stringMatching(/Bash.*Recorded.*Failed.*Replaced by WebFetch/),
      expect.stringMatching(/WebFetch.*Recorded.*Finished/),
      expect.stringMatching(/Grep.*Claimed by the agent.*Not tried/),
    ]);
    await userEvent.click(screen.getByRole('button', { name: 'Timeline' }));
    expect(screen.getByRole('img', { name: /^Decision over time/ })).toBeInTheDocument();
  });

  it('slides out beside Flight Recorder and returns focus when closed', async () => {
    render(<MemoryRouter><FlightWorkspace sessionRef={SESSION} /></MemoryRouter>);
    const mark = within(await screen.findByRole('group', { name: /^Time ruler/ })).getByRole('button');
    await userEvent.click(mark);
    const panel = await screen.findByRole('complementary', { name: 'Choice 360' });
    expect(panel).toHaveFocus();
    expect(await within(panel).findByRole('img', { name: /^Decision over time/ })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: /^Time ruler/ })).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('complementary', { name: 'Choice 360' })).not.toBeInTheDocument();
    expect(mark).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    await userEvent.click(await screen.findByRole('button', { name: 'Close Choice 360' }));
    expect(mark).toHaveFocus();
  });

  it('returns focus to the same step when the ruler was redrawn meanwhile', async () => {
    // The panel makes the ruler narrower, so steps that had their own marks can share one.
    const resize = new Set<() => void>();
    let width = 800;
    vi.stubGlobal('ResizeObserver', class { constructor(private call: () => void) { resize.add(call); } observe() {} disconnect() { resize.delete(this.call); } });
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => width);
    const resized = (to: number) => act(() => { width = to; resize.forEach(call => call()); });
    const near = (seq: number, second: number, kind: string) => ({ ...run.marks[0]!, seq, kind, at: `2026-12-22T09:0${second}:00.000Z` });
    server.use(http.get(`http://localhost:8000/v1/agent-sessions/${SESSION}/run`, () => HttpResponse.json({
      run: { ...run, marks: [near(1, 0, 'request_received'), near(2, 2, 'request_received'), { ...run.marks[0]!, at: '2026-12-22T09:03:00.000Z' }, near(4, 9, 'session_ended')] },
      trust: 'reported_not_verified',
    })));
    render(<StrictMode><MemoryRouter><FlightWorkspace sessionRef={SESSION} /></MemoryRouter></StrictMode>);
    await userEvent.click(await screen.findByRole('button', { name: /^Step 3, / }));
    await screen.findByRole('complementary', { name: 'Choice 360' });
    resized(200);
    expect(screen.queryByRole('button', { name: /^Step 3, / })).not.toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(document.activeElement).toHaveAttribute('data-step');
    resized(800);
    expect(document.activeElement).toHaveAccessibleName(expect.stringMatching(/^Step 3, /));
  });

  it('shows the same decision on its own page', async () => {
    page(`/choice360/${REF}`);
    expect(await screen.findByRole('img', { name: /^Decision over time/ })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: 'Choice 360' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See the whole session' })).toHaveAttribute('href', `/explore?view=flight&session=${SESSION}`);
    expect(asked[0]!.pathname).toBe(`/v1/choice360/decisions/${REF}`);
  });

  it('shows each of the seven facts, including those not recorded', async () => {
    await open();
    expect(factOf('Available')).toHaveTextContent(/Bash; WebFetch.*Partly recorded/);
    expect(factOf('Allowed')).toHaveTextContent(/Bash; WebFetch.*Partly recorded/);
    expect(factOf('Recommended')).toHaveTextContent('Not recorded');
    expect(factOf('Chosen')).toHaveTextContent(/WebFetch.*Recorded as its next call/);
    expect(factOf('Tried')).toHaveTextContent(/Bash; WebFetch.*Recorded/);
    expect(factOf('Replaced')).toHaveTextContent(/Bash.*Claimed by the agent/);
    expect(factOf('Request fulfilled')).toHaveTextContent('Not recorded');
  });

  it('says so when the same option was tried again and nothing was replaced', async () => {
    await open({ facts: { ...DECISION.facts, replaced: fact('observed', [], [1, 2]) } });
    expect(factOf('Replaced')).toHaveTextContent('Nothing. The next call used the same option.');
  });

  it('says so when the agent did not name what it switched to', async () => {
    const [bash, ...others] = DECISION.options;
    await open({ options: [{ ...bash, replaced_by: undefined }, ...others] });
    expect(factOf('Replaced')).toHaveTextContent('Claimed by the agent, which did not say what it switched to');
  });

  it('keeps an unnamed parent agent and every chosen option of a tracked agent', async () => {
    await open({ source: 'tracked_agent', facts: { ...DECISION.facts, selected: fact('observed', ['Bash', 'WebFetch']) }, asked_by: [
      { kind: 'person', ref: 'sam', state: 'known' }, { kind: 'agent', ref: null, state: 'unknown' }, { kind: 'child_agent', ref: 'bot', state: 'known' },
    ], gaps: [{ kind: 'executed_option_not_recorded', count: 1, from_seq: null, to_seq: null }] });
    expect(screen.getByText(/sam → Agent not recorded → bot/)).toBeInTheDocument();
    expect(factOf('Chosen')).toHaveTextContent(/^ChosenBash; WebFetchRecorded$/);
    expect(screen.getByText('WebFetch finished, pytest passed')).toBeInTheDocument();
    expect(screen.getByText('Something ran, but which option it was is not recorded.')).toBeInTheDocument();
  });

  it('labels a claimed option and an unproven reason in words', async () => {
    await open();
    expect(screen.getByText('The agent said: too slow. Unproven: the record does not show whether this is true.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Options table' }));
    expect(screen.getByRole('row', { name: /^Grep/ })).toHaveTextContent('Claimed by the agent');
  });

  it('shows withheld and unknown differently', async () => {
    await open({ asked_by: [{ kind: 'person', ref: null, state: 'withheld' }, { kind: 'agent', ref: 'bot', state: 'known' }] });
    expect(screen.getByText(/A person you may not see/)).toBeInTheDocument();
    expect(screen.queryByText(/Person not recorded/)).not.toBeInTheDocument();
  });

  it('says that two people were named instead of picking one', async () => {
    await open({ asked_by: [{ kind: 'person', ref: null, state: 'ambiguous' }, { kind: 'agent', ref: 'bot', state: 'known' }] });
    expect(screen.getByText(/More than one person was named/)).toBeInTheDocument();
    expect(screen.queryByText(/Person not recorded/)).not.toBeInTheDocument();
  });

  it.each([
    ['applied', 'The permission it named was in force then.'],
    ['not_in_force', 'The permission it named was not in force then.'],
    ['not_cited', 'The agent did not name a permission.'],
  ])('says how the permission stood at the time: %s', async (grant, words) => {
    await open({ source: 'tracked_agent', grant });
    expect(screen.getByText(words)).toBeInTheDocument();
  });

  it('says whom the permission was given for and what for', async () => {
    await open({ source: 'tracked_agent', grant: 'applied', on_behalf_of: { ref: 'acme', state: 'known' }, purpose: 'office supplies' });
    expect(screen.getByText('It was given on behalf of acme.')).toBeInTheDocument();
    expect(screen.getByText('It was given for: office supplies.')).toBeInTheDocument();
  });

  it('says nothing about a permission where none can be recorded', async () => {
    await open({ grant: 'not_recorded' });
    expect(screen.queryByRole('heading', { name: 'Permission' })).not.toBeInTheDocument();
  });

  it('says what people did later without changing the result', async () => {
    await open({ result: { ...DECISION.result, held: 'reopened', later: [
      { outcome: 'accepted', at: FIRST, amount: null, currency: null, evidence: ['a'] },
      { outcome: 'refunded', at: SECOND, amount: '20.00', currency: 'USD', evidence: ['b'] },
      { outcome: 'reopened', at: SECOND, amount: null, currency: null, evidence: ['c'] },
    ] } });
    const later = screen.getByRole('list', { name: 'What happened later' });
    expect(within(later).getAllByRole('listitem').map(item => item.textContent)).toEqual([
      expect.stringMatching(/^Accepted, /), expect.stringMatching(/^USD 20\.00 refunded, /), expect.stringMatching(/^Reopened, /),
    ]);
    expect(screen.getByText('WebFetch finished, pytest passed')).toBeInTheDocument();
    expect(screen.queryByText('Whether the result held later is not recorded.')).not.toBeInTheDocument();
  });

  it.each([
    ['outside', ['grant_not_active_at_action_time'], 'Outside the recorded permission: the permission was not in force at that time. Aether reports this and did not stop it.'],
    ['inside', [], 'Within the recorded permission.'],
    ['unknown', ['no_recorded_grant'], 'Aether cannot tell whether this was within a permission.'],
  ])('says whether a payment was %s its permission', async (status, reasons, words) => {
    await open({ permission: { status, reasons, evidence: ['e'] } });
    expect(screen.getByText(words)).toBeInTheDocument();
  });

  it('says nothing about permission when no payment was made', async () => {
    await open();
    expect(screen.queryByRole('heading', { name: 'Permission to spend' })).not.toBeInTheDocument();
  });

  it('says when the record contradicts the cheapest option', async () => {
    await open({ reason: { category: 'cheapest', verdict: 'contradicted', evidence: ['e'] } });
    expect(screen.getByText('The agent said: it was the cheapest. The record contradicts this.')).toBeInTheDocument();
  });

  it('says that an unknown person is not recorded', async () => {
    await open();
    expect(screen.getByText(/Person not recorded/)).toBeInTheDocument();
    expect(screen.queryByText(/may not see/)).not.toBeInTheDocument();
  });

  it('asks which run when a decision ID was reused', async () => {
    now = { decision_ref: 'd/1', source: 'tracked_agent', state: 'ambiguous', reason: 'decision_id_reused_across_runs', candidates: [
      { run_id: 'run-1', deployment_id: null, opened_at: FIRST }, { run_id: 'run-2', deployment_id: null, opened_at: SECOND },
    ] };
    page('/choice360/d%2F1?agent=bot');
    expect(await screen.findByText('More than one run used this decision ID')).toBeInTheDocument();
    const runs = screen.getAllByRole('link', { name: /^run-/ });
    expect(runs.map(link => link.getAttribute('href'))).toEqual(['/choice360/d%2F1?agent=bot&run=run-1', '/choice360/d%2F1?agent=bot&run=run-2']);
    now = { ...DECISION, decision_ref: 'd/1', source: 'tracked_agent' };
    await userEvent.click(runs[1]!);
    await screen.findByRole('img', { name: /^Decision over time/ });
    expect(asked.at(-1)!.searchParams.get('run')).toBe('run-2');
  });

  it('compares what was known then with what is known now', async () => {
    then = { ...DECISION, facts: { ...DECISION.facts, selected: none() }, evidence_count: { present: 1, expected: 9 } };
    await open();
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Compare with what Aether knew' }), 'After the first import (4 events)');
    const table = await screen.findByRole('table', { name: 'Then and now' });
    const rows = within(table).getAllByRole('row').slice(1).map(row => within(row).getAllByRole('cell').map(cell => cell.textContent));
    expect(rows).toEqual([
      ['Chosen', 'Not recorded', 'WebFetch. Recorded as its next call'],
      ['Result', 'Finished, pytest passed', 'WebFetch finished, pytest passed'],
      ['Evidence', '1 of 9 things observed', '2 of 9 things observed'],
    ]);
    expect(asked.at(-1)!.searchParams.get('as_of')).toBe(FIRST);
  });

  it('says when Aether did not know of the decision yet', async () => {
    then = null;
    await open();
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Compare with what Aether knew' }), 'Before the first import');
    expect(await screen.findByText(/^Aether has no record of this decision at /)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /^Decision over time/ })).toBeInTheDocument();
  });

  it('offers no earlier moment for a tracked agent', async () => {
    now = { ...DECISION, source: 'tracked_agent' };
    page('/choice360/d-1?agent=bot');
    await screen.findByRole('img', { name: /^Decision over time/ });
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
    expect(screen.getByText('Reported by the agent, not verified by Aether.')).toBeInTheDocument();
  });

  it('says a decision is no longer available when its session is gone', async () => {
    now = null;
    render(<MemoryRouter><Choice360 decisionRef={REF} /></MemoryRouter>);
    expect(await screen.findByText('This decision is no longer available')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('img')).not.toBeInTheDocument());
  });

  it('does not report a decision as missing when the read was cut short', async () => {
    now = { decision_ref: 'd-9', source: 'tracked_agent', state: 'unknown', reason: 'agent_behavior_source_truncated', candidates: [] };
    page('/choice360/d-9?agent=bot');
    expect(await screen.findByText('Aether cannot tell yet')).toBeInTheDocument();
    expect(screen.queryByText('This decision is no longer available')).not.toBeInTheDocument();
  });

  it('says how the first option came to be used, what replaced it and which offers were paid for', async () => {
    const selection = {
      first: 'a', basis: 'default', actor: 'host', default_owner: 'provider', reason: null, eligible: ['a', 'b'], eligible_evidence: ['e1'],
      offers: { b: { offer: 'o-1', version: '2', sponsored: true, evidence: ['e2'] } }, attempts: { a: 3, b: 1 },
      switches: [{ from: 'a', to: 'b', reason: 'failed', evidence: ['e3'] }], excluded: 'default',
    };
    expect(selectionWords({ ...DECISION, selection } as unknown as ExplainedDecision)).toEqual([
      "a was used first. It was the provider's default, so it was not a choice of the agent.", 'The program that ran the agent selected it.',
      'a was tried 3 times.', 'a was replaced by b: it failed.', 'b was shown as a paid offer.',
    ]);
    expect(selectionWords({ ...DECISION, selection: null } as unknown as ExplainedDecision)).toEqual([]);
    expect(selectionWords(DECISION as unknown as ExplainedDecision)).toEqual([]);
  });

  it('reads a decision that was shown to be a free choice', () => {
    const shown = { ...DECISION, free_choice: 'shown' };
    expect(explainedSchema.parse(shown).free_choice).toBe('shown');
    expect(choiceWords(shown as unknown as ExplainedDecision)).toContain('had a free choice');
  });
});
