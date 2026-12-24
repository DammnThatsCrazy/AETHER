import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ThemeProvider, queryCache } from '@aether/ui';
import { Choice360 } from '@aether-app/features/choice-360';
import { PeopleRuleBlock } from '@aether-app/pages/settings/people-rule-block';

const none = { state: 'unknown', options: [], evidence: [] };
const AT = '2026-03-04T09:00:00.000Z';
const decision = (person: object) => ({
  decision_ref: 'd-1', source: 'tracked_agent', state: 'available', decided_at: AT, trigger: 'selected_action',
  asked_by: [person, { kind: 'agent', ref: 'buyer', state: 'known' }],
  facts: { available: none, permitted: none, recommended: none, selected: none, attempted: none, replaced: none, fulfilled: none },
  free_choice: 'not_shown', options: [], path: [], reason: null, permission: null, gaps: [],
  result: { state: 'unknown', tests: [], pull_request: null, held: 'not_recorded', later: [] },
  evidence_count: { present: 1, expected: 9 }, fingerprint: { version: 1, options: 0, retries: 0, switches: 0, reversals: 0 },
});

let ceiling: string;
let group: object;
let journey: object;
let rule: { ceiling: string; group_floor: number; can_change: boolean };
const asked: (string | null)[] = [];
const saved: unknown[] = [];
const RANK = ['groups', 'work_only', 'full'];
const server = setupServer(
  http.get('http://localhost:8000/v1/choice360/decisions/d-1', ({ request }) => {
    const wanted = new URL(request.url).searchParams.get('people');
    asked.push(wanted);
    if (wanted && RANK.indexOf(wanted) > RANK.indexOf(ceiling)) {
      return HttpResponse.json({ detail: { code: 'people_above_ceiling', people_ceiling: ceiling } }, { status: 403 });
    }
    const people = wanted ?? (ceiling === 'groups' ? 'groups' : 'work_only');
    return HttpResponse.json({
      decision: decision(people === 'groups' ? { kind: 'person', ref: null, state: 'withheld' } : { kind: 'person', ref: 'sam', state: 'known' }),
      arrivals: [], source_truncated: false, people, people_ceiling: ceiling,
      group: people === 'groups' ? group : null, journey: people === 'full' ? journey : null,
    });
  }),
  http.get('http://localhost:8000/v1/choice360/people', () => HttpResponse.json(rule)),
  http.put('http://localhost:8000/v1/choice360/people', async ({ request }) => {
    const body = await request.json() as object;
    saved.push(body);
    rule = { ...rule, ...body };
    return HttpResponse.json(rule);
  }),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  ceiling = 'full';
  group = { state: 'known', name: 'Operations' };
  journey = { state: 'shown', truncated: false, events: [{ kind: 'order_opened', at: AT }] };
  rule = { ceiling: 'work_only', group_floor: 5, can_change: true };
  asked.length = saved.length = 0;
  queryCache.clear();
  vi.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => { server.resetHandlers(); vi.restoreAllMocks(); });

const open = async () => {
  render(<MemoryRouter><Choice360 decisionRef="d-1" agent="buyer" /></MemoryRouter>);
  await screen.findByText(/^Asked by/);
};
const dial = () => screen.getByRole('combobox', { name: 'How people are shown' });
const choose = async (name: string) => userEvent.selectOptions(dial(), name);

