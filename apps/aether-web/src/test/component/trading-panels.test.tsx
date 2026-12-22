import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { AgentTradingPanel, ProfileTradingActivityPanel } from '@aether-app/features/trading';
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
const server = setupServer(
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

  it('opens the Trading & DeFi tab from a ?tab=trading link', () => {
    expect(resolveProfileTab('trading')).toBe('defi');
  });
});
