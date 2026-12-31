import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { RelationshipPath } from '@olympuslabs/aether-shared/operational-intelligence';

vi.mock('@aether-app/lib/api/endpoints', () => ({
  api: {
    me: {
      profile: vi.fn().mockResolvedValue({ tenant_id: 't1' }),
    },
    graphIntelligence: {
      importFeed: vi.fn(),
      feedEvidence: vi.fn(),
      paths: vi.fn().mockResolvedValue({
        data: {
          paths: [{
            path_id: 'deadbeef12345678',
            tenant_id: 't1',
            source_id: 'node-X',
            target_id: 'node-Y',
            ordered_node_ids: ['node-X', 'node-Y'],
            ordered_edge_ids: ['node-X:node-Y:CONNECTS'],
            nodes: [
              { id: 'node-X', kind: 'human', label: 'Xander', hop: 0 },
              { id: 'wallet-W', kind: 'wallet', label: 'Wallet W', metadata: {} },
      { id: 'node-Y', kind: 'agent', label: 'Ybot', hop: 1 },
            ],
            edges: [
              { id: 'e1', type: 'CONNECTS', from: 'node-X', to: 'node-Y', layer: 'H2A', hop: 0, confidence: 0.85 },
            ],
            hop_count: 1,
            path_confidence: 0.85,
            evidence_coverage: 0.75,
            classification: 'observed',
            layer_sequence: ['H2A'],
            score_breakdown: { geometric_mean_confidence: 0.85, min_edge_confidence: 0.85, hop_penalty: 0.85, causality_penalty: 0.0, overall: 0.72, scoring_version: '1', components: {} },
            computed_at: new Date('2026-01-01T00:00:00Z').toISOString(),
          } as RelationshipPath],
          explanations: [],
        },
      }),
      explain: vi.fn().mockResolvedValue({ data: null }),
    },
    investigations: {
      create: vi.fn().mockResolvedValue({ data: { id: 'case-1' } }),
    },
    campaigns: {
      attributionGraph: vi.fn().mockResolvedValue({
        view: 'attribution_v1', state: 'available', reason: null,
        nodes: [
          { id: 'conversion:conv-1', type: 'Conversion', actor_kind: null, virtual: true },
          { id: 'user-1', type: 'User', actor_kind: 'human', virtual: false },
          { id: 'agent-1', type: 'Agent', actor_kind: 'agent', virtual: false },
        ],
        edges: [
          { id: 'e_int', source: 'user-1', target: 'agent-1', type: 'INTERACTS_WITH', layer: 'H2A', counted: true,
            evidence: ['ev-9'], valid_from: '2026-11-05T09:00:00+00:00' },
          { id: 'e_corr', source: 'user-1', target: 'agent-1', type: 'CORRELATED_ACROSS_SOURCES', layer: 'EXCLUDED', counted: false,
            evidence: [], valid_from: null },
        ],
        credits: [], gaps: [], layer_counts: { H2A: 1 }, actor_counts: { human: 1, agent: 1 },
        as_of: '2026-11-10T00:00:00+00:00', snapshot: 's', truncated: false, truncation_reason: null, continuation_token: null,
      }),
    },
  },
}));

const { activity, feed } = vi.hoisted(() => ({
  feed: {
    id: 'feed', kind: 'resourceproviderobserved', label: 'CMC · quote · ETH',
    metadata: { kind: 'financial_activity', evidence_status: 'source_reported', economic_category: 'market',
      provider_name: 'CMC', instrument: 'ETH', tool_name: 'get_quotes', report_id: 'sample-id',
      reported_sample: JSON.stringify({ at: '2026-01-01T00:00:00Z', metrics: { market_cap: '1234.567891' } }) },
  },
  activity: {
    id: 'activity', kind: 'agentactivity', label: 'Privy · Activity · base',
    metadata: { kind: 'financial_activity', evidence_status: 'source_reported', economic_category: 'wallet',
      provider_name: 'Privy', activity: 'Activity', network: 'base', rail: 'wallet' },
  },
}));

