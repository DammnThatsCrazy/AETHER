/**
 * Workstream E, Task 8 (T05, T06): the device remembers the installation it
 * registered, keeps its offline cache per tenant, principal and installation,
 * and forgets all of it on sign-out, so a second user on the same phone sees
 * nothing from the first.
 */
import { describe, expect, it } from 'vitest';

import {
  INSTALLATION_RECEIPT_KEY,
  createScopedProjectionCache,
  parseInstallationReceipt,
  projectionCacheNamespace,
  purgeDeviceSession,
  receiptFromInstallation,
  registerAndRemember,
  selectOwnInstallation,
  type MobileInstallation,
  type SecureStore,
} from '../index';

function memoryStore(): SecureStore & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    get: async (key) => data.get(key) ?? null,
    set: async (key, value) => { data.set(key, value); },
    delete: async (key) => { data.delete(key); },
  };
}

function installation(over: Partial<MobileInstallation> & Record<string, unknown> = {}): MobileInstallation {
  return {
    id: 'inst-1',
    principal_id: 'user-7',
    tenant_scope: 't:tenant-a',
    app_kind: 'aether',
    platform: 'ios',
    bundle_id: 'com.example.aether',
    environment: 'production',
    trust_state: 'registered',
    revoked_at: null,
    ...over,
  } as unknown as MobileInstallation;
}

const SCOPE_A = { tenantId: 'tenant-a', principalId: 'user-7', installationId: 'inst-1' };
const SCOPE_B = { tenantId: 'tenant-a', principalId: 'user-9', installationId: 'inst-2' };

describe('registration receipt', () => {
  it('builds a receipt from the registered installation', () => {
    expect(receiptFromInstallation(installation())).toEqual({
      id: 'inst-1', principalId: 'user-7', tenantId: 'tenant-a', platform: 'ios',
    });
  });

  it('registration stores a receipt the selector then uses', async () => {
    const store = memoryStore();
    const own = installation();
    const other = installation({ id: 'inst-other', device_name: 'second phone' });
    const client = { registerInstallation: async () => ({ installation: own, subscription: null }) };
    await registerAndRemember(client, store, {
      platform: 'ios', bundle_id: 'com.example.aether', environment: 'production',
    });
    const receipt = parseInstallationReceipt(store.data.get(INSTALLATION_RECEIPT_KEY));
    expect(receipt?.id).toBe('inst-1');
    // Two active installations would be ambiguous without the receipt.
    expect(selectOwnInstallation([own, other], { appKind: 'aether', environment: 'production' })).toBeNull();
    expect(selectOwnInstallation([other, own], { appKind: 'aether', environment: 'production', receipt })?.id)
      .toBe('inst-1');
  });

  it('a failed registration stores nothing', async () => {
    const store = memoryStore();
    const client = { registerInstallation: async () => { throw new Error('offline'); } };
    await expect(registerAndRemember(client, store, {
      platform: 'ios', bundle_id: 'b', environment: 'production',
    })).rejects.toThrow('offline');
    expect(store.data.size).toBe(0);
  });
});

describe('scoped projection cache', () => {
  it('the namespace includes tenant, principal and installation', () => {
    const ns = projectionCacheNamespace(SCOPE_A);
    expect(ns).toContain('tenant-a');
    expect(ns).toContain('user-7');
    expect(ns).toContain('inst-1');
    expect(projectionCacheNamespace(SCOPE_B)).not.toBe(ns);
  });

  it('separator characters in IDs cannot make two scopes collide', () => {
    expect(projectionCacheNamespace({ tenantId: 'a.b', principalId: 'c', installationId: 'd' }))
      .not.toBe(projectionCacheNamespace({ tenantId: 'a', principalId: 'b.c', installationId: 'd' }));
  });

  it('a second user sees nothing from the first', async () => {
    const store = memoryStore();
    const first = createScopedProjectionCache(store, SCOPE_A, 60_000);
    await first.put('today', { secret: 'first user data' });
    const second = createScopedProjectionCache(store, SCOPE_B, 60_000);
    expect(await second.get('today')).toBeNull();
    expect(await second.get('today', { online: false })).toBeNull();
  });
});

describe('sign-out purge', () => {
  it('purges the cache, the receipt and the session token', async () => {
    const store = memoryStore();
    const cache = createScopedProjectionCache(store, SCOPE_A, 60_000);
    await cache.put('today', { secret: 'x' });
    await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(installation())));
    const cleared: string[] = [];
    await purgeDeviceSession(store, {
      caches: [cache],
      auth: { clear: async () => { cleared.push('auth'); } },
    });
    expect(await cache.get('today', { online: false })).toBeNull();
    expect(store.data.has(INSTALLATION_RECEIPT_KEY)).toBe(false);
    expect(cleared).toEqual(['auth']);
    expect([...store.data.values()].join()).not.toContain('secret');
  });

  it('one failing step does not stop the rest of the purge', async () => {
    const store = memoryStore();
    await store.set(INSTALLATION_RECEIPT_KEY, '{}');
    const failing = { clear: async () => { throw new Error('locked'); } };
    await expect(purgeDeviceSession(store, {
      caches: [failing as never],
      auth: { clear: async () => {} },
    })).rejects.toThrow();
    expect(store.data.has(INSTALLATION_RECEIPT_KEY)).toBe(false);
  });
});
