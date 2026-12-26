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
