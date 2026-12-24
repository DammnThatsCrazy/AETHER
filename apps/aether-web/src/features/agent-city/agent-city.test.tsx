import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { AgentCityPage } from '@aether-app/pages/agent-city';

const task = (ref: string, agent: string, started: string, ended: string | null, state: string, reopened: string | null = null) => ({
  ref, agent, started_at: `2026-03-${started}:00:00+00:00`, ended_at: ended && `2026-03-${ended}:00:00+00:00`, state,
  reopened_at: reopened && `2026-03-${reopened}:00:00+00:00`,
});
const CITY = {
  synthetic: true, company: 'Harborlight Pay',
  companies: [
    { name: 'Harborlight Pay', sign_in: 'visitor@harborlight.agent-city.example', current: true },
    { name: 'Lumenfold Studio', sign_in: 'visitor@lumen.agent-city.example', current: false },
  ],
  window: { start: '2026-03-02T00:00:00+00:00', second_week: '2026-03-09T00:00:00+00:00', end: '2026-03-16T00:00:00+00:00' },
  agents: ['buyer', 'payer'],
  tasks: [
    task('t-1', 'payer', '02T09', '02T11', 'succeeded', '07T09'),
    task('t-2', 'buyer', '03T09', '03T12', 'failed'),
    task('t-3', 'buyer', '04T09', null, 'no_result'),
    task('t-4', 'payer', '05T09', '05T10', 'succeeded'),
  ],
  stories: [{ key: 'payment', title: 'The USD 100 payment', question: 'Did it hold?', answer: 'No, it was reopened.',
    decision: { ref: 'd-payment', agent: 'payer', run: 'r-payment' } }],
};

