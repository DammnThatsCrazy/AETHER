import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { queryCache } from '@aether/ui';
import { setSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock('@aether/ui', async (original) => ({
  ...(await original<typeof import('@aether/ui')>()),
  useToast: () => ({ toast }),
}));

import { CisPage } from '@kyber/pages/cis';
import { FleetGraphPage } from '@kyber/pages/noesis';
import { PatternDiscoveryPage } from '@kyber/pages/pattern-discovery';
import { ReviewPage } from '@kyber/pages/review';
import { DeliveryOpsPage } from '@kyber/pages/delivery/delivery-ops';
import { TenantsPage } from '@kyber/pages/tenants';
import { AuthHarness, makePrincipal, makeScope, makeSession } from '@kyber/test/kyber-auth-doubles';

const ok = (data: unknown) => ({ data, status: 'success', timestamp: '2026-12-24T03:00:00+00:00' });
const OPERATIONS = [
  'kyber.tenant.mirror.read', 'kyber.incident.manage', 'kyber.command.recompute', 'kyber.command.rebuild',
  'kyber.platform.health.read',
];
const READER = ['kyber.tenant.mirror.read', 'kyber.platform.health.read'];
const STEP_UP = 'A fresh step-up is required for this change';
const REVIEWS = '/v1/kyber/tenants/t1/agent-reviews';
const HELD = '/v1/kyber/tenants/t1/held-changes';

type Sent = { method: string; path: string; body: Record<string, unknown> | null };
let sent: Sent[];
let holds: string[];
let role: string;
let steppedUp: boolean;
let refused: string | null;
let batchStatus: string;
let changeStatus: string;
let blocked: string | null;
let many: boolean;
let kyberHolds: boolean;
let results: { mutation_id: string; status: string }[];

const batch = () => ({
  batch_id: 'review_1', tenant_id: 't1', objective_id: 'obj_1', status: batchStatus, mutation_ids: ['mut_1'],
  created_at: '2026-12-24T02:00:00+00:00', updated_at: '2026-12-24T02:00:00+00:00', reviewed_by: null, review_notes: null,
  mutations: [{
    mutation_id: 'mut_1', mutation_class: 2, operation: 'upsert', status: changeStatus,
    target: { kind: 'vertex', vertex_type: 'USER', vertex_id: 'u1' }, diff: { properties: { name: 'Ann' } },
  }],
});
const held = (id: string, status: string, held_by_kyber = false) => ({
  held_by_kyber,
  mutation_id: id, entity_id: `entity-${id}`, entity_type: 'USER', risk_score: 0.91, risk_band: 'high', status,
  proposed_changes: { trust: 1 }, initiated_at: '2026-12-24T02:00:00+00:00',
});

const deadJob = (id: string, tenant_id: string) => ({ id, tenant_id, provider_adapter: 'webhook', state: 'dead_letter', attempt_count: 5, max_attempts: 5 });

/** Answers as the server does, including who it refuses and why. */
function serve(method: string, path: string, body: Record<string, unknown> | null, query = new URLSearchParams()): [number, unknown] {
  if (path === '/v1/kyber/me') {
    return [200, ok(makePrincipal({
      capabilities: holds, role_template_ids: [role], max_disclosure: 4, max_action_class: role === 'founder_operator' ? 5 : 3,
      active_scope: makeScope({ tenant_id: 't1', purpose: 'security_investigation', disclosure_level: 3 }),
    }))];
  }
  if (path === '/v1/kyber/auth/session') return [200, ok(makeSession())];
  if (refused && method !== 'GET') return [403, { detail: refused }];
  if (path.startsWith('/v1/admin/') && role !== 'founder_operator') return [403, { detail: 'Your Kyber role does not allow this' }];
  const needsStepUp = method !== 'GET' && (/\/approve$/.test(path) || path.startsWith('/v1/admin/'));
  if (needsStepUp && !steppedUp) return [403, { detail: STEP_UP }];
  switch (`${method} ${path}`) {
    case `GET ${REVIEWS}`:
      if (many) {
        const all = Array.from({ length: 120 }, (_, i) => ({ ...batch(), batch_id: `review_${i + 1}` }));
        const from = Number(query.get('offset') ?? 0);
        const one = query.get('batch_id');
        return [200, ok({ batches: one ? all.filter(b => b.batch_id === one) : all.slice(from, from + 50), total: 120 })];
      }
      if (query.has('batch_id')) return [200, ok({ batches: [], total: 0 })];
      return [200, ok({ batches: [batch(), { ...batch(), batch_id: 'review_2', status: 'pending' }], total: 2 })];
    case `POST ${REVIEWS}/review_1/approve`:
      batchStatus = 'approved';
      return [200, ok({ batch: batch(), commit: blocked ? null : { results }, commit_blocked: blocked })];
    case `POST ${REVIEWS}/review_1/reject`: batchStatus = 'rejected'; return [200, ok({ batch: batch() })];
    case `GET ${HELD}`: return [200, ok({ mutations: [held('m1', 'quarantined', kyberHolds), held('m2', 'released')], total: 2 })];
    case `POST ${HELD}/m1/approve`: return [200, ok({ mutation_id: 'm1', status: 'approved' })];
    case `POST ${HELD}/m2/quarantine`: return [200, ok({ mutation_id: 'm2', status: 'quarantined' })];
    case 'GET /v1/kyber/patterns/queue': return [200, ok({ items: [], count: 0, total: 0 })];
    case 'GET /v1/kyber/tenants': return [200, ok({ tenants: [{ id: 't1', name: 'Acme', status: 'active' }], total: 1 })];
    case 'GET /v1/admin/delivery/jobs': return [200, ok({ items: [deadJob('job-of-t1', 't1'), deadJob('job-of-t2', 't2')] })];
    case 'POST /v1/kyber/tenants/t1/delivery/jobs/job-of-t1/replay': return [200, ok({ replayed: true, job: { ...deadJob('job-of-t1', 't1'), state: 'queued', attempt_count: 0 } })];
    case 'POST /v1/admin/tenants': return [200, ok({ id: 't9', ...body, status: 'active' })];
    case 'GET /v1/admin/tenants/t1': return [200, ok({ id: 't1', name: 'Acme', status: 'active' })];
    case 'GET /v1/admin/tenants/t1/api-keys': return [200, ok([{ id: 'abc123', name: 'ingest' }])];
    case 'POST /v1/admin/tenants/t1/api-keys': return [200, ok({ api_key: 'ak_only_shown_once', name: body?.name, tier: 'free' })];
    case 'DELETE /v1/admin/api-keys/abc123': return [200, ok({ revoked: true })];
    case 'POST /v1/admin/tenants/t1/deactivate': return [200, ok({ status: 'inactive' })];
    default: return [404, { detail: 'Not Found' }];
  }
}

function show(path: string) {
  render(
    <AuthHarness><MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/review" element={<ReviewPage />} />
        <Route path="/review/:batchId" element={<ReviewPage />} />
        <Route path="/cis" element={<CisPage />} />
        <Route path="/pattern-discovery" element={<PatternDiscoveryPage />} />
        <Route path="/fleet-graph" element={<FleetGraphPage />} />
        <Route path="/delivery" element={<DeliveryOpsPage />} />
        <Route path="/tenants" element={<TenantsPage />} />
        <Route path="/tenants/:tenantId" element={<TenantsPage />} />
      </Routes>
    </MemoryRouter></AuthHarness>,
  );
}
const button = (name: string | RegExp) => screen.findByRole('button', { name });
const press = async (name: string | RegExp) => fireEvent.click(await button(name));
const changes = () => sent.filter(s => s.method !== 'GET');
const why = (text: string) => fireEvent.change(screen.getByLabelText('Reason'), { target: { value: text } });

beforeEach(() => {
  // jsdom has no modal dialogs.
  HTMLDialogElement.prototype.showModal ??= function showModal() { this.open = true; };
  HTMLDialogElement.prototype.close ??= function close() { this.open = false; };
  sent = [];
  holds = OPERATIONS;
  role = 'operations_command';
  steppedUp = true;
  refused = null;
  batchStatus = 'pending';
  changeStatus = 'staged';
  blocked = null;
  many = false;
  results = [{ mutation_id: 'mut_1', status: 'committed' }];
  kyberHolds = false;
  toast.error.mockReset();
  toast.success.mockReset();
  queryCache.clear();
  setSelectedTenant('t1');
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit) => {
    const { pathname, searchParams } = new URL(input, 'http://kyber.test');
    const body = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : null;
    const method = init.method ?? 'GET';
    if (!/\/(me|session)$/.test(pathname)) sent.push({ method, path: pathname, body });
    const [status, payload] = serve(method, pathname, body, searchParams);
    await new Promise(resolve => { setTimeout(resolve, 10); });  // a real answer is never immediate
    const answer = status < 400 ? payload : { type: 'about:blank', title: 'Refused', status, code: 'REFUSED', retryable: false, ...(payload as object) };
    return new Response(JSON.stringify(answer), { status });
  }));
});
afterEach(() => {
  setSelectedTenant(null);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** The list is read again after a decision; what happened must still be on the page then. */
async function stays(text: string | RegExp) {
  await waitFor(() => expect(sent.filter(r => r.method === 'GET' && r.path === REVIEWS)).toHaveLength(2));
  await new Promise(resolve => { setTimeout(resolve, 50); });
  expect(screen.getByText(/USER u1/)).toBeInTheDocument();
  expect(screen.getByText(text)).toBeInTheDocument();
}

describe('approving what an agent proposed', () => {
  it('shows the exact change, sends the reason, and says it reached the graph', async () => {
    show('/review');
    expect(await screen.findByText(/"name": "Ann"/)).toBeInTheDocument();
    expect(screen.getByText(/USER u1/)).toBeInTheDocument();
    expect(await button('Approve')).toBeDisabled();
    why('matches the ticket');
    await press('Approve');
    await stays('Approved. 1 of 1 changes written to the graph.');
    expect(changes()).toEqual([
      { method: 'POST', path: `${REVIEWS}/review_1/approve`, body: { reason: 'matches the ticket' } }]);
  });

  it.each([
    ['not_enabled', /Nothing was written: writing approved changes to the graph is switched off/],
    ['kill_switch_engaged', /Nothing was written: the emergency stop is on/],
  ])('says when approval wrote nothing (%s)', async (reason, words) => {
    blocked = reason;
    show('/review');
    await screen.findByText(/USER u1/);
    why('matches the ticket');
    await press('Approve');
    await stays(words);
  });

  it('does not call a refused write a success', async () => {
    results = [{ mutation_id: 'mut_1', status: 'stale_version' }];
    show('/review');
    await screen.findByText(/USER u1/);
    why('matches the ticket');
    await press('Approve');
    await stays(/0 of 1 changes written to the graph. mut_1: stale version/);
  });

  it('declines, and offers no decision on a batch already decided', async () => {
    show('/review');
    await screen.findByText(/USER u1/);
    why('wrong person');
    await press('Decline');
    await stays('Declined. Nothing was written.');
    expect(changes()[0]?.path).toBe(`${REVIEWS}/review_1/reject`);
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Decline' })).not.toBeInTheDocument());
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('says when the link names a batch this tenant does not have', async () => {
    show('/review/review_9');
    expect(await screen.findByText('Batch not found')).toBeInTheDocument();
  });

  it('reaches every batch when there are more than one page of them', async () => {
    many = true;
    show('/review');
    expect(await screen.findByText('1–50 of 120')).toBeInTheDocument();
    await press('Next');
    expect(await screen.findByText('51–100 of 120')).toBeInTheDocument();
    await press('Next');
    expect(await screen.findByText('101–120 of 120')).toBeInTheDocument();
    expect(await button('Next')).toBeDisabled();
    await press(/review_120/);
    expect(await screen.findByRole('heading', { name: 'review_120' })).toBeInTheDocument();
  });

  it('opens a linked batch that is not on the first page', async () => {
    many = true;
    show('/review/review_110');
    expect(await screen.findByRole('heading', { name: 'review_110' })).toBeInTheDocument();
    expect(screen.queryByText('Batch not found')).not.toBeInTheDocument();
  });

  it.each([
    ['approved', 'that a stop held back'],
    ['failed_commit', 'whose write failed'],
  ])('writes a change (%s) %s', async status => {
    batchStatus = 'quarantined';
    changeStatus = status;
    show('/review/review_1');
    await screen.findByText(/USER u1/);
    why('the stop is lifted');
    await press('Write approved changes');
    await stays('Approved. 1 of 1 changes written to the graph.');
    expect(screen.queryByRole('button', { name: 'Decline' })).not.toBeInTheDocument();
  });

  it('offers no write for a change held on its own', async () => {
    batchStatus = 'quarantined';
    changeStatus = 'quarantined';
    show('/review/review_1');
    await screen.findByText(/USER u1/);
    expect(screen.queryByRole('button', { name: 'Write approved changes' })).not.toBeInTheDocument();
  });

  it('offers the sign-in when that is all that is missing', async () => {
    steppedUp = false;
    show('/review');
    await screen.findByText(/USER u1/);
    why('matches the ticket');
    await press('Approve');
    expect(await button('Confirm it is me')).toBeInTheDocument();
    expect(screen.queryByText(/^Approved/)).not.toBeInTheDocument();
  });

  it('shows a reader the change without the buttons', async () => {
    holds = READER;
    show('/review');
    expect(await screen.findByText(/USER u1/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Decline' })).not.toBeInTheDocument();
  });
});

describe('releasing a held change', () => {
  const open = async () => { show('/cis'); await press('Mutations'); };

  it('offers release on what is held and hold on what is released', async () => {
    await open();
    await screen.findByText('entity-m1');
    expect(screen.getAllByRole('button', { name: 'Approve' })).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: 'Quarantine' })).toHaveLength(1);
    await press('Approve');
    why('checked with the customer');
    await press('Confirm approve');
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(changes()).toEqual([
      { method: 'POST', path: `${HELD}/m1/approve`, body: { reason: 'checked with the customer' } }]);
  });

  it.each([[true, 'Held by Kyber'], [false, 'Held by the workspace']])('says who holds it (Kyber: %s)', async (byKyber, said) => {
    kyberHolds = byKyber;
    await open();
    expect(await screen.findAllByText(/^Held by/)).toHaveLength(1);
    expect(screen.getByText(said)).toBeInTheDocument();
  });

  it('keeps the reason and says why when refused', async () => {
    steppedUp = false;
    await open();
    await press('Approve');
    why('checked with the customer');
    await press('Confirm approve');
    expect(await button('Confirm it is me')).toBeInTheDocument();
    expect(toast.success).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Reason')).toHaveValue('checked with the customer');
  });

  it('shows a reader no buttons', async () => {
    holds = READER;
    await open();
    await screen.findByText('entity-m1');
    expect(screen.queryByRole('button', { name: /^(Approve|Quarantine)$/ })).not.toBeInTheDocument();
  });
});

describe('pattern discovery', () => {
  const loaded = async () => {
    await waitFor(() => expect(sent.some(r => r.path === '/v1/kyber/patterns/queue')).toBe(true));
    await waitFor(() => expect(screen.getByText('Nothing surfaced')).toBeInTheDocument());
  };

  it('opens for operations in the opened tenant, and hides the run from a reader', async () => {
    show('/pattern-discovery');
    expect(await button('Run discovery')).toBeInTheDocument();
    await loaded();
    cleanup();
    sent = [];
    holds = READER;
    show('/pattern-discovery');
    await loaded();
    expect(screen.queryByRole('button', { name: 'Run discovery' })).not.toBeInTheDocument();
  });
});

describe('tenants and their keys', () => {
  beforeEach(() => { role = 'founder_operator'; });

  it('shows a new key once', async () => {
    show('/tenants/t1');
    await press(/Provision key/);
    fireEvent.change(screen.getByPlaceholderText(/Key name/), { target: { value: 'ingest' } });
    await press('Provision');
    expect(await screen.findByText('ak_only_shown_once')).toBeInTheDocument();
    await press('Done');
    expect(screen.queryByText('ak_only_shown_once')).not.toBeInTheDocument();
  });

  it('revokes only after asking, and reads the keys again', async () => {
    show('/tenants/t1');
    await press('Revoke');
    expect(changes()).toEqual([]);
    await press('Revoke key');
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Key revoked'));
    expect(changes()).toEqual([{ method: 'DELETE', path: '/v1/admin/api-keys/abc123', body: null }]);
    await waitFor(() => expect(sent.filter(s => s.method === 'GET' && s.path.endsWith('/api-keys'))).toHaveLength(2));
  });

  it.each([
    ['Revoke', 'Revoke key'], ['Deactivate', 'Confirm deactivation'],
  ])('never reports a refused %s as done', async (first, second) => {
    refused = 'The service is not available';
    show('/tenants/t1');
    await press(first);
    await press(second);
    expect(await screen.findByText('The service is not available')).toBeInTheDocument();
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('creates a tenant', async () => {
    show('/tenants');
    await press(/New tenant/);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Beta' } });
    fireEvent.change(screen.getByLabelText('Contact email'), { target: { value: 'ops@beta.example' } });
    await press('Create tenant');
    await waitFor(() => expect(changes()).toEqual([
      { method: 'POST', path: '/v1/admin/tenants', body: { name: 'Beta', contact_email: 'ops@beta.example', plan: 'free' } }]));
    await waitFor(() => expect(sent.some(s => s.path === '/v1/admin/tenants/t9')).toBe(true));
  });
});

describe('the fleet graph', () => {
  it('offers Enter only to a role the server lets in', async () => {
    role = 'founder_operator';
    show('/fleet-graph');
    expect(await button(/^Enter/)).toBeInTheDocument();
  });
});

describe('failed deliveries', () => {
  it('replays only a job of the open tenant', async () => {
    role = 'founder_operator';
    holds = [...OPERATIONS, 'kyber.command.replay'];
    show('/delivery');
    fireEvent.click(await button('Dead-Letter'));
    expect(await screen.findByText('Open this tenant to replay')).toBeInTheDocument();
    fireEvent.click(await button('Replay'));
    fireEvent.click(screen.getAllByRole('button', { name: 'Replay' }).at(-1)!);
    expect(await screen.findByText(/confirmed queued/)).toBeInTheDocument();
    expect(sent.filter(s => s.method === 'POST').map(s => s.path)).toEqual(['/v1/kyber/tenants/t1/delivery/jobs/job-of-t1/replay']);
  });

  it('offers no replay to a role that cannot', async () => {
    role = 'founder_operator';
    holds = READER;
    show('/delivery');
    fireEvent.click(await button('Dead-Letter'));
    expect(await screen.findAllByText('webhook')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'Replay' })).toBeNull();
  });
});
