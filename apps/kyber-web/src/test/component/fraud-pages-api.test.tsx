import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { queryCache } from '@aether/ui';
import { setSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock('@aether/ui', async (original) => ({
  ...(await original<typeof import('@aether/ui')>()),
  useToast: () => ({ toast }),
}));
vi.mock('@kyber/features/permissions', () => ({
  PermissionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
const canvas = vi.hoisted(() => vi.fn());
vi.mock('@kyber/components/graph/graph-canvas', () => ({
  GraphCanvas: (props: { onSelectNode: (node: { id: string }) => void }) => {
    canvas(props);
    return <button onClick={() => props.onSelectNode({ id: 'e1' })}>pick e1</button>;
  },
}));

import { FlowTracePage } from '@kyber/pages/fraud/flow-trace-page';
import { FraudNetworkDetailPage } from '@kyber/pages/fraud/fraud-network-detail-page';
import { FraudNetworksPage } from '@kyber/pages/fraud/fraud-networks-page';
import { InvestigationsPage } from '@kyber/pages/investigations';

// Answers copied from the running routes (services/api/value/flow_trace/routes.py,
// intelligence/fraud_networks/routes.py, governance/investigation/routes.py).
// A single item comes bare; a list comes inside an envelope; cases come as a bare list.
const list = (data: unknown[]) => ({
  data, status: 'success', timestamp: '2026-12-23T03:40:59.491438+00:00',
  meta: { count: data.length, request_id: '89f56b1b', timestamp: '2026-12-23T03:40:59.491438+00:00' },
});
const TRACE = {
  id: 'trace-1', tenant_id: 't1', anchor_entity_id: 'e1', direction: 'downstream', label: null, status: 'complete',
  path_count: 1, node_count: 3, source_nodes: [], sink_nodes: [], aggregation_points: ['e1', 'e2', 'e3'],
  cycle_detected: true, cycle_nodes: ['e1', 'e2', 'e3'], risk_score: 47.9909, pattern_tags: ['layering', 'round_trip'],
  partial: false, partial_reasons: [], evidence_refs: [], created_at: '2026-12-23T03:40:59.192276+00:00',
  completed_at: '2026-12-23T03:40:59.192269+00:00', metadata: {},
};
const PATH = {
  id: 'path-1', trace_id: 'trace-1', tenant_id: 't1', path_nodes: ['e1', 'e2', 'e3', 'e1'], path_edges: ['tx0', 'tx1', 'tx2'],
  amounts: ['tx0', 'tx1', 'tx2'].map(transfer_id => ({ transfer_id, asset_id: 'USD', amount: '500' })),
  hop_count: 3, total_amount_usd: 1500, risk_score: 42.7349, pattern_tags: ['round_trip', 'layering'], contains_cycle: true,
  passes_through_sink: false, passes_through_source: false, discovered_at: '2026-12-23T03:40:59.192166+00:00', metadata: {},
};
const EVIDENCE = {
  id: 'ev-1', type: 'transaction', source: 'aether.fraud.detector.circular',
  observedAt: '2026-12-23T03:40:59.514549+00:00', confidence: 0.92, uri: 'aether://fraud-networks/net-1/evidence',
};
const NETWORK = {
  id: 'net-1', tenant_id: 't1', label: 'Ring', network_type: 'mule_network', status: 'active', risk_score: 38.875,
  confidence_score: 0.2232, member_count: 1, edge_count: 1, anchor_entity_ids: ['e1'], evidence_refs: [EVIDENCE],
  detected_signals: ['circular_transfer'], created_at: '2026-12-23T03:40:59.514882+00:00',
  updated_at: '2026-12-23T03:40:59.514882+00:00', metadata: {},
};
const NODE = {
  id: 'e1', label: 'e1', entity_type: 'user', role: 'mule', risk_score: 50, confidence: 0.2232, is_anchor: true, metadata: {},
};
const GRAPH = {
  network_id: 'net-1', nodes: [NODE],
  edges: [{ id: 'edge-1', source: 'e1', target: 'e2', edge_type: 'TRANSFERRED', risk_score: 10, transfer_count: 2, metadata: {} }],
  node_count: 1, edge_count: 1, computed_at: '2026-12-23T03:40:59.543614+00:00',
};
const MEMBER = {
  id: 'm-1', network_id: 'net-1', tenant_id: 't1', entity_id: 'member-e1', entity_type: 'user', role: 'mule', risk_score: 50,
  confidence: 0.2232, in_degree: 0, out_degree: 0, evidence_refs: [], joined_at: '2026-12-23T03:40:59.514549+00:00', metadata: {},
};
const CASE = {
  id: 'case-1', tenantId: 't1', title: 'Open ring case', status: 'open', subjects: [], graphStateId: null, evidence: [],
  annotations: [], createdBy: 'operator', createdAt: '2026-12-23T03:40:59.568415+00:00', updatedAt: '2026-12-23T03:40:59.568415+00:00',
};

const NETWORK_TYPES = [
  'synthetic_identity_ring', 'account_takeover_cluster', 'mule_network', 'card_fraud_ring', 'referral_abuse_ring',
  'airdrop_farming_cluster', 'reward_farming_ring', 'wash_trading_ring', 'layering_network', 'smurfing_network',
  'delegation_abuse_cluster', 'commerce_abuse_ring', 'coordinated_inauthentic_behavior', 'unknown',
];
const missing = { detail: [{ type: 'missing', loc: ['query', 'tenant_id'], msg: 'Field required', input: null }] };

type Sent = { method: string; path: string; body: Record<string, unknown> | null };
let sent: Sent[];
let refuse: number | null;
let status: string;
let notes: unknown[];

/** Answers as the routes do, and refuses a request that does not name the tenant. */
function serve(method: string, url: URL, body: Record<string, unknown> | null): [number, unknown] {
  if (refuse) return [refuse, { detail: 'Missing API key or Bearer token' }];
  const cases = url.pathname.startsWith('/v1/investigations');
  const tenant = body?.[cases ? 'tenantId' : 'tenant_id'] ?? url.searchParams.get(cases ? 'tenantId' : 'tenant_id');
  if (!tenant) return [422, missing];
  if (tenant !== 't1') return [403, { detail: 'tenantId does not match authenticated tenant' }];
  switch (`${method} ${url.pathname}`) {
    case 'POST /v1/flow-trace/trace': return [200, TRACE];
    case 'GET /v1/flow-trace': return [200, list([TRACE])];
    case 'GET /v1/flow-trace/trace-1': return [200, TRACE];
    case 'GET /v1/flow-trace/trace-1/paths': return [200, list([PATH])];
    case 'POST /v1/fraud/networks/build':
      return NETWORK_TYPES.includes(String(body?.network_type)) ? [200, NETWORK] : [422, missing];
    case 'GET /v1/fraud/networks': return [200, list([NETWORK])];
    case 'GET /v1/fraud/networks/net-1': return [200, NETWORK];
    case 'GET /v1/fraud/networks/net-1/graph': return [200, GRAPH];
    case 'GET /v1/fraud/networks/net-1/members': return [200, list([MEMBER])];
    case 'GET /v1/fraud/networks/net-1/evidence': return [200, list([EVIDENCE])];
    case 'POST /v1/fraud/networks/net-1/open-investigation':
      return [200, { case_id: 'case-2', title: body?.title, status: 'open', created_at: '2026-12-23T03:40:59.568415+00:00' }];
    case 'GET /v1/investigations': return [200, [CASE]];
    case 'POST /v1/investigations': return [200, { ...CASE, id: 'case-3', title: body?.title }];
    case 'GET /v1/investigations/case-1': return [200, { ...CASE, status, evidence: [EVIDENCE], annotations: notes }];
    case 'PATCH /v1/investigations/case-1/status': status = String(body?.status); return [200, { ...CASE, status }];
    case 'POST /v1/investigations/case-1/annotations':
      notes = [{ id: 'n-1', authorId: 'operator', body: body?.body, createdAt: '2026-12-23T03:40:59.568415+00:00' }];
      return [200, { ...CASE, annotations: notes }];
    case 'POST /v1/investigations/case-1/fraud-network': return [200, { ...CASE, graphStateId: 'net-1', evidence: [EVIDENCE] }];
    default: return [404, { detail: 'Not Found' }];
  }
}

function show(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/fraud-networks" element={<FraudNetworksPage />} />
        <Route path="/fraud-networks/flow-trace" element={<FlowTracePage />} />
        <Route path="/fraud-networks/flow-trace/:traceId" element={<FlowTracePage />} />
        <Route path="/investigations" element={<InvestigationsPage />} />
        <Route path="/investigations/:caseId" element={<InvestigationsPage />} />
        <Route path="/fraud-networks/:networkId" element={<FraudNetworkDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}
const tab = (name: string) => {
  const target = screen.getByRole('tab', { name });
  fireEvent.mouseDown(target);
  fireEvent.click(target);
};

beforeEach(() => {
  // jsdom has no modal dialogs.
  HTMLDialogElement.prototype.showModal ??= function showModal() { this.open = true; };
  HTMLDialogElement.prototype.close ??= function close() { this.open = false; };
  sent = [];
  refuse = null;
  status = 'open';
  notes = [];
  toast.error.mockReset();
  toast.success.mockReset();
  canvas.mockReset();
  queryCache.clear();
  setSelectedTenant('t1');
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit) => {
    const url = new URL(input, 'http://kyber.test');
    const body = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : null;
    sent.push({ method: String(init.method), path: url.pathname, body });
    const [status, answer] = serve(String(init.method), url, body);
    return new Response(JSON.stringify(answer), { status });
  }));
});
afterEach(() => {
  setSelectedTenant(null);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the fund trace page against the real answers', () => {
  it('lists the traces of the chosen tenant and opens one with its paths', async () => {
    show('/fraud-networks/flow-trace');
    fireEvent.click(await screen.findByRole('link', { name: /e1/ }));
    expect(await screen.findByText('Trace Result')).toBeInTheDocument();
    expect(await screen.findByText('Cycle Detected')).toBeInTheDocument();
    expect(await screen.findByText(/3 hops/)).toBeInTheDocument();
    expect(screen.getAllByText('500 USD')).toHaveLength(3);
  });

  it('creates a trace for the chosen tenant and opens it', async () => {
    show('/fraud-networks/flow-trace');
    fireEvent.change(screen.getByLabelText('Anchor Entity ID'), { target: { value: 'e1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Trace' }));
    expect(await screen.findByText('Trace Result')).toBeInTheDocument();
    expect(sent.find(s => s.method === 'POST')?.body).toEqual({
      tenant_id: 't1', anchor_entity_id: 'e1', direction: 'downstream', max_hops: 5,
    });
    expect(toast.success).toHaveBeenCalledWith('Trace created');
  });

  it('never says a refused trace was created', async () => {
    refuse = 401;
    show('/fraud-networks/flow-trace');
    fireEvent.change(screen.getByLabelText('Anchor Entity ID'), { target: { value: 'e1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Trace' }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Trace failed'));
    expect(toast.success).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Anchor Entity ID')).toHaveValue('e1');
  });

  it('says when the traces could not be read, instead of that there are none', async () => {
    refuse = 401;
    show('/fraud-networks/flow-trace/trace-1');
    expect(await screen.findByText('Could not load traces')).toBeInTheDocument();
    expect(await screen.findByText('Could not load this trace')).toBeInTheDocument();
    expect(screen.queryByText('No traces yet')).not.toBeInTheDocument();
    expect(screen.queryByText('No paths')).not.toBeInTheDocument();
  });

  it('starts from the entity a network page sent it', () => {
    show('/fraud-networks/flow-trace?anchor=e9&direction=upstream');
    expect(screen.getByLabelText('Anchor Entity ID')).toHaveValue('e9');
    expect(screen.getByLabelText('Direction')).toHaveValue('upstream');
  });

  it.each(['/fraud-networks', '/fraud-networks/net-1', '/fraud-networks/flow-trace'])(
    'asks for a tenant at %s and sends nothing without one', (path) => {
      setSelectedTenant(null);
      show(path);
      expect(screen.getByText('Choose a tenant')).toBeInTheDocument();
      expect(sent).toEqual([]);
    });

  it('reads again when another tenant is chosen', async () => {
    show('/fraud-networks/flow-trace');
    await screen.findByRole('link', { name: /e1/ });
    setSelectedTenant('t2');
    expect(await screen.findByText('Could not load traces')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /e1/ })).not.toBeInTheDocument();
  });
});

describe('the fraud network pages against the real answers', () => {
  it('lists the networks of the chosen tenant', async () => {
    show('/fraud-networks');
    expect(await screen.findByText('Ring')).toBeInTheDocument();
  });

  it('says when the networks could not be read', async () => {
    refuse = 401;
    show('/fraud-networks');
    expect(await screen.findByText('Could not load fraud networks')).toBeInTheDocument();
    expect(screen.queryByText('No fraud networks')).not.toBeInTheDocument();
  });

  it('offers only network types and statuses the API knows', async () => {
    show('/fraud-networks');
    const statuses = [...screen.getByLabelText<HTMLSelectElement>('Status').options].map(o => o.value).filter(Boolean);
    expect(statuses).toEqual(['active', 'under_review', 'escalated', 'suppressed', 'closed']);
    fireEvent.click(screen.getByRole('button', { name: 'Build Network' }));
    const types = [...screen.getByLabelText<HTMLSelectElement>('Network Type').options].map(o => o.value);
    expect(types).toEqual(NETWORK_TYPES);
  });

  it('builds a network for the chosen tenant and keeps its notes', async () => {
    show('/fraud-networks');
    fireEvent.click(screen.getByRole('button', { name: 'Build Network' }));
    fireEvent.change(screen.getByLabelText(/Anchor Entity IDs/), { target: { value: 'e1, e2' } });
    fireEvent.change(screen.getByLabelText(/Notes/), { target: { value: 'seen twice' } });
    fireEvent.click(screen.getByRole('button', { name: 'Build' }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Fraud network built'));
    expect(sent.find(s => s.method === 'POST')?.body).toEqual({
      tenant_id: 't1', anchor_entity_ids: ['e1', 'e2'], network_type: 'mule_network', metadata: { notes: 'seen twice' },
    });
  });

  it('never says a refused network was built', async () => {
    show('/fraud-networks');
    await screen.findByText('Ring');
    refuse = 403;
    fireEvent.click(screen.getByRole('button', { name: 'Build Network' }));
    fireEvent.change(screen.getByLabelText(/Anchor Entity IDs/), { target: { value: 'e1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Build' }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Build failed'));
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('shows one network with its graph, members and evidence', async () => {
    show('/fraud-networks/net-1');
    expect(await screen.findByText('Ring')).toBeInTheDocument();
    await waitFor(() => expect(canvas).toHaveBeenLastCalledWith(expect.objectContaining({
      nodes: [expect.objectContaining({ id: 'e1', type: 'human', label: 'e1', riskScore: 50 })],
      edges: [expect.objectContaining({ id: 'edge-1', source: 'e1', target: 'e2', type: 'TRANSFERRED', weight: 2 })],
    })));
    fireEvent.click(screen.getByText('pick e1'));
    expect(screen.getByText('Entity Detail')).toBeInTheDocument();
    expect(screen.getByText('50.0')).toBeInTheDocument();
    expect(screen.getByText('mule')).toBeInTheDocument();
    tab('Members');
    expect(await screen.findByText('member-e1')).toBeInTheDocument();
    tab('Evidence');
    expect(await screen.findByText('aether.fraud.detector.circular')).toBeInTheDocument();
  });

  it('tells a network that is not there from one that could not be read', async () => {
    show('/fraud-networks/other');
    expect(await screen.findByText('Could not load this network')).toBeInTheDocument();
  });

  it('attaches the network to the chosen case, and makes no second case', async () => {
    show('/fraud-networks/net-1');
    await screen.findByText('Ring');
    tab('Case');
    expect(await screen.findByText('Open ring case')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Attach to Existing' }));
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'case-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Attach' }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Network attached to case'));
    expect(sent.filter(s => s.method === 'POST')).toEqual([
      { method: 'POST', path: '/v1/investigations/case-1/fraud-network', body: { tenantId: 't1', network_id: 'net-1' } },
    ]);
  });

  it('opens a new case about this network', async () => {
    show('/fraud-networks/net-1');
    await screen.findByText('Ring');
    tab('Case');
    fireEvent.click(screen.getByRole('button', { name: 'Create Case' }));
    fireEvent.change(screen.getByPlaceholderText('Case title'), { target: { value: 'New case' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Case created'));
    expect(sent.filter(s => s.method === 'POST')).toEqual([{
      method: 'POST', path: '/v1/fraud/networks/net-1/open-investigation',
      body: { tenant_id: 't1', title: 'New case', created_by: 'operator' },
    }]);
  });
});

describe('the investigations page against the real answers', () => {
  it('lists the cases of the chosen tenant and opens one', async () => {
    show('/investigations');
    expect(await screen.findByText(/2026/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Open ring case' }));
    expect(await screen.findByText('aether.fraud.detector.circular')).toBeInTheDocument();
    expect(screen.getAllByText(/2026/).length).toBeGreaterThanOrEqual(3);
  });

  it('asks for a tenant before it reads anything', () => {
    setSelectedTenant(null);
    show('/investigations');
    expect(screen.getByText('Choose a tenant')).toBeInTheDocument();
    expect(sent).toEqual([]);
  });

  it('opens a case for the chosen tenant and reads the list again', async () => {
    show('/investigations');
    await screen.findByText('Open ring case');
    fireEvent.click(screen.getByRole('button', { name: /New case/ }));
    fireEvent.change(screen.getByPlaceholderText(/Case title/), { target: { value: 'Second ring' } });
    fireEvent.click(screen.getByRole('button', { name: 'Open case' }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Case created'));
    expect(sent.find(s => s.method === 'POST')?.body).toEqual({ tenantId: 't1', title: 'Second ring', createdBy: 'operator' });
    await waitFor(() => expect(sent.filter(s => s.method === 'GET')).toHaveLength(2));
  });

  it('adds a note and changes the status, and shows both', async () => {
    show('/investigations/case-1');
    fireEvent.change(await screen.findByPlaceholderText('Add a note…'), { target: { value: 'Seen before' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(await screen.findByText('Seen before')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Escalate' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm escalated' }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Case escalated'));
    await waitFor(() => expect(screen.getByText('escalated')).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: 'Escalate' })).not.toBeInTheDocument();
    expect(sent.filter(s => s.method !== 'GET').map(s => s.body?.tenantId)).toEqual(['t1', 't1']);
  });

  it('never says a refused change was made', async () => {
    show('/investigations/case-1');
    fireEvent.change(await screen.findByPlaceholderText('Add a note…'), { target: { value: 'Seen before' } });
    refuse = 401;
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Failed to add note'));
    expect(toast.success).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText('Add a note…')).toHaveValue('Seen before');
  });
});
