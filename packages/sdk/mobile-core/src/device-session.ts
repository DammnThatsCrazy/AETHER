/**
 * The device's own session state (Workstream E, T05 and T06).
 *
 *   - Registration stores an installation receipt, so the fail-closed selector
 *     can pick this device's own installation even when its principal has two.
 *   - The offline projection cache is namespaced by tenant, principal and
 *     installation, so one user's cached reads are never served to another.
 *   - Sign-out purges the cache, the receipt and the session token together.
 */
import type { InstallationRegisterInput, RegistrationResult } from './client';
import type { SecureStore } from './auth';
import type { MobileInstallation } from '@olympuslabs/aether-shared';
import { createOfflineCache, offlineEntryKey, readThrough, secureKeyPart, type OfflineCache } from './offline';
import { INSTALLATION_RECEIPT_KEY, parseInstallationReceipt, type InstallationReceipt } from './installation-select';

const PLATFORMS = ['ios', 'android', 'web'] as const;

export interface DeviceScope {
  tenantId: string;
  principalId: string;
  installationId: string;
}

/** The receipt a device keeps for the installation it registered. */
export function receiptFromInstallation(installation: MobileInstallation): InstallationReceipt {
  const raw = installation as unknown as { tenant_id?: unknown; tenant_scope?: unknown };
  const tenantId = typeof raw.tenant_id === 'string' && raw.tenant_id
    ? raw.tenant_id
    : typeof raw.tenant_scope === 'string' && raw.tenant_scope.startsWith('t:')
      ? raw.tenant_scope.slice(2)
      : null;
  if (!installation.id || !installation.principal_id
      || !(PLATFORMS as readonly string[]).includes(installation.platform)) {
    throw new Error('The registered installation is missing its id, principal or platform.');
  }
  return { id: installation.id, principalId: installation.principal_id, tenantId, platform: installation.platform };
}

/**
 * Register this device and store its receipt. Nothing is stored if registration fails.
 *
 * Registering again as the same person updates this device's installation
 * instead of adding another. The stored id is sent only when the API, which
 * lists the signed-in person's own installations, confirms it is theirs and
 * active. When the receipt changes, the old one's cached reads are cleared first.
 *
 * If the session ends or changes hands meanwhile, no receipt is kept and this
 * throws {@link SessionChangedError}.
 */
export async function registerAndRemember(
  client: {
    listInstallations(): Promise<MobileInstallation[]>;
    registerInstallation(input: InstallationRegisterInput): Promise<RegistrationResult>;
  },
  store: SecureStore,
  auth: { readonly sessionEpoch: number },
  input: InstallationRegisterInput,
): Promise<RegistrationResult> {
  const epoch = auth.sessionEpoch;
  const sameSession = (): void => { if (auth.sessionEpoch !== epoch) throw new SessionChangedError(); };
  const previous = parseInstallationReceipt(await store.get(INSTALLATION_RECEIPT_KEY));
  const own = previous
    ? (await client.listInstallations()).find((row) =>
        row.id === previous.id && row.principal_id === previous.principalId
        && !row.revoked_at && row.trust_state !== 'revoked'
        && row.bundle_id === input.bundle_id && row.environment === input.environment)
    : undefined;
  sameSession();
  const result = await client.registerInstallation(own ? { ...input, installation_id: own.id } : input);
  sameSession();
  const receipt = receiptFromInstallation(result.installation);
  if (previous && (previous.id !== receipt.id || previous.principalId !== receipt.principalId)) {
    await (await receiptScopedCache(store, 0))?.clear();
    sameSession();
  }
  const stored = JSON.stringify(receipt);
  await store.set(INSTALLATION_RECEIPT_KEY, stored);
  // A sign-out during the write purged the receipt before this one landed:
  // remove it, unless the next person's has already replaced it.
  if (auth.sessionEpoch !== epoch && (await store.get(INSTALLATION_RECEIPT_KEY)) === stored) {
    await store.delete(INSTALLATION_RECEIPT_KEY);
  }
  sameSession();
  return result;
}

/**
 * The cache namespace for one tenant, principal and installation. Each part is
 * encoded for the secure store, so an ID containing the separator cannot alias
 * another scope.
 */
export function projectionCacheNamespace(scope: DeviceScope): string {
  return `aether.projection.${[scope.tenantId, scope.principalId, scope.installationId].map(secureKeyPart).join('.')}`;
}

