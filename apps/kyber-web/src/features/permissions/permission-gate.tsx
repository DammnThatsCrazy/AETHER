/**
 * Capability gate.
 *
 * ADVISORY ONLY — see the banner in `permissions.ts`. This component hides
 * controls the backend would refuse; it is not a security boundary.
 * Name what the route behind the control asks for: usually a capability, and a
 * role template only for the `/v1/admin/` routes, which the server admits by role.
 */

import type { ReactNode } from 'react';
import type { ActionClass, CapabilityId } from '@kyber/types';
import { useCapabilities } from './permissions';

export interface PermissionGateProps {
  readonly children: ReactNode;
  /** Explicit backend capability id, e.g. `kyber.tenant.mirror.read`. */
  readonly capability?: CapabilityId | undefined;
  /** Passes when the principal holds ANY of these capabilities. */
  readonly anyCapability?: readonly CapabilityId[] | undefined;
  /** Passes when the principal holds EVERY one of these capabilities. */
  readonly allCapabilities?: readonly CapabilityId[] | undefined;
  /** A role template the backend sent, e.g. `founder_operator`. */
  readonly role?: string | undefined;
  /** Compared against the backend `max_action_class`. */
  readonly actionClass?: ActionClass | undefined;
  /** Compared against the backend `max_disclosure`. */
  readonly disclosureLevel?: number | undefined;
  readonly fallback?: ReactNode;
}

export function PermissionGate({
  children,
  capability,
  anyCapability,
  allCapabilities,
  role,
  actionClass,
  disclosureLevel,
  fallback,
}: PermissionGateProps) {
  const perms = useCapabilities();

  const denied =
    (capability !== undefined && !perms.has(capability)) ||
    (anyCapability !== undefined && !perms.hasAny(anyCapability)) ||
    (allCapabilities !== undefined && !perms.hasAll(allCapabilities)) ||
    (role !== undefined && !perms.roleTemplateIds.includes(role)) ||
    (actionClass !== undefined && !perms.canPerformAction(actionClass)) ||
    (disclosureLevel !== undefined && !perms.canDisclose(disclosureLevel));

  if (denied) return fallback ? <>{fallback}</> : null;
  return <>{children}</>;
}
