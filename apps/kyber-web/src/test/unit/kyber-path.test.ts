import { afterEach, describe, expect, it } from 'vitest';
import { queryCache } from '@aether/ui';
import { OpenTenantRequiredError, kyberPath, setOpenTenant } from '@kyber/lib/api/rest/kyber-path';

const LATER = new Date(Date.now() + 60_000).toISOString();

describe('kyberPath', () => {
  afterEach(() => setOpenTenant(null));

  it('leaves the routes a Kyber sign-in is admitted to alone', () => {
    for (const path of ['/v1/kyber/ops/commands', '/v1/admin/kyber/tenants?limit=1', '/healthz']) {
      expect(kyberPath('GET', path)).toBe(path);
    }
  });

  it('asks platform-wide questions of the platform, with or without a tenant open', () => {
    expect(kyberPath('GET', '/v1/diagnostics/health')).toBe('/v1/kyber/platform/read/diagnostics/health');
    setOpenTenant({ tenant_id: 'acme', expires_at: LATER });
    expect(kyberPath('GET', '/v1/diagnostics/errors?limit=5')).toBe('/v1/kyber/platform/read/diagnostics/errors?limit=5');
    expect(kyberPath('GET', '/v1/diagnostics/sdk/health')).toBe('/v1/kyber/tenants/acme/read/diagnostics/sdk/health');
  });

  it('asks everything else of the open tenant', () => {
    setOpenTenant({ tenant_id: 'ac/me', expires_at: LATER });
    expect(kyberPath('GET', '/v1/entities?limit=5')).toBe('/v1/kyber/tenants/ac%2Fme/read/entities?limit=5');
    expect(kyberPath('POST', '/v1/noesis/query')).toBe('/v1/kyber/tenants/ac%2Fme/ask/noesis/query');
    expect(kyberPath('POST', '/v1/campaigns/c1/graph')).toBe('/v1/kyber/tenants/ac%2Fme/ask/campaigns/c1/graph');
    expect(kyberPath('POST', '/v1/journeys/j1/rebuild')).toBe('/v1/kyber/tenants/ac%2Fme/journeys/j1/rebuild');
  });

  it('refuses before sending anything when no tenant is open, or its time is up', () => {
    expect(() => kyberPath('GET', '/v1/entities')).toThrow(OpenTenantRequiredError);
    setOpenTenant({ tenant_id: 'acme', expires_at: new Date(Date.now() - 1).toISOString() });
    expect(() => kyberPath('GET', '/v1/entities')).toThrow('Open a tenant first');
  });

  it('has the new tenant open before a mounted page is told to ask again', () => {
    setOpenTenant({ tenant_id: 'acme', expires_at: LATER });
    const asked: string[] = [];
    const stop = queryCache.subscribe('entities', () => asked.push(kyberPath('GET', '/v1/entities')));
    setOpenTenant({ tenant_id: 'globex', expires_at: LATER });
    stop();
    expect(asked).toEqual(['/v1/kyber/tenants/globex/read/entities']);
  });

  it('forgets one tenant’s answers when another is opened, and only then', () => {
    setOpenTenant({ tenant_id: 'acme', expires_at: LATER });
    queryCache.set('entities', ['acme’s'], queryCache.generation);
    setOpenTenant({ tenant_id: 'acme', expires_at: null });
    expect(queryCache.get('entities')).not.toBeNull();
    setOpenTenant({ tenant_id: 'globex', expires_at: LATER });
    expect(queryCache.get('entities')).toBeNull();
  });
});
