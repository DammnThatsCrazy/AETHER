import type { ReactElement } from 'react';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { GraphContextProvider } from '@aether/ui/exploration';
import { ThemeProvider } from '@aether/ui';
import {
  AgentCommunicationPanel, MessageDetailPanel, RunCommunicationSequence,
} from '@aether-app/features/agent-communication';

const API = 'http://localhost:8000';
const BASE = `${API}/v1/agent-communications`;
let renderCalls: string[] = [];

const contacts = {
  state: 'available',
  agentEntityId: 'agent:planner',
  counts: { sent: 3, received: 1, peers: 2 },
  peers: [
    {
      peer: 'agent:coder', peerAgentEntityId: 'agent:coder', peerResolved: true, sent: 2, received: 1,
      channels: { direct_message: 3 }, decodeStates: { decoded: 2, opaque: 1 },
      firstAt: '2026-12-01T10:00:00+00:00', lastAt: '2026-12-01T10:02:00+00:00',
      evidenceRefs: [{ id: 'm1' }],
      contactAssessment: { authority: 'denied', coverage: 'covered', off_roster: true, roster_evidence_ref: 'declared_tree:r1' },
    },
    {
      peer: 'ghost', peerAgentEntityId: null, peerResolved: false, sent: 1, received: 0,
      channels: { direct_message: 1 }, decodeStates: { decoded: 1 }, evidenceRefs: [{ id: 'm5' }], contactAssessment: null,
    },
  ],
  channels: { direct_message: 4 }, decodeStates: { decoded: 3, opaque: 1 }, languages: { ja: 1 }, toolCalls: {},
  swarms: [{ swarm_id: 's1', basis: 'declared_tree', members: ['agent:planner', 'agent:coder'], signals: [], root_run_id: 'r1' }],
  truncated: false,
};

const detail = {
  state: 'available', observationId: 'm1', bodyStored: true, bodyRetention: 'bodies_30d', translationsCached: [],
  sourceEvidence: { channel: 'direct_message', transport: 'mcp', decode_state: 'decoded', language: 'ja', run_id: 'r1' },
  interpretations: [{ interpretation_id: 'i1', method: 'structural_cluster', statement: 'same payload twice', confidence: 0.4, review_state: 'unreviewed' }],
};

const server = setupServer(
  http.get(`${BASE}/agents/:agent/contacts`, ({ params }) => HttpResponse.json(
    params.agent === 'agent:planner' ? contacts : { state: 'disabled', reason: 'FEATURE_AGENT_COMMUNICATIONS is off; nothing was read' })),
  http.get(`${BASE}/observations/m1/detail`, () => HttpResponse.json(detail)),
  http.get(`${BASE}/observations/m1/render`, ({ request }) => {
    const target = new URL(request.url).searchParams.get('target_language');
    renderCalls.push(target ?? 'original');
    return HttpResponse.json({
      source_evidence: {},
      decoded_content: { state: 'decoded', decoder_chain: [], text: 'ファイルを確認してください', language: 'ja', translation: null },
    });
  }),
  http.post(`${BASE}/observations/m1/translate`, () => HttpResponse.json({
    target_language: 'en', method: 'model', uncertain: false, layer: 'interpretation', text: 'Please check the file', cached: false,
  })),
  http.get(`${BASE}/observations/m9/detail`, () => HttpResponse.json({ ...detail, observationId: 'm9' })),
  http.get(`${BASE}/observations/m9/render`, () => HttpResponse.json({ detail: 'Permission denied: agent_payload' }, { status: 403 })),
  http.get(`${BASE}/runs/r1`, () => HttpResponse.json({
    state: 'available', runId: 'r1', steps: [
      { observationId: 'm1', occurredAt: '2026-12-01T10:00:00+00:00', channel: 'direct_message', sender: 'planner', recipients: ['coder'], delegationId: 'd1', decodeState: 'decoded' },
      { observationId: 'm2', occurredAt: '2026-12-01T10:00:02+00:00', channel: 'tool_call', sender: 'coder', recipients: ['tool:fs'], tool: 'fs', decodeState: 'opaque' },
    ],
  })),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => { server.resetHandlers(); renderCalls = []; });
afterAll(() => server.close());

function wrap(node: ReactElement, tenant = 'tenant-comm') {
  return render(
    <ThemeProvider>
      <MemoryRouter>
        <GraphContextProvider scope={{ tenant_id: tenant, workspace_id: 'w', environment_id: 'production' }}>
          {node}
        </GraphContextProvider>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe('Agent communication panels', () => {
  it('shows peers, off-roster contact, unresolved peers and the swarm', async () => {
    wrap(<AgentCommunicationPanel agentEntityId="agent:planner" />);
    const table = await screen.findByRole('table');
    expect(within(table).getByText('agent:coder')).toBeInTheDocument();
    expect(within(table).getByText('off roster')).toBeInTheDocument();
    expect(within(table).getByText('unresolved')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'declared_tree swarm of 2 agents' })).toBeInTheDocument();
    expect(renderCalls).toEqual([]); // nothing opened on load
  });

  it('says disabled instead of empty when the feature is off', async () => {
    wrap(<AgentCommunicationPanel agentEntityId="agent:other" />);
    expect(await screen.findByText('Agent communication is off')).toBeInTheDocument();
  });

  it('opens the original and the translation only on request, labelled as layers', async () => {
    wrap(<MessageDetailPanel observationId="m1" />);
    expect(await screen.findByText('structural_cluster')).toBeInTheDocument();
    expect(renderCalls).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Show original' }));
    expect(await screen.findByText('ファイルを確認してください')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show translation (en)' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Translate (uses model budget)' }));
    expect(await screen.findByText('Please check the file')).toBeInTheDocument();
    expect(screen.getByText(/not the original/)).toBeInTheDocument();
    expect(renderCalls).toEqual(['original', 'en']);
  });

  it('drops opened content when another message is selected', async () => {
    const tree = (id: string) => (
      <ThemeProvider>
        <MemoryRouter>
          <GraphContextProvider scope={{ tenant_id: 'tenant-comm', workspace_id: 'w', environment_id: 'production' }}>
            <MessageDetailPanel observationId={id} />
          </GraphContextProvider>
        </MemoryRouter>
      </ThemeProvider>
    );
    const view = render(tree('m1'));
    fireEvent.click(await screen.findByRole('button', { name: 'Show original' }));
    expect(await screen.findByText('ファイルを確認してください')).toBeInTheDocument();
    view.rerender(tree('m9'));
    expect(await screen.findByText('structural_cluster')).toBeInTheDocument();
    expect(screen.queryByText('ファイルを確認してください')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Metadata' }).closest('[data-observation-id]'))
      .toHaveAttribute('data-observation-id', 'm9');
  });

  it('explains a refused open', async () => {
    wrap(<MessageDetailPanel observationId="m9" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Show original' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('agent_payload permission');
  });

  it('lists a run in event-time order with tools and decode states', async () => {
    wrap(<RunCommunicationSequence runId="r1" />);
    const list = await screen.findByRole('list', { name: 'Agent messages in run r1' });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('delegation d1');
    expect(items[1]).toHaveTextContent('tool fs');
    expect(items[1]).toHaveTextContent('opaque');
  });
});