export function createScopedProjectionCache<T = unknown>(
  storage: SecureStore,
  scope: DeviceScope,
  defaultTtlMs: number,
): OfflineCache<T> {
  return createOfflineCache<T>({ storage, defaultTtlMs, namespace: projectionCacheNamespace(scope) });
}

/** The cache for the stored receipt's scope, or null when this device has no usable receipt. */
export async function receiptScopedCache(
  store: SecureStore,
  defaultTtlMs: number,
): Promise<OfflineCache<unknown> | null> {
  const scope = receiptScope(await store.get(INSTALLATION_RECEIPT_KEY));
  return scope ? createScopedProjectionCache<unknown>(store, scope, defaultTtlMs) : null;
}

function receiptScope(raw: string | null): DeviceScope | null {
  const receipt = parseInstallationReceipt(raw);
  if (!receipt || !receipt.tenantId) return null;
  return { tenantId: receipt.tenantId, principalId: receipt.principalId, installationId: receipt.id };
}

/** The session ended or changed hands while a read was in flight; its result was discarded. */
export class SessionChangedError extends Error {
  constructor() {
    super('The session changed while this was loading.');
    this.name = 'SessionChangedError';
    Object.setPrototypeOf(this, SessionChangedError.prototype);
  }
}

/**
 * Fetch for the session that is asking, and cache only in that session's scope.
 *
 * The scope is fixed before the request, so a response that arrives after
 * someone else signed in is neither returned nor stored: it throws
 * {@link SessionChangedError}. If only the receipt changed, the result is
 * returned but not cached.
 */
export async function readForSession<T>(
  store: SecureStore,
  auth: { readonly sessionEpoch: number },
  defaultTtlMs: number,
  key: string,
  fetcher: () => Promise<T>,
): Promise<T> {
  const epoch = auth.sessionEpoch;
  const receipt = await store.get(INSTALLATION_RECEIPT_KEY).catch(() => null);
  const scope = receiptScope(receipt);
  const unchanged = async (): Promise<boolean> =>
    auth.sessionEpoch === epoch && (await store.get(INSTALLATION_RECEIPT_KEY)) === receipt;
  const put = async (name: string, data: unknown): Promise<void> => {
    if (!scope || !(await unchanged())) return;
    const cache = createScopedProjectionCache<unknown>(store, scope, defaultTtlMs);
    await cache.put(name, data);
    // A sign-out during the write cleared this scope, index included, before the
    // entry landed: remove the entry itself, then anything still indexed.
    if (!(await unchanged())) {
      await store.delete(offlineEntryKey(projectionCacheNamespace(scope), name));
      await cache.clear();
    }
  };
  const fresh = await readThrough({ put }, key, fetcher);
  if (auth.sessionEpoch !== epoch) throw new SessionChangedError();
  return fresh;
}

/** Purge the receipt's cache, the receipt and the token: sign-out, or a new person signing in. */
export async function forgetDevice(store: SecureStore, auth: { clear(): Promise<void> }): Promise<void> {
  // An unreadable receipt must not stop the rest of the purge.
  const clear = async (): Promise<void> => { await (await receiptScopedCache(store, 0))?.clear(); };
  await purgeDeviceSession(store, { caches: [{ clear }], auth });
}

/**
 * Forget everything this device holds for the signed-in user. Every step runs
 * even if an earlier one fails; the first failure is rethrown at the end so
 * the caller can tell the user the purge was incomplete.
 */
export async function purgeDeviceSession(
  store: SecureStore,
  parts: { caches: Array<Pick<OfflineCache<unknown>, 'clear'>>; auth: { clear(): Promise<void> }; extraKeys?: string[] },
): Promise<void> {
  // The session ends first, so no read still in flight can write after the purge.
  const steps: Array<() => Promise<void>> = [
    () => parts.auth.clear(),
    ...parts.caches.map((cache) => () => cache.clear()),
    () => store.delete(INSTALLATION_RECEIPT_KEY),
    ...(parts.extraKeys ?? []).map((key) => () => store.delete(key)),
  ];
  let firstError: unknown = null;
  for (const step of steps) {
    try {
      await step();
    } catch (error) {
      firstError ??= error;
    }
  }
  if (firstError !== null) throw firstError;
}
