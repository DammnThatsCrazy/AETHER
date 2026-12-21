/**
 * Aether Mobile route map — the typed screen registry (M3b).
 *
 * Mirrors the Aether routes anticipated by `packages/ui/mobile`
 * (`src/__tests__/navigation.test.ts`). Every screen is a root tab with no params;
 * typed params can be added here (e.g. `Account: { section?: string }`) without
 * touching the navigator.
 */
import type { RouteMap } from '@aether/mobile-ui';

export interface AppRoutes extends RouteMap {
  Today: undefined;
  Copilot: undefined;
  Explore: undefined;
  Alerts: undefined;
  Account: undefined;
  /** Workstream E: pushed from Account. */
  Devices: undefined;
  /** Workstream E: one action's runtime story, opened by a deep link. */
  ExecutionExplain: { actionId: string; run: string };
}

/** The five root tabs. */
export type AppTab = 'Today' | 'Copilot' | 'Explore' | 'Alerts' | 'Account';

/** Routes pushed over the tabs. */
export type PushedRoute = { name: 'Devices' } | { name: 'ExecutionExplain'; actionId: string; run: string };
