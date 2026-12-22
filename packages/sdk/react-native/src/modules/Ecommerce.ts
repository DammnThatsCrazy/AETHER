// =============================================================================
// Aether SDK — E-COMMERCE MODULE (React Native) — Thin Native Bridge
//
// Commerce calls go through the one native module the iOS and Android bridges
// register, NativeModules.AetherNative: canonical registry types through
// observe() (product_viewed, cart_item_added, order_completed, ...) and the
// two non-registry list/cart views through track(). The native side applies
// consent gating, batching and queue bounds exactly as for every other event.
//
// Properties match the Web SDK and the native helpers (flat, `productId`), as
// certified by packages/shared/contracts/sdk-certification-v1.json.
// (An earlier version called a NativeModules.AetherEcommerce module that no
// native bridge registers, so every call was a silent no-op.)
// =============================================================================

import { NativeModules } from 'react-native';
import type { Product, CartItem, Order } from '@olympuslabs/aether-shared/ecommerce-types';

export type { Product, CartItem, Order };

type Properties = Record<string, unknown>;

function native(): { observe?: (type: string, props: Properties) => void; track?: (event: string, props: Properties) => void } | undefined {
  return NativeModules.AetherNative;
}

function observe(type: string, properties: Properties): void {
  native()?.observe?.(type, properties);
}

function track(event: string, properties: Properties): void {
  native()?.track?.(event, properties);
}

/** Flat product properties with the canonical `productId` key. */
export function productProperties(product: Product): Properties {
  const { id, ...rest } = product;
  return { ...rest, productId: id };
}

function withProductId(product: Properties): Properties {
  const { id, ...rest } = product;
  return rest.productId !== undefined || id === undefined ? { ...rest } : { ...rest, productId: id };
}

/** Flat order properties: `orderId`, `revenue` (also as `total`), currency, products. */
export function orderProperties(order: Order): Properties {
  return {
    ...order,
    total: order.revenue,
    products: order.products.map(productProperties),
  };
}

class RNEcommerceModule {
  /** Kept for source compatibility; the native SDK is configured by Aether.init(). */
  initialize(_apiKey: string, _endpoint: string): void {}

  productViewed(product: Product): void {
    observe('product_viewed', productProperties(product));
  }

  productListViewed(listId: string, products: Product[]): void {
    track('product_list_viewed', { listId, products: products.map(productProperties) });
  }

  addToCart(product: Product): void {
    observe('cart_item_added', productProperties(product));
  }

  removeFromCart(productId: string): void {
    observe('cart_item_removed', { productId });
  }

  cartViewed(): void {
    track('cart_viewed', {});
  }

  checkoutStarted(properties?: Properties): void {
    observe('checkout_started', properties ?? {});
  }

  checkoutStepCompleted(step: number, properties?: Properties): void {
    observe('checkout_step_completed', { ...(properties ?? {}), step });
  }

  orderCompleted(order: Order): void {
    observe('order_completed', orderProperties(order));
  }

  orderRefunded(orderId: string, products?: Product[]): void {
    observe('order_refunded', { orderId, products: (products ?? []).map(productProperties) });
  }

  couponApplied(coupon: string, discount?: number): void {
    observe('coupon_applied', { couponCode: coupon, discount: discount ?? 0 });
  }

  // Web-SDK-named helpers (documented in docs/reference/SDK-REACT-NATIVE.md).
  // They accept either `id` or `productId` and emit the same events.

  trackProductView(product: Properties): void {
    observe('product_viewed', withProductId(product));
  }

  trackAddToCart(item: Properties): void {
    observe('cart_item_added', withProductId(item));
  }

  trackPurchase(order: { orderId: string; total: number; currency?: string; items?: Properties[] } & Properties): void {
    const { items, ...rest } = order;
    observe('order_completed', {
      ...rest,
      ...(items ? { items: items.map(withProductId) } : {}),
    });
  }

  /** Kept for source compatibility; nothing to tear down on the JS side. */
  destroy(): void {}
}

export const RNEcommerce = new RNEcommerceModule();
export default RNEcommerce;