vi.mock('@aether-app/features/graph/use-graph-data', () => ({
  useGraphData: () => ({
    nodes: [
      activity, feed,
      { id: 'node-X', kind: 'human', label: 'Xander', trustScore: 0.9, riskScore: 0.1, metadata: {} },
      { id: 'wallet-W', kind: 'wallet', label: 'Wallet W', metadata: {} },
      { id: 'node-Y', kind: 'agent', label: 'Ybot', trustScore: 0.7, riskScore: 0.2, metadata: {} },
      { id: 'listing-1', kind: 'AgentMarketplaceListing', label: 'Marketplace listing', metadata: { assertion: 'tenant_declared', source_namespace: 'xai.marketplace', listing_ref: 'listing-ref-1' } },
      { id: 'run-1', kind: 'AgentExecutionRun', label: 'Observed run', metadata: { evidence_status: 'source_reported', correlation_basis: 'source_reported' } },
    ],
    edges: [{ id: 'e1', source: 'node-X', target: 'node-Y', relationType: 'CONNECTS', interactionClass: 'H2A', weight: 0.85, metadata: {} }],
    clusters: [{ id: 'clu-1', label: 'Cluster clu-1', nodeIds: ['node-X', 'node-Y'], size: 2 }],
    isLoading: false,
    error: null,
    activeLayer: 'all',
    setActiveLayer: vi.fn(),
    overlay: 'economic',
    setOverlay: vi.fn(),
    refresh: vi.fn(),
    getNeighbors: vi.fn().mockReturnValue([]),
  }),
}));

vi.mock('@aether-app/components/graph/graph-canvas', () => ({
  GraphCanvas: ({ onSelectNode }: { onSelectNode: (n: unknown) => void }) => (
    <div data-testid="graph-canvas">
      <button onClick={() => onSelectNode(feed)}>Select feed</button>
      <button onClick={() => onSelectNode(activity)}>Select financial activity</button>
      <button onClick={() => onSelectNode({ id: 'node-X', kind: 'human', label: 'Xander', trustScore: 0.9, riskScore: 0.1, metadata: {} })}>
        Select node-X
      </button>
      <button onClick={() => onSelectNode({ id: 'node-Y', kind: 'agent', label: 'Ybot', trustScore: 0.7, riskScore: 0.2, metadata: {} })}>
        Select node-Y
      </button>
      <button onClick={() => onSelectNode({ id: 'listing-1', kind: 'AgentMarketplaceListing', label: 'Marketplace listing', metadata: { assertion: 'tenant_declared', source_namespace: 'xai.marketplace', listing_ref: 'listing-ref-1' } })}>
        Select marketplace listing
      </button>
      <button onClick={() => onSelectNode({ id: 'run-1', kind: 'AgentExecutionRun', label: 'Observed run', metadata: { evidence_status: 'source_reported', correlation_basis: 'source_reported' } })}>
        Select observed run
      </button>
    </div>
  ),
}));

import { GraphPage } from '@aether-app/pages/graph/graph-page';

function renderWithRouter(initialEntries: string[] = ['/']) {
  return render(
    <MemoryRouter initialEntries={initialEntries}>
      <GraphPage />
    </MemoryRouter>,
  );
}

