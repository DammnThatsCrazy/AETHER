import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PlatformAgentPage } from '@kyber/pages/platform-agent';
import { renderWithAuth, type StubRoute } from '../kyber-auth-doubles';

const action = (over: Record<string, unknown> = {}) => ({
  action_id: 'kaa_1', kind: 'request', title: 'Tidy up', summary: '', reason: 'The customer asked to leave',
  request: { method: 'DELETE', path: '/v1/admin/tenants/ten_1', tenant_id: null, body: null }, external: null,
  evidence: { route: 'DELETE /v1/admin/tenants/{tenant_id}' }, digest: 'd'.repeat(64), needs_confirmation: true,
  status: 'pending', created_at: new Date().toISOString(), outcome: {}, ...over,
});

const BASE = '/v1/kyber/agent';

/** Specific routes first: the stub answers with the first pattern that matches. */
const open = (actions: { status: string }[], extra: Record<string, StubRoute> = {}) =>
  renderWithAuth(<PlatformAgentPage />, {
    extraRoutes: {
      ...extra,
      [`${BASE}/actions?status=pending`]: { body: { data: actions.filter((a) => a.status === 'pending') } },
      [`${BASE}/actions`]: { body: { data: actions } },
      [`${BASE}/keys`]: { body: { data: [] } },
    },
  });

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('PlatformAgentPage', () => {
  it('shows what will really happen beside the agent’s own words', async () => {
    open([action()]);
    expect(await screen.findByText('DELETE /v1/admin/tenants/ten_1')).toBeInTheDocument();
    expect(screen.getByText('The customer asked to leave')).toBeInTheDocument();
    expect(screen.getByText(/needs a fresh Google sign-in/)).toBeInTheDocument();
  });

  it('approves exactly the change on screen', async () => {
    const { fetchStub } = open([action()], { '/kaa_1/approve': { body: { data: action({ status: 'approved' }) } } });
    await userEvent.click(await screen.findByRole('button', { name: 'Approve' }));
    const posts = () => fetchStub.mock.calls.filter(([, init]) => init?.method === 'POST');
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(String(posts()[0]?.[0])).toContain(`${BASE}/actions/kaa_1/approve`);
    expect(JSON.parse(String(posts()[0]?.[1]?.body))).toEqual({ digest: 'd'.repeat(64) });
  });

  it('offers a fresh sign-in when Aether asks for one', async () => {
    open([action()], { '/kaa_1/approve': { status: 403, body: { detail: 'A fresh step-up is required' } } });
    await userEvent.click(await screen.findByRole('button', { name: 'Approve' }));
    expect(await screen.findByRole('button', { name: 'Confirm it is me' })).toBeInTheDocument();
  });

  it.each([
    ['unknown', 'Outcome unknown, check it'],
    ['unverified', 'Ran, result not confirmed'],
  ])('never draws an %s outcome as done', async (status, label) => {
    open([action({ status })]);
    expect(await screen.findByText(label)).toBeInTheDocument();
    expect(screen.queryByText('Done')).not.toBeInTheDocument();
  });

  it('still shows a waiting request that newer ones have pushed out of the history', async () => {
    open([action({ action_id: 'kaa_2', title: 'Newer', status: 'succeeded' })], {
      'status=pending': { body: { data: [action({ title: 'Older, still waiting' })] } },
    });
    expect(await screen.findByText('Older, still waiting')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
    expect(screen.getByText('Newer')).toBeInTheDocument();
  });

  it('offers to connect an agent when none is connected', async () => {
    open([]);
    expect(await screen.findByRole('button', { name: 'Connect the agent' })).toBeInTheDocument();
    expect(screen.getByText('Nothing is waiting for you')).toBeInTheDocument();
  });

  it('says so when the changes cannot be loaded, never that nothing is waiting', async () => {
    renderWithAuth(<PlatformAgentPage />, {
      extraRoutes: { [`${BASE}/actions`]: { status: 503, body: { detail: 'Aether is unavailable' } }, [`${BASE}/keys`]: { body: { data: [] } } },
    });
    expect(await screen.findByText('Aether is unavailable')).toBeInTheDocument();
    expect(screen.queryByText('Nothing is waiting for you')).not.toBeInTheDocument();
  });
});
