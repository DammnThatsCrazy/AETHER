import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { queryCache } from '@aether/ui';

vi.mock('@kyber/lib/featureFlags', async (original) => ({
  ...(await original<typeof import('@kyber/lib/featureFlags')>()),
  isFeatureEnabled: (flag: string) => ['enableAgentCommandCenter', 'enableModelHarness', 'enableIngestionOps'].includes(flag),
}));

// jsdom has no canvas to draw on.
vi.mock('@kyber/components/graph/graph-canvas', () => ({
  GraphCanvas: ({ edges }: { edges: readonly { id: string; undirected?: boolean }[] }) => (
    <output aria-label="Links drawn">{edges.map(e => `${e.id}${e.undirected ? '' : ' (arrow)'}`).join(', ')}</output>
  ),
}));

import { Providers } from '@kyber/app/providers';
import { AppRouter } from '@kyber/app/router';
import { setSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';
import { makePrincipal, makeScope, makeSession } from '@kyber/test/kyber-auth-doubles';

/**
 * Every page through the real router, against answers copied from the server.
 * The server refuses a Kyber sign-in every route outside /v1/kyber, and
 * /v1/admin to all but the owner; so does this one.
 */
const NOW = '2026-12-24T16:53:26.000000+00:00';
const ok = (data: unknown) => ({ data, status: 'success', timestamp: NOW, meta: { request_id: 'r1' } });
const listed = (rows: unknown[]) => ({ data: rows, pagination: { limit: 50, next_cursor: null, has_more: false } });
const READER = ['kyber.platform.health.read', 'kyber.tenant.mirror.read', 'kyber.graph.entities.cross_tenant.read'];
const OPERATIONS = [...READER, 'kyber.incident.manage', 'kyber.command.recompute', 'kyber.command.rebuild', 'kyber.command.replay'];
const T = '/v1/kyber/tenants/t1';
const P = '/v1/kyber/platform/read';

// Each page is loaded on first use, which can outlast the default second on a busy machine.
configure({ asyncUtilTimeout: 5000 });

type Answer = unknown | ((body: Record<string, unknown> | null, query: URLSearchParams) => unknown);
let answers: Record<string, Answer>;
let sent: { method: string; path: string; query: string; body: Record<string, unknown> | null }[];
let refused: string[];
let holds: string[];
let open: string | null;

class Refusal { constructor(readonly status: number, readonly detail: string) {} }

const REVIEW = { id: 's1', suggestion_id: 's1', tenant_id: 't1', status: 'review_required', title: 'Email them', suggestion_class: 'retention', priority: 'P1' };
const event = (id: string, type: string) => ({
  id: `evt_${id}`, event_id: id, tenant_id: 't1', event_type: type, user_id: 'ent0', session_id: 's1',
  occurred_at: NOW, properties: { path: '/a' }, record_type: 'analytics_event', created_at: NOW,
});
const ERROR = {
  fingerprint: 'f109736905dd1d39', error_type: 'ValueError', message: 'boom', service: 'graph', operation: 'write',
  category: 'graph_mutation', severity: 'high', remediation: 'Retry', occurrence_count: 7, first_seen: NOW, last_seen: NOW,
  resolved: false, suppressed: false, context: {},
};
const controller = (name: string, status: string) => ({
  tenant_id: 't1', controller: name, worker_id: null, status, queue_depth: name === 'intake' ? 4 : 0, worker_count: 1, workers: [], metadata: {}, updated_at: NOW,
});

function server(): Record<string, Answer> {
  return {
    'GET /v1/kyber/tenants': ok({ tenants: [{ id: 't1', name: 'Acme', plan: 'pro', status: 'active', created_at: NOW }], total: 1 }),
    [`GET ${P}/diagnostics/health`]: ok({ status: 'healthy', errors_per_minute: 1, critical_unresolved: 0, open_circuit_breakers: 0, unique_errors: 1 }),
    [`GET ${P}/diagnostics/errors`]: ok({ errors: [ERROR], count: 1 }),
    [`GET ${P}/diagnostics/circuit-breakers`]: ok({ 'graph.write': { state: 'closed', failures: 1 } }),
    [`GET ${P}/diagnostics/report`]: ok({
      generated_at: NOW, uptime_seconds: 8, summary: {}, service_health: { graph: { errors: 7, last_error: NOW, status: 'degraded' } },
    }),
    [`GET ${P}/cis/health/global`]: { tenants: [{ tenant_id: 't1', health_score: 91.5 }], count: 1 },
    [`GET ${T}/read/cis/drift`]: { tenant_id: 't1', window_hours: 24, clusters: [{ cluster_id: 'c9', avg_drift: 0.2, max_drift: 0.61, alert_count: 3, last_seen: NOW }] },
    [`GET ${T}/read/cis/forensics/u1`]: {
      node_id: 'u1', tenant_id: 't1', origin_nodes: [{ node_id: 'src_doc', contamination_score: 0.42 }], propagation_path: ['src_doc', 'u1'], affected_nodes_count: 12,
      hallucination_chains: [], unstable_agents: ['agent_7'], max_contamination_score: 0.42, computed_at: NOW,
    },
    [`GET ${T}/read/analytics/dashboard/summary`]: ok({
      period: '24h', total_events: 5123, total_sessions: 61, unique_users: 42, top_event_types: [{ event_type: 'purchase', count: 3000 }],
    }),
    [`GET ${T}/read/intelligence/alerts`]: ok({ alerts: [{ id: 'a1', name: 'Spike', severity: 'P1' }], count: 1, queried_at: NOW }),
    [`GET ${T}/read/automation/insights`]: [{ type: 'drop', severity: 'warning', message: 'Sign-ups fell by a third', data: {}, timestamp: NOW }],
    [`GET ${T}/read/agent/status`]: ok({ kill_switch: false, controllers: [controller('intake', 'healthy'), controller('discovery', 'degraded')], active_workers: 2 }),
    [`GET ${T}/read/agent/objectives`]: ok({
      objectives: [{ objective_id: 'o1', tenant_id: 't1', type: 'investigate', goal: 'Trace the refund loop', status: 'blocked', priority: 1, severity: 'high', created_at: NOW, updated_at: NOW }], total: 1,
    }),
    [`GET ${T}/read/agent/health`]: ok({
      kill_switch: { tenant_id: 't1', enabled: false, reason: '' }, controllers: [], workers: { count: 2, stale: 0 },
      runs: { queued: 9, running: 1, failed: 0, stuck: 0 },
    }),
    [`GET ${T}/read/agent/runs`]: ok({ runs: [], total: 0 }),
    [`GET ${T}/read/agent/runs/stuck`]: ok({ runs: [], total: 0 }),
    [`GET ${T}/read/agent/briefings`]: ok({ briefings: [], total: 0 }),
    [`GET ${T}/read/agent/ops/alerts`]: ok({ alerts: [], total: 0 }),
    [`GET ${T}/read/notifications/alerts`]: ok([{ id: 'n1', name: 'Checkout is failing', condition: 'errors > 5', severity: 'P1', created_at: NOW }]),
    [`GET ${T}/read/entities`]: (_: unknown, q: URLSearchParams) => ok({
      entities: [{ entity_id: `ent-${q.get('entity_type')}`, entity_type: q.get('entity_type'), display_name: `The ${q.get('entity_type')}`, metadata: {}, created_at: NOW, updated_at: NOW }], count: 1,
    }),
    [`GET ${T}/read/journeys`]: listed([{ journey_id: 'journey-one', profile_id: 'profile-one', step_count: 4, journey_state: 'open', computed_at: NOW }]),
    [`GET ${T}/read/conversions`]: listed([{ conversion_id: 'conversion-one', conversion_type: 'signup-done', occurred_at: NOW }]),
    [`GET ${T}/read/attribution/runs`]: listed([{ attribution_run_id: 'run-0001-x', conversion_id: 'conv-0001', model_type: 'shapley', status: 'complete' }]),
    [`GET ${T}/read/suggestions`]: ok([REVIEW]),
    [`GET ${T}/read/suggestions/review-queue`]: ok([REVIEW]),
    [`GET ${T}/read/suggestions/summary`]: ok({ total: 1, open: 0, review_required: 1, closed: 0 }),
    [`GET ${T}/read/comms/admin/sync-runs`]: ok({ items: [] }),
    [`GET ${T.replace('/tenants', '/graph/tenants')}`]: ok({ tenantVisible: {
      vertices: [
        { vertex_id: 'u1', vertex_type: 'User', properties: { name: 'Ann' } },
        { vertex_id: 'w1', vertex_type: 'Wallet', properties: {} },
        { vertex_id: 'x1', vertex_type: 'Campaign', properties: { name: 'Spring' } },
      ], vertex_count: 3, truncated: true,
    } }),
    [`GET ${T.replace('/tenants', '/graph/tenants')}/entities/u1`]: ok({ tenantVisible: {
      found: true, anchor: { vertex_id: 'u1', vertex_type: 'User', properties: { name: 'Ann' } },
      neighbors: [{ vertex_id: 'w1', vertex_type: 'Wallet', properties: {} }, { vertex_id: 'far1', vertex_type: 'Agent', properties: {} }], truncated: false,
    } }),
    [`POST ${T}/ask/analytics/events/query`]: { data: [event('e1', 'purchase')], pagination: { limit: 50, has_more: false, total: 1 }, meta: {} },
  };
}

function show(path: string) {
  window.history.pushState({}, '', path);
  return render(<Providers><AppRouter /></Providers>);
}
const asked = (path: string) => sent.filter(s => s.path === path);
const changes = () => sent.filter(s => s.method !== 'GET' && !s.path.includes('/ask/'));
const press = async (name: string | RegExp) => fireEvent.click(await screen.findByRole('button', { name }));

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function showModal() { this.open = true; };
  HTMLDialogElement.prototype.close ??= function close() { this.open = false; };
  answers = server();
  sent = [];
  refused = [];
  holds = OPERATIONS;
  open = 't1';
  queryCache.clear();
  setSelectedTenant('t1');
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit = {}) => {
    const { pathname, searchParams } = new URL(input, 'http://kyber.test');
    const path = decodeURIComponent(pathname);
    const method = init.method ?? 'GET';
    const body = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : null;
    let answer: unknown;
    if (path === '/v1/kyber/me') {
      answer = ok(makePrincipal({
        capabilities: holds, role_template_ids: ['operations_command'], max_disclosure: 4, max_action_class: 3,
        active_scope: open === null ? null : makeScope({ tenant_id: open, purpose: 'security_investigation', disclosure_level: 3 }),
      }));
    } else if (path === '/v1/kyber/auth/session') {
      answer = ok(makeSession());
    } else {
      sent.push({ method, path, query: searchParams.toString(), body });
      const known = answers[`${method} ${path}`];
      if (!path.startsWith('/v1/kyber/')) {
        refused.push(`${method} ${path}`);
        answer = new Refusal(403, 'Your Kyber role does not allow this');
      } else if (known === undefined) {
        answer = new Refusal(404, 'Not Found');
      } else {
        answer = typeof known === 'function' ? (known as (b: unknown, q: URLSearchParams) => unknown)(body, searchParams) : known;
      }
    }
    await Promise.resolve();
    return answer instanceof Refusal
      ? new Response(JSON.stringify({ type: 'about:blank', title: 'Refused', status: answer.status, code: 'REFUSED', retryable: false, detail: answer.detail }), { status: answer.status })
      : new Response(JSON.stringify(answer), { status: 200 });
  }));
});
afterEach(() => {
  cleanup();
  setSelectedTenant(null);
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('a page about one tenant', () => {
  it.each([
    '/live', '/noesis', '/noesis/graph', '/entities', '/entities/human/ent0', '/profile360/human/ent0', '/command',
    '/intelligence/suggestions', '/intelligence/suggestions/review', '/fraud-networks/risk-360', '/fraud-networks/fraud-360',
    '/measurement', '/measurement/attribution', '/measurement/journeys', '/measurement/conversions', '/measurement/campaigns',
    '/measurement/campaigns/c1', '/cis/forensics/u1', '/model-runtime/entitlements', '/model-runtime/traces',
  ])('asks for the tenant to be opened before it asks for any record (%s)', async (path) => {
    open = null;
    show(path);
    expect(await screen.findByText('Open t1')).toBeInTheDocument();
    expect(sent.filter(s => s.path.startsWith(`${T}/`) || !s.path.startsWith('/v1/kyber/'))).toEqual([]);
  });
});

describe('the tenant list', () => {
  it('is offered to a role that may open tenants but not administer them', async () => {
    show('/tenants');
    expect(await screen.findByRole('option', { name: 'Acme · t1' })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Acme' })).toBeInTheDocument();
    expect(refused.filter(r => r.endsWith('/v1/admin/tenants'))).toEqual([]);
  });

  it('is what the fleet page compares, and says so when it cannot be read', async () => {
    answers['GET /v1/kyber/tenants'] = new Refusal(403, 'Your Kyber role does not allow this');
    show('/noesis/fleet');
    expect(await screen.findByText('Tenant list unavailable')).toBeInTheDocument();
  });
});

describe('notifications', () => {
  it('belong to the open tenant, and nothing is sent on their account', async () => {
    open = null;
    const first = show('/tenants');
    await screen.findByRole('button', { name: 'Acme' });
    expect(sent.filter(s => s.path.includes('notifications'))).toEqual([]);
    first.unmount();
    open = 't1';
    show('/tenants');
    await waitFor(() => expect(asked(`${T}/read/notifications/alerts`)).toHaveLength(1));
    expect(changes()).toEqual([]);
  });
});

describe('Entities', () => {
  it('lists the four kinds the server keeps, and asks for the chosen one', async () => {
    show('/entities');
    expect(await screen.findByText('The human')).toBeInTheDocument();
    expect(screen.getAllByRole('tab').map(t => t.textContent)).toEqual(['Humans', 'Agents', 'Organizations', 'Systems']);
    fireEvent.click(screen.getByRole('tab', { name: 'Agents' }));
    expect(await screen.findByText('The agent')).toBeInTheDocument();
    expect(refused).toEqual([]);
  });
});

describe('Live', () => {
  it('shows stored events and picks up new ones by asking again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    show('/live');
    expect(await screen.findByText('purchase')).toBeInTheDocument();
    answers[`POST ${T}/ask/analytics/events/query`] = {
      data: [event('e2', 'refund'), event('e1', 'purchase')], pagination: { limit: 50, has_more: false, total: 2 }, meta: {},
    };
    await act(async () => { await vi.advanceTimersByTimeAsync(16_000); });
    expect(await screen.findByText('refund')).toBeInTheDocument();
    expect(screen.getAllByText('purchase')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: /Pause/ }));
    const before = asked(`${T}/ask/analytics/events/query`).length;
    await act(async () => { await vi.advanceTimersByTimeAsync(32_000); });
    expect(asked(`${T}/ask/analytics/events/query`)).toHaveLength(before);
  });
});

