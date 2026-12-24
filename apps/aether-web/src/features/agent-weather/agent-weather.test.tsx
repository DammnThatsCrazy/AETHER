import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { AgentWeather, weatherOf } from '.';

const ends = (more = {}) => ({ finished: 0, recovered: 0, failed: 0, stalled: 0, open: 0, ...more });
const task = (name: string, end: string, more = {}) => ({
  task: name, agent: `agent-${name}`, run: `r-${name}`, started_at: '2026-03-04T16:00:00Z', met_at: '2026-03-04T16:03:00Z', ended_at: '2026-03-04T16:09:00Z',
  last_at: '2026-03-04T16:09:00Z', end, problem_with_it: end === 'recovered', switched_to: null, decision_ref: `d-${name}`, ...more,
});
const FRONT = {
  state: 'observed', kind: 'provider', name: 'relaybox', version: '2', previous: null, first_seen: '2026-03-04T16:03:00Z', until: '2026-03-14T00:00:00Z',
  before: 'no', compared_from: '2026-03-04T16:03:00Z',
  exposed: { tasks: 3, agents: 3, compared: 3, ends: ends({ finished: 1, recovered: 1, stalled: 1 }), list: [
    task('one', 'recovered', { switched_to: 'sendwell' }), task('two', 'finished'), task('three', 'stalled', { ended_at: null })] },
  not_exposed: { tasks: 200, ends: ends({ finished: 180, failed: 20 }) },
  unknown: { tasks: 12, version_not_recorded: 8, nothing_recorded: 4, start_not_read: 0 },
};
const WEATHER = {
  window: { start: '2026-02-12T00:00:00Z', end: '2026-03-14T00:00:00Z' }, source_truncated: false, trust: 'reported_not_verified', front: null,
  changes: [{ kind: 'provider', name: 'relaybox', version: '2', previous: null, first_seen: '2026-03-04T16:03:00Z', last_seen: '2026-03-04T16:30:00Z', tasks: 8, agents: 8 },
    { kind: 'rule', name: 'spend', version: '4', previous: '3', first_seen: '2026-03-02T10:00:00Z', last_seen: '2026-03-03T10:00:00Z', tasks: 5, agents: 1 }],
  changes_total: 2,
  now: [{ kind: 'provider', name: 'relaybox', version: '1', agents: ['slow'], agents_total: 1, tasks: 2, last_seen: '2026-03-04T10:00:00Z', later_version: true },
    { kind: 'model', name: 'm-1', version: null, agents: ['a', 'b'], agents_total: 9, tasks: 30, last_seen: '2026-03-04T10:00:00Z', later_version: null }],
  now_total: 2,
};
const SESSIONS = {
  trust: 'reported_not_verified', sessions: 3, more: false, instructions_not_recorded: 0, gaps: [{ kind: 'call_without_result', count: 3 }],
  dependencies: [{ kind: 'program', name: 'claude_code', version: '2.1.0', sessions: 3, not_ended: 1, calls: 40, failed_calls: 4, first_seen: '2026-03-04T10:00:00Z', last_seen: '2026-03-05T10:00:00Z' }],
};

let weather: () => Response | Promise<Response>;
let sessions: () => Response;
let asked: URLSearchParams[];
const server = setupServer(
  http.get('http://localhost:8000/v1/choice360/weather', ({ request }) => { asked.push(new URL(request.url).searchParams); return weather(); }),
  http.get('http://localhost:8000/v1/choice360/weather/sessions', () => sessions()),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  asked = [];
  queryCache.clear();
  weather = () => HttpResponse.json(WEATHER);
  sessions = () => HttpResponse.json(SESSIONS);
});

const open = (path = '/explore?view=weather') => render(<MemoryRouter initialEntries={[path]}><AgentWeather /></MemoryRouter>);
const rowsOf = async (name: string) => within(await screen.findByRole('table', { name })).getAllByRole('row').slice(1);
const RELAY = weatherOf({ kind: 'provider', name: 'relaybox', version: '2' });

