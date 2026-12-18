import type { ReactElement } from 'react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { GraphContextProvider } from '@aether/ui/exploration';
import { ThemeProvider, queryCache } from '@aether/ui';
import { AgentWorkEvidencePanel, RunWorkEvidence } from '@aether-app/features/work-evidence';

const state = vi.hoisted(() => ({ flags: { work_evidence_enabled: true } as Record<string, boolean> }));

vi.mock('@aether/ui', async () => {
  const actual = await vi.importActual<typeof import('@aether/ui')>('@aether/ui');
  return {
    ...actual,
    useCapabilities: () => ({
      capabilities: { feature_flags: state.flags }, buildInfo: null, loading: false, error: null, refresh: vi.fn(),
    }),
  };
});

const API = 'http://localhost:8000/v1/work-evidence';
const VIEW = {
  state: 'available',
  attempts: [
    { attemptId: 'a2', caseId: 'case_dup', state: 'finished', startedAt: '2026-12-02T10:00:00Z', actions: 3,
      verdict: { verdict: 'accepted', source: 'case_tool', at: '2026-12-02T12:00:00Z' } },
    { attemptId: 'a1', caseId: 'case_short', state: 'failed', startedAt: '2026-12-01T10:00:00Z', actions: 1, verdict: null },
  ],
  tally: { accepted: 1, unreviewed: 1 }, acceptedShare: 1, truncated: false, evidenceRefs: [],
};
let calls: string[] = [];

const server = setupServer(
  http.get(`${API}/agents/:agent/attempts`, ({ params }) => {
    calls.push(String(params.agent));
    return HttpResponse.json(params.agent === 'agent:recon' ? VIEW : { state: 'empty', reason: 'no recorded attempts', attempts: [] });
  }),
  http.get(`${API}/runs/:run/attempts`, () => HttpResponse.json(VIEW)),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => { server.resetHandlers(); calls = []; queryCache.clear(); state.flags = { work_evidence_enabled: true }; });
afterAll(() => server.close());

function wrap(node: ReactElement) {
  return render(
    <ThemeProvider>
      <MemoryRouter>
        <GraphContextProvider scope={{ tenant_id: 'tenant-we', workspace_id: 'w', environment_id: 'production' }}>
          {node}
        </GraphContextProvider>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe('work evidence in Agent 360 and run evidence', () => {
  it('lists attempts with reviewer verdicts and links to Case Evidence', async () => {
    wrap(<AgentWorkEvidencePanel agentRef="agent:recon" />);
    const link = await screen.findByRole('link', { name: 'case_dup' }, { timeout: 15_000 });
    expect(link.getAttribute('href')).toBe('/work-evidence?case=case_dup');
    expect(screen.getByText('accepted (case_tool)')).toBeTruthy();
    expect(screen.getByText('unreviewed')).toBeTruthy();
    expect(screen.getByText(/100% accepted of reviewed/)).toBeTruthy();
  }, 20_000);

  it('says why when there is nothing to show', async () => {
    wrap(<AgentWorkEvidencePanel agentRef="agent:none" />);
    expect(await screen.findByText('no recorded attempts', undefined, { timeout: 15_000 })).toBeTruthy();
  }, 20_000);

  it('renders and reads nothing when the flag is off', async () => {
    state.flags = {};
    const { container } = wrap(<><AgentWorkEvidencePanel agentRef="agent:recon" /><RunWorkEvidence runId="r1" /></>);
    await new Promise((r) => setTimeout(r, 50));
    expect(container.textContent).toBe('');
    expect(calls).not.toContain('agent:recon');
  });

  it('shows the run section under its heading', async () => {
    wrap(<RunWorkEvidence runId="r1" />);
    expect(await screen.findByText('Work evidence for this run', undefined, { timeout: 15_000 })).toBeTruthy();
    expect(await screen.findByRole('link', { name: 'case_short' }, { timeout: 15_000 })).toBeTruthy();
  }, 20_000);
});