let body: object | null;
const server = setupServer(http.get('http://localhost:8000/v1/agent-city', () => (
  body ? HttpResponse.json(body) : HttpResponse.json({ detail: { code: 'not_found' } }, { status: 404 }))));
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => { body = CITY; queryCache.clear(); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

const HOUR = 3_600_000;
const START = Date.parse(CITY.window.start);
const open = async () => {
  render(<MemoryRouter><AgentCityPage /></MemoryRouter>);
  return screen.findByRole('slider', { name: 'Moment' });
};
const moveTo = (slider: HTMLElement, day: string) =>
  fireEvent.change(slider, { target: { value: String((Date.parse(`2026-03-${day}:00:00Z`) - START) / HOUR) } });
const table = () => within(screen.getByRole('table', { name: 'Tasks by agent at this moment' })).getAllByRole('row').slice(1)
  .map(row => within(row).getAllByRole('cell').filter(cell => !cell.querySelector('dl')).map(cell => cell.textContent));
const drawn = () => [...document.querySelectorAll('[data-task]')].map(mark => `${mark.getAttribute('data-task')} ${mark.getAttribute('data-look')}`).sort();

describe('Agent city', () => {
  it('says that it is made up, whose view this is and how to see another', async () => {
    await open();
    expect(screen.getByText(/made-up/i)).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Harborlight Pay' })).toBeVisible();
    const others = screen.getByRole('list', { name: 'Other companies' });
    expect(others).toHaveTextContent('Lumenfold Studio');
    expect(others).toHaveTextContent('visitor@lumen.agent-city.example');
    expect(others).not.toHaveTextContent('Harborlight');
  });

  it('opens on the last moment, with every task', async () => {
    await open();
    expect(drawn()).toEqual(['t-1 reopened', 't-2 failed', 't-3 no_result', 't-4 succeeded']);
    // agent, started, succeeded, reopened, failed, no result yet
    expect(table()).toEqual([['buyer', '2', '0', '0', '1', '1'], ['payer', '2', '1', '1', '0', '0'], ['All agents', '4', '1', '1', '1', '1']]);
  });

  it('draws the few that did not simply succeed over the many that did', async () => {
    await open();
    expect([...document.querySelectorAll('[data-task]')].map(mark => mark.getAttribute('data-look'))).toEqual(['succeeded', 'no_result', 'reopened', 'failed']);
  });

  it('gives a phone the same numbers in one column', async () => {
    await open();
    const all = within(screen.getByRole('table')).getByRole('row', { name: /^All agents/ });
    expect(all.querySelector('dl')).toHaveTextContent('Started4Succeeded1Reopened1Failed1No result yet1');
  });

  it('reads the mark that is pointed at, where it is drawn', async () => {
    await open();
    const drawing = screen.getByRole('img', { name: /one lane per agent/ });
    for (const [ref, words] of [['t-3', 'buyer, no result yet, started'], ['t-2', 'buyer, failed, started'], ['t-1', 'payer, succeeded, later reopened']] as const) {
      const [x, y] = document.querySelector(`[data-task="${ref}"] g`)!.getAttribute('transform')!.match(/[\d.]+/g)!.map(Number);
      fireEvent.pointerLeave(drawing);
      fireEvent(drawing, new MouseEvent('pointermove', { bubbles: true, clientX: x!, clientY: y! }));
      expect(screen.getByText(new RegExp(`^${words}`))).toBeInTheDocument();
    }
  });

  it('shows nothing at the first moment', async () => {
    const slider = await open();
    fireEvent.change(slider, { target: { value: '0' } });
    expect(drawn()).toEqual([]);
    expect(table().at(-1)).toEqual(['All agents', '0', '0', '0', '0', '0']);
  });

  it('shows only what had happened by the chosen moment', async () => {
    const slider = await open();
    moveTo(slider, '02T10');
    expect(drawn()).toEqual(['t-1 no_result']);
    moveTo(slider, '03T10');
    expect(drawn()).toEqual(['t-1 succeeded', 't-2 no_result']);
    expect(slider).toHaveAttribute('aria-valuetext', expect.stringContaining('Day 2'));
  });

  it('plays from the start through the same moments, and dragging takes over', async () => {
    const slider = await open();
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole('button', { name: 'Play' }));
    expect(slider).toHaveValue('0');
    let steps = 0;
    while (Number((slider as HTMLInputElement).value) < 34 && steps++ < 200) act(() => { vi.advanceTimersToNextTimer(); });
    expect(slider).toHaveValue('34');
    const played = [drawn(), table()];
    moveTo(slider, '05T12');
    moveTo(slider, '03T10');
    expect([drawn(), table()]).toEqual(played);
    expect(screen.getByRole('button', { name: 'Play' })).toBeVisible();
    act(() => { vi.advanceTimersByTime(5000); });
    expect(slider).toHaveValue('34');
  });

  it('stops by itself at the last moment', async () => {
    const slider = await open();
    vi.useFakeTimers();
    fireEvent.change(slider, { target: { value: '334' } });
    fireEvent.click(screen.getByRole('button', { name: 'Play' }));
    act(() => { vi.advanceTimersByTime(5000); });
    expect(slider).toHaveValue('336');
    expect(screen.getByRole('button', { name: 'Play' })).toBeVisible();
  });

  it('does not play for a person who asked for less motion, and stops when they ask', async () => {
    let tell = () => {};
    const query = { matches: false, addEventListener: (_: string, on: () => void) => { tell = on; }, removeEventListener: () => {} };
    vi.stubGlobal('matchMedia', () => query);
    const slider = await open();
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole('button', { name: 'Play' }));
    query.matches = true;
    act(() => tell());
    act(() => { vi.advanceTimersByTime(5000); });
    expect(slider).toHaveValue('0');
    expect(screen.queryByRole('button', { name: /Play|Pause/ })).not.toBeInTheDocument();
    expect(screen.getByText(/less motion/)).toBeVisible();
  });

  it('works by keyboard', async () => {
    await open();
    await userEvent.tab();
    expect(screen.getByRole('button', { name: 'Play' })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole('slider', { name: 'Moment' })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole('button', { name: 'Show the answer' })).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    expect(screen.getByText('No, it was reopened.')).toBeVisible();
  });

  it('asks before it answers, and leads to the evidence', async () => {
    await open();
    expect(screen.getByText('Did it hold?')).toBeVisible();
    expect(screen.queryByText('No, it was reopened.')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: /evidence/i })).toHaveAttribute('href', '/choice360/d-payment?agent=payer&run=r-payment');
  });

  it('says so when a company has no story to open yet', async () => {
    body = { ...CITY, stories: [] };
    await open();
    expect(screen.getByText(/No story/)).toBeVisible();
  });

  it('offers another try when the city could not be loaded', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    server.use(http.get('http://localhost:8000/v1/agent-city', () => new HttpResponse(null, { status: 503 }), { once: true }));
    render(<MemoryRouter><AgentCityPage /></MemoryRouter>);
    expect(await screen.findByText('The city could not be loaded')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: /try again|retry/i }));
    expect(await screen.findByRole('slider')).toBeVisible();
    vi.restoreAllMocks();
  });

  it('has nothing for a normal account', async () => {
    body = null;
    render(<MemoryRouter><AgentCityPage /></MemoryRouter>);
    expect(await screen.findByText('Nothing here for this account')).toBeVisible();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/visitor@|Harborlight/);
  });

  it('opens a story about a dropped option in Ghost Market', async () => {
    body = { ...CITY, stories: [{ key: 'default', title: 'The invisible default', question: 'Why?', answer: 'A rule.', decision: null, ghosts: { option: 'copperline' }, worlds: { change: 'rule', rule: 'preferred', version: '1' } },
      { key: 'update', title: 'The provider update', question: 'What?', answer: 'Three.', decision: null, weather: { kind: 'provider', name: 'relaybox', version: '2' } }] };
    await open();
    expect(screen.getAllByRole('link', { name: 'Look at the evidence' }).map(link => link.getAttribute('href'))).toEqual([
      '/explore?view=ghosts&option=copperline', '/explore?view=weather&kind=provider&name=relaybox&version=2']);
    expect(screen.getByRole('link', { name: 'Replay it without the rule' })).toHaveAttribute('href', '/explore?view=worlds&change=rule&rule=preferred&version=1');
  });

  it('opens the leaderboard for the story about work that came back', async () => {
    body = { ...CITY, stories: [{ key: 'held', title: 'The work that came back', question: 'Whose held?', answer: 'Support.',
      decision: { ref: 'd-1', agent: 'copperline-returns', run: 'r-1' }, leaderboard: true }] };
    open();
    expect(await screen.findByRole('link', { name: 'Look at the evidence' })).toHaveAttribute('href', '/explore?view=leaderboard');
    expect(screen.getByRole('link', { name: 'Walk back from one that came back' })).toHaveAttribute('href', '/choice360/d-1?agent=copperline-returns&run=r-1');
  });
});
