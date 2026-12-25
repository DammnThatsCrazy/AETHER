import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { WorkEvidencePage } from '@aether-app/pages/work-evidence';
import { queryCache } from '@aether/ui';
import { GraphContextProvider } from '@aether/ui/exploration';

const state = vi.hoisted(() => ({
  flags: { work_evidence_enabled: true } as Record<string, boolean>,
}));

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
const CASES = [
  { case_id: 'case_dup', exception_class: 'duplicate_charge', commerce_order_ref: 'shopify:order:1001', opened_at: '2026-12-16T09:00:00Z', revision: 1 },
  { case_id: 'case_short', exception_class: 'missing_reference', commerce_order_ref: 'shopify:order:1002', opened_at: '2026-12-15T09:00:00Z', revision: 2 },
];
const EVIDENCE = {
  case: CASES[0],
  packet: {
    packet_version: 1, case_id: 'case_dup', case_revision: 1, exception_class: 'duplicate_charge',
    evidence_class: 'duplicate_charge', commerce_order_ref: 'shopify:order:1001',
    facts: [
      { kind: 'order', source_ref: 'shopify:order:1001', grade: 'exact', amount: '40', currency: 'USD' },
      { kind: 'payment', source_ref: 'stripe:payment:pi_1', grade: 'exact' },
    ],
    reason_codes: ['two_charges_one_order'], missing: [], contradictions: [], candidates: [],
    coverage: { required: 2, present: 2 }, difference: { amount: '40', currency: 'USD' },
    digest: 'sha256:abc123',
  },
  attempts: [{
    attempt_id: 'att_1', agent_ref: 'agent:refund-bot', case_revision: 1, current_revision: true, state: 'submitted',
    evaluation: { verdict: 'pass', checks: { references: { ok: true }, arithmetic: { ok: true } } },
    scope: { verdict: 'out_of_scope', actions: 3, out_of_scope_actions: 1, cross_tenant_actions: 0, violations: [] },
    verdicts: [{ attempt_id: 'att_1', verdict: 'accepted', source: 'case_tool' }],
  }],
  timing: { status: 'observed', active_minutes: 4.5, reopened: 0 },
  costs: [{ kind: 'model', stage: 'settled', amount: '0.12', asset: 'USD', grade: 'receipt' }],
};
const SCORECARD = {
  status: 'insufficient_evidence', min_sample: 30,
  denominators: { eligible: 2, attempted: 1, reviewed: 1 },
  counts: { accepted: 1, returned: 0, escalated: 0 },
  evidence_coverage: 1, out_of_scope_actions: 1, cross_tenant_actions: 0,
  cost_per_accepted_case: { USD: '0.12' },
  gates: {
    operator_minutes: { target: '≥30% fewer than baseline', value: null, met: false },
    evidence_coverage: { target: '≥95%', value: 1, met: true },
    out_of_scope_or_cross_tenant: { target: '0', value: 1, met: false },
  },
};

const none = { count: 0, verified: 0, not_verified: 0, paid: {}, refunded: {}, net: {} };
const OUTCOMES = {
  by: 'harness', cases: 5, basis: 'observed_association', shared_with_other_campaigns: null, campaign_id: null,
  groups: [
    { group: 'claude-code', cases: 3, accepted: 2, failed: 1, undecided: 0, decided: 3,
      cost: { total: { USD: '9' }, per_accepted: { USD: '4.5' }, withheld: null, not_priced: 0 },
      orders: { count: 2, verified: 1, not_verified: 1, paid: { USD: '100' }, refunded: { USD: '20' }, net: { USD: '80' } } },
    { group: 'not_reported', cases: 2, accepted: 1, failed: 0, undecided: 1, decided: 1,
      cost: { total: {}, per_accepted: null, withheld: 'cost_not_complete', not_priced: 2 }, orders: none },
  ],
  comparison: { classes: [], minimum: 30, withheld: 'no_shared_kind_with_enough_cases' },
};

