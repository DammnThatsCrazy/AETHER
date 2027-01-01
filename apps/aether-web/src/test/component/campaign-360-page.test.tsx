import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { ThemeProvider, TimeProvider, queryCache } from '@aether/ui';
import { Campaign360Page } from '@aether-app/pages/campaigns/campaign-360-page';
import fixture from '../../../../../tests/fixtures/attribution/explain-v1.json';

const s = vi.hoisted(() => ({
  get: vi.fn(),
  externalRefs: vi.fn(),
  aliases: vi.fn(),
  web3Finance: vi.fn(),
  overview: null as unknown,
  overviewParams: [] as unknown[],
  attribution: null as unknown,
  attributionParams: [] as unknown[],
  conversions: null as unknown,
  explanation: null as unknown,
  explainCalls: [] as unknown[],
  agentCases: false,
  listParams: [] as Array<Record<string, unknown> | undefined>,
}));

vi.mock('@aether-app/lib/api/endpoints', () => ({
  api: { campaigns: { get: s.get, externalRefs: s.externalRefs, aliases: s.aliases, web3Finance: s.web3Finance } },
}));
vi.mock('@aether-app/features/campaigns/use-campaign-360', () => {
  const q = (data: unknown) => ({ data, loading: false, error: null, refetch: vi.fn() });
  return {
    useCampaign360Overview: (_id: string, params: unknown) => {
      s.overviewParams.push(params);
      return s.overview;
    },
    useCampaign360Population: () => q({ items: [] }),
    useCampaign360Clusters: () => q({ items: [] }),
    useCampaign360Conversions: () => q({ items: [] }),
    useCampaign360Attribution: (_id: string, params: unknown) => {
      s.attributionParams.push(params);
      return s.attribution;
    },
    useAttributedConversions: (_id: string, params?: Record<string, unknown>) => {
      s.listParams.push(params);
      return s.conversions;
    },
    useConversionExplanation: (_id: string, conversionId: string | null) => {
      s.explainCalls.push(conversionId);
      return conversionId ? s.explanation : q(null);
    },
  };
});
vi.mock('@aether-app/features/integrations', () => ({
  attentionReasonLabel: (r: string) => r,
  contextualReadiness: () => ({ connect: null, attention: [] }),
  useTenantIntegrationReadiness: () => ({ data: { items: [] }, isLoading: false, error: null }),
}));
vi.mock('@aether-app/features/targeting-intelligence', () => ({ CampaignTargetingIntelligenceTab: () => <div>TARGETING</div> }));
vi.mock('@aether-app/features/work-evidence', () => ({
  useWorkEvidenceEnabled: () => s.agentCases,
  WorkOutcomesPanel: ({ campaignId }: { campaignId?: string }) => <div>OUTCOMES {campaignId}</div>,
}));
vi.mock('@aether-app/features/projection-360', () => ({ ProjectionSurfacePanel: () => <div>PROJECTION</div> }));

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.search}</div>;
}

function renderPage(path = '/campaigns/c1') {
  return render(
    <ThemeProvider>
      <TimeProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/campaigns/:id" element={<><Campaign360Page /><Where /></>} />
          </Routes>
        </MemoryRouter>
      </TimeProvider>
    </ThemeProvider>,
  );
}

const q = (data: unknown) => ({ data, loading: false, error: null, refetch: vi.fn() });

