import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { queryCache } from '@aether/ui';
import { setSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock('@aether/ui', async (original) => ({
  ...(await original<typeof import('@aether/ui')>()),
  useToast: () => ({ toast }),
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
import { AuthHarness, makePrincipal, makeScope, makeSession } from '@kyber/test/kyber-auth-doubles';

// Answers copied from the running routes (services/api/governance/kyber/cases/routes.py):
// everything comes inside an envelope, and the tenant is in the path.
const ok = (data: unknown) => ({
  data, status: 'success', timestamp: '2026-12-23T03:40:59.491438+00:00',
  meta: { request_id: '89f56b1b', timestamp: '2026-12-23T03:40:59.491438+00:00' },
});
const READ = 'kyber.tenant.mirror.read';
const MANAGE = 'kyber.incident.manage';
const COMPUTE = 'kyber.command.recompute';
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
const move = (id: string, from: string, to: string, disputes: string[]) =>
  ({ id, from, to, asset: 'USD', amount: '500', paths: ['path-1'], disputes });
const ON_TRANSFERS = {
  transfers: [move('tx0', 'e1', 'e2', ['d-1']), move('tx1', 'e2', 'e3', []), move('tx2', 'e3', 'e1', [])],
  disputes: [{ id: 'd-1', amount: '500', currency: 'USD', at: '', transfers: ['tx0'], paths: ['path-1', 'path-2'] }],
  accounts: [{ id: 'e1', findings: [] }, { id: 'e2', findings: [{ id: 's', about: 'payment', claim: 'observed' }] }, { id: 'e3', findings: [] }],
  moved: { USD: '1500' }, disputed: { USD: '500' }, loss: null, loss_reason: 'a_dispute_is_not_a_final_loss', same_money: 'not_known',
  explanations: [{ kind: 'circular_funding', state: 'found', evidence: ['path-1'] }, { kind: 'same_market_move', state: 'not_permitted', evidence: [] }],
  missing: [], steps_without_an_id: 0, partial: false,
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
  annotations: [], createdBy: 'kyber:op_1', createdAt: '2026-12-23T03:40:59.568415+00:00', updatedAt: '2026-12-23T03:40:59.568415+00:00',
};

const NETWORK_TYPES = [
  'synthetic_identity_ring', 'account_takeover_cluster', 'mule_network', 'card_fraud_ring', 'referral_abuse_ring',
  'airdrop_farming_cluster', 'reward_farming_ring', 'wash_trading_ring', 'layering_network', 'smurfing_network',
  'delegation_abuse_cluster', 'commerce_abuse_ring', 'coordinated_inauthentic_behavior', 'unknown',
];
const invalid = { detail: [{ type: 'extra_forbidden', loc: ['body'], msg: 'Extra inputs are not permitted', input: null }] };
/** What each change may say; the server refuses anything more, such as an author or a tenant. */
const MAY_SAY: Record<string, string[]> = {
  'POST flow-traces': ['anchor_entity_id', 'direction', 'max_hops', 'min_amount_usd'],
  'POST fraud-networks': ['anchor_entity_ids', 'network_type', 'label', 'metadata'],
  'POST fraud-networks/net-1/open-investigation': ['title'],
  'POST investigations': ['title'],
  'PATCH investigations/case-1/status': ['status', 'reason'],
  'POST investigations/case-1/annotations': ['body'],
  'POST investigations/case-1/fraud-network': ['network_id'],
};

type Sent = { method: string; path: string; body: Record<string, unknown> | null };
let sent: Sent[];
let refuse: number | null;
let status: string;
let notes: unknown[];
let opened: string | null;
let holds: string[];
let refuseScope: boolean;

/** Answers as the routes do: nothing without the tenant's own scope, and no body field it does not know. */
function serve(method: string, url: URL, body: Record<string, unknown> | null): [number, unknown] {
  const scope = opened ? makeScope({ tenant_id: opened, purpose: 'security_investigation', disclosure_level: 3 }) : null;
  if (url.pathname === '/v1/kyber/me') {
    return [200, ok(makePrincipal({ capabilities: holds, max_disclosure: 4, max_action_class: 3, active_scope: scope }))];
  }
  if (url.pathname === '/v1/kyber/auth/session') return [200, ok(makeSession())];
  if (`${method} ${url.pathname}` === 'POST /v1/kyber/scopes') {
    if (refuseScope) return [403, { detail: 'Your Kyber role does not allow this' }];
    opened = String(body?.tenant_id);
    return [200, ok(makeScope({ tenant_id: opened, purpose: 'security_investigation', disclosure_level: 3 }))];
  }
  if (refuse) return [refuse, { detail: 'The access scope has ended' }];
  const [, tenant, path] = /^\/v1\/kyber\/tenants\/([^/]+)\/(.+)$/.exec(url.pathname) ?? [];
  if (!tenant || !path) return [401, { detail: 'Missing API key or Bearer token' }];
  if (tenant !== opened) return [403, { detail: 'ROUTE_POLICY_KYBER_CAPABILITY_REQUIRED' }];
  if (tenant !== 't1') return [200, ok([])];
  const allowed = MAY_SAY[`${method} ${path}`];
  if (body && (!allowed || Object.keys(body).some(key => !allowed.includes(key)))) return [422, invalid];
  switch (`${method} ${path}`) {
    case 'POST flow-traces': return [200, ok(TRACE)];
    case 'GET flow-traces': return [200, ok([TRACE])];
    case 'GET flow-traces/trace-1': return [200, ok(TRACE)];
    case 'GET flow-traces/trace-1/paths': return [200, ok([PATH])];
    case 'GET flow-traces/trace-1/evidence': return [200, ok(ON_TRANSFERS)];
    case 'POST fraud-networks':
      return NETWORK_TYPES.includes(String(body?.network_type)) ? [200, ok(NETWORK)] : [422, invalid];
    case 'GET fraud-networks': return [200, ok([NETWORK])];
    case 'GET fraud-networks/net-1': return [200, ok(NETWORK)];
    case 'GET fraud-networks/net-1/graph': return [200, ok(GRAPH)];
    case 'GET fraud-networks/net-1/members': return [200, ok([MEMBER])];
    case 'GET fraud-networks/net-1/evidence': return [200, ok([EVIDENCE])];
    case 'POST fraud-networks/net-1/open-investigation':
      return [200, ok({ case_id: 'case-2', title: body?.title, status: 'open', created_at: '2026-12-23T03:40:59.568415+00:00' })];
    case 'GET investigations': return [200, ok([CASE])];
    case 'POST investigations': return [200, ok({ ...CASE, id: 'case-3', title: body?.title })];
    case 'GET investigations/case-1': return [200, ok({ ...CASE, status, evidence: [EVIDENCE], annotations: notes })];
    case 'PATCH investigations/case-1/status': status = String(body?.status); return [200, ok({ ...CASE, status })];
    case 'POST investigations/case-1/annotations':
      notes = [{ id: 'n-1', authorId: 'kyber:op_1', body: body?.body, createdAt: '2026-12-23T03:40:59.568415+00:00' }];
      return [200, ok({ ...CASE, annotations: notes })];
    case 'POST investigations/case-1/fraud-network': return [200, ok({ ...CASE, graphStateId: 'net-1', evidence: [EVIDENCE] })];
    default: return [404, { detail: 'Not Found' }];
  }
}

function show(path: string) {
  render(
    <AuthHarness><MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/fraud-networks" element={<FraudNetworksPage />} />
        <Route path="/fraud-networks/flow-trace" element={<FlowTracePage />} />
        <Route path="/fraud-networks/flow-trace/:traceId" element={<FlowTracePage />} />
        <Route path="/investigations" element={<InvestigationsPage />} />
        <Route path="/investigations/:caseId" element={<InvestigationsPage />} />
        <Route path="/fraud-networks/:networkId" element={<FraudNetworkDetailPage />} />
      </Routes>
    </MemoryRouter></AuthHarness>,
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
  opened = 't1';
  holds = [READ, MANAGE, COMPUTE];
  refuseScope = false;
  toast.error.mockReset();
  toast.success.mockReset();
  canvas.mockReset();
  queryCache.clear();
  setSelectedTenant('t1');
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit) => {
    const url = new URL(input, 'http://kyber.test');
    const body = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : null;
    const method = init.method ?? 'GET';
    if (!/\/(me|session)$/.test(url.pathname)) sent.push({ method, path: url.pathname, body });
    const [status, answer] = serve(method, url, body);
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
    fireEvent.change(await screen.findByLabelText('Anchor Entity ID'), { target: { value: 'e1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Trace' }));
    expect(await screen.findByText('Trace Result')).toBeInTheDocument();
    expect(sent.find(s => s.method === 'POST')?.body).toEqual({
      anchor_entity_id: 'e1', direction: 'downstream', max_hops: 5,
    });
    expect(toast.success).toHaveBeenCalledWith('Trace created');
  });

  it('never says a refused trace was created', async () => {
    refuse = 401;
    show('/fraud-networks/flow-trace');
    fireEvent.change(await screen.findByLabelText('Anchor Entity ID'), { target: { value: 'e1' } });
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

  it('places a dispute on its own transfer, once, and marks no neighbour', async () => {
    show('/fraud-networks/flow-trace/trace-1');
    const box = await screen.findByRole('region', { name: 'Evidence on these transfers' });
    expect(box).toHaveTextContent('500 USD disputed. Each dispute is counted once');
    expect(box).toHaveTextContent('500 USD, on e1 → e2, in 2 paths');
    expect(box).toHaveTextContent('e2 payment (observed)');
    expect(box).not.toHaveTextContent('e3 ');
    expect(box).toHaveTextContent('Money sent round in a circle: Seen here');
    expect(box).toHaveTextContent('Accounts reacting to the same market move: Not open to you');
    expect(box).not.toHaveTextContent(/fraud/i);
  });

  it('starts from the entity a network page sent it', async () => {
    show('/fraud-networks/flow-trace?anchor=e9&direction=upstream');
    expect(await screen.findByLabelText('Anchor Entity ID')).toHaveValue('e9');
    expect(screen.getByLabelText('Direction')).toHaveValue('upstream');
  });

  it.each(['/fraud-networks', '/fraud-networks/net-1', '/fraud-networks/flow-trace'])(
    'asks for a tenant at %s and sends nothing without one', (path) => {
      setSelectedTenant(null);
      show(path);
      expect(screen.getByText('Choose a tenant')).toBeInTheDocument();
      expect(sent).toEqual([]);
    });

});

describe('opening a tenant', () => {
  const reason = 'A customer reported a ring';
  const open = async () => {
    fireEvent.change(await screen.findByLabelText('Reason'), { target: { value: reason } });
    fireEvent.click(screen.getByRole('button', { name: 'Open tenant' }));
  };

  it.each(['/fraud-networks', '/fraud-networks/net-1', '/fraud-networks/flow-trace', '/investigations', '/investigations/case-1'])(
    'asks why at %s before it reads anything', async (path) => {
      opened = null;
      show(path);
      expect(await screen.findByText('Open t1')).toBeInTheDocument();
      expect(sent).toEqual([]);
    });

  // The tenant list in the top bar is closed to roles that may still open a tenant.
  it('takes a tenant by its ID when none is chosen', async () => {
    opened = null;
    act(() => setSelectedTenant(null));
    show('/investigations');
    fireEvent.change(await screen.findByLabelText('Tenant ID'), { target: { value: ' t1 ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText('Open t1')).toBeInTheDocument();
    expect(sent).toEqual([]);
  });

  it('opens the tenant for a stated purpose and reason, and then shows its records', async () => {
    opened = null;
    show('/investigations');
    await open();
    expect(await screen.findByText('Open ring case')).toBeInTheDocument();
    expect(sent[0]).toEqual({ method: 'POST', path: '/v1/kyber/scopes', body: {
      tenant_id: 't1', purpose: 'security_investigation', reason, ticket_reference: null,
      disclosure_level: 3, requested_ttl_seconds: null,
    } });
  });

  it('waits for a reason the server will take', async () => {
    opened = null;
    show('/investigations');
    fireEvent.change(await screen.findByLabelText('Reason'), { target: { value: 'too short' } });
    expect(screen.getByRole('button', { name: 'Open tenant' })).toBeDisabled();
  });

  it('says why a tenant was not opened', async () => {
    opened = null;
    refuseScope = true;
    show('/investigations');
    await open();
    expect(await screen.findByRole('alert')).toHaveTextContent('Your Kyber role does not allow this');
    expect(screen.getByLabelText('Reason')).toHaveValue(reason);
  });

  it('asks again for another tenant, and says the open one will close', async () => {
    show('/fraud-networks/flow-trace');
    await screen.findByRole('link', { name: /e1/ });
    act(() => setSelectedTenant('t2'));
    expect(screen.getByText('Open t2')).toBeInTheDocument();
    expect(screen.getByText(/closes t1/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /e1/ })).not.toBeInTheDocument();
    await open();
    expect(await screen.findByText('No traces yet')).toBeInTheDocument();
  });
});

describe('a role that may only read', () => {
  beforeEach(() => { holds = [READ]; });

  it('is offered no way to change a case', async () => {
    show('/investigations/case-1');
    expect(await screen.findByText('Open ring case')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Escalate' })).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText('Add a note…')).not.toBeInTheDocument();
  });

  it('is offered no new case', async () => {
    show('/investigations');
    await screen.findByText('Open ring case');
    expect(screen.queryByRole('button', { name: /New case/ })).not.toBeInTheDocument();
  });

  it('is offered no case to open from a network', async () => {
    show('/fraud-networks/net-1');
    await screen.findByText('Ring');
    tab('Case');
    expect(await screen.findByText('Open ring case')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Create Case' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Attach to Existing' })).not.toBeInTheDocument();
  });

  it('is offered no network to build', async () => {
    show('/fraud-networks');
    await screen.findByText('Ring');
    expect(screen.queryByRole('button', { name: 'Build Network' })).not.toBeInTheDocument();
  });

  it('is offered no trace to run', async () => {
    show('/fraud-networks/flow-trace');
    await screen.findByRole('link', { name: /e1/ });
    expect(screen.queryByText('New Trace')).not.toBeInTheDocument();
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
    const statuses = [...(await screen.findByLabelText<HTMLSelectElement>('Status')).options].map(o => o.value).filter(Boolean);
    expect(statuses).toEqual(['active', 'under_review', 'escalated', 'suppressed', 'closed']);
    fireEvent.click(screen.getByRole('button', { name: 'Build Network' }));
    const types = [...screen.getByLabelText<HTMLSelectElement>('Network Type').options].map(o => o.value);
    expect(types).toEqual(NETWORK_TYPES);
  });

  it('builds a network for the chosen tenant and keeps its notes', async () => {
    show('/fraud-networks');
    fireEvent.click(await screen.findByRole('button', { name: 'Build Network' }));
    fireEvent.change(screen.getByLabelText(/Anchor Entity IDs/), { target: { value: 'e1, e2' } });
    fireEvent.change(screen.getByLabelText(/Notes/), { target: { value: 'seen twice' } });
    fireEvent.click(screen.getByRole('button', { name: 'Build' }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Fraud network built'));
    expect(sent.find(s => s.method === 'POST')?.body).toEqual({
      anchor_entity_ids: ['e1', 'e2'], network_type: 'mule_network', metadata: { notes: 'seen twice' },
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
      { method: 'POST', path: '/v1/kyber/tenants/t1/investigations/case-1/fraud-network', body: { network_id: 'net-1' } },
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
      method: 'POST', path: '/v1/kyber/tenants/t1/fraud-networks/net-1/open-investigation',
      body: { title: 'New case' },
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
    expect(sent.find(s => s.method === 'POST')?.body).toEqual({ title: 'Second ring' });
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
    expect(screen.getByText(/kyber:op_1/)).toBeInTheDocument();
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
