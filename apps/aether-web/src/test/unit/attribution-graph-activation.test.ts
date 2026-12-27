import { afterEach, expect, it, vi } from 'vitest';
import { isFeatureEnabled } from '../../lib/featureFlags';

afterEach(() => { vi.unstubAllEnvs(); });

it.each([
  ['{}', false],
  ['{', false],
  ['{"attribution_graph_v1":"false"}', false],
  ['{"attribution_graph_v1":true}', true],
] as const)('activates the attribution graph only on explicit boolean opt-in (%s)', (flags, enabled) => {
  vi.stubEnv('VITE_FEATURE_FLAGS', flags);
  expect(isFeatureEnabled('attribution_graph_v1')).toBe(enabled);
});
