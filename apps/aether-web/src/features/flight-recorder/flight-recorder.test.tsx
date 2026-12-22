import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { FlightRecorder } from '@aether-app/features/flight-recorder';
import type { Run } from './api';

const REF = 'a'.repeat(32);
const HELPER = 'b'.repeat(32);
const API = `http://localhost:8000/v1/agent-sessions/${REF}/run`;
const FIRST = '2026-12-22T10:00:00.000Z';
const SECOND = '2026-12-22T11:00:00.000Z';
const at = (seconds: number) => new Date(Date.parse('2026-12-22T09:00:00.000Z') + seconds * 1000).toISOString();
const call = (n: number) => String(n).padStart(32, '0');

type Mark = Run['marks'][number];
const mark = (seq: number, seconds: number, kind: string, extra: Partial<Mark> = {}): Mark => ({
  seq, at: at(seconds), lane: 'main', kind, basis: 'observed', call_ref: null, label: '', end_seq: null, state: null, ...extra,
});

/** One failed call the agent then says it switched away from, and a helper whose call has no result. */
const RUN: Run = {
  session_ref: REF, repository: 'acme/shop', agent_product: 'claude_code', environment: 'cloud',
  started_at: at(0), last_event_at: at(600), ended: false,
  lanes: [{ lane: 'main', label: 'Main agent' }, { lane: HELPER, label: 'Helper 1 (Explore)' }],
  marks: [
    mark(1, 0, 'session_started'),
    mark(2, 100, 'tool_started', { call_ref: call(1), label: 'Bash: pytest', end_seq: 3, state: 'failed' }),
    mark(3, 200, 'tool_failed', { call_ref: call(1), label: 'Bash', state: 'failed' }),
    mark(4, 300, 'fork_reported', { basis: 'claimed', label: 'switched, slow; considered Bash' }),
    mark(5, 400, 'tool_started', { lane: HELPER, call_ref: call(2), label: 'Read', state: 'no_result' }),
    mark(6, 500, 'tool_started', { call_ref: call(3), label: 'WebFetch', end_seq: 7, state: 'finished' }),
    mark(7, 600, 'tool_finished', { call_ref: call(3), label: 'WebFetch', state: 'finished' }),
  ],
  attempts: [
    { call_ref: call(1), lane: 'main', tool: 'Bash', programs: ['pytest'], start_seq: 2, end_seq: 3, state: 'failed', duration_ms: 1200 },
    { call_ref: call(2), lane: HELPER, tool: 'Read', programs: [], start_seq: 5, end_seq: null, state: 'no_result', duration_ms: null },
    { call_ref: call(3), lane: 'main', tool: 'WebFetch', programs: [], start_seq: 6, end_seq: 7, state: 'finished', duration_ms: 90 },
  ],
  decisions: [{ decision_ref: `${REF}-3`, seq: 3, lane: 'main', trigger: 'switched', next_seq: 6, no_next: null }],
  gaps: [
    { kind: 'call_without_result', count: 1, from_seq: 5, to_seq: 5 },
    { kind: 'recorder_error', count: 2, from_seq: null, to_seq: null },
    { kind: 'acceptance_not_recorded', count: 1, from_seq: null, to_seq: null },
    { kind: 'reopening_not_recorded', count: 1, from_seq: null, to_seq: null },
  ],
  knowledge: { as_of: null, arrivals: [{ at: FIRST, events: 4 }, { at: SECOND, events: 7 }], known_events: 7, total_events: 7 },
};

let run: Run = RUN;
let status = 200;
const asked: (string | null)[] = [];
const server = setupServer(http.get(API, ({ request }) => {
  const asOf = new URL(request.url).searchParams.get('as_of');
  asked.push(asOf);
  if (status !== 200) return HttpResponse.json({ detail: { code: 'not_found', where: '' } }, { status });
  if (asOf === null) return HttpResponse.json({ run, trust: 'reported_not_verified' });
  const known = asOf < FIRST ? 0 : 4;
  return HttpResponse.json({
    run: { ...run, marks: run.marks.slice(0, known), lanes: known ? run.lanes.slice(0, 1) : [], decisions: [], attempts: [], gaps: [],
      started_at: known ? at(0) : null, last_event_at: known ? at(300) : null,
      knowledge: { ...run.knowledge, as_of: asOf, known_events: known } },
    trust: 'reported_not_verified',
  });
}));

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => { run = RUN; status = 200; asked.length = 0; queryCache.clear(); vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { server.resetHandlers(); vi.restoreAllMocks(); });

