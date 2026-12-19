/**
 * Read-only projection cache for the Aether mobile screens (M3b, Workstream E).
 *
 * Built on `createScopedProjectionCache` from `@aether/mobile-core`, backed by the
 * same Keychain/Keystore store as auth. It stores successful network READS only —
 * there is no offline mutation path (M2 "no offline mutation" invariant).
 *
 * The namespace is the device's own tenant, principal and installation, read from
 * the registration receipt. Without a receipt nothing is cached or served: one
 * user's cached reads are never shown to another user of the same phone (T06).
 */
import {
  INSTALLATION_RECEIPT_KEY,
  createScopedProjectionCache,
  parseInstallationReceipt,
  type CachedRead,
  type OfflineCache,
  type ReadOfflineOptions,
  type WriteOfflineOptions,
} from '@aether/mobile-core';

import { secureStore } from './client';

/** 5-minute TTL for projections (config + today + briefing + alerts + profile). */
const DEFAULT_TTL_MS = 5 * 60 * 1000;

/** The cache for the current receipt's scope, or null when the device has none. */
export async function currentScopedCache(): Promise<OfflineCache<unknown> | null> {
  const receipt = parseInstallationReceipt(await secureStore.get(INSTALLATION_RECEIPT_KEY));
  if (!receipt || !receipt.tenantId) return null;
  return createScopedProjectionCache<unknown>(
    secureStore,
    { tenantId: receipt.tenantId, principalId: receipt.principalId, installationId: receipt.id },
    DEFAULT_TTL_MS,
  );
}

export const projectionCache: OfflineCache<unknown> = {
  async get(key: string, opts?: ReadOfflineOptions): Promise<CachedRead<unknown> | null> {
    const cache = await currentScopedCache();
    return cache ? cache.get(key, opts) : null;
  },
  async put(key: string, data: unknown, opts?: WriteOfflineOptions): Promise<void> {
    const cache = await currentScopedCache();
    if (cache) await cache.put(key, data, opts);
  },
  async clear(): Promise<void> {
    const cache = await currentScopedCache();
    if (cache) await cache.clear();
  },
};
