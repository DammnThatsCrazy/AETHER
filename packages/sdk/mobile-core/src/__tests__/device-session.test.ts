/**
 * Workstream E, Task 8 (T05, T06): the device remembers the installation it
 * registered, keeps its offline cache per tenant, principal and installation,
 * and forgets all of it on sign-out, so a second user on the same phone sees
 * nothing from the first.
 */
import { describe, expect, it, vi } from 'vitest';

import {
  INSTALLATION_RECEIPT_KEY,
  createScopedProjectionCache,
  parseInstallationReceipt,
  projectionCacheNamespace,
  purgeDeviceSession,
  receiptFromInstallation,
  registerAndRemember,
  selectOwnInstallation,
  forgetDevice,
  readForSession,
  receiptScopedCache,
  SessionChangedError,
  SecureStoreAuthProvider,
  type InstallationRegisterInput,
  type MobileInstallation,
  type SecureStore,
} from '../index';

/** Rejects what the phone's secure store (expo-secure-store) rejects. */
function assertKey(key: string): void {
  if (!/^[\w.-]+$/.test(key)) throw new Error(`Invalid key provided to SecureStore: ${key}`);
}

function memoryStore(): SecureStore & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    get: async (key) => { assertKey(key); return data.get(key) ?? null; },
    set: async (key, value) => { assertKey(key); data.set(key, value); },
    delete: async (key) => { assertKey(key); data.delete(key); },
  };
}

/** The API as one signed-in person sees it: it lists only their installations. */
function api(principal: string, listed: MobileInstallation[], registeredId = 'inst-new') {
  const sent: Array<Record<string, unknown>> = [];
  return {
    sent,
    listInstallations: async () => listed,
    registerInstallation: async (input: InstallationRegisterInput) => {
      sent.push({ ...input });
      return {
        installation: installation({ id: input.installation_id ?? registeredId, principal_id: principal }),
        subscription: null,
      };
    },
  };
}
/** A session that does not change. */
const signedIn = () => ({ sessionEpoch: 0 });
const REGISTRATION = { platform: 'ios', bundle_id: 'com.example.aether', environment: 'production' } as const;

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
    const client = {
      listInstallations: async () => [],
      registerInstallation: async () => ({ installation: own, subscription: null }),
    };
    await registerAndRemember(client, store, signedIn(), {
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
    const client = {
      listInstallations: async () => [],
      registerInstallation: async () => { throw new Error('offline'); },
    };
    await expect(registerAndRemember(client, store, signedIn(), {
      platform: 'ios', bundle_id: 'b', environment: 'production',
    })).rejects.toThrow('offline');
    expect(store.data.size).toBe(0);
  });
});

describe('registering while the session changes', () => {
  async function pending() {
    const store = memoryStore();
    const auth = new SecureStoreAuthProvider(store);
    await auth.setAccessToken('first-token');
    let finish!: () => void;
    const client = { ...api('user-7', []) };
    const register = client.registerInstallation;
    client.registerInstallation = async (input) => {
      const result = await register(input);
      await new Promise<void>((resolve) => { finish = resolve; });
      return result;
    };
    const outcome = expect(registerAndRemember(client, store, auth, REGISTRATION))
      .rejects.toBeInstanceOf(SessionChangedError);
    await vi.waitFor(() => expect(finish).toBeDefined());
    return { store, auth, outcome, finish };
  }

  it('stores no receipt after sign-out', async () => {
    const { store, auth, outcome, finish } = await pending();
    await forgetDevice(store, auth);
    finish();
    await outcome;
    expect(store.data.size).toBe(0);
  });

  it('never replaces the next person\'s receipt', async () => {
    const { store, auth, outcome, finish } = await pending();
    await forgetDevice(store, auth);
    await auth.setAccessToken('second-token');
    await registerAndRemember(api('user-9', [], 'inst-9'), store, auth, REGISTRATION);
    finish();
    await outcome;
    expect(parseInstallationReceipt(store.data.get(INSTALLATION_RECEIPT_KEY))?.id).toBe('inst-9');
  });

  it('leaves nothing behind when sign-out runs during the receipt write', async () => {
    const store = memoryStore();
    const auth = new SecureStoreAuthProvider(store);
    await auth.setAccessToken('first-token');
    const write = store.set;
    store.set = async (key, value) => {
      if (key === INSTALLATION_RECEIPT_KEY) await forgetDevice(store, auth);
      await write(key, value);
    };
    await expect(registerAndRemember(api('user-7', []), store, auth, REGISTRATION))
      .rejects.toBeInstanceOf(SessionChangedError);
    expect(store.data.size).toBe(0);
  });

  it('does not register for someone who signed in while it was preparing', async () => {
    const store = memoryStore();
    const auth = new SecureStoreAuthProvider(store);
    await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(installation())));
    const client = api('user-9', []);
    client.listInstallations = async () => { await auth.setAccessToken('second-token'); return []; };
    await expect(registerAndRemember(client, store, auth, REGISTRATION)).rejects.toBeInstanceOf(SessionChangedError);
    expect(client.sent).toEqual([]);
  });
});

