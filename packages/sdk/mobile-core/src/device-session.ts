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
import { createOfflineCache, type OfflineCache } from './offline';
import { INSTALLATION_RECEIPT_KEY, type InstallationReceipt } from './installation-select';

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

/** Register this device and store its receipt. Nothing is stored if registration fails. */
export async function registerAndRemember(
  client: { registerInstallation(input: InstallationRegisterInput): Promise<RegistrationResult> },
  store: SecureStore,
  input: InstallationRegisterInput,
): Promise<RegistrationResult> {
  const result = await client.registerInstallation(input);
  await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(result.installation)));
  return result;
}

/**
 * The cache namespace for one tenant, principal and installation. Each part is
 * URI-encoded, so an ID containing the separator cannot alias another scope.
 */
export function projectionCacheNamespace(scope: DeviceScope): string {
  const part = (value: string) => encodeURIComponent(value).replace(/\./g, '%2E');
  return `aether.projection.${part(scope.tenantId)}.${part(scope.principalId)}.${part(scope.installationId)}`;
}

export function createScopedProjectionCache<T = unknown>(
  storage: SecureStore,
  scope: DeviceScope,
  defaultTtlMs: number,
): OfflineCache<T> {
  return createOfflineCache<T>({ storage, defaultTtlMs, namespace: projectionCacheNamespace(scope) });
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
  const steps: Array<() => Promise<void>> = [
    ...parts.caches.map((cache) => () => cache.clear()),
    () => store.delete(INSTALLATION_RECEIPT_KEY),
    ...(parts.extraKeys ?? []).map((key) => () => store.delete(key)),
    () => parts.auth.clear(),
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
