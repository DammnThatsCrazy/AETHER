import { afterEach, expect, it, vi } from 'vitest';
import { isFeatureEnabled } from '../../lib/featureFlags';

afterEach(() => { vi.unstubAllEnvs(); });

it.each([
  ['{}', false],
  ['{', false],
  ['null', false],
  ['{"attribution_graph_v1":"true"}', false],
  ['{"attribution_graph_v1":1}', false],
  ['{"attribution_graph_v1":0}', false],
  ['{"attribution_graph_v1":null}', false],
  ['{"attribution_graph_v1":{}}', false],
  ['{"attribution_graph_v1":[]}', false],
  ['{"attribution_graph_v1":false}', false],
  ['{"attribution_graph_v1":"false"}', false],
  ['{"attribution_graph_v1":true}', true],
] as const)('activates the attribution graph only on explicit boolean opt-in (%s)', (flags, enabled) => {
  vi.stubEnv('VITE_FEATURE_FLAGS', flags);
  expect(isFeatureEnabled('attribution_graph_v1')).toBe(enabled);
});

it('does not retain a previous opt-in when flags change or roll back', () => {
  vi.stubEnv('VITE_FEATURE_FLAGS', undefined);
  expect(isFeatureEnabled('attribution_graph_v1')).toBe(false);
  vi.stubEnv('VITE_FEATURE_FLAGS', '{"attribution_graph_v1":true}');
  expect(isFeatureEnabled('attribution_graph_v1')).toBe(true);
  vi.stubEnv('VITE_FEATURE_FLAGS', '{}');
  expect(isFeatureEnabled('attribution_graph_v1')).toBe(false);
});