describe('Agent Weather', () => {
  it('lists each version when it was first used, with the one before or that none is on record', async () => {
    open();
    const rows = await rowsOf('First used in this period');
    expect(rows[0]).toHaveTextContent('relaybox 2');
    expect(rows[0]).toHaveTextContent('No earlier version on record');
    expect(rows[1]).toHaveTextContent('After 3');
    expect(within(rows[0]!).getByRole('link')).toHaveAttribute('href', RELAY);
  });

  it('draws one change through the tasks that met it, with the same in a table', async () => {
    weather = () => HttpResponse.json({ ...WEATHER, front: FRONT });
    const { container } = open(RELAY);
    const rows = await rowsOf('Tasks that used it');
    expect(Object.fromEntries(asked[0]!)).toEqual({ kind: 'provider', name: 'relaybox', version: '2' });
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent('Finished after a problem');
    expect(rows[0]).toHaveTextContent('Switched to sendwell');
    expect(rows[2]).toHaveTextContent('Stopped without a recorded end');
    expect(within(rows[0]!).getAllByRole('link')[0]).toHaveAttribute('href', '/choice360/d-one?agent=agent-one&run=r-one');
    expect(container.querySelectorAll('[data-task]')).toHaveLength(3);
    expect(container.querySelector('[data-front]')!.getAttribute('d')!.match(/[ML]/g)).toHaveLength(3);
  });

  it('does not call a use without a recorded version a change', async () => {
    weather = () => HttpResponse.json({ ...WEATHER, front: { ...FRONT, version: null } });
    open(weatherOf({ kind: 'provider', name: 'relaybox', version: null }));
    await rowsOf('Tasks that used it');
    expect(Object.fromEntries(asked[0]!)).toEqual({ kind: 'provider', name: 'relaybox' });
    expect(screen.getByText(/used it, first on/)).toHaveTextContent('Its version is not recorded, so this may not be a change.');
  });

  it('puts the tasks that did not use it beside it, and counts the unknown ones', async () => {
    weather = () => HttpResponse.json({ ...WEATHER, front: FRONT });
    open(RELAY);
    const rows = await rowsOf('How the tasks ended');
    expect(rows[0]).toHaveTextContent('Exposed');
    expect(rows[1]).toHaveTextContent('Not exposed');
    expect(rows[1]).toHaveTextContent('180');
    expect(screen.getByText(/12 more tasks/)).toHaveTextContent('8 used relaybox without a recorded version, and 4 name nothing that they used');
  });

  it('never says that a change caused an end, and predicts nothing', async () => {
    weather = () => HttpResponse.json({ ...WEATHER, front: FRONT });
    const { container } = open(RELAY);
    await rowsOf('Tasks that used it');
    expect(container.textContent).toContain('It does not say why a task ended as it did');
    expect(container.textContent).not.toMatch(/caused|because of|due to|will |likely|forecast/i);
  });

  it('says which agents depend on what, and where another version was first used later, which need not be newer', async () => {
    open();
    const rows = await rowsOf('What agents depend on');
    expect(rows[0]).toHaveTextContent('Another version was first used later');
    expect(document.body).not.toHaveTextContent(/newer/);
    expect(rows[1]).toHaveTextContent('a, b and 7 more');
  });

  it.each([['not_observed', 'Not observed. No agent here used relaybox 2 in this period.'], ['unknown', 'Unknown. relaybox 2 is not in the part of the record that was read.']])('answers when it is %s', async (state, words) => {
    weather = () => HttpResponse.json({ ...WEATHER, front: { state } });
    open(RELAY);
    expect(await screen.findByText(words)).toBeVisible();
    expect(screen.queryByRole('table', { name: 'Tasks that used it' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Show every change' })).toHaveAttribute('href', '/explore?view=weather');
  });

  it('keeps own sessions apart, with their gaps', async () => {
    open();
    const own = await screen.findByRole('region', { name: 'Your imported sessions' });
    const [row] = within(await within(own).findByRole('table')).getAllByRole('row').slice(1);
    expect(row).toHaveTextContent('Claude Code 2.1.0');
    expect(own).toHaveTextContent('3 tool calls have no recorded result.');
    expect(own).toHaveTextContent('not part of the numbers above');
  });

  it('tells a failure, no permission and nothing recorded apart', async () => {
    weather = () => HttpResponse.json({ detail: { code: 'facts_unavailable' } }, { status: 503 });
    open();
    expect(await screen.findByText('Agent Weather could not be loaded')).toBeVisible();
    weather = () => HttpResponse.json({ ...WEATHER, changes: [], changes_total: 0, now: [], now_total: 0 });
    await userEvent.click(screen.getByRole('button', { name: /retry|try again/i }));
    expect(await screen.findByText(/No agent names a provider, model, rule or instructions/)).toBeVisible();
    queryCache.clear();
    weather = () => HttpResponse.json({ detail: 'no' }, { status: 403 });
    open();
    expect(await screen.findByText(/may not see the agents/i)).toBeVisible();
  });

  it('does not call it the first use when it was in use before or the start was not read', async () => {
    const model = { kind: 'model', name: 'm-1', version: null };
    weather = () => HttpResponse.json({ ...WEATHER, front: { ...FRONT, ...model, before: 'yes' } });
    const first = open(weatherOf(model as never));
    expect(await screen.findByText(/agents used it/)).toHaveTextContent('It was already in use when this period began.');
    expect(screen.getByText(/agents used it/)).not.toHaveTextContent('first');
    first.unmount();
    queryCache.clear();
    weather = () => HttpResponse.json({ ...WEATHER, source_truncated: true, front: { ...FRONT, before: 'unknown' } });
    open(RELAY);
    expect(await screen.findByText(/agents used it/)).toHaveTextContent('It may have been in use before the part of the record that was read.');
    expect(screen.getByText(/agents used it/)).not.toHaveTextContent('first');
  });

  it('compares only the tasks of the same time and says how many it leaves out', async () => {
    weather = () => HttpResponse.json({ ...WEATHER, front: { ...FRONT, exposed: { ...FRONT.exposed, compared: 2 }, unknown: { tasks: 1, version_not_recorded: 0, nothing_recorded: 0, start_not_read: 1 } } });
    open(RELAY);
    const rows = await rowsOf('How the tasks ended');
    expect(rows[0]).toHaveTextContent('2 tasks');
    expect(screen.getByText(/1 exposed task was at work outside this time/)).toBeVisible();
    expect(screen.getByText(/1 more task:/)).toHaveTextContent('1 began before the part of the record that was read');
  });

  it('keeps the period of the address in every link', async () => {
    weather = () => HttpResponse.json({ ...WEATHER, front: FRONT });
    open('/explore?view=weather&from=2026-03-01T00%3A00%3A00Z&to=2026-03-09T00%3A00%3A00Z');
    for (const name of ['spend 4', 'm-1', 'Show every change']) {
      const to = new URL((await screen.findByRole('link', { name })).getAttribute('href')!, 'http://x').searchParams;
      expect([to.get('from'), to.get('to')]).toEqual(['2026-03-01T00:00:00Z', '2026-03-09T00:00:00Z']);
    }
  });

  it('says that no use without a version is on record, not that nobody used it', async () => {
    weather = () => HttpResponse.json({ ...WEATHER, front: { state: 'not_observed' } });
    open('/explore?view=weather&kind=provider&name=relaybox');
    expect(await screen.findByText('Not observed. No agent here used relaybox without a recorded version in this period.')).toBeVisible();
  });

  it('says what it leaves out', async () => {
    weather = () => HttpResponse.json({ ...WEATHER, source_truncated: true, changes_total: 140, front: { ...FRONT, exposed: { ...FRONT.exposed, tasks: 130 } } });
    open(RELAY);
    expect(await screen.findByText(/older work was not read/i)).toBeVisible();
    expect(screen.getByText('The first 3 of 130 tasks are listed.')).toBeVisible();
  });

  it('shows a change of instructions as "after", by name and digest, for agents and for own sessions', async () => {
    const instruction = { kind: 'instruction', name: 'support-guide', version: 'ab12cd34ef56ab12cd34ef56ab12cd34' };
    weather = () => HttpResponse.json({ ...WEATHER, front: { ...FRONT, ...instruction, previous: '99887766554433221100aabbccddeeff' },
      changes: [{ ...WEATHER.changes[0], ...instruction, previous: '99887766554433221100aabbccddeeff' }], changes_total: 1 });
    sessions = () => HttpResponse.json({ ...SESSIONS, instructions_not_recorded: 2,
      dependencies: [...SESSIONS.dependencies, { ...SESSIONS.dependencies[0], kind: 'instruction', name: 'CLAUDE.md', version: 'ab12cd34ef56ab12cd34ef56ab12cd34' }] });
    const { container } = open(weatherOf(instruction as never));
    const rows = await rowsOf('First used in this period');
    expect(rows[0]).toHaveTextContent('Instructions. After 99887766');
    expect(rows[0]).toHaveTextContent('support-guide ab12cd34');
    expect(rows[0]).not.toHaveTextContent('ab12cd34ef56');
    expect(within(rows[0]!).getByRole('link')).toHaveAttribute('href', expect.stringContaining('ab12cd34ef56ab12cd34ef56ab12cd34'));
    const own = await rowsOf('What your sessions shared');
    expect(own[1]).toHaveTextContent('CLAUDE.md ab12cd34');
    expect(screen.getByText(/2 of these sessions do not say which instructions/)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/because/i);
  });

  it('does not say that a version was not used while its answer still loads', async () => {
    const user = userEvent.setup();
    weather = () => HttpResponse.json({ ...WEATHER, front: { state: 'not_observed' } });
    open(weatherOf({ kind: 'provider', name: 'quiet', version: '1' }));
    expect(await screen.findByText(/No agent here used quiet 1/)).toBeVisible();
    weather = () => new Promise<Response>(() => {});
    await user.click(within((await rowsOf('First used in this period'))[1]!).getByRole('link'));
    expect(screen.queryByText(/No agent here used/)).not.toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'First used in this period' })).toBeVisible();
  });
});
