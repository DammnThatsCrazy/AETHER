import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { AgentToolsSection } from '@aether-app/pages/agent-access/agent-tools-section';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('@aether-app/lib/api/rest/client', () => ({ restClient: { get: mocks.get } }));

const envelope = (data: unknown) => ({ data, status: 'success', timestamp: '2026-11-24T00:00:00Z' });

const ACTIVITY = {
  source: 'audit_ledger:access.interaction', scanned: 3, truncated: false, matched: 3,
  totals: { interactions: 3, allowed: 2, blocked: 1, failed: 0 },
  clients: [
    { client_reported: 'claude-code/2.1', protocol: 'mcp', interactions: 2, allowed: 2, blocked: 0, failed: 0,
      first_seen: '2026-11-24T09:00:00Z', last_seen: '2026-11-24T10:00:00Z', actor_count: 1,
      capabilities: [{ capability_id: 'entities.list', count: 2 }] },
    { client_reported: 'unreported', protocol: 'cli', interactions: 1, allowed: 0, blocked: 1, failed: 0,
      first_seen: '2026-11-24T08:00:00Z', last_seen: '2026-11-24T08:00:00Z', actor_count: 1,
      capabilities: [{ capability_id: 'agents.behavior', count: 1 }] },
  ],
  recent: [
    { occurred_at: '2026-11-24T10:00:00Z', client_reported: 'claude-code/2.1', protocol: 'mcp',
      capability_id: 'entities.list', outcome: 'allowed', request_id: 'req-1', audit_event_id: 'audit-1',
      integrity_hash_present: true },
  ],
  client_label_basis: 'client_reported (the calling tool’s own User-Agent); not verified identity',
};

function renderSection() {
  return render(<MemoryRouter><AgentToolsSection /></MemoryRouter>);
}

beforeEach(() => {
  queryCache.clear?.();
  mocks.get.mockReset();
});

describe('Agent tools connected to Aether', () => {
  it('shows each tool as a claim with outcomes, and each call with its evidence', async () => {
    mocks.get.mockImplementation(async (_path: string, schema: { parse: (v: unknown) => unknown }) =>
      schema.parse(envelope(ACTIVITY)));
    renderSection();
    expect((await screen.findAllByText('claude-code/2.1')).length).toBeGreaterThan(0);
    expect(document.querySelector('[data-agent-tool="claude-code/2.1"]')).not.toBeNull();
    expect(screen.getByText('Unnamed client')).toBeInTheDocument();
    expect(screen.getByText('1 blocked')).toBeInTheDocument();
    expect(screen.getByText(/not verified identity/)).toBeInTheDocument();
    await userEvent.click(screen.getByText('Recent calls and their evidence'));
    expect(screen.getByText(/request req-1 · audit audit-1 · chained/)).toBeInTheDocument();
    expect(mocks.get.mock.calls[0]?.[0]).toBe('/v1/agent-interface/activity?limit=25');
  });

  it('explains admin-only access instead of rendering an empty list', async () => {
    mocks.get.mockRejectedValue(new Error('403 Missing permission: admin'));
    renderSection();
    expect(await screen.findByText(/visible to workspace admins/)).toBeInTheDocument();
  });

  it('points to Settings when no tool has called yet', async () => {
    mocks.get.mockImplementation(async (_p: string, schema: { parse: (v: unknown) => unknown }) =>
      schema.parse(envelope({ ...ACTIVITY, clients: [], recent: [], matched: 0,
        totals: { interactions: 0, allowed: 0, blocked: 0, failed: 0 } })));
    renderSection();
    expect(await screen.findByText('No agent tool has called this workspace yet')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Connect a tool →' })).toHaveAttribute('href', '/settings/agents');
  });
});
