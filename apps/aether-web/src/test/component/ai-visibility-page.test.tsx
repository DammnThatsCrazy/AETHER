import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { delay, http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AiVisibilityPage } from '@aether-app/pages/ai-visibility';
import { queryCache } from '@aether/ui';

const state = vi.hoisted(() => ({
  flags: { ai_visibility_enabled: true, ai_visibility_probes_enabled: false } as Record<string, boolean>,
  runState: 'running',
  overviewCalls: 0,
  slowRefresh: false,
}));

vi.mock('@aether/ui', async () => {
  const actual = await vi.importActual<typeof import('@aether/ui')>('@aether/ui');
  return {
    ...actual,
    useCapabilities: () => ({
      capabilities: { feature_flags: state.flags }, buildInfo: null, loading: false, error: null, refresh: vi.fn(),
    }),
  };
});

const API = 'http://localhost:8000';
const BUDGET = {
  month: '2026-12', answers_used: 12, answer_cap: 5000, spend_used_usd: 0.4, spend_cap_usd: 250,
  answers_left: 4988, spend_left_usd: 249.6,
};
const FIX = {
  fix_id: 'fix_1', gap_id: 'gap_price', fix_kind: 'pricing_page', title: 'Publish machine-readable pricing',
  body: 'Finding: price is wrong', state: 'draft', drafted_at: '2026-12-16T10:00:00Z',
};
const OVERVIEW = {
  tenant_id: 'tenant-zero',
  own_brand: { name: 'Aether', domains: ['aether.dev'] },
  question_sets: { state: 'available', data: [{
    set_id: 'qs_aether_tenant_zero', name: 'Tenant zero', category: 'product analytics', questions: 4,
    engines: ['openai'], latest_run: { run_id: 'pr_1', state: 'completed', finished_at: '2026-12-16T09:00:00Z' },
    scores: {
      overall: { answers: 6, discovery_score: 0.5, mention_rate: 0.67, recommendation_rate: 0.5, citation_rate: 0.33, average_rank: 2 },
      share_of_voice: [{ brand: 'Aether', own: true, recommendation_share: 0.4, mention_share: 0.3 },
        { brand: 'Segment', own: false, recommendation_share: 0.6, mention_share: 0.5 }],
    },
    changes: { gained: [{ question_id: 'q1', engine: 'openai', before: 'absent', after: 'recommended' }], lost: [] },
  }] },
  sources_cited: { state: 'available', data: {
    domains: [{ domain: 'g2.com', kind: 'review_site', citations: 3 }], listicles: [{ url: 'https://x' }], community: [],
  } },
  claims: { state: 'available', data: [{ wrong_facts: [{
    fact_id: 'fact_price_growth', kind: 'price', expected: '$499', answers: 2, engines: ['openai'],
    examples: ['Aether Growth costs $299 a month.'], traced_to: ['old-review.example'],
  }] }] },
  site: { state: 'available', data: { site: 'https://aether.dev', findings: [
    { kind: 'robots_blocks_ai_crawler', severity: 'high', url: 'https://aether.dev/robots.txt', detail: 'GPTBot is disallowed' },
  ] } },
  referrals: { state: 'no_data', data: null },
  agents: { state: 'available', data: [{ agent: 'deterministic', certified: false, furthest_step: 'install', failures: [{ step: 'install', kind: 'package_not_found' }] }] },
  gaps: { state: 'available', data: [
    { gap_id: 'gap_price', kind: 'wrong_claim', fix_kind: 'pricing_page', title: 'Engines quote the wrong price', impact: 3.2, fix: { fix_id: 'fix_1', state: 'draft' } },
    { gap_id: 'gap_listicle', kind: 'listicle', fix_kind: 'outreach_brief', title: 'Missing from a roundup', impact: 1.1, fix: null },
  ] },
  fixes: { state: 'available', data: [FIX] },
  readiness: { engines: {}, sources: [], entitled: true, budget: BUDGET },
};

const calls: { path: string; body: unknown }[] = [];

