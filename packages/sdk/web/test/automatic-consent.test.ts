// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AetherSDK } from '../src';

const config = {
  apiKey: 'pk_private_test', siteId: 'shop', endpoint: 'https://intake.test',
  consentMode: 'deferred', autocapture: 'safe',
  modules: { autoDiscovery: false, performance: false, formAnalytics: false, commerceDetection: false },
} as const;
let sdk: AetherSDK;
let receipts: { body: any; headers: any }[];
let events: any[];
let status: number;
beforeEach(() => {
  localStorage.clear();
  sdk = new AetherSDK();
  receipts = [];
  events = [];
  status = 200;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const body = init?.body && JSON.parse(String(init.body));
    if (url.endsWith('/consent/records')) {
      receipts.push({ body, headers: init?.headers });
      return { ok: status < 300, status, json: async () => status === 200
        ? { data: { authoritative_receipt_ids: ['receipt'] } } : {} };
    }
    if (body?.batch) events.push(...body.batch);
    return { ok: true, status: 200, json: async () => ({ accepted: body?.batch?.length ?? 0 }) };
  }));
});
afterEach(() => {
  sdk.destroy();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it.each(['deferred', 'callback'] as const)('starts and stops safe capture on %s choices', async (consentMode) => {
  const page = vi.spyOn(sdk, 'pageView');
  sdk.init({ ...config, consentMode });
  expect(page).not.toHaveBeenCalled();
  expect(receipts).toHaveLength(0);
  sdk.consent.grant(['analytics']);
  expect(page).toHaveBeenCalledTimes(1);
  sdk.track('manual');
  await sdk.flush();
  expect(events.map(e => e.type)).toContain('track');
  expect(receipts[0].headers['X-Aether-Site']).toBe('shop');
  expect(receipts[0].body).toMatchObject({
    anonymous_id: events.find(e => e.type === 'track').anonymousId, granted: true, purposes: ['analytics'],
  });
  expect(receipts[0].body).not.toHaveProperty('user_id');
  expect(receipts[0].body).not.toHaveProperty('tenant_id');
  sdk.consent.revoke(['analytics']);
  history.pushState({}, '', '/next');
  expect(page).toHaveBeenCalledTimes(1);
  expect(await sdk.consent.sync()).toBe(true);
  expect(receipts.map(r => r.body.granted)).toEqual([true, false]);
});

it('records banner choices with automatic collection off and still accepts manual events', async () => {
  const page = vi.spyOn(sdk, 'pageView');
  sdk.init({ ...config, autocapture: 'off', consentMode: 'required' });
  document.querySelector<HTMLButtonElement>('.acb-accept')!.click();
  sdk.track('manual');
  await sdk.flush();
  expect(receipts[0].body.granted).toBe(true);
  expect(page).not.toHaveBeenCalled();
  expect(events.some(e => e.type === 'track')).toBe(true);
});

it.each([503, 204])('holds batches until confirmed and replays the same decision after HTTP %i', async (failure) => {
  status = failure;
  sdk.init(config);
  sdk.consent.grant(['analytics']);
  sdk.track('held');
  expect(await sdk.consent.sync()).toBe(false);
  await sdk.flush();
  sdk.destroy();
  expect(events).toHaveLength(0);
  expect(JSON.stringify(localStorage)).not.toContain(config.apiKey);
  const original = receipts[0].body;
  const count = receipts.length;
  sdk = new AetherSDK();
  sdk.init({ ...config, siteId: 'different' });
  expect(sdk.consent.getState().analytics).toBe(false);
  expect(receipts).toHaveLength(count);
  sdk.destroy();
  status = 200;
  sdk = new AetherSDK();
  sdk.init(config);
  await sdk.flush();
  expect(receipts).toHaveLength(count + 1);
  expect(receipts.at(-1)?.body).toEqual(original);
  expect(events.some(e => e.type === 'track')).toBe(true);
});

it('keeps rapid choices in order and discards events on withdrawal', async () => {
  sdk.init(config);
  sdk.consent.grant(['analytics']);
  sdk.track('discard');
  sdk.consent.revoke(['analytics']);
  sdk.consent.grant(['analytics']);
  await sdk.flush();
  expect(receipts.map(r => r.body.granted)).toEqual([true, false, true]);
  expect(events.some(e => e.type === 'track')).toBe(false);
});

it('resets consent for a fresh device without fabricating a withdrawal', async () => {
  sdk.init(config);
  sdk.consent.grant(['analytics']);
  await sdk.consent.sync();
  sdk.reset();
  expect(sdk.consent.getState().analytics).toBe(false);
  expect(receipts).toHaveLength(1);
  sdk.consent.grant(['analytics']);
  await sdk.consent.sync();
  expect(receipts[1].body.anonymous_id).not.toBe(receipts[0].body.anonymous_id);
});

it('drops the old journey before emitting the reset event', async () => {
  sdk.init(config);
  sdk.consent.grant(['analytics']);
  sdk.startJourney('old-journey');
  await sdk.flush();
  sdk.reset();
  await sdk.flush();
  const reset = events.find(e => e.type === 'consent' && e.anonymousId !== receipts[0].body.anonymous_id);
  expect(reset).toBeDefined();
  expect(reset.context.journey).toBeUndefined();
});

it('does not restore grants or banner choices for a different anonymous identity', async () => {
  const required = { ...config, consentMode: 'required' as const };
  sdk.init(required);
  document.querySelector<HTMLButtonElement>('.acb-accept')!.click();
  await sdk.flush();
  sdk.destroy();
  sdk.init({ ...config, siteId: 'other' });
  sdk.reset();
  sdk.destroy();
  sdk.init(required);
  expect(sdk.consent.getState().analytics).toBe(false);
  expect(document.querySelector('.acb-accept')).toBeTruthy();
});

it('reconciles another tab’s pending withdrawal before sync, flush and page hiding', async () => {
  sdk.init(config);
  sdk.consent.grant(['analytics']);
  await sdk.flush();
  const tab = new AetherSDK();
  tab.init(config);
  try {
    tab.track('pending');
    events = [];
    status = 503;
    sdk.consent.revoke(['analytics']);
    expect(await tab.consent.sync()).toBe(false);
    window.dispatchEvent(new Event('pagehide'));
    await tab.flush();
    expect(tab.consent.getState().analytics).toBe(false);
    expect(events).toEqual([]);
    status = 200;
    await tab.flush();
    expect(events.some(e => e.type === 'track')).toBe(false);
  } finally {
    tab.destroy();
  }
});

it('cannot retry a withdrawn batch after a rapid regrant', async () => {
  sdk.init({ ...config, advanced: { retry: { maxRetries: 1, baseDelay: 5 } } });
  sdk.consent.grant(['analytics']);
  await sdk.flush();
  sdk.track('in-flight');
  const original = globalThis.fetch;
  let attempts = 0;
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    if (url.endsWith('/batch') && JSON.parse(String(init.body)).batch.some((e: any) => e.type === 'track')) {
      attempts++;
      if (attempts === 1) return { status: 503, ok: false };
    }
    return original(url, init);
  });
  const pending = sdk.flush();
  await Promise.resolve();
  sdk.consent.revoke(['analytics']);
  sdk.consent.grant(['analytics']);
  await pending;
  await sdk.flush();
  expect(attempts).toBe(1);
});