const calls: { path: string; body: unknown }[] = [];
const server = setupServer(
  http.get(`${API}/v1/work-evidence/cases`, () => HttpResponse.json({ cases: CASES })),
  http.get(`${API}/v1/work-evidence/cases/:id/evidence`, ({ params }) => {
    calls.push({ path: `evidence:${String(params.id)}`, body: null });
    return HttpResponse.json(params.id === 'case_dup' ? EVIDENCE : {
      ...EVIDENCE, case: CASES[1],
      packet: { ...EVIDENCE.packet, case_id: 'case_short', exception_class: 'missing_reference', evidence_class: null,
        missing: ['evidence:completed_payment'], coverage: { required: 2, present: 1 }, difference: null },
      attempts: [], timing: { status: 'unknown', active_minutes: null, reopened: 0 }, costs: [],
    });
  }),
  http.get(`${API}/v1/work-evidence/scorecard`, () => HttpResponse.json(SCORECARD)),
  http.get(`${API}/v1/work-evidence/outcomes`, ({ request }) => {
    calls.push({ path: `outcomes${new URL(request.url).search}`, body: null });
    return HttpResponse.json(OUTCOMES);
  }),
  http.get(`${API}/v1/work-evidence/report.csv`, () =>
    new HttpResponse('case_id,exception_class\ncase_dup,duplicate_payment\n', { headers: { 'Content-Type': 'text/csv' } })),
  http.post(`${API}/v1/work-evidence/verdicts/annotate`, async ({ request }) => {
    const body = await request.json();
    calls.push({ path: 'annotate', body });
    return HttpResponse.json({ ...(body as object), source: 'aether_annotation' });
  }),
  http.post(`${API}/v1/work-evidence/cases/:id/disclosures`, async ({ request, params }) => {
    calls.push({ path: `disclose:${String(params.id)}`, body: await request.json() });
    return HttpResponse.json({ disclosure_id: 'wd_1', summary: {}, signature: { alg: 'HS256', key_id: 'default', value: 'f00' } });
  }),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
beforeEach(() => {
  queryCache.clear();
  state.flags = { work_evidence_enabled: true };
  calls.length = 0;
});

function renderPage() {
  return render(
    <GraphContextProvider scope={{ tenant_id: 't', workspace_id: 'w', environment_id: 'test' }}>
      <MemoryRouter><WorkEvidencePage /></MemoryRouter>
    </GraphContextProvider>,
  );
}

describe('Case Evidence page', () => {
  it('stays off when the tenant capability is off', () => {
    state.flags = { work_evidence_enabled: false };
    renderPage();
    expect(screen.getByText('Case Evidence is not enabled')).toBeInTheDocument();
  });

  it('shows the scorecard gates and the newest case evidence', async () => {
    renderPage();
    expect(await screen.findByTestId('work-evidence-gates')).toHaveTextContent('Not enough cases yet: 1 of 30 needed.');
    expect(screen.getByTestId('work-evidence-gates')).toHaveTextContent('cost per accepted case 0.12 USD');
    expect(await screen.findByTestId('work-evidence-digest')).toHaveTextContent('sha256:abc123');
    // 64 characters without a space would push a phone page sideways.
    expect(screen.getByTestId('work-evidence-digest')).toHaveClass('break-all');
    expect(screen.getByTestId('work-evidence-packet')).toHaveTextContent('coverage 2/2 · difference 40 USD');
    const attempt = screen.getByTestId('work-evidence-attempt-att_1');
    expect(attempt).toHaveTextContent('evaluator pass');
    expect(attempt).toHaveTextContent('1 of 3 actions were outside the recorded grant');
    expect(attempt).toHaveTextContent('accepted (case_tool)');
    expect(screen.getByTestId('work-evidence-timing')).toHaveTextContent('4.5 active operator minutes');
  });

  it('puts agent results side by side, withholds a cost that is not complete and claims no lift', async () => {
    renderPage();
    const row = (await screen.findByRole('rowheader', { name: 'claude-code' })).closest('tr');
    expect(row).toHaveTextContent('4.5 USD');
    expect(row).toHaveTextContent('1 of 3');
    expect(row).toHaveTextContent('80 USD, after 20 USD refunded · 1 of 2 without a confirmed payment');
    expect(screen.getByRole('rowheader', { name: 'Not reported' }).closest('tr')).toHaveTextContent('Not shown: some cases have no complete cost');
    const panel = screen.getByTestId('work-outcomes');
    expect(panel).toHaveTextContent('Not compared: no kind of case has 30 decided cases in two groups.');
    expect(panel).toHaveTextContent('does not show that one group works better');
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'campaign' } });
    await waitFor(() => expect(calls.map(c => c.path)).toContain('outcomes?by=campaign'));
  });

  it('says whether acceptances lasted, and why a cost is not shown', async () => {
    const durable = { numerator: 3, denominator: 4, rate: 0.75, days: 7, pending: 2, unknown: 1, open: 0, not_accepted: 0 };
    let cost: object = { per_resolution: { USD: '10' }, withheld: null, not_priced: 0 };
    server.use(http.get(`${API}/v1/work-evidence/scorecard`, () => HttpResponse.json({ ...SCORECARD, durable, cost_per_durable_resolution: cost })));
    const { unmount } = renderPage();
    expect(await screen.findByTestId('work-evidence-durable')).toHaveTextContent('3 of 4 accepted cases stayed accepted for 7 days. Not counted: 2 still inside the 7 days, 1 without a complete history. Cost of one that did, with the others\' cost included: 10 USD.');
    unmount();
    queryCache.clear();
    cost = { per_resolution: null, withheld: 'cost_not_complete', not_priced: 1 };
    renderPage();
    expect(await screen.findByTestId('work-evidence-durable')).toHaveTextContent('Its cost is not shown, because some cases have no complete cost.');
  });

  it('switches cases and says when handling time is unknown', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'case_short' }));
    expect(await screen.findByText(/Missing: evidence:completed_payment/)).toBeInTheDocument();
    expect(screen.getByTestId('work-evidence-timing')).toHaveTextContent('Operator time unknown');
    expect(screen.getByText('No agent attempts recorded.')).toBeInTheDocument();
  });

  it('records an annotation and signs a summary only when asked', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Annotate returned' }));
    await waitFor(() => expect(calls).toContainEqual({ path: 'annotate', body: { attempt_id: 'att_1', verdict: 'returned' } }));
    expect(calls.some(c => c.path.startsWith('disclose'))).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Sign summary' }));
    expect(await screen.findByTestId('work-evidence-signed')).toHaveTextContent('wd_1 (HS256, key default)');
  });

  it('downloads the CSV report with the caller credentials', async () => {
    const created = vi.fn(() => 'blob:report');
    const revoked = vi.fn();
    Object.assign(URL, { createObjectURL: created, revokeObjectURL: revoked });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Download CSV report' }));
    await waitFor(() => expect(created).toHaveBeenCalledTimes(1));
    expect(revoked).toHaveBeenCalledWith('blob:report');
    expect(click).toHaveBeenCalledTimes(1);
    click.mockRestore();
  });
});
