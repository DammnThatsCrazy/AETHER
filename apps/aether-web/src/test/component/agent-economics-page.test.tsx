/** The answers come from the real API: tests/agent_economics/test_web_fixture.py keeps the fixture equal to it. */
import type { ReactElement } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { GraphContextProvider } from '@aether/ui/exploration';
import { queryCache } from '@aether/ui';
import { AgentEconomicsPanel, CaseEconomics, TaskEconomics } from '@aether-app/features/agent-economics';
import { AgentEconomicsPage } from '@aether-app/pages/agent-economics';
import fixture from '../fixtures/agent-economics.json';

const state = vi.hoisted(() => ({ on: true }));
vi.mock('@aether/ui', async () => ({
  ...(await vi.importActual<typeof import('@aether/ui')>('@aether/ui')),
  useCapabilities: () => ({
    capabilities: { feature_flags: { agent_economics_enabled: state.on } }, buildInfo: null, loading: false, error: null, refresh: vi.fn(),
  }),
}));

const API = 'http://localhost:8000/v1/work-evidence/economics';
const asked: { path: string; query: URLSearchParams; body: unknown }[] = [];
const EMPTY = { ...fixture.overview, projection: { ...fixture.overview.projection, views: {} } };
const SNAPSHOT = { snapshot_id: 'es_1', kept_at: '2026-12-24T10:00:00Z', state: 'kept', digest: `sha256:${'a'.repeat(64)}` };
const SIGNAL = {
  signal_id: 'sig_1', case: null as object | null,
  kind: 'review_test', state: 'review', title: 'Money went out and came back', summary: 'The same amount returned within a day.',
  operation: 'client-0', account_ref: null, order: null, mandate: null, source_system: null,
  evidence: [{ kind: 'line', record_id: 'client-0' }], missing: [], review: 'Ask who asked for it.', first_seen: '2026-01-06T00:00:00Z',
};
const SHARE = fixture.share.share_id;
const BROUGHT = {
  records: 2, restated: 0, doubted: 0, by_kind: { mandate: 2 }, organization: 'north', skipped: [{ source: 'ai_calls', reason: 'no_known_cost', count: 3, text: 'The source does not know the cost.' }],
};
const answers = new Map<string, unknown>(Object.entries(fixture));

