import type { ReactNode } from 'react';
import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ExplorationClient } from '@aether/ui/exploration';
import { GraphContextProvider } from '@aether/ui/exploration';
import { economicGroup } from '@aether-app/features/graph/economic-overlay';
import { api } from '@aether-app/lib/api/endpoints';
import { useGraphData, useGraphZoom } from '@aether-app/features/graph/use-graph-data';

describe('canonical graph exploration hook', () => {
  it('keeps a cluster link on the graph and in the human view, without calling it human contact', async () => {
    const queryLatest = vi.fn().mockResolvedValue({
      contract_version: '1',
      query_id: 'query-1',
      normalized_context: {
        version: '1',
        scope: { tenant_id: 'tenant-authority', surface: 'graph' },
        temporal: { mode: 'window', field: 'occurred_at', timezone: 'UTC' },
      },
      data: {
        nodes: [
          { id: 'human-1', kind: 'User', label: 'Human one', properties: {} },
          { id: 'agent-1', kind: 'Agent', label: 'Agent one', properties: {} },
        ],
        edges: [
          { id: 'edge-2', type: 'MEMBER_OF_CLUSTER', from: 'human-1', to: 'cluster-1', directed: true, properties: {} },
          {
            id: 'edge-1',
            type: 'DELEGATES',
            from: 'human-1',
            to: 'agent-1',
            directed: true,
            properties: {},
          },
        ],
      },
      completeness: { complete: true, sampled: false, truncated: false },
      truth: { overall_state: 'ready', dimensions: [], freshness_watermark: '2026-07-28T00:00:00Z' },
      applicability: { entries: [] },
      execution: { duration_ms: 2, cache_status: 'miss', adapters: ['graph'] },
      warnings: [],
    });
    const client = { queryLatest } as unknown as ExplorationClient;
    const wrapper = ({ children }: { children: ReactNode }) => (
      <GraphContextProvider
        scope={{
          tenant_id: 'tenant-authority',
          workspace_id: 'workspace-authority',
          environment_id: 'environment-authority',
        }}
        surface="graph"
        client={client}
      >
        {children}
      </GraphContextProvider>
    );

    const { result } = renderHook(() => useGraphData(), { wrapper });

    await waitFor(() => expect(result.current.status).toBe('ready'));
    expect(result.current.nodes.map(node => node.id)).toEqual(['human-1', 'agent-1']);
    const shown = () => result.current.edges.map(edge => edge.id).sort();
    expect(shown()).toEqual(['edge-1', 'edge-2']);
    expect(result.current.edges.find(edge => edge.id === 'edge-2')?.interactionClass).toBe('GROUP');
    act(() => result.current.setActiveLayer('H2H'));
    expect(shown()).toEqual(['edge-2']);
    act(() => result.current.setActiveLayer('H2A'));
    expect(shown()).toEqual(['edge-1']);
  });

  it('uses provider tenant authority and maps the confirmed graph adapter shape', async () => {
    const queryLatest = vi.fn().mockResolvedValue({
      contract_version: '1',
      query_id: 'query-1',
      normalized_context: {
        version: '1',
        scope: { tenant_id: 'tenant-authority', surface: 'graph' },
        temporal: { mode: 'window', field: 'occurred_at', timezone: 'UTC' },
      },
      data: {
        nodes: [
          { id: 'human-1', kind: 'User', label: 'Human one', properties: {} },
          { id: 'agent-1', kind: 'Agent', label: 'Agent one', properties: {} },
          { id: 'activity-1', kind: 'agentactivity', properties: {
            kind: 'financial_activity', display_name: 'Bybit · Fill', economic_category: 'exchange', rail: 'perpetuals',
          } },
        ],
        edges: [
          { id: 'edge-2', type: 'AGENT_TRIGGERED_ACTIVITY', from_: 'agent-1', to: 'activity-1' },
          {
            id: 'edge-1',
            type: 'DELEGATES',
            from: 'human-1',
            to: 'agent-1',
            directed: true,
            properties: {},
          },
        ],
      },
      completeness: { complete: true, sampled: false, truncated: false },
      truth: { overall_state: 'ready', dimensions: [], freshness_watermark: '2026-07-28T00:00:00Z' },
      applicability: { entries: [] },
      execution: { duration_ms: 2, cache_status: 'miss', adapters: ['graph'] },
      warnings: [],
    });
    const client = { queryLatest } as unknown as ExplorationClient;
    const wrapper = ({ children }: { children: ReactNode }) => (
      <GraphContextProvider
        scope={{
          tenant_id: 'tenant-authority',
          workspace_id: 'workspace-authority',
          environment_id: 'environment-authority',
        }}
        surface="graph"
        client={client}
      >
        {children}
      </GraphContextProvider>
    );

    const { result } = renderHook(() => useGraphData(), { wrapper });

    await waitFor(() => expect(result.current.status).toBe('ready'));
    expect(result.current.nodes.map(node => node.id)).toEqual(['human-1', 'agent-1', 'activity-1']);
    expect(result.current.nodes[2]?.label).toBe('Bybit · Fill');
    expect(economicGroup(result.current.nodes[2]!)?.label).toBe('Perpetuals');
    expect(result.current.edges).toEqual([
      expect.objectContaining({ source: 'agent-1', target: 'activity-1', interactionClass: 'A2A' }),
      expect.objectContaining({
        id: 'edge-1',
        source: 'human-1',
        target: 'agent-1',
        interactionClass: 'H2A',
      }),
    ]);
    expect(result.current.truth?.overall_state).toBe('ready');

    const request = queryLatest.mock.calls[0]?.[0];
    expect(request.context.scope).toEqual({
      tenant_id: 'tenant-authority',
      surface: 'graph',
    });
    expect(queryLatest.mock.calls[0]?.[1]).toEqual(expect.objectContaining({
      key: 'graph:tenant-authority:workspace-authority:environment-authority:live',
    }));
  });

  it('blocks semantic zoom when a legacy tenant argument conflicts with host scope', async () => {
    const query = vi.spyOn(api.graphIntelligence, 'query').mockResolvedValue({ nodes: [], edges: [] });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <GraphContextProvider
        scope={{
          tenant_id: 'tenant-authority',
          workspace_id: 'workspace-authority',
          environment_id: 'environment-authority',
        }}
      >
        {children}
      </GraphContextProvider>
    );

    const { result } = renderHook(() => useGraphZoom('spoofed-tenant'), { wrapper });

    await act(async () => {
      await result.current.fetchMacro();
    });

    expect(result.current.error).toBe('Graph scope does not match the authenticated tenant');
    expect(query).not.toHaveBeenCalled();
    query.mockRestore();
  });
});
