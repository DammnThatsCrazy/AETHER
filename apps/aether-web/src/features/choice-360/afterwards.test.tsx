import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { Afterwards } from './afterwards';

const fork = (decision_ref: string, more = {}) => ({
  decision_ref, at: '2026-03-04T10:00:00Z', known: true, used: ['ledgerly'], others: [], tried: [], refused: [], unfit: [], list_complete: false, ...more,
});
const REWIND = {
  state: 'observed', agent: 'returns', run: 'r-1', task: 't-1', ended: { outcome: 'reopened', at: '2026-03-06T10:00:00Z' }, accepted_later: null,
  forks: [fork('d-form', { used: ['formwise'] }), fork('d-middle', { known: false, used: [] }), fork('d-first', { others: ['notewell'], refused: ['slowly'], unfit: ['weakly'], tried: ['quickly'] })],
  earliest: 'd-first', complete: true,
};
const ECHOES = {
  state: 'observed', shape: { options: ['ledgerly', 'notewell'], refused: [], tried: [], used: ['ledgerly'], worked: true },
  found: [{ decision_ref: 'd-9', agent: 'support', run: 'r-9', at: '2026-03-05T10:00:00Z', work: 'taken_back' }],
  total: 12, counts: { held: 7, taken_back: 2, failed: 1, not_over: 1, unclear: 0, no_verdict: 1 },
};
let rewind: () => Response;
let echoes: () => Response;
let asked: URLSearchParams[];
const server = setupServer(
  http.get('http://localhost:8000/v1/choice360/rewind', ({ request }) => { asked.push(new URL(request.url).searchParams); return rewind(); }),
  http.get('http://localhost:8000/v1/choice360/echoes', () => echoes()),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  asked = [];
  queryCache.clear();
  rewind = () => HttpResponse.json(REWIND);
  echoes = () => HttpResponse.json(ECHOES);
});
const open = () => render(<MemoryRouter><Afterwards decisionRef="d-form" agent="returns" run="r-1" /></MemoryRouter>);

describe('what happened afterwards', () => {
  it('walks back from the end and marks the earliest decision with another open option', async () => {
    const { container } = open();
    const steps = within(await screen.findByRole('list', { name: 'Decisions, newest first' })).getAllByRole('listitem');
    expect(Object.fromEntries(asked[0]!)).toEqual({ decision: 'd-form', agent: 'returns', run: 'r-1' });
    expect(steps).toHaveLength(3);
    expect(steps[0]).toHaveTextContent('This decision');
    expect(within(steps[0]!).queryByRole('link')).toBeNull();
    expect(steps[1]).toHaveTextContent('The options are not recorded');
    expect(steps[2]).toHaveTextContent('Earliest decision with another open option on record');
    expect(steps[2]).toHaveTextContent('Could not do it: weakly');
    expect(steps[2]).toHaveTextContent('Also open: notewell');
    expect(steps[2]).toHaveTextContent('Tried first: quickly');
    expect(steps[2]).toHaveTextContent('Refused: slowly');
    expect(within(steps[2]!).getByRole('link')).toHaveAttribute('href', '/choice360/d-first?agent=returns&run=r-1');
    expect(screen.getByText(/Nobody knows whether another option would have worked/)).toBeInTheDocument();
    expect(container.querySelectorAll('[data-earliest]')).toHaveLength(1);
    expect(container.textContent).not.toMatch(/because|caused/);
  });

  it('reads an answer that leaves out the outcomes nothing had', async () => {
    echoes = () => HttpResponse.json({ ...ECHOES, total: 2, counts: { taken_back: 2 } });
    open();
    await userEvent.click(await screen.findByRole('button', { name: 'Find similar decisions' }));
    expect(await screen.findByText(/0 held, 2 were taken back\./)).toBeInTheDocument();
  });

  it('says that the work was accepted later', async () => {
    rewind = () => HttpResponse.json({ ...REWIND, ended: { outcome: 'rejected', at: '2026-03-06T10:00:00Z' }, accepted_later: '2026-03-07T10:00:00Z' });
    open();
    expect(await screen.findByText(/It was accepted later/)).toBeInTheDocument();
  });

  it('says when no decision had another open option, and when older ones were not read', async () => {
    rewind = () => HttpResponse.json({ ...REWIND, forks: REWIND.forks.slice(0, 2), earliest: null, complete: false });
    open();
    expect(await screen.findByText(/No decision here has another open option on record/)).toBeInTheDocument();
    expect(screen.getByText(/Older decisions of this work may not have been read/)).toBeInTheDocument();
  });

  it.each([
    [{ state: 'not_taken_back' }, /Nothing on record says that this work failed or was taken back/],
    [{ state: 'unknown', reason: 'task_not_recorded' }, /which task this decision belongs to/],
    [{ state: 'unknown', reason: 'outcome_not_placed' }, /could be about other work/],
    [{ state: 'unknown', reason: 'not_read' }, /older than the part of the record that is read here/],
    [{ state: 'ambiguous', runs: ['r-1', 'r-2'] }, /Several decisions have this name/],
  ])('answers %j in words', async (answer, words) => {
    rewind = () => HttpResponse.json(answer);
    open();
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it('finds similar decisions only when asked, and counts what became of their work', async () => {
    open();
    await userEvent.click(await screen.findByRole('button', { name: 'Find similar decisions' }));
    expect(await screen.findByText(/12 other decisions/)).toHaveTextContent('7 held, 2 were taken back, 1 failed, 1 is accepted but its seven days are not over, 1 has no verdict on record');
    expect(screen.getByRole('region', { name: 'Similar decisions' })).toHaveFocus();
    const row = within(screen.getByRole('table', { name: 'Similar decisions' })).getAllByRole('row')[1]!;
    expect(row).toHaveTextContent('Taken back');
    expect(within(row).getByRole('link')).toHaveAttribute('href', '/choice360/d-9?agent=support&run=r-9');
    expect(screen.getByText('The newest 1 of 12 are listed.')).toBeInTheDocument();
  });

  it('shows nothing to an account that may not see it, and offers another try after a failure', async () => {
    rewind = () => HttpResponse.json({}, { status: 404 });
    const { container, unmount } = open();
    await waitFor(() => expect(asked).toHaveLength(1));
    await waitFor(() => expect(container).toBeEmptyDOMElement());
    unmount(); queryCache.clear();
    rewind = () => HttpResponse.json({}, { status: 503 });
    open();
    expect(await screen.findByRole('button', { name: /try again|retry/i }, { timeout: 5000 })).toBeInTheDocument();
  });
});