const open = async (props: { onOpenDecision?: (ref: string, asOf: string | null) => void } = {}) => {
  render(<MemoryRouter><FlightRecorder sessionRef={REF} {...props} /></MemoryRouter>);
  return screen.findByRole('group', { name: /^Time ruler/ });
};
const drawn = (ruler: HTMLElement) => within(ruler).getAllByRole('button');
const names = (ruler: HTMLElement) => drawn(ruler).map(item => item.getAttribute('aria-label'));
const xOf = (item: HTMLElement) => Number(item.getAttribute('data-x'));
const table = () => screen.getByRole('table', { name: 'Every step of this run' });

/** Many steps in the same minute, then one an hour later. */
const crowded = (count: number): Run => ({
  ...RUN, decisions: [], attempts: [], gaps: [], lanes: RUN.lanes.slice(0, 1),
  marks: [...Array.from({ length: count }, (_, n) => mark(n + 1, n, 'request_received')), mark(count + 1, 36_000, 'session_ended')],
});

describe('FlightRecorder', () => {
  it('draws marks at their time and lanes in order', async () => {
    const ruler = await open();
    expect(drawn(ruler)).toHaveLength(6);           // the result of a call is drawn with its start
    const [first, second, third] = drawn(ruler).map(xOf);
    expect(third! - second!).toBeCloseTo(second! - first!, 1);
    expect([...ruler.querySelectorAll('[data-lane-label]')].map(label => label.textContent)).toEqual(['Main agent', 'Helper 1 (Explore)']);
    const rows = drawn(ruler).map(item => item.getAttribute('data-lane'));
    expect(rows).toEqual(['main', 'main', 'main', 'main', HELPER, 'main']);
  });

  it('draws a gap with a place as a break, and lists a gap without one beside the ruler', async () => {
    const ruler = await open();
    expect(ruler.querySelectorAll('[data-gap]')).toHaveLength(1);
    expect(ruler.querySelector('[data-gap="call_without_result"]')).not.toBeNull();
    const missing = screen.getByRole('list', { name: 'Not recorded' });
    expect(missing).toHaveTextContent('The recorder failed 2 times');
    expect(missing).toHaveTextContent('Whether the work was accepted is not recorded.');
    expect(missing).toHaveTextContent('Whether the work was reopened later is not recorded.');
    expect(missing).toHaveTextContent('1 tool call has no recorded result. Shown at step 5.');
  });

  it('shows the same facts in the table as on the ruler', async () => {
    const ruler = await open();
    const rows = within(table()).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(drawn(ruler).length);
    names(ruler).forEach((name, index) => {
      const step = /^Step (\d+), (.+?), /.exec(name!)!;
      expect(rows[index]).toHaveTextContent(step[1]!);
      expect(rows[index]).toHaveTextContent(step[2]!);
    });
    expect(rows[1]).toHaveTextContent('Bash: pytest');
    expect(rows[1]).toHaveTextContent('Failed after 1.2 s');
    expect(rows[4]).toHaveTextContent('No result recorded');
  });

  it('gives the result under what happened on a phone, in place of its own column', async () => {
    await open();
    expect(within(table()).getByRole('columnheader', { name: 'Result' })).toHaveClass('max-sm:hidden');
    const cells = within(within(table()).getAllByRole('row')[2]!).getAllByRole('cell');
    expect(cells[4]).toHaveClass('max-sm:hidden');
    expect(cells[4]).toHaveTextContent('Failed after 1.2 s');
    expect(within(cells[3]!).getByText('Failed after 1.2 s').closest('.sm\\:hidden')).not.toBeNull();
  });

  it('moves between marks with the arrow keys and opens a decision with Enter', async () => {
    const opened = vi.fn();
    const ruler = await open({ onOpenDecision: opened });
    expect(drawn(ruler).filter(item => item.getAttribute('tabindex') === '0')).toHaveLength(1);
    const user = userEvent.setup();
    act(() => drawn(ruler)[0]!.focus());
    await user.keyboard('{ArrowRight}{ArrowRight}');
    expect(document.activeElement).toHaveAttribute('aria-label', expect.stringContaining('Step 3, '));
    await user.keyboard('{Enter}');
    expect(opened).toHaveBeenCalledWith(`${REF}-3`, null);
    await user.keyboard('{ArrowLeft}');
    expect(document.activeElement).toHaveAttribute('aria-label', expect.stringContaining('Step 2, '));
    await user.keyboard('{End}');
    expect(document.activeElement).toHaveAttribute('aria-label', expect.stringContaining('Step 6, '));
  });

  it('shows an opened decision with what the same agent did next', async () => {
    const ruler = await open();
    await userEvent.click(drawn(ruler)[2]!);
    const shown = screen.getByRole('region', { name: 'Selected step' });
    expect(shown).toHaveTextContent('Tool failed');
    expect(shown).toHaveTextContent('Then switched (claimed by the agent)');
    expect(shown).toHaveTextContent('Step 6: WebFetch');
  });

  it('marks what only the agent reported as claimed', async () => {
    const ruler = await open();
    expect(names(ruler)[3]).toContain('claimed by the agent');
    expect(names(ruler).filter(name => name!.includes('claimed'))).toHaveLength(2);    // the report, and the decision it names
    expect(within(table()).getAllByRole('row')[4]).toHaveTextContent('Claimed by the agent');
  });

  it('says the run is reported and not verified', async () => {
    await open();
    expect(screen.getByText('Reported by your file, not verified by Aether.')).toBeInTheDocument();
  });

  it('groups crowded marks with an exact count and shows each one when zoomed in', async () => {
    run = crowded(20);
    const ruler = await open();
    expect(drawn(ruler)).toHaveLength(2);
    expect(names(ruler)[0]).toMatch(/^20 steps, /);
    await userEvent.click(drawn(ruler)[0]!);
    expect(drawn(ruler)).toHaveLength(20);
    expect(screen.queryByText(/^20 steps, /)).toBeNull();      // the reading line follows the new view
    await userEvent.click(screen.getByRole('button', { name: 'Whole run' }));
    expect(drawn(ruler)).toHaveLength(2);
  });

  it('marks a circle with how many calls in it failed or were not permitted', async () => {
    const plain = crowded(20);
    run = { ...plain, marks: [...plain.marks.slice(0, 20),
      // One failed call has two marks and counts once.
      mark(21, 20, 'tool_started', { call_ref: call(1), label: 'Bash', end_seq: 22, state: 'failed' }),
      mark(22, 21, 'tool_failed', { call_ref: call(1), label: 'Bash', state: 'failed' }),
      mark(23, 22, 'permission_denied', { call_ref: call(2), label: 'Write', state: 'not_permitted' }),
      mark(24, 36_000, 'request_received'), mark(25, 36_001, 'request_received')] };
    const ruler = await open();
    const [first] = drawn(ruler);
    expect(first).toHaveAccessibleName(/2 calls failed or not permitted/);
    const marks = [...ruler.querySelectorAll('[data-failures]')];
    expect(marks.map(item => [item.getAttribute('data-failures'), item.textContent])).toEqual([['1', '2']]);
    expect(first).toHaveTextContent(/^23$/);      // the spoken name must contain the button's visible text
    expect(screen.getByRole('list', { name: 'What the marks mean' })).toHaveTextContent('Calls in a circle that failed or were not permitted');
  });

  it('keeps moving with the arrow keys past the edge of a zoomed view', async () => {
    run = crowded(20);
    const ruler = await open();
    await userEvent.click(drawn(ruler)[0]!);
    act(() => drawn(ruler).at(-1)!.focus());
    await userEvent.keyboard('{ArrowRight}');
    await waitFor(() => expect(document.activeElement).toHaveAttribute('aria-label', expect.stringContaining('Step 21, ')));
  });

  it('never draws more than 400 marks and still counts every step', async () => {
    const lanes = Array.from({ length: 30 }, (_, n) => ({ lane: n ? call(n) : 'main', label: n ? `Helper ${n}` : 'Main agent' }));
    run = { ...RUN, decisions: [], attempts: [], gaps: [], lanes,
      marks: Array.from({ length: 20_000 }, (_, n) => mark(n + 1, n, 'request_received', { lane: lanes[n % 30]!.lane })) };
    const began = performance.now();
    const ruler = await open();
    expect(performance.now() - began).toBeLessThan(8000);        // jsdom; the browser is measured separately
    expect(drawn(ruler).length).toBeLessThanOrEqual(400);
    const counted = names(ruler).reduce((sum, name) => sum + Number(/^(\d+) steps/.exec(name!)?.[1] ?? 1), 0);
    expect(counted).toBe(20_000);
    expect(within(table()).getAllByRole('row')).toHaveLength(201);
    expect(screen.getByText('Steps 1 to 200 of 20000')).toBeInTheDocument();
  }, 30_000);

  it('replays an earlier moment and says how many events were known then', async () => {
    await open();
    await userEvent.selectOptions(screen.getByLabelText('Show what Aether knew'), 'After the first import (4 events)');
    expect(await screen.findByText(/Aether knew of 4 of 7 events/)).toBeInTheDocument();
    expect(asked.at(-1)).toBe(FIRST);
    await userEvent.selectOptions(screen.getByLabelText('Show what Aether knew'), 'Before the first import');
    expect(await screen.findByText(/Aether knew nothing about this session yet/)).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: /^Time ruler/ })).toBeNull();
  });

  it('says the session is no longer available when it is deleted', async () => {
    await open();
    status = 404;
    fireEvent(window, new Event('focus'));
    expect(await screen.findByText('This session is not available')).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: /^Time ruler/ })).toBeNull();
    expect(screen.queryByText('Bash: pytest')).toBeNull();
  });

  it('keeps showing the run when a check fails for another reason', async () => {
    await open();
    status = 500;
    fireEvent(window, new Event('focus'));
    expect(await screen.findByText(/could not be checked again/)).toBeInTheDocument();
    expect(screen.getByRole('group', { name: /^Time ruler/ })).toBeInTheDocument();
  });

  it.each([401, 403])('stops showing the run when access ends (%i)', async code => {
    await open();
    status = code;
    fireEvent(window, new Event('focus'));
    expect(await screen.findByText('This session is not available')).toBeInTheDocument();
    expect(screen.queryByText('Bash: pytest')).toBeNull();
  });

  it('stays on the table page being read when the session is checked again', async () => {
    run = { ...crowded(450), session_ref: REF };
    await open();
    await userEvent.click(within(table()).getAllByRole('row')[1]!);
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    const before = asked.length;
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(asked.length).toBeGreaterThan(before));
    await act(() => new Promise(done => setTimeout(done, 50)));
    expect(screen.getByText('Steps 201 to 400 of 451')).toBeInTheDocument();
  });

  it('counts a failed call once in a group', async () => {
    run = { ...RUN, gaps: [], marks: [...RUN.marks.map(item => ({ ...item, at: at(item.seq) })), mark(8, 36_000, 'session_ended')] };
    const ruler = await open();
    expect(names(ruler)[0]).toMatch(/^5 steps, .*, 1 call failed or not permitted, 1 decision$/);
  });

  it('places a gap that starts at the end of a call on the step that shows the call', async () => {
    run = { ...RUN, gaps: [{ kind: 'clock_moved_back', count: 1, from_seq: 7, to_seq: 7 }] };
    const ruler = await open();
    expect(screen.getByRole('list', { name: 'Not recorded' })).toHaveTextContent('Shown at step 6.');
    expect(within(table()).getAllByRole('row')[6]).toHaveTextContent('Clock moved back after this step');
    expect(names(ruler)[5]).toContain('Clock moved back after this step');
  });

  it('spreads steps in order while the clock was behind, and never calls them simultaneous', async () => {
    const seconds = [0, 3600, 600, 1200, 1800, 2400, 9000];
    run = { ...RUN, decisions: [], attempts: [], lanes: RUN.lanes.slice(0, 1), marks: seconds.map((s, n) => mark(n + 1, s, 'request_received')),
      gaps: [{ kind: 'clock_moved_back', count: 1, from_seq: 2, to_seq: 7 }] };
    const ruler = await open();
    expect(drawn(ruler)).toHaveLength(7);             // 3 to 6 are placed between 2 and 7
    const xs = drawn(ruler).map(xOf);
    expect([...xs].sort((a, b) => a - b)).toEqual(xs);
    expect(screen.getByText(/The computer's clock moved back during this run/)).toBeInTheDocument();
  });

  it('lists at most 20 steps that are too close together to draw apart', async () => {
    run = { ...crowded(30), marks: [...Array.from({ length: 30 }, (_, n) => mark(n + 1, n / 1000, 'request_received')), mark(31, 3600, 'session_ended')] };
    const ruler = await open();
    await userEvent.click(drawn(ruler)[0]!);
    const shown = screen.getByRole('region', { name: 'Selected step' });
    expect(shown).toHaveTextContent('30 steps too close together to draw apart');
    expect(within(shown).getAllByRole('button')).toHaveLength(20);
    expect(shown).toHaveTextContent('The table below lists all of them.');
  });

  it.each([
    [null, 'No later tool use by this agent is recorded.'],
    ['stopped', 'This agent stopped before it used another tool.'],
    ['new_request', 'A new request came in, so what this agent used next is not shown as its answer to this step.'],
  ] as const)('says why a decision has no next step (%s)', async (why, words) => {
    run = { ...RUN, decisions: [{ ...RUN.decisions[0]!, next_seq: null, no_next: why }] };
    const ruler = await open();
    await userEvent.click(drawn(ruler)[2]!);
    expect(screen.getByRole('region', { name: 'Selected step' })).toHaveTextContent(words);
  });

  it('says that the next step is unknown when the agent is unknown', async () => {
    run = { ...RUN, lanes: [...RUN.lanes, { lane: 'unknown', label: 'Agent not known' }],
      marks: RUN.marks.map(item => (item.seq === 4 ? { ...item, lane: 'unknown' } : item)),
      decisions: [{ decision_ref: `${REF}-4`, seq: 4, lane: 'unknown', trigger: 'switched', next_seq: null, no_next: null }],
      gaps: [{ kind: 'report_without_agent', count: 1, from_seq: 4, to_seq: 4 }] };
    const ruler = await open();
    await userEvent.click(drawn(ruler)[3]!);
    const shown = screen.getByRole('region', { name: 'Selected step' });
    expect(shown).toHaveTextContent('What came next is unknown, because it is not known which agent this was.');
    expect(shown).not.toHaveTextContent('No later tool use');
    expect(shown).not.toHaveTextContent('Main agent');
  });

  it('tells a screen reader how to use the ruler and when a step opens', async () => {
    const ruler = await open();
    expect(ruler).toHaveAccessibleDescription('Use the arrow keys to move between marks and Enter to open one.');
    const news = screen.getByRole('status', { name: 'Opened step' });
    expect(news).toBeEmptyDOMElement();
    await userEvent.click(drawn(ruler)[1]!);
    expect(news).toHaveTextContent('Step 2 is open. Its details are after the ruler.');
  });

  it('keeps the keyboard in the panel when a step is opened from it', async () => {
    const ruler = await open();
    await userEvent.click(drawn(ruler).find(item => item.querySelector('[data-decision]'))!);
    const panel = screen.getByRole('region', { name: 'Selected step' });
    await userEvent.click(within(panel).getByRole('button', { name: /^Step/ }));
    expect(screen.getByRole('region', { name: 'Selected step' })).toHaveFocus();
  });

  it('asks for a session when the address names none', () => {
    render(<MemoryRouter><FlightRecorder sessionRef={null} /></MemoryRouter>);
    expect(screen.getByRole('link', { name: 'Choose a session' })).toHaveAttribute('href', '/imports/agent-sessions');
    expect(asked).toEqual([]);
  });
});