describe('Campaign 360', () => {
  beforeEach(() => {
    queryCache.invalidatePrefix('campaign:');
    s.get.mockResolvedValue({ id: 'c1', name: 'Spring Upgrade', status: 'active', channel: 'email', platform: 'hubspot' });
    s.overviewParams.length = 0;
    s.overview = q({
      dimension_rollups: {
        actor_type: [{ value: 'human', attributed_conversions: 70 }, { value: 'agent', attributed_conversions: 30 }],
        source_class: [{ value: 'email', attributed_conversions: 70 }, { value: 'paid_social', attributed_conversions: 30 }],
      },
      observed_count: 1000, resolved_count: 800, engaged_count: 400, converted_count: 100, attributed_count: 90,
      spend_usd: 2000, impressions: 50000, clicks: 1500, roas: 3.1, gross_attributed_revenue: 6200,
      net_attributed_revenue: 5800, touchpoint_count: 4200, identity_resolution_rate: 0.8, attribution_model: 'last_touch',
    });
    s.attribution = q({ dimension_rollups: [
      { actor_type: 'human', source_class: 'email', conversions: 70, attributed_net_revenue: 4000 },
      { actor_type: 'agent', source_class: 'paid_social', conversions: 30, attributed_net_revenue: 1800 },
    ] });
  });

  it('renders overview KPIs and a breakdown that follows the selected KPI', async () => {
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Spring Upgrade' })).toBeInTheDocument();
    expect(screen.getByTestId('campaign-kpi-reached')).toHaveTextContent('1,000');
    expect(screen.getByText('80% of the people this campaign reached are resolved to a known profile.')).toBeInTheDocument();
    const breakdown = screen.getByTestId('campaign-breakdown');
    expect(within(breakdown).getByText('Cost per 1,000')).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('campaign-kpi-conversions'));
    expect(within(breakdown).getByText('Value per conversion')).toBeInTheDocument();
    expect(within(breakdown).getByText('70')).toBeInTheDocument();
    await userEvent.click(within(breakdown).getByRole('button', { name: 'Actor' }));
    expect(within(breakdown).getByText('agent')).toBeInTheDocument();
  });

  it('separates priced source volume from revenue and filters by network and app', async () => {
    s.overview = q({ web3: {
      state: 'partial', volume_usd: '10000.05', actions: 2, active_wallets: 1, lookback_hours: 24,
      unpriced_count: 1, unpriced_native: { USDC: '99' }, price_coverage: 0.5,
      excluded: { awaiting_receipt: 1 }, cost_per_active_usd: '12.00',
      routes: [{ source: '1', destination: '8453', actions: 1, volume_usd: '10000.05' }],
      breakdown: [{ chain: '1', app: 'swap', actions: 1, volume_usd: null }],
      kinds: [{ kind: 'swap', actions: 1, active_wallets: 1, volume_usd: null }],
    } });
    renderPage();
    const panel = within(await screen.findByTestId('campaign-web3'));
    expect(panel.getByText('$10,000.05')).toBeInTheDocument();
    expect(panel.getByText('50.0%')).toBeInTheDocument();
    expect(panel.getByText(/Ethereum → Base/)).toBeInTheDocument();
    expect(panel.getByText(/99 USDC/)).toBeInTheDocument();
    expect(within(panel.getByLabelText('Actions by kind')).getByText('Swaps')).toBeInTheDocument();
    expect(panel.getByText(/1 awaiting receipt/)).toBeInTheDocument();
    await userEvent.selectOptions(panel.getByLabelText('Network and app'), panel.getByText('Ethereum · swap'));
    expect(panel.queryByText('$10,000.05')).not.toBeInTheDocument();
    expect(panel.queryByText('Cost per active wallet')).not.toBeInTheDocument();
    expect(panel.queryByText('$0.00')).not.toBeInTheDocument();
  });

  it('shows what campaign wallets did next only when asked, and says who is left out', async () => {
    s.web3Finance.mockResolvedValue({
      state: 'partial', gaps: ['consent_missing'], followup_days: 30,
      wallets: { verified: 3, consented: 2, linked: 2, with_later_activity: 1 },
      verified_actions: { total: 3, by_kind: { swap: 3 }, also_reported: 1, different_amounts: 0 },
      later: { reports: 2, by_category: { payment: 2 }, by_provider: { ledger: 2 },
        paid: [{ unit: 'USDC', amount: '12.5', transfers: 2 }], received: [] },
      agents: [{ id: 'bot', reports: 1, funded: [{ unit: 'USDC', amount: '7.5', transfers: 1 }] }], reports: [],
    });
    s.overview = q({ web3: { state: 'available', actions: 3 } });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Show later activity' }));
    const panel = within(screen.getByTestId('campaign-web3-finance'));
    expect(await panel.findByText('12.5 USDC')).toBeInTheDocument();
    expect(panel.getByText(/1 wallet left out: no consent/)).toBeInTheDocument();
    expect(panel.getByText('bot')).toBeInTheDocument();
    expect(panel.getByText(/does not show that the campaign caused it/)).toBeInTheDocument();
    expect(s.web3Finance).toHaveBeenCalledWith('c1', { followup_days: 30 });
  });

  it('keeps the follow-up period fixed while its report loads', async () => {
    let answer: (value: unknown) => void = () => undefined;
    s.web3Finance.mockReturnValue(new Promise(resolve => { answer = resolve; }));
    s.overview = q({ web3: { state: 'available', actions: 3 } });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Show later activity' }));
    expect(screen.getByLabelText('Follow-up period')).toBeDisabled();
    answer({ state: 'empty' });
    expect(await screen.findByText('No verified on-chain actions in this period.')).toBeInTheDocument();
    expect(screen.getByLabelText('Follow-up period')).toBeEnabled();
  });

  it('opens the participant stage from the funnel', async () => {
    renderPage();
    await screen.findByRole('heading', { name: 'Spring Upgrade' });
    await userEvent.click(within(screen.getByTestId('campaign-funnel')).getByRole('button', { name: /Converted/ }));
    expect(screen.getByTestId('where')).toHaveTextContent('tab=population');
    expect(screen.getByTestId('where')).toHaveTextContent('population=converted');
    expect(screen.getByText('No entities')).toBeInTheDocument();
  });

  it('shows source campaigns and marks a degraded read as unavailable', async () => {
    s.externalRefs.mockResolvedValue({ items: [{ platform: 'hubspot', external_campaign_id: 'em_4412', external_campaign_name: 'Upgrade Reminder', external_status: 'SENT' }], source_status: 'available' });
    s.aliases.mockResolvedValue({ items: [], source_status: 'missing' });
    renderPage('/campaigns/c1?tab=sources');
    expect(await screen.findByText('Upgrade Reminder')).toBeInTheDocument();
    expect(await screen.findByText('Campaign aliases are unavailable right now.')).toBeInTheDocument();
    expect(screen.queryByText(/No aliases recorded/)).not.toBeInTheDocument();
  });

  it('reads the breakdown from the same overview window and model', async () => {
    s.attributionParams.length = 0;
    renderPage('/campaigns/c1?start=2026-11-01&end=2026-11-30&attribution_model=linear');
    expect(await screen.findByRole('heading', { name: 'Spring Upgrade' })).toBeInTheDocument();
    expect(s.overviewParams).toContainEqual({ attribution_model: 'linear', time_start: '2026-11-01', time_end: '2026-11-30' });
    expect(s.attributionParams).toHaveLength(0);
  });

  it('Influence uses the page model and window, not a fixed last touch', async () => {
    s.attributionParams.length = 0;
    s.attribution = q({ model: 'linear', conversions: 3, dimension_rollups: [] });
    renderPage('/campaigns/c1?tab=attribution&start=2026-11-01&end=2026-11-30&attribution_model=linear');
    expect(await screen.findByText('Attribution credits')).toBeInTheDocument();
    expect(s.attributionParams).toContainEqual({ model: 'linear', start_date: '2026-11-01', end_date: '2026-11-30' });
    expect(s.attributionParams).not.toContainEqual(expect.objectContaining({ model: 'last_touch' }));
  });

  it('Influence shows unavailable when the credit read fails', async () => {
    s.attribution = { data: null, loading: false, error: 'attribution store down', refetch: vi.fn() };
    renderPage('/campaigns/c1?tab=attribution');
    expect(await screen.findByText('Attribution unavailable')).toBeInTheDocument();
  });

  it('shows the campaign read failure instead of tabs', async () => {
    s.get.mockRejectedValue(new Error('offline'));
    renderPage();
    expect(await screen.findByText('Failed to load campaign')).toBeInTheDocument();
    expect(screen.queryByTestId('campaign-overview')).not.toBeInTheDocument();
  });

  describe('attribution drill-down (attribution_graph_v1)', () => {
    const explanation = {
      state: 'available', reason: null,
      conversion: { conversion_id: 'conv-1', occurred_at: '2026-11-05T10:00:00Z', state: 'confirmed',
        money: { gross: '120.00', net: '100.00', refund: '20.00', chargeback: '0.00', currency: 'USD', monetary_state: 'normalized' } },
      run: { attribution_run_id: 'run-1', model_type: 'linear', model_version: 'v1', completed_at: '2026-11-06T00:00:00Z' },
      credits: [
        { credit_id: 'cr-a', campaign_id: 'c1', channel: 'email', touchpoint_id: 'tp-a', weight: '0.600000', gross: '72.00', net: '60.00', currency: 'USD', this_campaign: true },
        { credit_id: 'cr-b', campaign_id: 'c-other', channel: 'search', touchpoint_id: 'tp-b', weight: '0.300000', gross: '36.00', net: '30.00', currency: 'USD', this_campaign: false },
      ],
      campaign_share: { weight: '0.600000', gross: '72.00', net: '60.00', currency: 'USD' },
      unattributed_weight: '0.100000',
      proof: { state: 'proven', reason: null, references: [{ kind: 'payment_id', provider_family: 'stripe', object_type: 'payment_intent', ref_digest: 'abc' }],
        chain: { observations: [], proven_links: [{ verdict_id: 'v-1', evidence_class: 'CRYPTOGRAPHICALLY_ATTESTED', key_kind: 'aether_correlation_token' }],
          unproven_links: [], task: { task_ref: 't-1', agent_platform: 'openai', declared_principal: { ref: 'user:alice', basis: 'declared' } }, gaps: [] },
        gaps: [] },
      gaps: [{ code: 'run_stale_to_conversion', detail: 'the conversion changed after its attribution run completed' }],
      snapshot: 'snap',
    };

    beforeEach(() => {
      s.explainCalls.length = 0;
      s.conversions = q({ state: 'available', conversions: [
        { conversion_id: 'conv-1', occurred_at: '2026-11-05T10:00:00Z', model_type: 'linear', campaign_weight: '0.600000', attributed_gross: '72.00', attributed_net: '60.00' },
      ], next_cursor: null });
      s.explanation = q(explanation);
    });

    it("flag off keeps today's Influence", async () => {
      vi.stubEnv('VITE_FEATURE_FLAGS', '{}');
      renderPage('/campaigns/c1?tab=attribution');
      expect(await screen.findByText('Attribution credits')).toBeInTheDocument();
      expect(screen.queryByTestId('attribution-drilldown')).not.toBeInTheDocument();
      vi.unstubAllEnvs();
    });

    it('agent cases on this campaign follow their own switch', async () => {
      vi.stubEnv('VITE_FEATURE_FLAGS', '{}');
      const { unmount } = renderPage('/campaigns/c1?tab=attribution');
      await screen.findByText('Attribution credits');
      expect(screen.queryByText("Agent work on this campaign's orders")).not.toBeInTheDocument();
      unmount();
      s.agentCases = true;
      renderPage('/campaigns/c1?tab=attribution');
      expect(await screen.findByText("Agent work on this campaign's orders")).toBeInTheDocument();
      expect(screen.getByText('OUTCOMES c1')).toBeInTheDocument();
      s.agentCases = false;
      vi.unstubAllEnvs();
    });

    it('drill-down shows credits, proof and gaps from one response', async () => {
      vi.stubEnv('VITE_FEATURE_FLAGS', '{"attribution_graph_v1":true}');
      renderPage('/campaigns/c1?tab=attribution');
      const list = await screen.findByTestId('attribution-drilldown');
      await userEvent.click(within(list).getByRole('button', { name: /conv-1/ }));
      expect(screen.getByTestId('where')).toHaveTextContent('conversion=conv-1');
      const panel = await screen.findByTestId('conversion-explanation');
      expect(s.explainCalls).toContain('conv-1');
      const rows = within(panel).getAllByTestId('credit-row');
      expect(rows[0]).toHaveAttribute('data-this-campaign', 'true');
      expect(rows[1]).toHaveAttribute('data-this-campaign', 'false');
      expect(within(panel).getByText('Unattributed')).toBeInTheDocument();
      expect(within(panel).getByText('0.100000')).toBeInTheDocument();
      expect(within(panel).getByText(/Proven/)).toBeInTheDocument();
      expect(within(panel).getByText(/user:alice/)).toBeInTheDocument();
      expect(within(panel).getByText(/declared, not proof/i)).toBeInTheDocument();
      expect(within(panel).getByText(/conversion changed after its attribution run/)).toBeInTheDocument();
      expect(within(panel).getByRole('link', { name: 'Open in graph' }))
        .toHaveAttribute('href', '/graph?overlay=campaign&campaign=c1&conversion=conv-1&attribution_model=last_touch');
      vi.unstubAllEnvs();
    });

    it('the conversion list shows currency and pages with the server cursor', async () => {
      vi.stubEnv('VITE_FEATURE_FLAGS', '{"attribution_graph_v1":true}');
      s.listParams.length = 0;
      s.conversions = q({ state: 'available', next_cursor: 'cur-2', conversions: [
        { conversion_id: 'conv-1', occurred_at: '2026-11-05T10:00:00Z', campaign_weight: '0.600000',
          attributed_gross: '72.00', attributed_net: '60.00', currency: 'USD', monetary_state: 'normalized' },
        { conversion_id: 'conv-2', occurred_at: '2026-11-06T10:00:00Z', campaign_weight: '1.000000',
          attributed_gross: null, attributed_net: null, currency: null, monetary_state: 'unknown' },
      ] });
      renderPage('/campaigns/c1?tab=attribution');
      const list = await screen.findByTestId('attribution-drilldown');
      expect(within(list).getByRole('button', { name: /conv-1/ })).toHaveTextContent('60.00 USD');
      expect(within(list).getByRole('button', { name: /conv-2/ })).toHaveTextContent('—');
      expect(s.listParams.at(-1)?.cursor).toBeUndefined();
      await userEvent.click(within(list).getByRole('button', { name: 'Next conversions' }));
      expect(s.listParams.at(-1)?.cursor).toBe('cur-2');
      vi.unstubAllEnvs();
    });

    it('attribution parity mapping: the shared fixture renders its own numbers', async () => {
      // tests/fixtures/attribution/explain-v1.json is also asserted by the API reader,
      // the HTTP routes, the graph view and the Access Kit (T35).
      vi.stubEnv('VITE_FEATURE_FLAGS', '{"attribution_graph_v1":true}');
      s.explanation = q(fixture);
      renderPage('/campaigns/camp-1?tab=attribution&conversion=conv-1');
      const panel = await screen.findByTestId('conversion-explanation');
      const rows = within(panel).getAllByTestId('credit-row');
      expect(rows).toHaveLength(fixture.credits.length);
      fixture.credits.forEach((credit: { gross: string; weight: string; this_campaign: boolean }, i: number) => {
        expect(rows[i]).toHaveAttribute('data-this-campaign', String(credit.this_campaign));
        expect(rows[i]).toHaveTextContent(credit.gross);
        expect(rows[i]).toHaveTextContent(credit.weight);
      });
      expect(within(panel).getByText(fixture.unattributed_weight)).toBeInTheDocument();
      expect(panel).toHaveTextContent(fixture.conversion.money.gross);
      vi.unstubAllEnvs();
    });

    it('a deep-linked conversion opens directly and an unavailable read says so', async () => {
      vi.stubEnv('VITE_FEATURE_FLAGS', '{"attribution_graph_v1":true}');
      s.explanation = q({ ...explanation, state: 'unavailable', reason: 'no_run_for_model', credits: [], campaign_share: null,
        conversion: { conversion_id: 'conv-1', money: null }, proof: null, gaps: [] });
      renderPage('/campaigns/c1?tab=attribution&conversion=conv-1');
      const panel = await screen.findByTestId('conversion-explanation');
      expect(within(panel).getByText(/No attribution run for this model/)).toBeInTheDocument();
      vi.unstubAllEnvs();
    });
  });
});
