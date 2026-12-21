/**
 * Read-only projection cache for the Aether mobile screens (M3b, Workstream E).
 *
 * Built on `receiptScopedCache` from `@aether/mobile-core`, backed by the
 * same Keychain/Keystore store as auth. It stores successful network READS only —
 * there is no offline mutation path (M2 "no offline mutation" invariant).
 *
 * The namespace is the device's own tenant, principal and installation, read from
 * the registration receipt. Without a receipt nothing is cached or served: one
 * user's cached reads are never shown to another user of the same phone (T06).
 */
import {
  readForSession,
  receiptScopedCache,
  type CachedRead,
  type ReadOfflineOptions,
} from '@aether/mobile-core';

import { auth, secureStore } from './client';

/** 5-minute TTL for projections (config + today + briefing + alerts + profile). */
const DEFAULT_TTL_MS = 5 * 60 * 1000;

/** A cached read for the current receipt's scope, or null when there is none. */
export async function cachedProjection(key: string, opts?: ReadOfflineOptions): Promise<CachedRead<unknown> | null> {
  const cache = await receiptScopedCache(secureStore, DEFAULT_TTL_MS);
  return cache ? cache.get(key, opts) : null;
}

/** Fetch and cache for the session that asked; see `readForSession`. */
export function readProjection<T>(key: string, fetcher: () => Promise<T>): Promise<T> {
  return readForSession(secureStore, auth, DEFAULT_TTL_MS, key, fetcher);
}
