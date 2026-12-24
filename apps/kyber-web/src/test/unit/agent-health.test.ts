/** The health strip must read what GET /v1/agent/health actually sends. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '@kyber/lib/api/endpoints';
import { setOpenTenant } from '@kyber/lib/api/rest/kyber-path';

/** Shape returned by `controller_health` in services/api/actions/agent/routes.py. */
const SERVER_HEALTH = {
  kill_switch: {
    tenant_id: 'tenant_001',
    enabled: true,
    scope: 'fleet',
    reason: 'Stopped for every tenant by a Kyber operator',
    updated_at: '2026-12-22T10:00:00+00:00',
    updated_by: null,
  },
  controllers: [],
  queue_depth: 12,
  runs: { queued: 12, running: 3, failed: 2, stuck: 1 },
  workers: { count: 4, stale: 1, stale_after_seconds: 90 },
};

afterEach(() => {
  setOpenTenant(null);
  vi.unstubAllGlobals();
});

describe('api.agent.health', () => {
  it('reads the stop and the counts from the server record', async () => {
    setOpenTenant({ tenant_id: 't1', expires_at: null });
    vi.stubGlobal('fetch', vi.fn(async () => new Response(
      JSON.stringify({ data: SERVER_HEALTH, status: 'success', timestamp: '2026-12-22T10:00:00Z' }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    )));

    expect(await api.agent.health()).toMatchObject({
      kill_switch: true,
      queue_depth: 12,
      worker_count: 4,
      stale_workers: 1,
      active_runs: 3,
      failed_runs: 2,
      stuck_runs: 1,
    });
  });
});
