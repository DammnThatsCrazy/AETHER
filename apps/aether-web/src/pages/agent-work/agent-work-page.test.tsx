/** The page over HTTP, with the answers of the real lookup (tests/fixtures/runtime/agent-work-v1.json). */
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { ThemeProvider } from '@aether/ui';
import { ExecutionExplainPage } from '../executions';
import { AgentWorkPage } from './agent-work-page';
import work from '../../../../../tests/fixtures/runtime/agent-work-v1.json';
import explained from '../../../../../tests/fixtures/runtime/explain-v1.json';

vi.mock('@aether/ui', async () => ({
  ...await vi.importActual<typeof import('@aether/ui')>('@aether/ui'),
  useCapabilities: () => ({ capabilities: { feature_flags: {} }, buildInfo: null, loading: false, error: null, refresh: vi.fn() }),
}));

const API = 'http://localhost:8000/v1';
const answers: Record<string, unknown> = { 'payment:pi-sam': work.payment, 'run:r-sam': work.run, 'action:a-1': work.action };
const none = { ...work.payment, state: 'not_found', runs: [], gaps: [], next_before: null };
const asked: string[] = [];
const server = setupServer(
  http.get(`${API}/agent/agents/work`, ({ request }) => {
    const params = new URL(request.url).searchParams;
    asked.push(params.toString());
    return HttpResponse.json({ data: answers[`${params.get('by')}:${params.get('ref')}`] ?? none });
  }),
  http.get(`${API}/executions/:id/explain`, () => HttpResponse.json({ data: explained })),
  http.get(`${API}/agent/agents/:ref/behavior`, () => HttpResponse.json({ data: { agent_ref: 'bot', sections: {} } })),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => { server.resetHandlers(); asked.length = 0; });
afterAll(() => server.close());

const Where = () => { const { pathname, search } = useLocation(); return <output data-testid="where">{pathname + search}</output>; };
const open = (at: string) => render(
  <ThemeProvider>
    <MemoryRouter initialEntries={[at]}>
      <Where />
      <Routes>
        <Route path="/agent-work" element={<AgentWorkPage />} />
        <Route path="/executions/:actionId" element={<ExecutionExplainPage />} />
      </Routes>
    </MemoryRouter>
  </ThemeProvider>,
);
const records = async () => {
  const run = await screen.findByTestId('agent-run');
  return within(run).getAllByText(/^sam-/).map(item => item.textContent?.replace(' (matched)', ''));
};

it('goes from a payment to its run and action and back, by keyboard, with the same records', async () => {
  const user = userEvent.setup();
  open('/agent-work');
  await user.type(screen.getByRole('textbox', { name: 'Exact ID' }), 'pi-sam{Enter}');
  const seen = await records();
  expect(seen).toEqual(['sam-pick', 'sam-pay', 'sam-end']);
  expect(screen.getByTestId('where').textContent).toBe('/agent-work?by=payment&ref=pi-sam');
  expect(screen.getByText('20.00 USD')).toBeTruthy();

  const action = screen.getByRole('link', { name: 'a-1' });
  action.focus();
  await user.keyboard('{Enter}');
  expect(screen.getByTestId('where').textContent).toBe('/executions/a-1?run=r-sam');
  expect(await records()).toEqual(seen);

  await user.click(within(screen.getByTestId('agent-run')).getByRole('link', { name: 'task-sam' }));
  expect(screen.getByTestId('where').textContent).toBe('/agent-work?by=task&ref=task-sam');
});

it('opens a shared address straight away, and lists runs apart when an ID is not unique', async () => {
  open('/agent-work?by=action&ref=a-1');
  expect(await screen.findAllByTestId('agent-run')).toHaveLength(2);
  expect(screen.getByText(/^Several runs use this ID/)).toBeTruthy();
  expect(asked).toEqual(['by=action&ref=a-1']);
});

it('keeps that it ran, was allowed, was paid and was accepted apart', async () => {
  open('/agent-work?by=payment&ref=pi-sam');
  const run = await screen.findByTestId('agent-run');
  const said = Object.fromEntries([...run.querySelectorAll('dl > div')].map(part => [part.querySelector('dt')?.textContent, part.querySelector('dd')?.textContent]));
  expect(said).toMatchObject({ 'The run': 'Finished', Permission: 'Permission in force', Payment: 'Paid', Result: 'Not recorded', For: 'sam' });
});

it.each([
  [404, '/agent-work?by=payment&ref=other', 'No agent work was found for this exact ID.'],
  [403, '/agent-work?by=person&ref=sam', 'Your role may not read which agent work was done for a person.'],
  [500, '/agent-work?by=payment&ref=pi-broken', 'Agent work could not be read'],
])('says what is wrong (%s)', async (status, at, words) => {
  if (status !== 404) server.use(http.get(`${API}/agent/agents/work`, () => HttpResponse.json({ detail: 'x' }, { status })));
  open(at);
  expect(await screen.findByText(words, { exact: false }, { timeout: 8000 })).toBeTruthy();
  expect(screen.queryByTestId('agent-run')).toBeNull();
}, 10_000);

it('does not blame the role when the plan leaves agents out', async () => {
  server.use(http.get(`${API}/agent/agents/work`, () => HttpResponse.json({
    type: 'https://errors.aether.dev/entitlement/service-not-available', title: 'Service Not Available On Plan', status: 403,
    code: 'SERVICE_NOT_AVAILABLE', detail: 'The Autonomy service requires Gamma (gamma) or higher.', retryable: false,
  }, { status: 403 })));
  open('/agent-work?by=payment&ref=pi-plan');
  expect(await screen.findByText('The plan of this workspace does not include agent work.')).toBeTruthy();
  expect(screen.queryByText(/Your role/)).toBeNull();
});

it('says so when the reader may not see who the work was for', async () => {
  const [run] = work.payment.runs;
  const hidden = { ...run, person: { ref: null, state: 'withheld' }, gaps: [] };
  server.use(http.get(`${API}/agent/agents/work`, () => HttpResponse.json({ data: { ...work.payment, runs: [hidden] } })));
  open('/agent-work?by=payment&ref=pi-hidden');
  expect(await screen.findByText('You may not see who')).toBeTruthy();
  expect(screen.queryByRole('link', { name: 'sam' })).toBeNull();
});