it.each(['off', 'custom'] as const)('retains manual wallets and custom receipt headers with capture %s', async autocapture => {
  sdk.init({ ...config, autocapture, modules: { walletTracking: true },
    advanced: { customHeaders: { 'X-Route': 'tenant-gateway' } } });
  sdk.consent.grant(['analytics', 'web3']);
  const changed = vi.fn();
  sdk.wallet.onWalletChange(changed);
  sdk.wallet.connect('0x1234567890123456789012345678901234567890');
  await sdk.flush();
  expect(changed).toHaveBeenCalledWith([expect.objectContaining({ vm: 'evm', isConnected: true })]);
  expect(receipts[0].headers['X-Route']).toBe('tenant-gateway');
  expect(events.some(e => e.type === 'wallet')).toBe(true);
});

it('hydrates cached funnel definitions on first grant and regrant', async () => {
  const original = globalThis.fetch;
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => url.includes('/v1/config') ?
    { ok: true, json: async () => ({ funnelDefinitions: [
      { id: 'buy', name: 'Buy', steps: [{ id: 'pay', name: 'Pay', event: 'pay' }] },
    ] }) } : original(url, init));
  sdk.init({ ...config, modules: { ...config.modules, funnels: true } });
  await new Promise(resolve => setTimeout(resolve, 0));
  for (let i = 0; i < 2; i++) {
    sdk.consent.grant(['analytics']);
    sdk.funnel.tagEvent('pay');
    await sdk.flush();
    sdk.consent.revoke(['analytics']);
  }
  expect(events.filter(e => e.properties.funnelId === 'buy')).toHaveLength(2);
});

