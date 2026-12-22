// U5 certification: React Native calls reach the native SDK as the same
// canonical events and properties every SDK emits for the shared script in
// packages/shared/contracts/sdk-certification-v1.json. Screen views go to the
// native screenView (which adds the `screen` property, certified natively);
// commerce goes through native observe() with flat `productId` properties.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { readFileSync } from 'node:fs';

const { nativeMethods } = vi.hoisted(() => ({
  nativeMethods: {
    initialize: vi.fn(),
    track: vi.fn(),
    observe: vi.fn(),
    screenView: vi.fn(),
    reset: vi.fn(),
    getQueueDepth: vi.fn(async () => 0),
  },
}));

vi.mock('react-native', () => ({
  NativeModules: { AetherNative: nativeMethods },
  NativeEventEmitter: class {
    addListener = vi.fn(() => ({ remove: vi.fn() }));
  },
  Platform: { OS: 'ios', Version: '17.0' },
  Dimensions: { get: vi.fn(() => ({ width: 390, height: 844 })) },
}));

import Aether from '../bridge';
import { RNEcommerce } from '../modules/Ecommerce';

type Step = {
  call: string;
  args: Record<string, any>;
  expected: { type: string; properties: Record<string, unknown> };
};

const vector = JSON.parse(
  readFileSync(new URL('../../../../shared/contracts/sdk-certification-v1.json', import.meta.url), 'utf8'),
) as { steps: Step[] };

describe('React Native — shared certification script (U5)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('forwards every commerce step to native observe() as the certified event', () => {
    for (const step of vector.steps) {
      const { call, args, expected } = step;
      if (call === 'identify') continue;
      if (call === 'screen') {
        Aether.screenView(args.name);
        expect(nativeMethods.screenView).toHaveBeenLastCalledWith(args.name, {});
        continue;
      }
      if (call === 'productView') {
        const { productId, ...rest } = args.product;
        RNEcommerce.productViewed({ id: productId, ...rest });
      } else if (call === 'addToCart') {
        const { productId, ...rest } = args.item;
        RNEcommerce.addToCart({ id: productId, ...rest });
      } else if (call === 'purchase') {
        RNEcommerce.orderCompleted({ orderId: args.orderId, revenue: args.total, currency: args.currency, products: [] });
      } else {
        throw new Error(`unknown certification call ${call}`);
      }
      const [type, properties] = nativeMethods.observe.mock.calls.at(-1)!;
      expect(type).toBe(expected.type);
      expect(properties).toMatchObject(expected.properties);
    }
  });

  it('never targets a native module the bridges do not register', () => {
    RNEcommerce.productViewed({ id: 'p-1', name: 'Mug', price: 1 });
    RNEcommerce.cartViewed();
    expect(nativeMethods.observe).toHaveBeenCalledWith('product_viewed', { productId: 'p-1', name: 'Mug', price: 1 });
    expect(nativeMethods.track).toHaveBeenCalledWith('cart_viewed', {});
  });
});

describe('React Native — documented Web-named commerce helpers', () => {
  beforeEach(() => vi.clearAllMocks());

  it('trackProductView / trackAddToCart / trackPurchase emit the canonical events', () => {
    RNEcommerce.trackProductView({ id: 'sku-001', name: 'Widget Pro', price: 29.99 });
    expect(nativeMethods.observe).toHaveBeenLastCalledWith('product_viewed', { productId: 'sku-001', name: 'Widget Pro', price: 29.99 });
    RNEcommerce.trackAddToCart({ productId: 'sku-001', quantity: 2, price: 29.99 });
    expect(nativeMethods.observe).toHaveBeenLastCalledWith('cart_item_added', { productId: 'sku-001', quantity: 2, price: 29.99 });
    RNEcommerce.trackPurchase({ orderId: 'order-456', total: 29.99, currency: 'USD', items: [{ productId: 'sku-001', quantity: 1 }] });
    expect(nativeMethods.observe).toHaveBeenLastCalledWith('order_completed', {
      orderId: 'order-456', total: 29.99, currency: 'USD', items: [{ productId: 'sku-001', quantity: 1 }],
    });
  });
});
