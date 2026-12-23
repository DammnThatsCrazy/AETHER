import type { ReactNode } from 'react';
import { EmptyState } from '@aether/ui';
import { useSelectedTenant } from '@kyber/features/tenant-switcher/selected-tenant';

/** Draws a page for the tenant chosen in the top bar, afresh for each one, or asks for a choice. */
export function ForTenant({ children }: { readonly children: (tenantId: string) => ReactNode }) {
  const [tenantId] = useSelectedTenant();
  if (!tenantId) {
    return <EmptyState title="Choose a tenant" description="These records belong to one tenant. Choose it in the top bar." />;
  }
  return <div key={tenantId}>{children(tenantId)}</div>;
}