it.each(['off', 'custom', 'safe'] as const)('keeps feature reads independent of %s capture', async autocapture => {
  const original = globalThis.fetch;
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => url.endsWith('/v1/config') ?
    { ok: true, json: async () => ({ flags: [{ key: 'limit', enabled: true, value: 9 }] }) }
    : original(url, init));
  sdk.init({ ...config, autocapture, modules: { ...config.modules, featureFlags: true } });
  expect(sdk.featureFlag.getValue('missing', 5)).toBe(5);
  expect(sdk.featureFlag.isEnabled('missing')).toBe(false);
  await sdk.featureFlag.refresh();
  expect(sdk.featureFlag.getValue('limit', 5)).toBe(9);
  expect(events).toEqual([]);
  sdk.consent.grant(['analytics']);
  expect(sdk.featureFlag.isEnabled('limit')).toBe(true);
  sdk.consent.revoke(['analytics']);
  expect(sdk.featureFlag.getValue('limit', 5)).toBe(9);
  await sdk.consent.sync();
  sdk.destroy();
  sdk.init({ ...config, autocapture, siteId: 'another-install', modules: { featureFlags: true } });
  expect(sdk.featureFlag.getValue('limit', 5)).toBe(5);
});

it('uses one receipt device when both tabs open before the first decision', async () => {
  document.cookie = '_aether_aid=; Max-Age=0; path=/';
  sdk.init(config);
  const other = new AetherSDK();
  other.init(config);
  expect(other.getIdentity()?.anonymousId).not.toBe(sdk.getIdentity()?.anonymousId);
  try {
    sdk.consent.grant(['analytics']);
    await sdk.consent.sync();
    other.consent.revoke(['analytics']);
    await other.consent.sync();
    expect(receipts.map(r => r.body.granted)).toEqual([true, false]);
    expect(receipts[1].body.anonymous_id).toBe(receipts[0].body.anonymous_id);
    expect(other.getIdentity()?.anonymousId).toBe(sdk.getIdentity()?.anonymousId);
    other.destroy();
    other.init(config);
    expect(other.consent.getState().analytics).toBe(false);
  } finally {
    other.destroy();
  }
});

it('replaces a single-wallet account while retaining multiple EVM accounts', () => {
  sdk.init({ ...config, autocapture: 'off', autoResumeJourney: false,
    modules: { walletTracking: true, svmTracking: true } });
  const changed = vi.fn();
  sdk.wallet.onWalletChange(changed);
  sdk.wallet.connectSVM('first');
  sdk.wallet.connectSVM('second');
  expect(changed).toHaveBeenLastCalledWith([expect.objectContaining({ address: 'second', isPrimary: true })]);
  sdk.wallet.connect('0x1');
  sdk.wallet.connect('0x2');
  expect(changed.mock.calls.at(-1)?.[0].map((w: any) => w.address)).toEqual(['second', '0x1', '0x2']);
  sdk.wallet.disconnect();
  expect(changed).toHaveBeenLastCalledWith([]);
});
