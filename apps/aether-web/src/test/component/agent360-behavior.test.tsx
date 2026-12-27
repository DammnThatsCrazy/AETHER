import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { GraphContextProvider } from '@aether/ui/exploration';
import { ThemeProvider } from '@aether/ui';
import { AgentBehaviorPanel, RunDecisions } from '@aether-app/features/agent360';

const state = vi.hoisted(() => ({ flags: {} as Record<string, boolean> }));
vi.mock('@aether/ui', async () => ({
  ...await vi.importActual<typeof import('@aether/ui')>('@aether/ui'),
  useCapabilities: () => ({ capabilities: { feature_flags: state.flags }, buildInfo: null, loading: false, error: null, refresh: vi.fn() }),
}));

const API = 'http://localhost:8000';

function envelope(data: unknown) {
  return { data, status: 'ok', timestamp: '2026-10-29T12:00:00Z' };
}

const available = {
  agent_ref: 'agent-demo',
  source_truncated: true,
  sections: {
    behavior: {
      state: 'partial',
      data: {
        what_it_usually_does: { usual_disposition: 'constrained_non_action', top_tools: [{ tool: 'commerce_search', invocations: 7 }] },
        features: {
          tool_success_rate: { value: 0.8, n: 10, interval: [0.49, 0.94] },
          authority_denial_rate: { value: null, n: 2 },
          failure_resolution_rate: { state: 'not_applicable', n: 0 },
        },
      },
    },
    decisions: { state: 'partial', data: [{ decision_id: 'derived:agent-demo:t1', disposition: 'constrained_non_action', status: 'closed' }] },
    observability: { state: 'available', data: { what_aether_cannot_see: ['memory', 'chain_of_thought'] } },
  },
};

const server = setupServer(
  http.get(`${API}/v1/agent/agents/agent-demo/behavior`, () => HttpResponse.json(envelope(available))),
  http.get(`${API}/v1/agent/agents/quiet-agent/behavior`, () => HttpResponse.json(envelope({
    agent_ref: 'quiet-agent',
    sections: {
      behavior: { state: 'unavailable', data: null, reason: 'no facts for this agent' },
      observability: { state: 'available', data: { what_aether_cannot_see: ['decision'] } },
    },
  }))),
  http.get(`${API}/v1/agent/agents/two-runtimes/behavior`, () => HttpResponse.json(envelope({
    agent_ref: 'two-runtimes', source_status: 'ambiguous_runtime_binding', sections: null,
  }))),
  http.get(`${API}/v1/agent/agents/shared-agent/behavior`, () => HttpResponse.json(envelope({
    agent_ref: 'shared-agent',
    sections: {
      behavior: { state: 'available', data: {} },
      decisions: {
        state: 'available',
        data: [
          { decision_id: 'd-1', disposition: 'executed', status: 'closed', evidence: ['s-1'], scope: { run_id: 'run-sam' },
            overrides: [{ event_id: 'o-1', override_kind: 'corrected_amount', outcome_state: 'linked', outcome_after: 'agent_execution_succeeded' }] },
          { decision_id: 'd-1', disposition: 'executed', status: 'open', evidence: ['p-1'], scope: { run_id: 'run-pat' },
            overrides: [{ event_id: 'o-2', override_kind: 'unspecified', outcome_state: 'open', outcome_after: null }] },
          { decision_id: 'd-2', disposition: 'executed', status: 'closed', evidence: ['p-2'], scope: { run_id: 'run-pat' },
            overrides: [{ event_id: 'o-3', override_kind: 'rejected', outcome_state: 'ambiguous', outcome_after: null }] },
        ],
      },
    },
  }))),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  state.flags = {};
});
afterAll(() => server.close());

