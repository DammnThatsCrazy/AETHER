import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { TradingPlatformsPage } from '@aether-app/pages/settings/integrations/trading-platforms';
import { queryCache } from '@aether/ui';

const state = vi.hoisted(() => ({
  flags: { trading_observability_enabled: true, trading_platform_labels_enabled: true } as Record<string, boolean>,
  coverageStatus: 200,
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
const rate = (numerator: number, denominator: number) => ({
  numerator, denominator, rate: denominator ? Math.round((numerator / denominator) * 10000) / 10000 : null,
});
const COVERAGE = {
  tenant_id: 'tenant-1', window_days: 30,
  sources: [{
    provider: 'alpaca_paper', attempts: 4, accepted: 3,
    duplicates: rate(1, 4), conflicts: rate(0, 4), consent_denied: rate(0, 4), invalid: rate(0, 4),
    missing_actor_evidence: rate(0, 4), unknown_route_steps: rate(1, 6), ambiguous_route_steps: rate(0, 6),
    newest_observed_at: '2026-12-20T10:00:00Z', data_age_seconds: 7200,
  }],
  label_feeds: {
    tenant_dune: { state: 'available', rows: 12, published_at: null, label_age_seconds: 600, last_refresh_at: null, failed_pulls: rate(0, 1) },
    olympus_dune: { state: 'no_grant', rows: null, published_at: null, label_age_seconds: null, last_refresh_at: null, failed_pulls: rate(0, 0) },
    tenant_registry: { state: 'empty', rows: 0 },
  },
};
const SEARCH = {
  items: [{ platform_id: 'jupiter', display_name: 'Jupiter', category: 'dex_aggregator', group: 'protocol', source: 'registry', aliases: ['jup'], hostnames: ['jup.ag'], contracts: [] }],
  sources: { registry: { state: 'available' }, tenant_registry: { state: 'empty', rows: 0 }, tenant_dune: { state: 'no_grant' } },
  note: 'A label identifies a platform.',
};

const calls: { path: string; body: unknown }[] = [];
const server = setupServer(
  http.get(`${API}/v1/observability/external-accounts/trading-observations/coverage`, ({ request }) => {
    calls.push({ path: `coverage:${new URL(request.url).searchParams.get('days')}`, body: null });
    if (state.coverageStatus !== 200) return HttpResponse.json({ detail: 'boom' }, { status: state.coverageStatus });
    return HttpResponse.json(COVERAGE);
  }),
  http.get(`${API}/v1/web3/trading-platforms`, () => HttpResponse.json(SEARCH)),
  http.get(`${API}/v1/integrations/connectors/dune/platform-feed`, () =>
    HttpResponse.json({ feed: null, grant: null, sources: SEARCH.sources })),
  http.put(`${API}/v1/integrations/connectors/dune/platform-feed`, async ({ request }) => {
    calls.push({ path: 'save', body: await request.json() });
    return HttpResponse.json({ feed: { schedule: 'hourly', schedule_active: true }, grant: { state: 'active' } });
  }),
  http.post(`${API}/v1/integrations/connectors/dune/platform-feed/refresh`, () => {
    calls.push({ path: 'refresh', body: null });
    return HttpResponse.json({ queries: [] });
  }),
  http.post(`${API}/v1/integrations/connectors/dune/platform-feed/schedule`, async ({ request }) => {
    calls.push({ path: 'schedule', body: await request.json() });
    return HttpResponse.json({ schedule: 'hourly', schedule_active: false });
  }),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
beforeEach(() => {
  queryCache.clear();
  state.flags = { trading_observability_enabled: true, trading_platform_labels_enabled: true };
  state.coverageStatus = 200;
  calls.length = 0;
});

const renderPage = () => render(<MemoryRouter><TradingPlatformsPage /></MemoryRouter>);

describe('Trading platforms page', () => {
  it('stays off when trading observability is off', () => {
    state.flags = { trading_observability_enabled: false, trading_platform_labels_enabled: false };
    renderPage();
    expect(screen.getByText('Trading observability is off')).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it('shows coverage with numerators and denominators, label sources and search results', async () => {
    renderPage();
    expect(await screen.findByTestId('trading-coverage-table')).toBeInTheDocument();
    expect(screen.getByText('3 / 4')).toBeInTheDocument();
    expect(screen.getByText('25.0% (1/4)')).toBeInTheDocument();
    expect(screen.getByText('16.7% (1/6)')).toBeInTheDocument();
    expect(await screen.findByText('Jupiter')).toBeInTheDocument();
    expect(screen.getByTestId('trading-label-sources')).toHaveTextContent('Built-in registry');
    expect(screen.getByText(/creates no trade, integration or ownership claim/)).toBeInTheDocument();
  });

  it('shows an empty window as empty, not as a failure', async () => {
    server.use(http.get(`${API}/v1/observability/external-accounts/trading-observations/coverage`,
      () => HttpResponse.json({ ...COVERAGE, sources: [] })));
    renderPage();
    expect(await screen.findByText('No trading observations in this window')).toBeInTheDocument();
  });

  it('shows a failed coverage read as unavailable, never as empty', async () => {
    state.coverageStatus = 500;
    renderPage();
    expect(await screen.findByText('Coverage is unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No trading observations in this window')).not.toBeInTheDocument();
  });

  it('hides label search and the Dune setup when labels are off', async () => {
    state.flags = { trading_observability_enabled: true, trading_platform_labels_enabled: false };
    renderPage();
    expect(await screen.findByText('Platform labels are off')).toBeInTheDocument();
    expect(screen.queryByLabelText('Search platforms')).not.toBeInTheDocument();
  });

  it('saves Dune label queries only with explicit authorization, then syncs', async () => {
    renderPage();
    const input = await screen.findByLabelText('Dune query IDs or links');
    fireEvent.change(input, { target: { value: '1234567, https://dune.com/queries/7654321' } });
    const save = screen.getByRole('button', { name: 'Save and sync' });
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByLabelText('Import private labels now and refresh hourly'));
    fireEvent.click(save);
    await waitFor(() => expect(calls.map((c) => c.path)).toContain('refresh'));
    expect(calls.find((c) => c.path === 'save')?.body).toEqual({
      query_ids: ['1234567', 'https://dune.com/queries/7654321'], authorize_private_labels: true, hourly: true,
    });
  });

  it('reads the persisted schedule state and stops an active hourly refresh', async () => {
    server.use(http.get(`${API}/v1/integrations/connectors/dune/platform-feed`, () => HttpResponse.json({
      feed: { query_ids: ['1234567'], schedule: 'hourly', schedule_active: true },
      grant: { state: 'active' }, sources: SEARCH.sources,
    })));
    renderPage();
    expect(await screen.findByTestId('dune-feed-summary')).toHaveTextContent('Schedule: hourly');
    fireEvent.click(screen.getByRole('button', { name: 'Stop hourly refresh' }));
    await waitFor(() => expect(calls.find((c) => c.path === 'schedule')?.body).toEqual({ active: false }));
  });

  it('rolls a query back only while the hourly refresh is stopped', async () => {
    let active = true;
    server.use(
      http.get(`${API}/v1/integrations/connectors/dune/platform-feed`, () => HttpResponse.json({
        feed: { query_ids: ['1234567'], schedule: 'hourly', schedule_active: active },
        grant: { state: 'active' }, sources: SEARCH.sources,
      })),
      http.post(`${API}/v1/integrations/connectors/dune/platform-feed/rollback`, async ({ request }) => {
        calls.push({ path: 'rollback', body: await request.json() });
        return HttpResponse.json({ query_id: '1234567', status: 'rolled_back', rows: 3 });
      }),
    );
    const { unmount } = renderPage();
    expect(await screen.findByRole('button', { name: 'Roll back 1234567' })).toBeDisabled();
    unmount();
    queryCache.clear();
    active = false;
    renderPage();
    const button = await screen.findByRole('button', { name: 'Roll back 1234567' });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    await waitFor(() => expect(calls.find((c) => c.path === 'rollback')?.body).toEqual({ query_id: '1234567' }));
  });
});