describe('How people are shown in Choice 360', () => {
  it('takes what the person did off the page when it cannot be checked again', async () => {
    await open();
    await choose('Full');
    await screen.findByRole('table', { name: 'What the person did around that time' });
    server.use(http.get('http://localhost:8000/v1/choice360/decisions/d-1',
      () => HttpResponse.json({ detail: { code: 'people_log_unavailable' } }, { status: 503 })));
    window.dispatchEvent(new Event('focus'));
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be checked again');
    expect(screen.queryByRole('table', { name: 'What the person did around that time' })).not.toBeInTheDocument();
    expect(screen.getByText('Not shown until it can be checked again.')).toBeInTheDocument();
  });

  it('offers only what the admin allows', async () => {
    ceiling = 'work_only';
    await open();
    expect(within(dial()).getAllByRole('option').map(option => option.textContent)).toEqual(['Groups only', 'Work only']);
    expect(dial()).toHaveValue('work_only');
    expect(screen.queryByText(/audit log/)).not.toBeInTheDocument();
  });

  it('says that Full is logged before it is chosen', async () => {
    await open();
    expect(screen.getByText('Full also shows what the person did around that time. Each view of it is written to the audit log.')).toBeInTheDocument();
    expect(asked).toEqual([null]);
  });

  it('names the group and not the person, and keeps the keyboard where it was', async () => {
    await open();
    expect(screen.getByText('Asked by: sam → buyer')).toBeInTheDocument();
    dial().focus();
    await choose('Groups only');
    expect(await screen.findByText('Asked by: Someone in Operations → buyer')).toBeInTheDocument();
    expect(screen.queryByText(/sam/)).not.toBeInTheDocument();
    expect(dial()).toHaveFocus();
  });

  it('says when no group is large enough', async () => {
    ceiling = 'groups';
    group = { state: 'none_large_enough', name: null };
    await open();
    expect(screen.getByText('Asked by: Someone, in no group large enough to name → buyer')).toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: 'How people are shown' })).not.toBeInTheDocument();
    expect(screen.getByText('Your admin allows Groups only.')).toBeInTheDocument();
  });

  it('lists what the person did in Full, as kinds and times', async () => {
    await open();
    await choose('Full');
    const table = await screen.findByRole('table', { name: 'What the person did around that time' });
    expect(within(table).getByRole('row', { name: /order opened/ })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'What the person did around that time' })).toBeVisible();
    expect(screen.getByText(/One day before the decision to one day after/)).toBeInTheDocument();
  });

  it.each([
    [{ state: 'shown', truncated: true, events: [{ kind: 'click', at: AT }] }, 'There is more than is shown here.'],
    [{ state: 'shown', truncated: false, events: [] }, 'Nothing is recorded for that time.'],
    [{ state: 'not_shared', truncated: false, events: [] }, "Not shown: this person's consent does not cover it."],
    [{ state: 'not_linked', truncated: false, events: [] }, 'Not shown: the record does not show that this person gave the agent its permission.'],
    [{ state: 'withheld', truncated: false, events: [] }, 'Not shown: you may not see this person.'],
  ])('explains a journey that is %o', async (given, words) => {
    journey = given;
    await open();
    await choose('Full');
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it('goes back to what is allowed when the admin lowers the ceiling', async () => {
    await open();
    ceiling = 'groups';
    await choose('Full');
    expect(await screen.findByText(/Your admin now allows less/)).toBeInTheDocument();
    expect(await screen.findByText('Asked by: Someone in Operations → buyer')).toBeInTheDocument();
    expect(asked).toEqual([null, 'full', null]);
  });

  it('asks again for a setting that was refused before', async () => {
    await open();
    ceiling = 'groups';
    await choose('Full');
    await screen.findByText(/Your admin now allows less/);
    await screen.findByText('Asked by: Someone in Operations → buyer');
    ceiling = 'full';                       // the admin allows it again, and the page reads the decision again
    fireEvent.focus(window);
    await screen.findByText('Asked by: sam → buyer');
    await choose('Full');
    expect(await screen.findByText(/order opened/i)).toBeInTheDocument();
    expect(dial()).toHaveDisplayValue('Full');
  });
});

describe('The rule for people in settings', () => {
  const block = () => render(<ThemeProvider><PeopleRuleBlock /></ThemeProvider>);

  it('lets an admin raise the ceiling and the floor', async () => {
    block();
    await userEvent.click(await screen.findByRole('button', { name: 'Full' }));
    const floor = screen.getByRole('spinbutton', { name: 'Smallest group that can be named' });
    await userEvent.clear(floor);
    await userEvent.type(floor, '8');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(saved).toEqual([{ ceiling: 'full', group_floor: 8 }]));
    expect(await screen.findByText('Saved.')).toBeInTheDocument();
  });

  it.each(['4', '', '5.5'])('cannot send a floor of "%s"', async value => {
    block();
    const floor = await screen.findByRole('spinbutton', { name: 'Smallest group that can be named' });
    await userEvent.clear(floor);
    if (value) await userEvent.type(floor, value);
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(screen.getByText('Use a whole number from 5 to 10,000.')).toBeInTheDocument();
  });

  it('shows the rule and no controls to someone who may not change it', async () => {
    rule = { ceiling: 'groups', group_floor: 6, can_change: false };
    block();
    expect(await screen.findByText('Groups only')).toBeInTheDocument();
    expect(screen.getByText('6 people')).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('says when a change was not saved', async () => {
    server.use(http.put('http://localhost:8000/v1/choice360/people', () => HttpResponse.json({}, { status: 503 })));
    block();
    await userEvent.click(await screen.findByRole('button', { name: 'Full' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Not saved. The rule is unchanged.')).toBeInTheDocument();
  });

  it('is absent where Choice 360 is off', async () => {
    let reads = 0;
    server.use(http.get('http://localhost:8000/v1/choice360/people', () => { reads += 1; return HttpResponse.json({}, { status: 404 }); }));
    const { container } = block();
    await waitFor(() => expect(reads).toBeGreaterThan(0));
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
