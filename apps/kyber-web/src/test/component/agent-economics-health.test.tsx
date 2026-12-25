import { screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it } from 'vitest';
import { queryCache } from '@aether/ui';
import { AgentEconomicsHealth } from '@kyber/features/agent-economics/evidence-health';
import { setSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';
import { makePrincipal, makeScope, renderWithAuth, type StubRoute } from '@kyber/test/kyber-auth-doubles';

const READ = '/v1/kyber/tenants/t1/read/work-evidence/economics/diagnostics';
const HEALTH = {
  records: { line: 33, mandate: 5 }, revisions: 40, corrected: 1, withdrawn: 1, verification: { provider_reported: 38 }, synthetic: 0,
  last_recorded_at: '2026-04-13T00:00:00Z', snapshots: { kept: 1 }, reading: 'available', digest: 'sha256:abc',
  scopes: { unknown: 2 }, gaps: { payer_relation_unknown: 2 }, set_aside: {}, gap_text: { payer_relation_unknown: 'A payer may be related to the team.' },
  sources: { quiet: 1 }, replay: { differs: 1 }, reporting_lag: { records: 33, median_days: 2, longest_days: 9 },
};
const show = (route: StubRoute, open = true) => renderWithAuth(<MemoryRouter><AgentEconomicsHealth /></MemoryRouter>, {
  principal: makePrincipal({ active_scope: open ? makeScope({ tenant_id: 't1' }) : null }), extraRoutes: { [READ]: route },
});

beforeEach(() => { queryCache.clear(); setSelectedTenant('t1'); });

describe('agent economics records in Kyber', () => {
  it('shows counts for the open tenant, with each gap in words', async () => {
    show({ body: HEALTH });
    expect(await screen.findByText(/40 revisions stored, 1 corrected, 1 withdrawn/)).toBeInTheDocument();
    expect(screen.getByText('A payer may be related to the team.')).toBeInTheDocument();
    expect(screen.getByText('Nothing was set aside.')).toBeInTheDocument();
    expect(screen.getByText(/usually arrives 2 days after the event. The slowest took 9/)).toBeInTheDocument();
    expect(screen.getByText('Gone quiet')).toBeInTheDocument();
    expect(screen.getByText('A different answer')).toBeInTheDocument();
  });

  it('asks nothing until the tenant is open', async () => {
    const { fetchStub } = show({ body: HEALTH }, false);
    expect(await screen.findByText('Open t1')).toBeInTheDocument();
    expect(fetchStub.mock.calls.some(([url]) => String(url).includes('economics'))).toBe(false);
  });

  it('says when the feature is off for the tenant', async () => {
    show({ status: 404, body: { detail: 'Not Found' } });
    await waitFor(() => expect(screen.getByText('Not on for this tenant')).toBeInTheDocument());
  });
});
