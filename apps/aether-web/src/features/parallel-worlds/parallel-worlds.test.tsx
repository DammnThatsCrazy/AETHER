import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { delay, http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { ParallelWorlds, worldsOf } from '.';
import { recipePage } from './api';

const ASKED = { change: 'rule', rule: 'preferred', version: '1', option: null, allowed: null, amount: null, currency: null, agent: null };
const LOCKED = { state: 'locked', reason: 'few_contestable', scored: 68, needed: 30, score: 0.5, baseline: 0.382, estimated: 0, not_estimated: 12, shares: [] };
const WORLD = {
  window: { start: '2026-02-12T00:00:00Z', end: '2026-03-14T00:00:00Z' }, source_truncated: false, trust: 'reported_not_verified', causal_claim: 'counterfactual_estimate',
  state: 'observed', asked: ASKED,
  counts: { decisions: 400, unchanged: 380, contestable: 12, narrowed: 0, closed: 0, not_replayable: 8, not_about_spending: 0 },
  not_replayable: { options_not_recorded: 5, rule_not_recorded: 3, price_not_recorded: 0 },
  opened: [{ option: 'copperline', decisions: 12 }],
  fork: [{ option: 'copperline', used: 0, opened: 12, shut: 0, stayed: 0 }, { option: 'brightforge', used: 12, opened: 0, shut: 0, stayed: 0 }],
  decisions: [{ decision_ref: 'd-1', agent: 'buyer', run: 'r-1', at: '2026-03-04T10:00:00Z', state: 'contestable', used: 'brightforge',
    also_used: [], open_before: ['brightforge'], open_after: ['brightforge', 'copperline'], opened: ['copperline'], shut: [], list_complete: false }],
  decisions_total: 12, estimate: LOCKED, evidence: { facts: 90, digest: 'x' },
};
const CHOICES = {
  rules: [{ rule: 'preferred', version: '1', decisions: 12 }], options: [{ name: 'copperline', decisions: 12, refused: 12 }, { name: 'brightforge', decisions: 12, refused: 0 }],
  options_total: 2, currencies: ['USD'], agents: ['buyer'],
};
const RECIPE = { recipe_ref: 'a'.repeat(32), saved_at: '2026-03-15T00:00:00Z', window: WORLD.window, asked: ASKED };

let world: () => Response | Promise<Response>;
let choices: () => Response;
let recipes: unknown[];
let canChange: boolean;
let save: () => Response;
let asked: URLSearchParams[];
let saved: unknown[];
let changed: boolean;
const API = 'http://localhost:8000/v1/choice360/worlds';
const server = setupServer(
  http.get(API, ({ request }) => { asked.push(new URL(request.url).searchParams); return world(); }),
  http.get(`${API}/choices`, () => choices()),
  http.get(`${API}/recipes`, async () => { await delay(60); return HttpResponse.json({ recipes, room: 200 - recipes.length, can_change: canChange }); }),
  http.get(`${API}/recipes/:ref`, () => HttpResponse.json({ ...RECIPE, evidence_changed: changed, ...WORLD })),
  http.post(`${API}/recipes`, async ({ request }) => { saved.push(await request.json()); return save(); }),
  http.delete(`${API}/recipes/:ref`, () => { recipes = []; return HttpResponse.json({ deleted: true }); }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  asked = [];
  saved = [];
  recipes = [];
  canChange = true;
  changed = false;
  queryCache.clear();
  world = () => HttpResponse.json(WORLD);
  choices = () => HttpResponse.json(CHOICES);
  save = () => { recipes = [RECIPE]; return HttpResponse.json(RECIPE, { status: 201 }); };
});

const open = (path = '/explore?view=worlds') => render(<MemoryRouter initialEntries={[path]}><ParallelWorlds /></MemoryRouter>);
const rowsOf = async (name: string) => within(await screen.findByRole('table', { name })).getAllByRole('row').slice(1);
const RULE = worldsOf({ change: 'rule', rule: 'preferred', version: '1' });
const last = () => Object.fromEntries(asked.at(-1)!);

describe('Parallel Worlds', () => {
  it('asks nothing until a change is chosen, and says that no real rule changes', async () => {
    open();
    expect(await screen.findByLabelText('What if')).toBeVisible();
    expect(screen.getByText(/No real rule changes/)).toBeVisible();
    expect(asked).toEqual([]);
  });

  it('replays without a rule', async () => {
    open();
    await userEvent.selectOptions(await screen.findByLabelText('Rule'), 'preferred, version 1');
    await userEvent.click(screen.getByRole('button', { name: 'Replay' }));
    await rowsOf('Decisions that would have been different');
    expect(last()).toEqual({ change: 'rule', rule: 'preferred', version: '1' });
  });

  it.each([
    ['An option had been allowed', { Option: 'copperline' }, { change: 'permission', option: 'copperline', allowed: 'true' }],
    ['An option had been refused', { Option: 'brightforge' }, { change: 'permission', option: 'brightforge', allowed: 'false' }],
    ['An option had not been there', { Option: 'brightforge' }, { change: 'option', option: 'brightforge' }],
    ['There had been a limit for each purchase', { Amount: '12.50', Currency: 'USD' }, { change: 'limit', amount: '12.50', currency: 'USD' }],
  ])('replays when %s', async (name, fields, query) => {
    open();
    await userEvent.selectOptions(await screen.findByLabelText('What if'), name);
    for (const [label, value] of Object.entries(fields)) {
      await userEvent.clear(screen.getByLabelText(label));
      await userEvent.type(screen.getByLabelText(label), value);
    }
    await userEvent.click(screen.getByRole('button', { name: 'Replay' }));
    await waitFor(() => expect(last()).toEqual(query));
  });

  it('stops at the fork: what was used solid, what would have been open hollow, and the same in a table', async () => {
    const { container } = open(RULE);
    expect(await screen.findByText(/12 of 400 decisions would have been open to another choice/)).toHaveTextContent('Which option the agents would have used then is unknown.');
    expect(container.querySelectorAll('[data-fork="used"]')).toHaveLength(1);
    expect(container.querySelectorAll('[data-fork="opened"]')).toHaveLength(1);
    const rows = await rowsOf('The options at the fork');
    expect(rows[0]).toHaveTextContent('copperline');
    expect(rows[1]).toHaveTextContent('brightforge');
    const [decision] = await rowsOf('Decisions that would have been different');
    expect(decision).toHaveTextContent('Also open: copperline');
    expect(decision).toHaveTextContent('The agent did not say that its list was complete.');
    expect(within(decision!).getByRole('link')).toHaveAttribute('href', '/choice360/d-1?agent=buyer&run=r-1');
    expect(screen.getByText('1 of 12 shown.')).toBeVisible();
    expect(container.textContent).not.toMatch(/would have chosen|likely|caused/i);
  });

  it('names every option that was used', async () => {
    world = () => HttpResponse.json({ ...WORLD, decisions: [{ ...WORLD.decisions[0], also_used: ['airfield'] }] });
    open(RULE);
    expect((await rowsOf('Decisions that would have been different'))[0]).toHaveTextContent('airfield, brightforge');
  });

  it('keeps the focus on the form after a replay', async () => {
    open();
    const button = await screen.findByRole('button', { name: 'Replay' });
    await userEvent.click(button);
    await rowsOf('Decisions that would have been different');
    expect(screen.getByRole('button', { name: 'Replay' })).toHaveFocus();
  });

  it('fills the form from an open recipe, with its period', async () => {
    recipes = [RECIPE];
    choices = () => HttpResponse.json({ ...CHOICES, rules: [{ rule: 'other', version: null, decisions: 20 }, ...CHOICES.rules] });
    open(recipePage(RECIPE.recipe_ref));
    await waitFor(() => expect(screen.getByLabelText('Rule')).toHaveDisplayValue('preferred, version 1'));
    await userEvent.click(screen.getByRole('button', { name: 'Replay' }));
    await waitFor(() => expect(last()).toEqual({ change: 'rule', rule: 'preferred', version: '1', from: WORLD.window.start, to: WORLD.window.end }));
  });

  it('keeps the period when it starts again', async () => {
    world = () => HttpResponse.json({ detail: 'no' }, { status: 503 });
    open(`${RULE}&from=2026-03-01T00%3A00%3A00Z`);
    expect(await screen.findByRole('link', { name: 'Start again' })).toHaveAttribute('href', worldsOf({ from: '2026-03-01T00:00:00Z' }));
  });

  it('always says how many decisions could not be replayed, and why', async () => {
    const first = open(RULE);
    expect(await screen.findByText(/8 decisions could not be replayed/)).toHaveTextContent('5 have no recorded options, and 3 were refused by a rule without a recorded name');
    first.unmount();
    queryCache.clear();
    world = () => HttpResponse.json({ ...WORLD, counts: { ...WORLD.counts, not_replayable: 0, unchanged: 388 }, not_replayable: { options_not_recorded: 0, rule_not_recorded: 0, price_not_recorded: 0 } });
    open(RULE);
    expect(await screen.findByText('Every decision could be replayed.')).toBeVisible();
  });

  it('says when nothing would have been different, not observed or unknown', async () => {
    const none = { ...WORLD, counts: { ...WORLD.counts, contestable: 0, unchanged: 392 }, opened: [], fork: [], decisions: [], decisions_total: 0 };
    for (const [answer, words] of [
      [none, 'None of the 392 decisions that could be replayed would have been open to anything else.'],
      [{ ...none, counts: { ...none.counts, decisions: 392, not_replayable: 0 } }, 'No decision would have been open to anything else.'],
      [{ ...none, counts: { ...none.counts, decisions: 8, unchanged: 0 } }, 'Unknown. None of these decisions could be replayed.'],
      [{ ...none, state: 'not_observed' }, 'Not observed. No agent decision is recorded in this period.'],
      [{ ...none, state: 'unknown' }, 'Unknown. The part of the record that was read holds no whole decision.'],
    ] as const) {
      world = () => HttpResponse.json(answer);
      queryCache.clear();
      const { unmount } = open(RULE);
      expect(await screen.findByText(words)).toBeVisible();
      expect(screen.queryByRole('table', { name: 'The options at the fork' })).not.toBeInTheDocument();
      unmount();
    }
  });

  it.each([
    [{ ...LOCKED, reason: 'too_few', scored: 12, score: null, baseline: null }, /It needs 30 past choices to be tested on, and there are 12/],
    [{ ...LOCKED, reason: 'not_better' }, /right for 50% of 68 past choices that it had not seen. Always guessing the option used most was right for 38%. That is not clearly better/],
    [LOCKED, /right for 50% .* 38%.*12 of these decisions have an option that was never open before/],
  ])('keeps the estimate locked with its reason', async (estimate, words) => {
    world = () => HttpResponse.json({ ...WORLD, estimate });
    open(RULE);
    const box = await screen.findByRole('region', { name: 'An estimate of the choice' });
    expect(box).toHaveTextContent('Locked');
    expect(box.textContent).toMatch(words);
    expect(within(box).queryByRole('table')).not.toBeInTheDocument();
  });

  it('shows an estimate that was earned with both scores, as shares and never as a pick', async () => {
    world = () => HttpResponse.json({ ...WORLD, estimate: { ...LOCKED, state: 'unlocked', reason: null, score: 0.8, estimated: 12, not_estimated: 0, shares: [{ option: 'copperline', share: 0.75 }, { option: 'brightforge', share: 0.25 }] } });
    open(RULE);
    const rows = await rowsOf('Estimated shares');
    expect(rows[0]).toHaveTextContent('copperline75%');
    const box = screen.getByRole('region', { name: 'An estimate of the choice' });
    expect(box).toHaveTextContent('right for 80%');
    expect(box).toHaveTextContent('right for 38%');
    expect(box).toHaveTextContent('It says nothing about any one of them');
  });

  it('saves the question, opens it again and says when the evidence changed, and deletes it', async () => {
    open(`${RULE}&from=2026-03-01T00%3A00%3A00Z`);
    await userEvent.click(await screen.findByRole('button', { name: 'Save this what-if' }));
    const note = await screen.findByText(/Saved. It keeps the question, not the answer/);
    await rowsOf('Saved what-ifs');
    expect(note).toBeVisible();
    expect(saved).toEqual([{ change: 'rule', rule: 'preferred', version: '1', from: '2026-03-01T00:00:00Z' }]);
    changed = true;
    const [row] = await rowsOf('Saved what-ifs');
    await userEvent.click(within(row!).getByRole('link', { name: 'The rule preferred, version 1, had not been there' }));
    expect(await screen.findByText(/The record has changed since this was saved/)).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Save this what-if' })).not.toBeInTheDocument();
    await userEvent.click(within((await rowsOf('Saved what-ifs'))[0]!).getByRole('button', { name: /^Delete/ }));
    await userEvent.click(within(await screen.findByRole('group', { name: 'Delete this for good?' })).getByRole('button', { name: 'Delete' }));
    expect(await screen.findByText('Nothing is saved yet.')).toBeVisible();
    expect(screen.queryByText(/The record has changed/)).not.toBeInTheDocument();
  });

  it('offers neither saving nor deleting to an account that may only read', async () => {
    canChange = false;
    recipes = [RECIPE];
    open(RULE);
    expect(await rowsOf('Saved what-ifs')).toHaveLength(1);
    await rowsOf('Decisions that would have been different');
    expect(screen.queryByRole('button', { name: /Save|Delete/ })).not.toBeInTheDocument();
  });

  it('says that it could not be saved', async () => {
    save = () => HttpResponse.json({ detail: 'no' }, { status: 403 });
    open(RULE);
    await userEvent.click(await screen.findByRole('button', { name: 'Save this what-if' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('It was not saved. Your account may not save here, or 200 are saved already.');
  });

  it('says that imported sessions are not replayed', async () => {
    open();
    expect(await screen.findByText(/Your imported sessions are not replayed/)).toBeVisible();
  });

  it('tells a failure, no permission and an empty record apart', async () => {
    world = () => HttpResponse.json({ detail: { code: 'facts_unavailable' } }, { status: 503 });
    const first = open(RULE);
    expect(await screen.findByText('This could not be replayed')).toBeVisible();
    first.unmount();
    queryCache.clear();
    choices = () => HttpResponse.json({ rules: [], options: [], options_total: 0, currencies: [], agents: [] });
    const second = open();
    expect(await screen.findByText('No agent decision is recorded yet')).toBeVisible();
    second.unmount();
    queryCache.clear();
    choices = () => HttpResponse.json({ detail: 'no' }, { status: 403 });
    open();
    expect(await screen.findByText(/may not see the agents/i)).toBeVisible();
  });

  it('does not call the next question gone while it loads', async () => {
    const user = userEvent.setup();
    world = () => HttpResponse.json({ detail: 'no' }, { status: 403 });
    open(RULE);
    expect(await screen.findByText('This what-if is gone')).toBeVisible();
    world = () => new Promise<Response>(() => {});
    await user.selectOptions(screen.getByLabelText('What if'), 'option');
    await user.type(screen.getByLabelText('Option'), 'copperline{Enter}');
    expect(screen.queryByText('This what-if is gone')).not.toBeInTheDocument();
  });
});
