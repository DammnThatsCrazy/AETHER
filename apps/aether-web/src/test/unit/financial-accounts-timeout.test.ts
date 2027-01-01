import { beforeEach, expect, it, vi } from 'vitest';

const s = vi.hoisted(() => ({ post: vi.fn(), patch: vi.fn() }));
vi.mock('@aether-app/lib/api/rest/client', async original => ({
  ...(await original<Record<string, unknown>>()), restClient: s,
}));
import { api } from '@aether-app/lib/api/endpoints';

beforeEach(() => { vi.clearAllMocks(); });

it('waits longer than the 40 seconds the server gives a provider', () => {
  void api.graphIntelligence.connectFinancialAccount({});
  void api.graphIntelligence.syncFinancialAccount('a');
  void api.graphIntelligence.changeFinancialAccount('a', {});
  const waits = [...s.post.mock.calls, ...s.patch.mock.calls].map(call => (call[3] as { timeout: number } | undefined)?.timeout ?? 0);
  expect(waits).toHaveLength(3);
  expect(Math.min(...waits)).toBeGreaterThan(45_000);
});