function renderPanel(agentRef: string) {
  return render(
    <ThemeProvider>
      <MemoryRouter>
        <GraphContextProvider scope={{ tenant_id: 'tenant-behavior', workspace_id: 'w', environment_id: 'production' }}>
          <AgentBehaviorPanel agentRef={agentRef} />
        </GraphContextProvider>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe('Agent 360 behavior panel', () => {
  it('renders the backend read model with evidence limits and blind spots', async () => {
    renderPanel('agent-demo');
    expect(await screen.findByText('constrained_non_action', { selector: 'dd' })).toBeInTheDocument();
    expect(screen.getByText(/80% \(95% interval 0.49–0.94, n=10\)/)).toBeInTheDocument();
    expect(screen.getByText('Not enough evidence (n=2)')).toBeInTheDocument();
    expect(screen.getByText(/commerce_search — 7 calls/)).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('most recent 1,000 facts');
    expect(screen.getByText('memory, chain_of_thought')).toBeInTheDocument();
  });

  it('says when nothing has been observed instead of showing zeros', async () => {
    renderPanel('quiet-agent');
    expect(await screen.findByText('No behavior observed yet')).toBeInTheDocument();
    expect(screen.getByText('no facts for this agent')).toBeInTheDocument();
    expect(screen.queryByText('Tool success')).not.toBeInTheDocument();
  });

  it('says a binding is ambiguous instead of calling the source unavailable', async () => {
    renderPanel('two-runtimes');
    expect(await screen.findByText('Several runtimes report as this agent')).toBeInTheDocument();
    expect(screen.queryByText('Behavior could not be read')).not.toBeInTheDocument();
  });

  it('leads to the choices of this agent, and to each decision in its own run, only where Choice 360 is on', async () => {
    const { unmount } = renderPanel('shared-agent');
    await screen.findByText('run-sam');
    expect(screen.queryByRole('link', { name: /choice/i })).not.toBeInTheDocument();
    unmount();
    state.flags = { choice360_enabled: true };
    renderPanel('shared-agent');
    expect(await screen.findByRole('link', { name: 'How this agent chooses' })).toHaveAttribute('href', '/explore?view=choices&about=selection&agent=shared-agent');
    expect(screen.getAllByRole('link', { name: 'd-1' }).map(link => link.getAttribute('href'))).toEqual([
      '/choice360/d-1?agent=shared-agent&run=run-sam', '/choice360/d-1?agent=shared-agent&run=run-pat',
    ]);
  });

  it('keeps two runs that reuse one decision id apart, and states each human change with its outcome', async () => {
    renderPanel('shared-agent');
    expect(await screen.findByText('run-sam')).toBeInTheDocument();
    expect(screen.getAllByText('d-1')).toHaveLength(2);
    expect(screen.getByText('A person changed this decision (corrected amount). Outcome: agent execution succeeded.')).toBeInTheDocument();
    expect(screen.getByText('A person changed this decision. Outcome unconfirmed.')).toBeInTheDocument();
    expect(screen.getByText('A person changed this decision (rejected). Reported outcomes disagree.')).toBeInTheDocument();
  });

  describe('the decisions of one run', () => {
    const show = (agent: string, run: string) => render(
      <ThemeProvider><MemoryRouter><GraphContextProvider scope={{ tenant_id: 'tenant-a', workspace_id: 'w', environment_id: 'production' }}><RunDecisions agentRef={agent} run={run} /></GraphContextProvider></MemoryRouter></ThemeProvider>);

    it('links each decision of this run, and only of this run, to why it was made', async () => {
      state.flags = { choice360_enabled: true };
      show('shared-agent', 'run-sam');
      const link = await screen.findByRole('link', { name: 'd-1' });
      expect(link).toHaveAttribute('href', '/choice360/d-1?agent=shared-agent&run=run-sam');
      expect(screen.getAllByRole('link')).toHaveLength(1);
    });

    it('does not say a run made no decision when only recent activity was read', async () => {
      state.flags = { choice360_enabled: true };
      show('agent-demo', 'run-old');
      expect(await screen.findByText(/older decisions are not shown/i)).toBeInTheDocument();
      expect(screen.queryByText(/no decision was reported/i)).toBeNull();
    });

    it('shows nothing where Choice 360 is off', () => {
      state.flags = {};
      const { container } = show('shared-agent', 'run-sam');
      expect(container.textContent).toBe('');
    });
  });
});


it('records a scoped decision and reloads the canonical binding state', async () => {
  let confirmed = false;
  const review = { id: 'r1', status: 'open', deployment_ids: ['one', 'two'], scope_complete: true };
  server.use(
    http.get(`${API}/v1/agent/agents/review-agent/behavior`, () => HttpResponse.json(envelope({
      ...available, agent_ref: 'review-agent', sections: { ...available.sections, identity: { state: 'available',
        data: confirmed ? { continuity_decisions: [{ ...review, status: 'confirmed', claim: 'Same logical agent',
          binding_resolution: 'binding_required' }] } : { queued_reviews: [review] } } },
    }))),
    http.post(`${API}/v1/agent/agents/review-agent/continuity-reviews/r1/confirm`, () => {
      confirmed = true;
      return HttpResponse.json(envelope({ id: 'r1', status: 'confirmed', merge_performed: false }));
    }),
  );
  renderPanel('review-agent');
  fireEvent.click(await screen.findByRole('button', { name: 'Same agent' }));
  expect(await screen.findByText(/Canonical binding · binding required/)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'two' })).toHaveAttribute('href', '/deployments/two');
  expect(screen.queryByRole('button', { name: 'Distinct agents' })).toBeNull();
});
