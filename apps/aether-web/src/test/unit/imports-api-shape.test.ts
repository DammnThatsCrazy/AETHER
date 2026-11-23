import { afterEach, describe, expect, it, vi } from 'vitest';
import { createImport, fetchSuggestedMapping } from '@aether-app/features/imports';
import { fetchVisitingAgents } from '@aether-app/features/agent-access';

afterEach(() => vi.restoreAllMocks());

function respond(body: unknown): void {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
    ok: true, status: 200, statusText: 'OK', json: () => Promise.resolve(body),
  }));
}

const SESSION = {
  id: 'imp-1', tenant_id: 't1', status: 'created', source_kind: 'file_upload', file_count: 0,
  created_at: '2026-11-23T00:00:00Z', updated_at: '2026-11-23T00:00:00Z',
};

describe('imports client reads the routes as they answer', () => {
  it('parses a bare record (the /v1/imports routes do not envelope)', async () => {
    respond(SESSION);
    expect((await createImport()).id).toBe('imp-1');
  });

  it('still parses an enveloped record', async () => {
    respond({ data: SESSION, status: 'success', timestamp: '2026-11-23T00:00:00Z' });
    expect((await createImport()).id).toBe('imp-1');
  });

  it('parses the bare suggested mapping', async () => {
    respond({ import_id: 'imp-1', source: 'none', template: null, fields: [], columns: [], unmapped: [] });
    expect((await fetchSuggestedMapping('imp-1')).source).toBe('none');
  });
});

describe('visiting agents client', () => {
  it('parses the bare summary', async () => {
    respond({ since: '2026-10-24T00:00:00Z', totals: { agent: 1, machine: 0, other: 3 }, agents: [], truncated: false });
    expect((await fetchVisitingAgents()).totals.other).toBe(3);
  });
});