const server = setupServer(
  http.all(`${API}/*`, async ({ request }) => {
    const url = new URL(request.url);
    const path = url.pathname.replace('/v1/work-evidence/economics/', '');
    const query = url.searchParams;
    asked.push({ path, query, body: request.method === 'POST' ? await request.json() : null });
    if (path === 'overview') return HttpResponse.json(query.get('sample') === 'uncertain' ? fixture['overview:uncertain'] : query.get('sample') ? fixture.overview : EMPTY);
    if (path === 'signals') return HttpResponse.json({ ...fixture.signals, signals: [SIGNAL] });
    if (path === 'snapshots') return HttpResponse.json(request.method === 'POST' ? SNAPSHOT : { snapshots: [SNAPSHOT] });
    if (path === 'snapshots/es_1') return HttpResponse.json({ ...SNAPSHOT, check: { state: 'cannot_rebuild', why: [{ code: 'record_gone', count: 1, text: 'One record it used is gone.' }] } });
    const sent = asked.at(-1)?.body as { dry_run?: boolean; text?: string } | null;
    if (path === 'shares' && request.method === 'POST') return HttpResponse.json({ share_id: SHARE, code: 'the-code', code_until: '2027-01-01T00:00:00Z' });
    if (path === 'shares/read') return HttpResponse.json(fixture.offer);
    if (/^shares\/(answer|confirm|end)$/.test(path)) return HttpResponse.json({ share_id: SHARE, state: 'done' });
    if (path === `shares/${SHARE}`) return HttpResponse.json(fixture.share);
    if (path === 'intake') return HttpResponse.json({ ...BROUGHT, dry_run: sent?.dry_run, outcomes: sent?.dry_run ? {} : { stored: 2 } });
    if (path === 'records/csv') return HttpResponse.json({ kind: 'line', rows: 1, dry_run: sent?.dry_run, outcomes: sent?.dry_run ? {} : { stored: 1 },
      errors: sent?.text?.includes('bad') ? [{ row: 2, error: 'money.amount must be a whole number' }] : [] });
    if (/^(cases|tasks)\//.test(path)) return HttpResponse.json(fixture.task);
    const key = { 'next-evidence': 'next', 'casebook/shared-wallet': 'shared-wallet', 'casebook/cross-chain': 'cross-chain' }[path]
      ?? path.replace(/^lenses\//, '').replace(/^agents\/.*/, 'agent');
    return answers.has(key) ? HttpResponse.json(answers.get(key) as object) : HttpResponse.json({ detail: `no answer for ${path}` }, { status: 500 });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => { queryCache.clear(); asked.length = 0; state.on = true; });
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const show = (node: ReactElement, at = '/agent-economics') => render(
  <MemoryRouter initialEntries={[at]}>
    <GraphContextProvider scope={{ tenant_id: 't', workspace_id: 'w', environment_id: 'test' }}>{node}</GraphContextProvider>
  </MemoryRouter>,
);
const page = (query = 'sample=baseline') => show(<AgentEconomicsPage />, `/agent-economics?${query}`);
const last = (path: string) => asked.filter(a => a.path === path).at(-1);

describe('Agent economics page', () => {
  it('asks nothing when the workspace does not have it', () => {
    state.on = false;
    page();
    expect(screen.getByText('Agent economics is not on for this workspace')).toBeInTheDocument();
    expect(asked).toEqual([]);
  });

  it('opens a sample from an empty workspace and says that it is one', async () => {
    page('');
    fireEvent.click(await screen.findByRole('button', { name: 'Open a sample' }));
    expect(await screen.findByText('Customers paid for all of it.')).toBeInTheDocument();
    expect(screen.getByText(/This is a sample/)).toBeInTheDocument();
    expect(last('overview')?.query.get('sample')).toBe('baseline');
  });

  it('does not call a workspace empty because the date is too early', async () => {
    page('known_at=2020-01-01T23:59:59Z');
    expect(await screen.findByText('Nothing was known by that date')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open a sample' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Back to today' }));
    expect(await screen.findByRole('button', { name: 'Open a sample' })).toBeInTheDocument();
  });

  it('starts with the widest scope and draws every period', async () => {
    page();
    const answer = await screen.findByTestId('economics-answer');
    expect(screen.getByLabelText('For')).toHaveValue('group/portfolio');
    expect(within(answer).getAllByText('$60.00')).toHaveLength(3);
    fireEvent.click(within(answer).getByRole('button', { name: 'Show table' }));
    expect(within(answer).getByRole('table')).toBeInTheDocument();
  });

  it('says what is unknown and which record would settle it', async () => {
    page('sample=uncertain');
    expect(await screen.findByText('The records do not settle it yet.')).toBeInTheDocument();
    expect(screen.getByText('A payer may be related to the team.')).toBeInTheDocument();
    expect(await screen.findByTestId('economics-next')).toBeInTheDocument();
  });

  it('explains one amount, step by step', async () => {
    page('sample=baseline&operation=client-0');
    const panel = await screen.findByTestId('economics-explain');
    expect(await within(panel).findByText('$120.00')).toBeInTheDocument();
    expect(within(panel).getByText('The payer is recorded as independent.')).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Close' }));
    expect(screen.queryByTestId('economics-explain')).toBeNull();
  });

  it('reads the same records for a seller and a buyer', async () => {
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'I sell to agents' }));
    expect(await screen.findByText('order-client-0')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'I buy agent work' }));
    expect(await screen.findByText(/Possibly charged twice/)).toBeInTheDocument();
  });

  it('shows the operator the ratio and holds the checklist to a stricter test', async () => {
    page();
    const earned = await screen.findByRole('region', { name: 'Observed costs covered by earned receipts' });
    expect(earned).toHaveTextContent('1.75');
    expect(within(earned).getAllByText('No').length).toBeGreaterThan(0);
    fireEvent.click(within(earned).getAllByRole('button')[0] as HTMLElement);
    const panel = await screen.findByTestId('economics-explain');
    expect(await within(panel).findByText('Who chose the action?')).toBeInTheDocument();
    expect(panel).toHaveTextContent('No record says who chose this action.');
  });

  it('shows a platform where a permission ended', async () => {
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'I run a wallet or platform' }));
    expect(await screen.findByText('Ended but still open somewhere: none')).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Sources' })).toBeInTheDocument();
  });

  it('shows what would come in before it stores anything', async () => {
    page('');
    fireEvent.click(await screen.findByRole('button', { name: 'Add records' }));
    fireEvent.change(await screen.findByLabelText('Organization these agents belong to'), { target: { value: 'north' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show what would come in' }));
    expect(await screen.findByText('Ready: Permissions 2. Nothing is stored yet.')).toBeInTheDocument();
    expect(screen.getByText('The source does not know the cost.')).toBeInTheDocument();
    expect(last('intake')?.body).toEqual({ organization: 'north', dry_run: true });
    fireEvent.click(screen.getByRole('button', { name: 'Bring in 2' }));
    expect(await screen.findByText('Done: 2 new.')).toBeInTheDocument();
    expect(last('intake')?.body).toEqual({ organization: 'north', dry_run: false });
  });

  it('offers the update when a case cost replaces an AI cost and nothing else is new', async () => {
    server.use(http.post(`${API}/intake`, () => HttpResponse.json({ ...BROUGHT, records: 0, restated: 1, by_kind: {}, dry_run: true, outcomes: {} })));
    page('tab=add');
    fireEvent.change(await screen.findByLabelText('Organization these agents belong to'), { target: { value: 'north' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show what would come in' }));
    expect(await screen.findByText('Ready: Costs that a newer figure replaces, kept as estimates 1. Nothing is stored yet.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Update 1' })).toBeInTheDocument();
  });

  it('compares with a day before anything was recorded', async () => {
    const { result } = fixture.compare;
    server.use(http.get(`${API}/compare`, () => HttpResponse.json({ ...fixture.compare,
      result: { ...result, coverage_then: null, periods: result.periods.map(p => ({ ...p, then: null })) } })));
    page('sample=baseline&tab=time');
    fireEvent.change(await screen.findByLabelText('What did we know on'), { target: { value: '2026-01-02' } });
    expect(await screen.findByText(/nothing was recorded/)).toBeInTheDocument();
    expect(screen.getAllByText('Nothing recorded')).toHaveLength(result.periods.length);
  });

  it('names who answers for an account when a record says so', async () => {
    const { result } = fixture.accounts;
    const known = { question: 'Who answers for it?', state: 'answered', text: null, answers: [{ actor_ref: 'person:9' }, { actor_ref: 'person:9' }] };
    const account = { account_ref: 'acct-9', network: 'base', shared: false, questions: { responsible: known } };
    server.use(http.get(`${API}/accounts`, () => HttpResponse.json({ ...fixture.accounts, result: { ...result, accounts: [{ ...result.accounts[0], ...account }] } })));
    page('sample=baseline&tab=records');
    expect(await screen.findByText('person:9')).toBeInTheDocument();
  });

  it('names the row to fix in a file and stores nothing until it reads', async () => {
    page('tab=add');
    const input = await screen.findByLabelText('CSV file');
    const choose = (text: string) => fireEvent.change(input, { target: { files: [Object.assign(new File([text], 'costs.csv'), { text: async () => text })] } });
    choose('bad');
    expect(await screen.findByText('money.amount must be a whole number')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Store/ })).toBeNull();
    choose('fine');
    fireEvent.click(await screen.findByRole('button', { name: 'Store 1 row' }));
    expect(await screen.findByText('Done: 1 new.')).toBeInTheDocument();
    expect(asked.filter(a => a.path === 'records/csv').map(a => (a.body as { dry_run: boolean }).dry_run)).toEqual([true, true, false]);
  });

  it('shows a spending limit in its own currency', async () => {
    const budget = { mandate: 'm', state: 'open', asset: 'USDC', decimals: 6, cap: '5000000', remaining: '1000000', usable: null, reasons: [] };
    server.use(http.get(`${API}/lenses/operator`, () => HttpResponse.json({ ...fixture.operator, result: {
      ...fixture.operator.result, budget: { state: 'open', text: 'Within the limit.', budget } } })));
    page('sample=baseline');
    expect(await screen.findByText(/^1\.00 USDC left of 5\.00 USDC\./)).toBeInTheDocument();
  });

  it('sends only the changes a person chose to the stress lab, and labels the result', async () => {
    page('sample=baseline&tab=whatif');
    const run = await screen.findByRole('button', { name: 'Run scenario' });
    expect(run).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Largest customer leaves' }));
    fireEvent.click(run);
    expect(await screen.findByTestId('economics-stress-result')).toHaveTextContent('A scenario, not a forecast.');
    expect(last('stress')?.body).toMatchObject({ scope: 'group/portfolio', shocks: [{ kind: 'lose_payer', payer: 'largest' }] });
  });

  it('says when a source no longer confirms a payment', async () => {
    server.use(http.post(`${API}/intake`, () => HttpResponse.json({ ...BROUGHT, records: 0, by_kind: {}, doubted: 1, dry_run: true, outcomes: {} })));
    page('tab=add');
    fireEvent.change(await screen.findByLabelText('Organization these agents belong to'), { target: { value: 'north' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show what would come in' }));
    expect(await screen.findByText(/no longer confirms, kept as claims 1/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Update 1' })).toBeEnabled();
  });

  it('drops a scenario that answers after a reset', async () => {
    let answer = () => {};
    const held = new Promise<void>(done => { answer = done; });
    let sent = false;
    server.use(http.post(`${API}/stress`, async () => { sent = true; await held; return HttpResponse.json(fixture.stress); }));
    page('sample=baseline&tab=whatif');
    const run = await screen.findByRole('button', { name: 'Run scenario' });
    fireEvent.click(screen.getByRole('button', { name: 'Largest customer leaves' }));
    fireEvent.click(run);
    await waitFor(() => expect(sent).toBe(true));
    fireEvent.click(screen.getByRole('button', { name: 'Reset' }));
    answer();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Run scenario' })).toBeInTheDocument());
    expect(screen.queryByTestId('economics-stress-result')).toBeNull();
  });

  it('never offers to store what it found for another organization', async () => {
    let answer = () => {};
    const held = new Promise<void>(done => { answer = done; });
    let sent = false;
    server.use(http.post(`${API}/intake`, async () => { sent = true; await held; return HttpResponse.json({ ...BROUGHT, dry_run: true, outcomes: {} }); }));
    page('tab=add');
    const name = await screen.findByLabelText('Organization these agents belong to');
    fireEvent.change(name, { target: { value: 'north' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show what would come in' }));
    await waitFor(() => expect(sent).toBe(true));
    fireEvent.change(name, { target: { value: 'south' } });
    answer();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Show what would come in' })).toBeEnabled());
    expect(screen.queryByRole('button', { name: /^(Bring in|Update) / })).toBeNull();
  });

  it('compares a past day with today and names the record that changed it', async () => {
    page('sample=baseline&tab=time');
    fireEvent.change(await screen.findByLabelText('What did we know on'), { target: { value: '2026-04-02' } });
    expect(await screen.findByText('compute-2')).toBeInTheDocument();
    expect(last('compare')?.query.get('then')).toBe('2026-04-02T00:00:00Z');
  });

  it('shows limits, balances, orders and accounts apart', async () => {
    page('sample=baseline&tab=records');
    expect(await screen.findByRole('table', { name: 'Spending limits' })).toBeInTheDocument();
    expect(await screen.findByRole('table', { name: 'Balances' })).toBeInTheDocument();
    expect(await screen.findByText('order-reviewer-0')).toBeInTheDocument();
    expect(await screen.findByRole('table', { name: 'Spending rules' })).toHaveTextContent('none past a rule');
    expect(await screen.findByText('190 days')).toBeInTheDocument();
    expect(await screen.findByTestId('economics-counts')).toHaveTextContent('12 for 12');
    expect((await screen.findAllByText('Who can spend?')).length).toBeGreaterThan(0);
  });

  it('opens the record behind a signal', async () => {
    page('sample=baseline&tab=signals');
    expect(await screen.findByText('Money went out and came back')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Explain client-0' }));
    expect(await screen.findByTestId('economics-explain')).toBeInTheDocument();
  });

  it('reviews a signal and closes it with what was found', async () => {
    let held: object | null = null;
    const review = { opened_at: '2026-02-01T00:00:00Z', opened_by: 'user:u1', closed_at: null, case_id: 'review:sig_1', text: 'Someone is looking at this.' };
    const { overview, signals } = fixture;
    server.use(
      http.get(`${API}/overview`, () => HttpResponse.json(overview)),
      http.get(`${API}/signals`, () => HttpResponse.json({ ...signals, signals: [{ ...SIGNAL, case: held }], settled: [] })),
      http.post(`${API}/reviews`, () => { held = { ...review, state: 'open' }; return HttpResponse.json({ signal_id: 'sig_1', state: 'open' }); }),
      http.post(`${API}/reviews/close`, async ({ request }) => {
        asked.push({ path: 'reviews/close', query: new URLSearchParams(), body: await request.json() });
        held = { ...review, state: 'closed', closed_at: '2026-02-03T00:00:00Z', text: 'Money or control was lost.' };
        return HttpResponse.json({ signal_id: 'sig_1', state: 'closed' });
      }));
    page('tab=signals&signal=sig_1');
    fireEvent.click(await screen.findByRole('button', { name: 'Start a review' }));
    const close = await screen.findByRole('button', { name: 'Close review' });
    expect(screen.getByRole('link', { name: 'Open the case' })).toHaveAttribute('href', '/work-evidence?case=review%3Asig_1');
    expect(close).toBeDisabled();
    fireEvent.change(screen.getByRole('combobox', { name: /review of sig_1/ }), { target: { value: 'loss_confirmed' } });
    fireEvent.click(close);
    expect(await screen.findByText(/Reviewed .* Money or control was lost\./)).toBeInTheDocument();
    expect(last('reviews/close')?.body).toEqual({ signal_id: 'sig_1', outcome: 'loss_confirmed' });
  });

  it('starts no review from a sample, and says when an alert is about something gone', async () => {
    page('sample=baseline&tab=signals');
    expect(await screen.findByText('Money went out and came back')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Start a review' })).toBeNull();
    server.use(http.get(`${API}/overview`, () => HttpResponse.json(fixture.overview)));
    page('tab=signals&signal=sig_old');
    expect(await screen.findByText('The records no longer raise the finding in that alert.')).toBeInTheDocument();
  });

  it('marks only the scope whose source went quiet, and offers the last good day', async () => {
    const stale = { state: 'out_of_date', since: '2026-03-17T00:00:00Z', sources: [], periods: [2], text: 'No new record from stripe since 2026-03-17.' };
    server.use(http.get(`${API}/overview`, () => HttpResponse.json({ ...fixture.overview,
      freshness: { ...stale, scopes: { 'group/portfolio': stale } } })));
    page();
    expect(await screen.findByTestId('economics-stale')).toHaveTextContent('No new record from stripe since 2026-03-17.');
    fireEvent.change(screen.getByLabelText('For'), { target: { value: 'mandate/desk' } });
    await waitFor(() => expect(screen.queryByTestId('economics-stale')).toBeNull());
    fireEvent.change(screen.getByLabelText('For'), { target: { value: 'group/portfolio' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Read it as of that day' }));
    await waitFor(() => expect(screen.getByLabelText('As known on')).toHaveValue('2026-03-17'));
  });

  it('shows what a quicker check would have said, and which data the answers need', async () => {
    page('sample=sponsor&tab=check');
    const table = await screen.findByRole('table', { name: 'Methods' });
    expect(within(table).getByRole('row', { name: /all money in/ })).toHaveTextContent('Wrong');
    expect(within(table).getByRole('row', { name: /Aether/ })).toHaveTextContent('Right');
    const least = await screen.findByRole('table', { name: 'Without each kind of data' });
    expect(within(least).getByRole('row', { name: /Who each customer is/ })).toBeInTheDocument();
  });

  it('tells a seller when one account pays for several customers', async () => {
    server.use(http.get(`${API}/lenses/seller`, () => HttpResponse.json({ ...fixture.seller, result: { ...fixture.seller.result,
      shared_payers: [{ payer: 'acct-hub', buyers: ['north', 'south'], orders: [], known: ['north'], not_known: ['south'], text: '' }] } })));
    page('sample=baseline&lens=seller');
    expect(await screen.findByRole('table', { name: 'Accounts that pay for several customers' }))
      .toHaveTextContent('Known for north. Not known for south until they share a link to the account.');
  });

  it('works the shared account example again when evidence is taken away', async () => {
    page('tab=examples');
    fireEvent.click(await screen.findByLabelText('The signer links R17 to intent I8'));
    await waitFor(() => expect(last('casebook/shared-wallet')?.query.getAll('have')).not.toContain('sign'));
    expect(await screen.findByText('What each kind of evidence can show')).toBeInTheDocument();
  });

  it('keeps a result from own records only, and admits when it cannot be checked', async () => {
    page('sample=baseline&tab=saved');
    expect(await screen.findByRole('button', { name: 'Keep this result' })).toBeDisabled();
    fireEvent.click(await screen.findByRole('button', { name: 'Check it' }));
    expect(await screen.findByText(/cannot be worked out again. One record it used is gone/)).toBeInTheDocument();
  });

  it('offers orders for a code, and says that the code is shown only now', async () => {
    page('tab=shared&sample=uncertain');
    const offer = within(await screen.findByTestId('economics-offer'));
    const get = offer.getByRole('button', { name: 'Get a code' });
    fireEvent.change(offer.getByLabelText('Your company, as they know it'), { target: { value: 'North Labs' } });
    fireEvent.change(offer.getByLabelText('What it is for'), { target: { value: 'Invoices' } });
    fireEvent.change(offer.getByLabelText('Until'), { target: { value: '2027-02-01' } });
    fireEvent.change(offer.getByLabelText('Reference 1'), { target: { value: 'INV-7' } });
    expect(get).toBeDisabled();
    const order = fixture.orders.result.tree.orders[0]?.order_id ?? '';
    await offer.findByRole('option', { name: order });
    fireEvent.change(offer.getByLabelText('Order 1'), { target: { value: order } });
    fireEvent.click(get);
    expect(await offer.findByLabelText('Code to send')).toHaveValue('the-code');
    expect(last('shares')?.body ?? asked.filter(x => x.path === 'shares' && x.body).at(-1)?.body)
      .toEqual({ own_name: 'North Labs', purpose: 'Invoices', until: '2027-02-01T23:59:59Z', orders: { 'INV-7': order } });
    expect(last('orders')?.query.toString()).toBe('');  // own records, even while a sample is open
  });

  it('reads an offer before agreeing, and sends only the orders that were picked', async () => {
    page('tab=shared');
    const box = within(await screen.findByTestId('economics-answer-code'));
    fireEvent.change(box.getByLabelText('Code you were sent'), { target: { value: ' the-code ' } });
    fireEvent.click(box.getByRole('button', { name: 'Read the offer' }));
    expect(await box.findByText('North Labs')).toBeInTheDocument();
    expect(asked.some(x => x.path === 'shares/answer')).toBe(false);
    const order = fixture.orders.result.tree.orders[0]?.order_id ?? '';
    await within(box.getByLabelText('Your order for INV-7')).findByRole('option', { name: order });
    fireEvent.change(box.getByLabelText('Your order for INV-7'), { target: { value: order } });
    fireEvent.change(box.getByLabelText('Your company, as they know you'), { target: { value: 'The Shop' } });
    fireEvent.click(box.getByRole('button', { name: 'Agree to share' }));
    expect(await box.findByText(/open once they confirm/)).toBeInTheDocument();
    expect(last('shares/answer')?.body).toEqual({ code: 'the-code', own_name: 'The Shop', orders: { 'INV-7': order } });
  });

  it('asks who answered before anything opens', async () => {
    server.use(http.get(`${API}/shares`, () => HttpResponse.json(fixture['shares:confirm'])));
    page('tab=shared');
    const box = within(await screen.findByTestId('economics-shares'));
    expect(await box.findByText('The Shop')).toBeInTheDocument();
    expect(box.queryByRole('button', { name: 'Look at the orders' })).toBeNull();
    fireEvent.click(box.getByRole('button', { name: 'Yes, it is them' }));
    await waitFor(() => expect(last('shares/confirm')?.body).toEqual({ share_id: SHARE }));
  });

  it('shows both sides of a shared order, marks what differs, and ends it after one question', async () => {
    page('tab=shared');
    const box = within(await screen.findByTestId('economics-shares'));
    fireEvent.click(await box.findByRole('button', { name: 'Look at the orders' }));
    const paid = within(await box.findByRole('table', { name: 'INV-7' })).getByRole('row', { name: /^Money paid/ });
    expect(paid).toHaveTextContent('Money paid✕ Different$5.00$4.50');
    expect(box.getByText('They did not add their side of INV-8.')).toBeInTheDocument();
    fireEvent.click(box.getByRole('button', { name: 'End sharing' }));
    expect(asked.some(x => x.path === 'shares/end')).toBe(false);
    fireEvent.click(box.getByRole('button', { name: 'End it now' }));
    await waitFor(() => expect(last('shares/end')?.body).toEqual({ share_id: SHARE }));
  });

  it('says in plain words why a code does not work', async () => {
    server.use(http.post(`${API}/shares/read`, () => HttpResponse.json({ detail: { code: 'code_not_usable' } }, { status: 404 })));
    page('tab=shared');
    const box = within(await screen.findByTestId('economics-answer-code'));
    fireEvent.change(box.getByLabelText('Code you were sent'), { target: { value: 'x' } });
    fireEvent.click(box.getByRole('button', { name: 'Read the offer' }));
    expect(await box.findByText(/This code does not work/)).toBeInTheDocument();
  });

  it('shows the server error and lets the person try again', async () => {
    server.use(http.get(`${API}/overview`, () => HttpResponse.json({ detail: 'down' }, { status: 500 })));
    page();
    expect(await screen.findByRole('button', { name: /try again|retry/i })).toBeInTheDocument();
  });
});

describe('Agent economics on other pages', () => {
  it('shows an agent, a task and a case their own records', async () => {
    show(<><AgentEconomicsPanel agentRef="atlas" /><TaskEconomics taskRef="job-0" /><CaseEconomics caseId="case-1" /></>);
    expect(await screen.findByRole('link', { name: 'Job: desk' })).toHaveAttribute('href', '/agent-economics?scope=mandate%2Fdesk');
    expect(await screen.findAllByTestId('agent-economics-lines')).toHaveLength(2);
    expect(asked.map(a => a.path).sort()).toEqual(['agents/atlas', 'cases/case-1', 'tasks/job-0']);
  });

  it('adds nothing when it is off or the task has no name', () => {
    show(<TaskEconomics taskRef={null} />);
    state.on = false;
    show(<AgentEconomicsPanel agentRef="atlas" />);
    expect(screen.queryByTestId('agent-economics-panel')).toBeNull();
    expect(asked).toEqual([]);
  });
});