describe('Diagnostics', () => {
  it('shows the count and severity the server recorded, and suppresses once', async () => {
    answers[`POST ${P.replace('/read', '')}/diagnostics/errors/${ERROR.fingerprint}/suppress`] = ok({ fingerprint: ERROR.fingerprint, suppressed: true });
    show('/diagnostics');
    expect(await screen.findByText('degraded', { exact: false })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Error Fingerprints' }));
    const row = (await screen.findByText('boom')).closest('tr') as HTMLElement;
    expect(within(row).getByText('7')).toBeInTheDocument();
    expect(within(row).getByText('P1')).toBeInTheDocument();
    fireEvent.click(within(row).getByRole('button', { name: 'Suppress' }));
    expect(await within(row).findByText('suppressed')).toBeInTheDocument();
    expect(changes()).toHaveLength(1);
  });

  it('shows a role what it may see and names what it may not', async () => {
    holds = ['kyber.platform.health.read'];
    open = null;
    const no = new Refusal(403, 'Your Kyber role does not allow this');
    answers[`GET ${P}/diagnostics/errors`] = no;
    answers[`GET ${P}/diagnostics/report`] = no;
    show('/diagnostics');
    expect(await screen.findByText('HEALTHY')).toBeInTheDocument();
    expect(screen.getByText(/Not shown: errors, services\. Your Kyber role does not allow this/)).toBeInTheDocument();
  });
});

describe('Fleet health', () => {
  it('stands without a tenant, and claims nothing about customers', async () => {
    open = null;
    show('/mission');
    expect(await screen.findByText('HEALTHY')).toBeInTheDocument();
    expect(screen.getByText('Open t1')).toBeInTheDocument();
    expect(screen.queryByText(/All customers healthy|operating normally|evt\/s/)).toBeNull();
    expect(sent.filter(s => s.path.startsWith(`${T}/`))).toEqual([]);
  });

  it('shows the open tenant as counted, and one missing part does not hide the rest', async () => {
    answers[`GET ${T}/read/intelligence/alerts`] = new Refusal(503, 'Alerts are switched off');
    show('/mission');
    expect(await screen.findByText('5.1K')).toBeInTheDocument();
    expect(screen.getByText('Sign-ups fell by a third')).toBeInTheDocument();
    expect(screen.getByText('Alerts are switched off')).toBeInTheDocument();
    expect(screen.getByText('1 of 2')).toBeInTheDocument();
  });
});

describe('Command', () => {
  it('shows the queue and controllers, and sends the stop to its own page', async () => {
    show('/command');
    expect(await screen.findByTestId('ops-metric-queue-depth')).toHaveTextContent('9');
    expect(screen.getByRole('link', { name: 'Stop or release agents' })).toHaveAttribute('href', '/kyber-commands');
    expect(screen.queryByRole('button', { name: /kill switch/i })).toBeNull();
    expect(screen.getByRole('button', { name: 'Generate briefing' })).toBeInTheDocument();
    expect(screen.getAllByText('Signal Intake').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('tab', { name: /Blocked/ }));
    expect(screen.getAllByText('Trace the refund loop').length).toBeGreaterThan(0);
    expect(refused).toEqual([]);
  });

  it('does not offer a briefing to a role that cannot ask for one', async () => {
    holds = READER;
    show('/command');
    await screen.findByTestId('ops-metric-queue-depth');
    expect(screen.queryByRole('button', { name: 'Generate briefing' })).toBeNull();
  });
});

describe('Cognitive integrity', () => {
  it('lists each tenant’s score, the open tenant’s drift, and a node’s forensics', async () => {
    const page = show('/cis');
    expect(await screen.findByText('91.5')).toBeInTheDocument();
    await press('Drift');
    expect(await screen.findByText('c9')).toBeInTheDocument();
    expect(screen.getByText('0.61')).toBeInTheDocument();
    page.unmount();
    show('/cis/forensics/u1');
    expect(await screen.findByText('0.42')).toBeInTheDocument();
    expect(screen.getByText('agent_7')).toBeInTheDocument();
    expect(screen.getAllByText('src_doc').length).toBeGreaterThan(0);
  });
});

describe('Suggestions', () => {
  it('asks for the closed ones too, so that every status can be chosen', async () => {
    show('/intelligence/suggestions');
    await waitFor(() => expect(asked(`${T}/read/suggestions`).map(s => s.query)).toContainEqual(expect.stringContaining('include_closed=true')));
  });

  it('decides through Kyber, and says why when the server refuses', async () => {
    answers[`POST ${T}/suggestions/s1/approve`] = new Refusal(403, 'A fresh step-up is required for this change');
    answers[`POST ${T}/suggestions/s1/reject`] = ok({ ...REVIEW, status: 'rejected' });
    show('/intelligence/suggestions/review');
    expect(await screen.findByText('Email them')).toBeInTheDocument();
    await press('Approve');
    expect(await screen.findByRole('button', { name: 'Confirm it is me' })).toBeInTheDocument();
    await press('Reject');
    fireEvent.change(screen.getByPlaceholderText('Reason for rejection'), { target: { value: 'too often' } });
    await press('Confirm');
    await waitFor(() => expect(changes().map(c => c.path)).toEqual([`${T}/suggestions/s1/approve`, `${T}/suggestions/s1/reject`]));
    expect(refused).toEqual([]);
  });

  it('offers no decision to a role that cannot make one', async () => {
    holds = READER;
    show('/intelligence/suggestions/review');
    expect(await screen.findByText('Email them')).toBeInTheDocument();
    for (const name of ['Approve', 'Reject', 'Suppress']) expect(screen.queryByRole('button', { name })).toBeNull();
  });
});

describe('Graph explorer', () => {
  it('draws every kind of node, and brings in the links of the chosen one', async () => {
    show('/noesis/graph?focus=u1');
    expect(await screen.findByText(/Only the first 3 are shown/)).toBeInTheDocument();
    await waitFor(() => expect(asked('/v1/kyber/graph/tenants/t1/entities/u1')).toHaveLength(1));
    await press('Table');
    for (const id of ['u1', 'w1', 'x1', 'far1']) expect(await screen.findAllByText(id)).not.toHaveLength(0);
    expect(asked('/v1/kyber/graph/tenants/t1/entities/u1')).toHaveLength(1);
    expect(refused).toEqual([]);
  });

  it('gives a link no direction, since the server names none', async () => {
    show('/noesis/graph?focus=u1');
    const drawn = await screen.findByLabelText('Links drawn');
    await waitFor(() => expect(drawn).toHaveTextContent('u1|w1, u1|far1'));
    expect(drawn).not.toHaveTextContent('arrow');
    for (const layer of ['H2A', 'A2H']) {
      await press(layer);
      expect(screen.getByLabelText('Links drawn').textContent).toBe('u1|far1');
    }
  });
});

describe('Measurement', () => {
  it.each([
    ['/measurement/journeys', /journey-/], ['/measurement/conversions', /signup-done/], ['/measurement/attribution', /shapley/],
  ])('reads the rows of an Aether list (%s)', async (path, row) => {
    show(path);
    expect((await screen.findAllByText(row)).length).toBeGreaterThan(0);
  });

  it('schedules a backfill for the days chosen, and reports a refusal', async () => {
    const page = show('/measurement/attribution');
    const start = await screen.findByLabelText('Start date');
    fireEvent.change(start, { target: { value: '2026-12-01' } });
    fireEvent.change(screen.getByLabelText('End date'), { target: { value: '2026-12-02' } });
    answers[`POST ${T}/attribution/backfills`] = ok({ status: 'queued' });
    await press('Schedule backfill');
    expect(await screen.findByText('Backfill scheduled.')).toBeInTheDocument();
    expect(changes()[0]?.body).toEqual({ start_at: '2026-12-01T00:00:00Z', end_at: '2026-12-02T23:59:59Z' });
    answers[`POST ${T}/attribution/backfills`] = new Refusal(400, 'Window too long');
    await press('Schedule backfill');
    expect(await screen.findByText('Window too long')).toBeInTheDocument();
    page.unmount();
  });

  it('acts on the open tenant’s communications, and cannot erase them', async () => {
    answers[`GET ${P}/comms/admin/health`] = ok({ tenants: [] });
    answers[`POST ${T}/comms/admin/state/rebuild`] = ok({ rebuilt: 1 });
    answers['GET /v1/kyber/measurement/overview'] = ok({});
    show('/measurement/ops');
    fireEvent.change(await screen.findByLabelText('Entity ID'), { target: { value: 'ent0' } });
    expect(screen.queryByText(/DSR/)).toBeNull();
    expect(screen.queryByLabelText('Tenant ID')).toBeNull();
    await press('Rebuild entity state + journey');
    const confirm = screen.queryByRole('button', { name: /Confirm/ });
    if (confirm) fireEvent.click(confirm);
    await waitFor(() => expect(changes().map(c => c.path)).toEqual([`${T}/comms/admin/state/rebuild`]));
  });
});

describe('Profile 360', () => {
  it('shows the parts that were read, and names the ones that were not', async () => {
    answers[`GET ${T}/read/profile360/customer/u1`] = ok({ id: 'u1', name: 'Ann Example' });
    answers[`GET ${T}/read/profile/u1`] = ok({ id: 'u1', name: 'Ann Example' });
    answers[`GET ${T}/read/profile/u1/sessions`] = ok({ sessions: [] });
    show('/profile360/customer/u1');
    expect(await screen.findByRole('heading', { name: 'Ann Example' })).toBeInTheDocument();
    const missing = screen.getByText(/Not shown, because they could not be read/);
    expect(missing).toHaveTextContent('wallets');
    expect(missing).not.toHaveTextContent('sessions');
    expect(screen.queryByText('disconnected')).toBeNull();
    const before = asked(`${T}/read/profile/u1/sessions`).length;
    await press('Refresh');
    await waitFor(() => expect(asked(`${T}/read/profile/u1/sessions`).length).toBe(before + 1));
  });
});

describe('Campaign spend', () => {
  const record = { spend_record_id: 'r1', platform: 'meta', campaign_id: 'spring', total_cost: '40', billing_currency: 'USD', period_start: NOW };

  it('lists every campaign without comparing one, and compares the one chosen', async () => {
    answers[`GET ${T}/read/spend`] = listed([record]);
    answers[`GET ${T}/read/spend/reconciliation`] = ok({
      tenant_id: 't1', campaign_id: 'spring', period_start: NOW, period_end: NOW, total_spend: '40', record_count: 3,
      daily_breakdown: [{ date: '2026-12-20', spend: 15 }, { date: '2026-12-21', spend: 25 }],
    });
    show('/measurement/campaigns');
    expect(await screen.findByText('meta')).toBeInTheDocument();
    expect(asked(`${T}/read/spend/reconciliation`)).toEqual([]);
    fireEvent.change(screen.getByPlaceholderText(/Campaign ID/), { target: { value: 'spring' } });
    await press('Filter');
    expect(await screen.findByText('Spend by day, last 30 days')).toBeInTheDocument();
    expect(screen.getByText('2026-12-21')).toBeInTheDocument();
    expect(asked(`${T}/read/spend/reconciliation`)[0]?.query).toContain('campaign_id=spring');
  });
});

describe('Ingestion', () => {
  it('reads the server\'s bare answers', async () => {
    const instrumentation = { monitored_stages: ['received'], declared_unmonitored: [], scope: 'process' };
    const I = 'GET /v1/kyber/ingest';
    answers[`${I}/observability`] = { enabled: false, recorded_at: NOW, instrumentation };
    answers[`${I}/observability/funnel`] = {
      enabled: false, recorded_at: NOW, instrumentation, stages: [], rollup: { received: 0, accepted: 0, duplicates: 0, rejected: 0, degraded: 0 },
    };
    answers[`${I}/observability/traces`] = { traces: [] };
    answers[`${I}/replay/status`] = { enabled: false, source_service: 'ingest.replay', dry_run_default: true };
    answers[`GET ${P}/health/pipeline`] = ok({});
    answers[`GET ${P}/config/sdk/versions`] = ok({});
    show('/ingestion-ops');
    await waitFor(() => expect(asked('/v1/kyber/ingest/replay/status').length).toBeGreaterThan(0));
    await act(async () => { await new Promise(r => setTimeout(r, 50)); });
    expect(screen.queryByText(/failed to load/)).toBeNull();
  });
});

describe('Model runtime', () => {
  it('asks the platform for the catalog and the open tenant for its entitlements', async () => {
    answers[`GET ${P}/model-runtime/registry`] = {
      models: [{ modelId: 'model-one', provider: 'acme', status: 'stable', capabilities: [], inputCostPerMTok: 1, outputCostPerMTok: 2 }],
    };
    answers[`GET ${T}/read/model-runtime/entitlements`] = { entitlements: [] };
    const first = show('/model-runtime/registry');
    expect(await screen.findByText('model-one')).toBeInTheDocument();
    first.unmount();
    show('/model-runtime/entitlements');
    await waitFor(() => expect(asked(`${T}/read/model-runtime/entitlements`)).toHaveLength(1));
    expect(refused).toEqual([]);
  });
});

describe('Fleet comparison', () => {
  it('says a tenant that is not open must be entered', async () => {
    answers['GET /v1/kyber/tenants'] = ok({ tenants: [{ id: 't2', name: 'Beta' }], total: 1 });
    answers['GET /v1/kyber/tenants/t2/operational-envelope'] = new Refusal(403, 'ROUTE_POLICY_KYBER_CAPABILITY_REQUIRED');
    show('/noesis/fleet');
    expect(await screen.findByText('Enter this tenant to see its health')).toBeInTheDocument();
  });
});
