import { useQuery, useMutation } from '@aether/ui';
import { api } from '@kyber/lib/api/endpoints';

const STALE = 30_000;

export function useTenantList(params?: { limit?: number; offset?: number; plan?: string; status?: string }) {
  return useQuery({
    key: `admin:tenants:${JSON.stringify(params ?? {})}`,
    fetcher: () => api.admin.tenants.list(params),
    staleTime: STALE,
  });
}

export function useTenantDetail(tenantId: string) {
  return useQuery({
    key: `admin:tenant:${tenantId}`,
    fetcher: () => api.admin.tenants.get(tenantId),
    staleTime: STALE,
    enabled: !!tenantId,
  });
}

export function useTenantApiKeys(tenantId: string) {
  return useQuery({
    key: `admin:tenant:${tenantId}:api-keys`,
    fetcher: () => api.admin.apiKeys.list(tenantId),
    staleTime: STALE,
    enabled: !!tenantId,
  });
}

export function useTenantBilling(tenantId: string) {
  return useQuery({
    key: `admin:tenant:${tenantId}:billing`,
    fetcher: () => api.admin.billing.info(tenantId),
    staleTime: STALE,
    enabled: !!tenantId,
  });
}

export function useTenantUsage(tenantId: string) {
  return useQuery({
    key: `admin:tenant:${tenantId}:usage`,
    fetcher: () => api.admin.billing.usage(tenantId),
    staleTime: STALE,
    enabled: !!tenantId,
  });
}

export function useTenantInvoices(tenantId: string) {
  return useQuery({
    key: `admin:tenant:${tenantId}:invoices`,
    fetcher: () => api.admin.billing.invoices(tenantId),
    staleTime: STALE,
    enabled: !!tenantId,
  });
}

export function useCreateTenant() {
  return useMutation({
    mutationFn: (tenant: { name: string; contact_email: string; plan: string }) => api.admin.tenants.create(tenant),
  });
}

/** Resolves to the new key, which the server shows only this once. */
export function useProvisionKey(tenantId: string) {
  return useMutation({
    mutationFn: (name: string) => api.admin.apiKeys.create(tenantId, { name }),
    invalidateKeys: [`admin:tenant:${tenantId}:api-keys`],
  });
}

export function useRevokeKey(tenantId: string) {
  return useMutation({
    mutationFn: (keyId: string) => api.admin.apiKeys.revoke(keyId),
    invalidateKeys: [`admin:tenant:${tenantId}:api-keys`],
  });
}

export function useDeactivateTenant(tenantId: string) {
  return useMutation({
    mutationFn: (_: void) => api.admin.tenants.deactivate(tenantId),
    invalidateKeys: [`admin:tenant:${tenantId}`],
  });
}