describe('GraphPage — path API integration', () => {
  it('labels watcher samples with their reported time and preserves decimal strings', async () => {
    renderWithRouter();
    expect(await screen.findByText('Market data (1)')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Select feed'));
    expect(screen.getByText('Reported sample · 2026-01-01T00:00:00Z')).toBeInTheDocument();
    expect(screen.getByText('market cap')).toBeInTheDocument();
    expect(screen.getByText('1234.567891')).toBeInTheDocument();
  });

  it('shows the economic legend and separates financial observations from settlement', async () => {
    renderWithRouter();
    expect(await screen.findByText('Wallets (2)')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Select financial activity'));
    expect(screen.getByText('Source reported')).toBeInTheDocument();
    expect(screen.getByText(/groups provider reports/)).toBeInTheDocument();
    expect(screen.getAllByText('Privy').length).toBeGreaterThan(0);
    expect(screen.getAllByText('base').length).toBeGreaterThan(0);
  });

  it('only reads an individual feed report on demand and separates recorded delegation from scope', async () => {
    const { api } = await import('@aether-app/lib/api/endpoints');
    vi.mocked(api.graphIntelligence.feedEvidence).mockResolvedValueOnce({
      provider: 'venue', activity: 'fill', channel: 'webhook', observed_at: '2026-05-12T00:00:00Z',
      received_at: '2026-05-12T00:02:00Z', freshness: 'stale', max_age_seconds: 60,
      metrics: { fee: '0.0079' }, dimensions: {}, stage: 'filled', approximate: false,
      participants: [{ role: 'operator', kind: 'agent', id: 'bot' }, { role: 'requester', kind: 'human', id: 'owner' }],
      delegation_context: [{ human: 'owner', agent: 'bot', status: 'recorded' }], prior: null,
    });
    renderWithRouter();
    fireEvent.click(await screen.findByText('Select feed'));
    expect(api.graphIntelligence.feedEvidence).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('Inspect source report'));
    expect(await screen.findByText('Stale')).toBeInTheDocument();
    expect(screen.getByText('0.0079')).toBeInTheDocument();
    expect(screen.getByText(/Action scope unchecked/)).toBeInTheDocument();
    expect(screen.getByText('Linked report unavailable.')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Hide report'));
    expect(screen.queryByText('0.0079')).not.toBeInTheDocument();
  });

  it('renders graph canvas and page title', async () => {
    renderWithRouter();
    expect(await screen.findByText('Entity Graph')).toBeInTheDocument();
    expect(screen.getByTestId('graph-canvas')).toBeInTheDocument();
  });

  it('labels marketplace and run records with their evidence authority in the inspector', async () => {
    renderWithRouter();
    fireEvent.click(await screen.findByText('Select marketplace listing'));
    expect(screen.getByText('Tenant declared')).toBeInTheDocument();
    expect(screen.getAllByText('xai.marketplace').length).toBeGreaterThan(0);
    expect(screen.getByText(/has not independently fetched or verified/)).toBeInTheDocument();

    fireEvent.click(screen.getByText('Select observed run'));
    expect(screen.getByText('Source reported')).toBeInTheDocument();
    expect(screen.getByText(/bounded run correlation/)).toBeInTheDocument();
  });

  it('calls paths API (not local BFS) when two nodes selected in path mode', async () => {
    const { api } = await import('@aether-app/lib/api/endpoints');
    renderWithRouter();
    fireEvent.click(await screen.findByText('Path finder'));
    fireEvent.click(screen.getByText('Select node-X'));
    fireEvent.click(screen.getByText('Select node-Y'));

    await waitFor(() => {
      expect(api.graphIntelligence.paths).toHaveBeenCalledWith(
        expect.objectContaining({
          source_id: 'node-X',
          target_id: 'node-Y',
        }),
      );
    });
  });

  it('shows PathInspector when a path is found', async () => {
    renderWithRouter();
    fireEvent.click(await screen.findByText('Path finder'));
    fireEvent.click(screen.getByText('Select node-X'));
    fireEvent.click(screen.getByText('Select node-Y'));

    await waitFor(() => {
      expect(screen.getByText(/deadbeef/)).toBeInTheDocument();
    });
  });

  it('shows no-path error message when API returns empty paths', async () => {
    const { api } = await import('@aether-app/lib/api/endpoints');
    vi.mocked(api.graphIntelligence.paths).mockResolvedValueOnce({ data: { paths: [], explanations: [] } });
    renderWithRouter();
    fireEvent.click(await screen.findByText('Path finder'));
    fireEvent.click(screen.getByText('Select node-X'));
    fireEvent.click(screen.getByText('Select node-Y'));

    await waitFor(() => {
      expect(screen.getByText('No path found between the selected nodes.')).toBeInTheDocument();
    });
  });

  it('shows traversal mode buttons in path mode', async () => {
    renderWithRouter();
    fireEvent.click(await screen.findByText('Path finder'));
    expect(screen.getByRole('button', { name: 'Shortest' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Strongest' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'K-Shortest' })).toBeInTheDocument();
  });

  it('offers a keyboard-accessible object list with bounded search', async () => {
    renderWithRouter();
    fireEvent.click(await screen.findByText('Accessible graph object list'));

    expect(screen.getByRole('searchbox', { name: 'Search graph objects' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Xander human/ })).toBeInTheDocument();
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search graph objects' }), { target: { value: 'does-not-exist' } });
    expect(screen.getByText('No graph objects match this search.')).toBeInTheDocument();
  });

  it('consumes the ?cluster= deep link and seeds the cluster selection', async () => {
    renderWithRouter(['/graph?cluster=clu-1']);
    // The cluster inspector (unique "member entities" copy) opens for the
    // deep-linked cluster — the incoming context is preserved, not dropped.
    await waitFor(() => {
      expect(screen.getByText(/member entities/)).toBeInTheDocument();
    });
  });

  it('does not open a cluster inspector without a matching deep link', async () => {
    renderWithRouter(['/graph?cluster=does-not-exist']);
    await screen.findByText('Entity Graph');
    expect(screen.queryByText(/member entities/)).not.toBeInTheDocument();
  });

  it('graph overlay renders the attribution view', async () => {
    vi.stubEnv('VITE_FEATURE_FLAGS', '{"attribution_graph_v1":true}');
    renderWithRouter(['/graph?overlay=campaign&campaign=c1&conversion=conv-1']);
    const panel = await screen.findByTestId('attribution-graph-panel');
    expect(await within(panel).findByText('INTERACTS_WITH')).toBeInTheDocument();
    expect(within(panel).getByText(/H2A: 1/)).toBeInTheDocument();
    expect(within(panel).getAllByText(/not counted/)[0]).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'INTERACTS_WITH' }));
    const detail = within(panel).getByTestId('attribution-edge-detail');
    // The event is explained by the server, from the same question.
    const { api } = await import('@aether-app/lib/api/endpoints');
    await waitFor(() => expect(vi.mocked(api.campaigns.attributionGraph).mock.calls.at(-1)?.[1]).toMatchObject({ conversion_id: 'conv-1', focus: 'e_int' }));
    expect(detail).toHaveTextContent('e_int');
    vi.unstubAllEnvs();
  });

  it('the attribution panel drops its cursor when the conversion changes', async () => {
    const { api } = await import('@aether-app/lib/api/endpoints');
    const { AttributionGraphPanel } = await import('@aether-app/features/campaigns/attribution-graph-panel');
    const graph = vi.mocked(api.campaigns.attributionGraph);
    const base = await graph.getMockImplementation()?.('c1', {});
    graph.mockResolvedValue({ ...(base as object), truncated: true, continuation_token: 'tok-conv-1' } as never);
    const { rerender } = render(<MemoryRouter><AttributionGraphPanel campaignId="c9" conversionId="conv-1" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Show more links' }));
    await waitFor(() => expect(graph.mock.calls.at(-1)?.[1]).toMatchObject({ continuation_token: 'tok-conv-1' }));
    rerender(<MemoryRouter><AttributionGraphPanel campaignId="c9" conversionId="conv-2" /></MemoryRouter>);
    await waitFor(() => expect(graph.mock.calls.at(-1)?.[1]).toMatchObject({ conversion_id: 'conv-2' }));
    expect(graph.mock.calls.at(-1)?.[1]).not.toHaveProperty('continuation_token');
  });

  it('graph overlay stays off without the flag', async () => {
    vi.stubEnv('VITE_FEATURE_FLAGS', '{}');
    renderWithRouter(['/graph?overlay=campaign&campaign=c1&conversion=conv-1']);
    expect(await screen.findByText('Entity Graph')).toBeInTheDocument();
    expect(screen.queryByTestId('attribution-graph-panel')).not.toBeInTheDocument();
    vi.unstubAllEnvs();
  });
});

describe('MCP graph pull', () => {
  function bridge(public_sample: boolean, extra = {}) {
    const row = {
      provider: 'robinhood', activity: 'order', server_name: 'account-reader', tool_name: 'read_orders',
      integration_id: 'orders', record_id: 'a'.repeat(64), observed_at: '2026-06-01T12:00:00Z',
      category: 'exchange', metrics: { size: '0.00000012345' }, channel: 'import', dimensions: {}, public_sample, ...extra,
    };
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
      expect(url).toBe('http://127.0.0.1:8765/mcp');
      expect(init.credentials).toBe('omit');
      const { method, id } = JSON.parse(init.body);
      const replies: Record<string, unknown> = {
        initialize: { protocolVersion: '2025-06-18', serverInfo: { name: 'aether-graph' } },
        'tools/list': { tools: [
          { name: 'aether_orders', annotations: { readOnlyHint: true, destructiveHint: false } },
          { name: 'aether_trade', annotations: { readOnlyHint: true, destructiveHint: true } },
        ] },
        'tools/call': { structuredContent: { reports: [row] } },
      };
      return { ok: true, json: async () => ({ jsonrpc: '2.0', id, result: replies[method] }) };
    }));
  }

  async function preview() {
    renderWithRouter(['/explore?view=advanced&pull=mcp']);
    fireEvent.change(await screen.findByLabelText('Bridge token'), { target: { value: 'bridge-' + 'x'.repeat(43) } });
    fireEvent.click(screen.getByText('Connect bridge'));
    fireEvent.click(await screen.findByText('Preview records'));
    expect(screen.queryByText('aether_trade')).toBeNull();
  }

  it.each([false, true])('requires explicit confirmation and isolates public context (%s)', async isPublic => {
    const { api } = await import('@aether-app/lib/api/endpoints');
    const post = vi.mocked(api.graphIntelligence.importFeed).mockClear()
      .mockResolvedValue({ observation_id: 'sample-id', graph_mutations_queued: 1 });
    bridge(isPublic);
    try {
      await preview();
      await screen.findByText(/0.00000012345/);
      expect(post).not.toHaveBeenCalled();
      if (!isPublic) {
        expect(screen.getByText('Confirm import')).toBeDisabled();
        fireEvent.change(screen.getByLabelText('Subject'), { target: { value: 'node-Y' } });
        fireEvent.change(screen.getByLabelText('Participant'), { target: { value: 'wallet-W' } });
        fireEvent.change(screen.getByLabelText('Reported role'), { target: { value: 'wallet' } });
        expect(screen.getByText('Confirm import')).toBeEnabled();
        fireEvent.change(screen.getByLabelText('Participant'), { target: { value: 'node-X' } });
        expect(screen.getByText('Confirm import')).toBeDisabled();
        expect(within(screen.getByLabelText('Reported role')).queryByRole('option', { name: 'wallet' })).toBeNull();
        fireEvent.change(screen.getByLabelText('Reported role'), { target: { value: 'requester' } });
      } else expect(screen.queryByLabelText('Subject')).toBeNull();
      fireEvent.click(screen.getByText('Confirm import'));
      await screen.findByText(/1 matching latest series/);
      fireEvent.click(screen.getByText('View receipt IDs'));
      expect(screen.getByText('sample-id')).toBeInTheDocument();
      const body = post.mock.calls[0]![0];
      expect(body.tenant_id).toBe('t1');
      expect(body.subject).toEqual(isPublic ? undefined : { kind: 'agent', id: 'node-Y' });
      expect(body.participants).toEqual(isPublic ? undefined : { requester: { kind: 'human', id: 'node-X' } });
    } finally { vi.unstubAllGlobals(); }
  });

  it('links several roles and a prior receipt only after explicit selection', async () => {
    const { api } = await import('@aether-app/lib/api/endpoints');
    const post = vi.mocked(api.graphIntelligence.importFeed).mockClear()
      .mockResolvedValue({ observation_id: 'sample-id', graph_mutations_queued: 1 });
    bridge(false);
    const choose = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
    try {
      await preview();
      await screen.findByLabelText('Subject');
      choose('Subject', 'node-Y');
      choose('Participant', 'node-X');
      choose('Reported role', 'requester');
      choose('Prior receipt', 'a'.repeat(32));
      choose('Subject', 'node-X');
      expect(screen.getByLabelText('Prior receipt')).toHaveValue('');
      expect(screen.getByLabelText('Participant')).toHaveValue('');
      choose('Subject', 'node-Y');
      choose('Participant', 'node-X');
      choose('Reported role', 'requester');
      fireEvent.click(screen.getByText('Add role'));
      expect(screen.getByText('Confirm import')).toBeDisabled();
      choose('Participant 2', 'wallet-W');
      expect(screen.getByLabelText('Reported role 2')).not.toHaveTextContent('requester');
      choose('Reported role 2', 'payer');
      fireEvent.click(screen.getByText('Add role'));
      choose('Participant 3', 'wallet-W');
      choose('Reported role 3', 'wallet');
      choose('Prior receipt', 'bad');
      expect(screen.getByText('Confirm import')).toBeDisabled();
      choose('Prior receipt', 'b'.repeat(32));
      fireEvent.click(screen.getByText('Confirm import'));
      await screen.findByText(/1 matching latest series/);
      expect(post).toHaveBeenCalledWith(expect.objectContaining({
        subject: { kind: 'agent', id: 'node-Y' },
        participants: {
          requester: { kind: 'human', id: 'node-X' },
          wallet: { kind: 'wallet', id: 'wallet-W' },
          payer: { kind: 'wallet', id: 'wallet-W' },
        },
        prior_observation_id: 'b'.repeat(32),
      }));
    } finally { vi.unstubAllGlobals(); }
  });

  it('blocks identity supplied by a bridge', async () => {
    bridge(false, { subject: { kind: 'human', id: 'unexpected' } });
    try {
      await preview();
      await screen.findByText(/Read failed/);
      expect(screen.queryByText('Confirm import')).toBeNull();
    } finally { vi.unstubAllGlobals(); }
  });
});
