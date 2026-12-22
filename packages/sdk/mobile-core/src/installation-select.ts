/**
 * Choose the device's own installation from a principal's installation list.
 *
 * A principal can hold several installations (two phones, a reinstall, the other
 * app). Picking "the first one" resolves deep links against somebody else's
 * device, so this selector fails closed:
 *
 *   - With a stored receipt, only the installation with that exact id is chosen,
 *     and only when its principal, tenant, platform, app kind, environment and
 *     (when given) bundle id all agree and it is not revoked.
 *   - Without a receipt, an installation is chosen only when exactly one active
 *     installation of this app kind and environment exists.
 *
 * Anything else returns `null`, and callers report the surface unavailable.
 */
import type {
  InstallationAppKind,
  InstallationPlatform,
  MobileInstallation,
} from '@olympuslabs/aether-shared';

// Mirrors `installationPlatforms` in the shared contract; a type-only import keeps
// this module free of a runtime dependency on the shared package.
const PLATFORMS: readonly InstallationPlatform[] = ['ios', 'android', 'web'];

/** Secure-store key under which an app keeps its installation receipt (JSON). */
export const INSTALLATION_RECEIPT_KEY = 'aether.installation_receipt';

/** What the device remembers about the installation it registered. */
export interface InstallationReceipt {
  id: string;
  principalId: string;
  tenantId?: string | null;
  platform: InstallationPlatform;
}

export interface InstallationExpectation {
  appKind: InstallationAppKind;
  bundleId?: string;
  environment: string;
  receipt?: InstallationReceipt | null;
}

function isActive(installation: MobileInstallation): boolean {
  return !installation.revoked_at && installation.trust_state !== 'revoked';
}

function matchesApp(installation: MobileInstallation, expect: InstallationExpectation): boolean {
  return (
    installation.app_kind === expect.appKind &&
    installation.environment === expect.environment &&
    (expect.bundleId === undefined || installation.bundle_id === expect.bundleId)
  );
}

/**
 * The tenant an installation belongs to. The installations API returns
 * `tenant_scope` (`"t:<tenant>"`) rather than the contract's `tenant_id`, so
 * both shapes are read.
 */
function installationTenant(installation: MobileInstallation): string | null {
  if (installation.tenant_id) return installation.tenant_id;
  const scope = (installation as unknown as { tenant_scope?: unknown }).tenant_scope;
  return typeof scope === 'string' && scope.startsWith('t:') ? scope.slice(2) : null;
}

export function selectOwnInstallation(
  installations: MobileInstallation[],
  expect: InstallationExpectation,
): MobileInstallation | null {
  const receipt = expect.receipt ?? null;
  if (receipt) {
    const own = installations.find(installation => installation.id === receipt.id);
    if (!own || !isActive(own) || !matchesApp(own, expect)) return null;
    if (own.principal_id !== receipt.principalId || own.platform !== receipt.platform) return null;
    if (receipt.tenantId !== undefined && installationTenant(own) !== (receipt.tenantId ?? null)) {
      return null;
    }
    return own;
  }
  const candidates = installations.filter(
    installation => isActive(installation) && matchesApp(installation, expect),
  );
  return candidates.length === 1 ? candidates[0] : null;
}

/** Parse a stored receipt; absent or malformed values yield `null`. */
export function parseInstallationReceipt(raw: string | null | undefined): InstallationReceipt | null {
  if (!raw) return null;
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!value || typeof value !== 'object') return null;
  const record = value as Record<string, unknown>;
  const { id, principalId, tenantId, platform } = record;
  if (typeof id !== 'string' || !id) return null;
  if (typeof principalId !== 'string' || !principalId) return null;
  if (typeof platform !== 'string' || !(PLATFORMS as readonly string[]).includes(platform)) {
    return null;
  }
  if (tenantId !== undefined && tenantId !== null && typeof tenantId !== 'string') return null;
  const receipt: InstallationReceipt = { id, principalId, platform: platform as InstallationPlatform };
  if (tenantId !== undefined) receipt.tenantId = tenantId as string | null;
  return receipt;
}

/**
 * The signed-in principal, read from the installation list. Every listed
 * installation is the caller's own (the API scopes the list to the session
 * principal), so several devices are not ambiguous here: the principal is
 * returned when all active installations of this app agree on it.
 */
export function selectOwnPrincipalId(
  installations: MobileInstallation[],
  expect: Omit<InstallationExpectation, 'receipt'>,
): string | null {
  const principals = new Set(
    installations
      .filter(installation => isActive(installation) && matchesApp(installation, expect))
      .map(installation => installation.principal_id),
  );
  return principals.size === 1 ? [...principals][0] : null;
}