describe('registering again', () => {
  it('reuses this device\'s installation for the same person', async () => {
    const store = memoryStore();
    await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(installation())));
    const client = api('user-7', [installation()]);
    await registerAndRemember(client, store, signedIn(), REGISTRATION);
    expect(client.sent[0]!.installation_id).toBe('inst-1');
    expect(parseInstallationReceipt(store.data.get(INSTALLATION_RECEIPT_KEY))?.id).toBe('inst-1');
  });

  it('never sends another person\'s installation, and clears their cached reads first', async () => {
    const store = memoryStore();
    await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(installation())));
    await (await receiptScopedCache(store, 60_000))!.put('today', { secret: 'first user data' });
    const client = api('user-9', []);
    await registerAndRemember(client, store, signedIn(), REGISTRATION);
    expect(client.sent[0]!.installation_id).toBeUndefined();
    expect([...store.data.values()].join()).not.toContain('first user data');
    expect(parseInstallationReceipt(store.data.get(INSTALLATION_RECEIPT_KEY))?.principalId).toBe('user-9');
  });

  it('does not revive a revoked installation', async () => {
    const store = memoryStore();
    await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(installation())));
    const client = api('user-7', [installation({ revoked_at: '2026-12-01T00:00:00Z' })]);
    await registerAndRemember(client, store, signedIn(), REGISTRATION);
    expect(client.sent[0]!.installation_id).toBeUndefined();
  });
});

describe('a new session', () => {
  async function signedInDevice() {
    const store = memoryStore();
    const auth: SecureStoreAuthProvider = new SecureStoreAuthProvider(store, undefined, () => forgetDevice(store, auth));
    await auth.setAccessToken('first-token');
    await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(installation())));
    await (await receiptScopedCache(store, 60_000))!.put('today', { secret: 'first user data' });
    return { store, auth };
  }

  it('forgets the previous person before the new token is stored', async () => {
    const { store, auth } = await signedInDevice();
    await auth.setAccessToken('second-token');
    expect(await auth.getAccessToken()).toBe('second-token');
    expect(store.data.size).toBe(1);
  });

  it('keeps the device when the same session refreshes its token', async () => {
    const { store, auth } = await signedInDevice();
    await auth.setAccessToken('refreshed', { sameSession: true });
    expect(store.data.has(INSTALLATION_RECEIPT_KEY)).toBe(true);
    expect(await (await receiptScopedCache(store, 60_000))!.get('today')).not.toBeNull();
  });

  it('stores no new token when the previous person could not be forgotten', async () => {
    const { store, auth } = await signedInDevice();
    const remove = store.delete;
    store.delete = async (key) => { if (key === INSTALLATION_RECEIPT_KEY) throw new Error('locked'); return remove(key); };
    await expect(auth.setAccessToken('second-token')).rejects.toThrow('locked');
    expect(await auth.getAccessToken()).toBeNull();
  });
});

describe('a read that outlives its session', () => {
  async function device(person = 'user-7') {
    const store = memoryStore();
    const auth: SecureStoreAuthProvider = new SecureStoreAuthProvider(store, undefined, () => forgetDevice(store, auth));
    await auth.setAccessToken('first-token');
    await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(installation({ principal_id: person }))));
    return { store, auth };
  }
  const SECRET = { secret: 'first user data' };
  const held = (store: ReturnType<typeof memoryStore>) => [...store.data.values()].join();

  it('is cached for the person who asked', async () => {
    const { store, auth } = await device();
    expect(await readForSession(store, auth, 60_000, 'today', async () => SECRET)).toEqual(SECRET);
    expect((await (await receiptScopedCache(store, 60_000))!.get('today'))?.data).toEqual(SECRET);
  });

  it('is neither returned to nor stored for the next person', async () => {
    const { store, auth } = await device();
    let finish!: (value: unknown) => void;
    const read = readForSession(store, auth, 60_000, 'today', () => new Promise((resolve) => { finish = resolve; }));
    const outcome = expect(read).rejects.toBeInstanceOf(SessionChangedError);
    await vi.waitFor(() => expect(finish).toBeDefined());
    await forgetDevice(store, auth);
    await auth.setAccessToken('second-token');
    await registerAndRemember(api('user-9', []), store, auth, REGISTRATION);
    finish(SECRET);
    await outcome;
    expect(held(store)).not.toContain('first user data');
  });

  it('leaves nothing behind when sign-out runs during the cache write', async () => {
    const { store, auth } = await device();
    const write = store.set;
    let purge: Promise<void> | null = null;
    store.set = async (key, value) => {
      if (value.includes('first user data') && !purge) { purge = forgetDevice(store, auth); await purge; }
      await write(key, value);
    };
    await expect(readForSession(store, auth, 60_000, 'today', async () => SECRET)).rejects.toBeInstanceOf(SessionChangedError);
    expect(held(store)).not.toContain('first user data');
  });

  it('is shown but not cached when the same person\'s registration changed meanwhile', async () => {
    const { store, auth } = await device();
    const read = await readForSession(store, auth, 60_000, 'today', async () => {
      await store.set(INSTALLATION_RECEIPT_KEY, JSON.stringify(receiptFromInstallation(installation({ id: 'inst-2' }))));
      return SECRET;
    });
    expect(read).toEqual(SECRET);
    expect(held(store)).not.toContain('first user data');
  });
});

describe('scoped projection cache', () => {
  it('stores reads whose IDs and keys the phone\'s secure store would reject', async () => {
    const store = memoryStore();
    const cache = createScopedProjectionCache(store, {
      tenantId: 'org:1/é', principalId: 'auth0|user#7', installationId: 'inst_1%2F' }, 60_000);
    await cache.put('explain:exec/1:run 1', { a: 1 });
    await cache.put('explain:exec/1:run_1', { a: 2 });
    expect((await cache.get('explain:exec/1:run 1'))?.data).toEqual({ a: 1 });
    expect((await cache.get('explain:exec/1:run_1'))?.data).toEqual({ a: 2 });
    await cache.clear();
    expect(store.data.size).toBe(0);
  });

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
