import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { AgentTradingPanel, ProfileTradingActivityPanel, ProfileTradingReconciliationPanel } from '@aether-app/features/trading';
import { resolveProfileTab } from '@aether-app/pages/user-profile/user-profile-page';

const state = vi.hoisted(() => ({ flags: { trading_observability_enabled: true } as Record<string, boolean> }));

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
const OBS = {
  observation_id: 'obs-1', kind: 'decision_approved', observed_at: '2026-12-20T10:00:00Z', provider: 'alpaca_paper',
  market_family: 'brokerage', mode: 'paper', roles: ['actor'],
  actor: { kind: 'agent', id: 'agent-9' }, owner: { kind: 'human', id: 'user-7' },
  principal: { kind: 'human', id: 'user-7' }, delegation_id: 'del-1', portfolio_id: 'pf-1', instrument: { asset_class: 'stock', symbol: 'AAPL' },
  route: [{ order: 0, role: 'broker', status: 'known', platform: { platform_id: 'alpaca', display_name: 'Alpaca' } }],
  details: {}, consistency: { status: 'inconsistent', reasons: ['gate_failed'] },
};

let activityStatus = 200;
const reconcileQueries: URLSearchParams[] = [];
const server = setupServer(
  http.get(`${API}/v1/profile/:id/trading-reconciliation`, ({ request }) => {
    reconcileQueries.push(new URL(request.url).searchParams);
    return HttpResponse.json({ data: {
      state: 'available', window: { from_exclusive: null, to_exclusive: null, portfolio_id: null },
      orders: [{
        provider: 'alpaca', portfolio_id: 'pf-1', order_id: 'o-2', mode: 'live', instrument: { asset_class: 'stock', symbol: 'AAPL' },
        side: 'buy', status: 'filled', quantity: '5', filled_quantity: '3', fills: 1, fees: { USD: '0.25' },
        protection: { kind: 'intended', stop_order_id: null, required: true }, last_reported_at: '2026-12-20T15:00:00Z',
        issues: ['protection_missing', 'status_says_filled_but_fills_short'],
      }],
      issues: { protection_missing: 1 }, orphan_fills: 2, suppressed: 1, truncated: false,
    } });
  }),
  http.get(`${API}/v1/profile/:id/trading-activity`, () => (activityStatus === 200
    ? HttpResponse.json({ data: { state: 'available', items: [OBS], shown: 1, suppressed: 1, truncated: false } })
    : HttpResponse.json({ detail: 'down' }, { status: activityStatus }))),
  http.get(`${API}/v1/profile/:id/agent/trading`, () => HttpResponse.json({ data: {
    state: 'available', reason: null, decisions: [OBS], strategies: ['momentum-v2'], desk_roles: ['executor'],
    principals: [{ kind: 'human', id: 'user-7' }],
    platforms: [{ platform_id: 'alpaca', display_name: 'Alpaca', roles: ['broker'] }],
    summary: { by_kind: { decision_approved: 1 }, by_mode: { paper: 1 }, inconsistent_reviews: 1 },
    shown: 1, suppressed: 0, truncated: false,
  } })),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
beforeEach(() => {
  queryCache.clear();
  state.flags = { trading_observability_enabled: true };
  activityStatus = 200;
});

describe('Trading panels', () => {
  it('renders nothing and calls nothing when trading observability is off', () => {
    state.flags = {};
    const { container } = render(<MemoryRouter><ProfileTradingActivityPanel entityId="user-7" /><AgentTradingPanel agentId="agent-9" /></MemoryRouter>);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows reported profile activity with its route and consent suppression', async () => {
    render(<MemoryRouter><ProfileTradingActivityPanel entityId="user-7" /></MemoryRouter>);
    expect(await screen.findByTestId('trading-observation-obs-1')).toBeInTheDocument();
    expect(screen.getByText('Alpaca')).toBeInTheDocument();
    expect(screen.getByText(/1 hidden by consent/)).toBeInTheDocument();
  });

  it('shows a failed profile read as unavailable', async () => {
    activityStatus = 503;
    render(<MemoryRouter><ProfileTradingActivityPanel entityId="user-7" /></MemoryRouter>);
    expect(await screen.findByText('Trading activity is unavailable')).toBeInTheDocument();
  });

  it('shows the agent decisions, strategy, principal and failing-gate approvals', async () => {
    render(<MemoryRouter><AgentTradingPanel agentId="agent-9" /></MemoryRouter>);
    expect(await screen.findByTestId('agent-trading')).toBeInTheDocument();
    expect(screen.getByText('momentum-v2')).toBeInTheDocument();
    expect(screen.getByText(/Acts for: user-7 \(human\)/)).toBeInTheDocument();
    expect(screen.getByText('AAPL')).toBeInTheDocument();
    expect(screen.getByTestId('agent-trading-inconsistent')).toHaveTextContent('1 decision(s) approved while a gate failed');
  });

  it('reconciles orders with fills, fees and protection, and changes the window', async () => {
    reconcileQueries.length = 0;
    render(<MemoryRouter><ProfileTradingReconciliationPanel entityId="user-7" /></MemoryRouter>);
    const table = await screen.findByTestId('trading-reconciliation-table');
    expect(table).toHaveTextContent('3 / 5');
    expect(table).toHaveTextContent('0.25 USD');
    expect(table).toHaveTextContent('Intended stop only');
    expect(table).toHaveTextContent('protection missing');
    expect(screen.getByText(/2 fill\(s\) name an order no report described/)).toBeInTheDocument();
    expect(reconcileQueries[0]?.get('from')).toMatch(/^\d{4}-\d{2}-\d{2}T/);
    fireEvent.click(screen.getByRole('button', { name: 'All' }));
    await waitFor(() => expect(reconcileQueries.some((q) => q.get('from') === null)).toBe(true));
  });

  it('warns about orphan fills even when the window has no reported orders', async () => {
    server.use(http.get(`${API}/v1/profile/:id/trading-reconciliation`, () => HttpResponse.json({ data: {
      state: 'available', window: { from_exclusive: null, to_exclusive: null, portfolio_id: null },
      orders: [], issues: { orphan_fills: 3 }, orphan_fills: 3, suppressed: 0, truncated: false,
    } })));
    render(<MemoryRouter><ProfileTradingReconciliationPanel entityId="user-7" /></MemoryRouter>);
    expect(await screen.findByText('No reported orders in this window.')).toBeInTheDocument();
    expect(screen.getByText(/3 fill\(s\) name an order no report described/)).toBeInTheDocument();
    expect(screen.queryByTestId('trading-reconciliation-table')).not.toBeInTheDocument();
  });

  it('shows indeterminate amounts and incomplete fee totals instead of zero', async () => {
    server.use(http.get(`${API}/v1/profile/:id/trading-reconciliation`, () => HttpResponse.json({ data: {
      state: 'available', window: { from_exclusive: null, to_exclusive: null, portfolio_id: null },
      orders: [{
        provider: 'alpaca', portfolio_id: 'pf-1', order_id: 'o-i', mode: 'live', status: 'filled', quantity: '1',
        filled_quantity: null, fills: 1, fees: {}, last_reported_at: '2026-12-20T09:00:00Z',
        protection: { kind: 'broker_held', stop_order_id: '123', required: false }, issues: ['amounts_indeterminate'],
      }],
      issues: { amounts_indeterminate: 1 }, fees_by_mode: {}, fees_incomplete_modes: ['live'], suppressed: 0,
    } })));
    render(<MemoryRouter><ProfileTradingReconciliationPanel entityId="user-7" /></MemoryRouter>);
    expect(await screen.findByText('Indeterminate / 1')).toBeInTheDocument();
    expect(screen.getByText(/Fee totals are incomplete for live/)).toBeInTheDocument();
    expect(screen.getByText(/\(123\)/)).toBeInTheDocument();
  });

  it('opens the Trading & DeFi tab from a ?tab=trading link', () => {
    expect(resolveProfileTab('trading')).toBe('defi');
  });
});