const server = setupServer(
  http.get(`${API}/v1/ai-visibility/overview`, async () => {
    state.overviewCalls += 1;
    if (state.slowRefresh && state.overviewCalls > 1) await delay(200); // a real network round trip
    return HttpResponse.json(OVERVIEW);
  }),
  http.get(`${API}/v1/ai-visibility/runs/:id`, ({ params }) =>
    HttpResponse.json({ run_id: String(params.id), state: state.runState })),
  http.post(`${API}/v1/ai-visibility/runs/estimate`, async ({ request }) => {
    calls.push({ path: 'estimate', body: await request.json() });
    return HttpResponse.json({
      run_id: 'pr_est', state: 'estimated', dry_run: true,
      estimate: { answers: 8, cost_usd: 0.16, per_engine: {}, unconfigured_engines: [] }, budget_at_start: BUDGET,
    });
  }),
  http.post(`${API}/v1/ai-visibility/runs`, async ({ request }) => {
    calls.push({ path: 'runs', body: await request.json() });
    return HttpResponse.json({ run_id: 'pr_2', state: 'queued' });
  }),
  http.post(`${API}/v1/ai-visibility/fixes`, async ({ request }) => {
    calls.push({ path: 'draft', body: await request.json() });
    return HttpResponse.json({ ...FIX, fix_id: 'fix_2', gap_id: 'gap_listicle' });
  }),
  http.post(`${API}/v1/ai-visibility/fixes/:id/transition`, async ({ request, params }) => {
    calls.push({ path: `transition:${String(params.id)}`, body: await request.json() });
    return HttpResponse.json({ ...FIX, state: 'approved' });
  }),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
beforeEach(() => {
  queryCache.clear();
  state.flags = { ai_visibility_enabled: true, ai_visibility_probes_enabled: false };
  state.runState = 'running';
  state.overviewCalls = 0;
  state.slowRefresh = false;
  calls.length = 0;
});

function renderPage() {
  return render(<MemoryRouter><AiVisibilityPage /></MemoryRouter>);
}

describe('Visibility 360 page', () => {
  it('stays off when the tenant capability is off', () => {
    state.flags = { ai_visibility_enabled: false };
    renderPage();
    expect(screen.getByText('AI visibility is not enabled')).toBeInTheDocument();
  });

  it('renders every section from the overview evidence', async () => {
    renderPage();
    expect(await screen.findByTestId('ai-visibility-overall')).toHaveTextContent('Discovery score 50%');
    expect(screen.getByText(/Segment: 60% of recommendations/)).toBeInTheDocument();
    expect(screen.getByText(/1 gained, 0 lost/)).toBeInTheDocument();
    expect(screen.getByText(/g2\.com/)).toBeInTheDocument();
    expect(screen.getByText(/traced to old-review\.example/)).toBeInTheDocument();
    expect(screen.getByText('GPTBot is disallowed')).toBeInTheDocument();
    expect(screen.getByText('No AI-referred visitors yet.')).toBeInTheDocument();
    expect(screen.getByText(/deterministic: stops at install/)).toBeInTheDocument();
    expect(screen.getByTestId('ai-visibility-readiness')).toHaveTextContent('live runs are off in this environment');
  });

  it('prices a run without starting one while live probes are off', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Estimate a run' }));
    expect(await screen.findByTestId('ai-visibility-estimate')).toHaveTextContent('8 answers · $0.16');
    expect(screen.queryByRole('button', { name: 'Start run' })).not.toBeInTheDocument();
    expect(calls).toEqual([{ path: 'estimate', body: { set_id: 'qs_aether_tenant_zero' } }]);
  });

  it('starts a run after an estimate when live probes are on', async () => {
    state.flags = { ai_visibility_enabled: true, ai_visibility_probes_enabled: true };
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Estimate a run' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Start run' }));
    await waitFor(() => expect(calls.map(c => c.path)).toEqual(['estimate', 'runs']));
    // The run is followed while it works, and Start run waits for it.
    // It reads queued until the first status answer arrives.
    await waitFor(() => expect(screen.getByTestId('ai-visibility-run-progress')).toHaveTextContent('run running'));
    expect(screen.getByRole('button', { name: 'Start run' })).toBeDisabled();
  });

  it('refreshes the overview once the started run finishes', async () => {
    state.flags = { ai_visibility_enabled: true, ai_visibility_probes_enabled: true };
    state.runState = 'completed';
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Estimate a run' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Start run' }));
    await waitFor(() => expect(state.overviewCalls).toBeGreaterThanOrEqual(3));
    await waitFor(() => expect(screen.queryByTestId('ai-visibility-run-progress')).not.toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Start run' })).toBeEnabled();
  });

  it('keeps following a started run while the overview refreshes', async () => {
    state.flags = { ai_visibility_enabled: true, ai_visibility_probes_enabled: true };
    state.slowRefresh = true;
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Estimate a run' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Start run' }));
    // Starting refetches the overview; the card must not unmount and lose the run.
    await waitFor(() => expect(state.overviewCalls).toBeGreaterThanOrEqual(2));
    await new Promise(resolve => setTimeout(resolve, 400)); // let the refreshed overview land
    await screen.findByTestId('ai-visibility-overall');
    expect(screen.getByTestId('ai-visibility-run-progress')).toHaveTextContent('run running');
    expect(screen.getByRole('button', { name: 'Start run' })).toBeDisabled();
    state.runState = 'completed';
    await waitFor(() => expect(screen.queryByTestId('ai-visibility-run-progress')).not.toBeInTheDocument(), { timeout: 8000 });
    await waitFor(() => expect(state.overviewCalls).toBeGreaterThanOrEqual(3));
  }, 15_000); // the run is polled every 5 s

  it('says a docs check passed without claiming the agent installs end to end', async () => {
    server.use(http.get(`${API}/v1/ai-visibility/overview`, () => HttpResponse.json({
      ...OVERVIEW,
      agents: { state: 'available', data: [{ agent: 'deterministic', certified: false, docs_ready: true,
        furthest_step: 'real_task', failures: [] }] },
    })));
    renderPage();
    expect(await screen.findByText(/deterministic: docs check passed; no end-to-end agent run yet/)).toBeInTheDocument();
  });

  it('drafts a fix for an undrafted gap and moves a draft forward, never to verified', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Draft fix' }));
    await waitFor(() => expect(calls).toContainEqual({ path: 'draft', body: { set_id: 'qs_aether_tenant_zero', gap_id: 'gap_listicle' } }));
    expect(screen.queryByRole('button', { name: 'Mark verified' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Mark approved' }));
    await waitFor(() => expect(calls).toContainEqual({ path: 'transition:fix_1', body: { to_state: 'approved' } }));
  });

  it('says each section is empty instead of inventing numbers', async () => {
    const empty = { state: 'no_data', data: null };
    server.use(http.get(`${API}/v1/ai-visibility/overview`, () => HttpResponse.json({
      tenant_id: 'tenant-zero', own_brand: null, question_sets: { state: 'no_data', data: [] }, sources_cited: empty,
      claims: { state: 'no_data', data: [] }, site: empty, referrals: empty, agents: { state: 'no_data', data: [] },
      gaps: { state: 'no_data', data: [] }, fixes: { state: 'no_data', data: [] },
      readiness: { engines: {}, sources: null, entitled: null, budget: null },
    })));
    renderPage();
    expect(await screen.findByText('No question sets yet.')).toBeInTheDocument();
    for (const what of ['citations', 'wrong claims', 'site check', 'AI-referred visitors', 'harness runs', 'gaps', 'drafted fixes']) {
      expect(screen.getByText(`No ${what} yet.`)).toBeInTheDocument();
    }
    expect(screen.getByTestId('ai-visibility-readiness')).toHaveTextContent('Entitled: unknown');
  });

  it('shows an error, not an empty page, when the overview fails', async () => {
    server.use(http.get(`${API}/v1/ai-visibility/overview`, () => HttpResponse.json({ detail: 'boom' }, { status: 500 })));
    renderPage();
    expect(await screen.findByText('Visibility 360 is unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No question sets yet.')).not.toBeInTheDocument();
  });
});
