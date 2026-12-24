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
  kind: 'review_test', state: 'review', title: 'Money went out and came back', summary: 'The same amount returned within a day.',
  operation: 'client-0', account_ref: null, order: null, mandate: null, source_system: null,
  evidence: [{ kind: 'line', record_id: 'client-0' }], missing: [], review: 'Ask who asked for it.', first_seen: '2026-01-06T00:00:00Z',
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

  it('sends only the changes a person chose to the stress lab, and labels the result', async () => {
    page('sample=baseline&tab=whatif');
    const run = await screen.findByRole('button', { name: 'Run scenario' });
    expect(run).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Largest customer leaves' }));
    fireEvent.click(run);
    expect(await screen.findByTestId('economics-stress-result')).toHaveTextContent('A scenario, not a forecast.');
    expect(last('stress')?.body).toMatchObject({ scope: 'group/portfolio', shocks: [{ kind: 'lose_payer', payer: 'largest' }] });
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
    expect((await screen.findAllByText('Who can spend?')).length).toBeGreaterThan(0);
  });

  it('opens the record behind a signal', async () => {
    page('sample=baseline&tab=signals');
    expect(await screen.findByText('Money went out and came back')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Explain client-0' }));
    expect(await screen.findByTestId('economics-explain')).toBeInTheDocument();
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
