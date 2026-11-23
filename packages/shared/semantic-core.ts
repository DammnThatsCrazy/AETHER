/**
 * DO NOT EDIT — generated from packages/shared/contracts/semantic-core-registry.json
 * Run: python scripts/generate_platform_contracts.py
 */

export const semanticCoreContractVersion = '1.0.0' as const;
export const semanticFallbackAction = 'observed' as const;

/** Closed entity-kind vocabulary. */
export const semanticEntityKinds = [
  'person',
  'anonymous_visitor',
  'organization',
  'agent',
  'service',
  'device',
  'session',
  'product',
  'offer',
  'cart',
  'order',
  'payment',
  'invoice',
  'subscription',
  'campaign',
  'message',
  'page',
  'screen',
  'feature',
  'form',
  'search',
  'journey',
  'task',
  'tool',
  'wallet',
  'transaction',
  'entitlement',
  'consent',
  'support_case',
  'event',
] as const;
export type SemanticEntityKind = typeof semanticEntityKinds[number];

/** Who (or what) performed the action. */
export const semanticActorKinds = [
  'person',
  'anonymous_visitor',
  'agent',
  'service',
  'system',
  'unknown',
] as const;
export type SemanticActorKind = typeof semanticActorKinds[number];

/** Closed action vocabulary. */
export const semanticActions = [
  'viewed',
  'added',
  'removed',
  'updated',
  'created',
  'started',
  'completed',
  'abandoned',
  'failed',
  'purchased',
  'paid',
  'refunded',
  'cancelled',
  'subscribed',
  'renewed',
  'signed_up',
  'logged_in',
  'logged_out',
  'identified',
  'consented',
  'searched',
  'submitted',
  'sent',
  'delivered',
  'opened',
  'clicked',
  'invoked',
  'granted',
  'revoked',
  'transferred',
  'observed',
] as const;
export type SemanticAction = typeof semanticActions[number];

/** Where a fact came from. */
export const semanticSourceTypes = ['sdk', 'provider', 'import', 'webhook', 'mcp', 'cli'] as const;
export type SemanticSourceType = typeof semanticSourceTypes[number];

/** Canonical semantic field ids. */
export const semanticFieldIds = [
  'actor.kind',
  'actor.on_behalf_of',
  'actor.ref',
  'context.campaign_id',
  'context.country',
  'context.device_id',
  'context.page_url',
  'context.session_id',
  'context.surface',
  'fact.action',
  'fact.binding',
  'fact.id',
  'fact.tenant_id',
  'object.ref',
  'provenance.account_id',
  'provenance.provider',
  'provenance.registry_version',
  'provenance.source_event_type',
  'provenance.source_record_id',
  'provenance.source_type',
  'time.observed_at',
  'time.occurred_at',
  'value.amount',
  'value.currency',
] as const;
export type SemanticFieldId = typeof semanticFieldIds[number];

/** Canonical entity reference (Python twin: shared/semantic/fact.py). */
export interface SemanticEntityRef {
  kind: SemanticEntityKind;
  id: string;
  label?: string | null;
}

export interface SemanticActor {
  kind: SemanticActorKind;
  ref?: SemanticEntityRef | null;
  onBehalfOf?: SemanticEntityRef | null;
}

export interface SemanticValue {
  amount: string;
  currency: string;
}

export interface SemanticTime {
  occurredAt: string;
  observedAt: string;
}

export interface SemanticProvenance {
  sourceType: SemanticSourceType;
  sourceRecordId: string;
  sourceEventType: string;
  provider?: string | null;
  accountId?: string | null;
}

/** One canonical fact (Python twin: shared/semantic/fact.py::SemanticFact). */
export interface SemanticFact {
  factId: string;
  tenantId: string;
  action: SemanticAction;
  binding: 'registry' | 'fallback';
  actor: SemanticActor;
  object: SemanticEntityRef;
  value?: SemanticValue | null;
  time: SemanticTime;
  context: Record<string, string>;
  provenance: SemanticProvenance;
  registryVersion: string;
}

/** Source event type → action/object binding. */
export const semanticBindings = [
  {
    action: 'updated',
    eventType: 'commerce.cart.updated',
    id: 'provider:commerce.cart.updated',
    objectId: ['data.cart_id', 'data.id'],
    objectKind: 'cart',
    qualifyObjectId: false,
    source: 'provider',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'created',
    eventType: 'commerce.customer.created',
    id: 'provider:commerce.customer.created',
    objectId: ['data.customer_id', 'data.id'],
    objectKind: 'person',
    qualifyObjectId: true,
    source: 'provider',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'updated',
    eventType: 'commerce.customer.updated',
    id: 'provider:commerce.customer.updated',
    objectId: ['data.customer_id', 'data.id'],
    objectKind: 'person',
    qualifyObjectId: true,
    source: 'provider',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'cancelled',
    eventType: 'commerce.order.cancelled',
    id: 'provider:commerce.order.cancelled',
    objectId: ['context.commerce_order_ref', 'data.order_id'],
    objectKind: 'order',
    qualifyObjectId: false,
    source: 'provider',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'purchased',
    eventType: 'commerce.order.created',
    id: 'provider:commerce.order.created',
    objectId: ['context.commerce_order_ref', 'data.order_id'],
    objectKind: 'order',
    qualifyObjectId: false,
    source: 'provider',
    valueAmount: ['data.totals.total.amount'],
    valueCurrency: ['data.totals.total.currency', 'data.currency']
  },
  {
    action: 'paid',
    eventType: 'commerce.order.paid',
    id: 'provider:commerce.order.paid',
    objectId: ['context.commerce_order_ref', 'data.order_id'],
    objectKind: 'order',
    qualifyObjectId: false,
    source: 'provider',
    valueAmount: ['data.totals.total.amount'],
    valueCurrency: ['data.totals.total.currency', 'data.currency']
  },
  {
    action: 'refunded',
    eventType: 'commerce.order.refunded',
    id: 'provider:commerce.order.refunded',
    objectId: ['context.commerce_order_ref', 'data.order_id'],
    objectKind: 'order',
    qualifyObjectId: false,
    source: 'provider',
    valueAmount: ['data.totals.total.amount'],
    valueCurrency: ['data.totals.total.currency', 'data.currency']
  },
  {
    action: 'updated',
    eventType: 'commerce.order.updated',
    id: 'provider:commerce.order.updated',
    objectId: ['context.commerce_order_ref', 'data.order_id'],
    objectKind: 'order',
    qualifyObjectId: false,
    source: 'provider',
    valueAmount: ['data.totals.total.amount'],
    valueCurrency: ['data.totals.total.currency', 'data.currency']
  },
  {
    action: 'updated',
    eventType: 'commerce.product.updated',
    id: 'provider:commerce.product.updated',
    objectId: ['data.product_id'],
    objectKind: 'product',
    qualifyObjectId: true,
    source: 'provider',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'completed',
    eventType: 'agent_task_completed',
    id: 'sdk:agent_task_completed',
    objectId: ['properties.taskId', 'properties.task_id'],
    objectKind: 'task',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'failed',
    eventType: 'agent_task_failed',
    id: 'sdk:agent_task_failed',
    objectId: ['properties.taskId', 'properties.task_id'],
    objectKind: 'task',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'started',
    eventType: 'agent_task_started',
    id: 'sdk:agent_task_started',
    objectId: ['properties.taskId', 'properties.task_id'],
    objectKind: 'task',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'invoked',
    eventType: 'agent_tool_called',
    id: 'sdk:agent_tool_called',
    objectId: ['properties.toolName', 'properties.tool_name', 'properties.toolId'],
    objectKind: 'tool',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'added',
    eventType: 'cart_item_added',
    id: 'sdk:cart_item_added',
    objectId: ['properties.productId', 'properties.product_id'],
    objectKind: 'product',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.price'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'removed',
    eventType: 'cart_item_removed',
    id: 'sdk:cart_item_removed',
    objectId: ['properties.productId', 'properties.product_id'],
    objectKind: 'product',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'started',
    eventType: 'checkout_started',
    id: 'sdk:checkout_started',
    objectId: ['properties.cartId', 'properties.cart_id', 'properties.checkoutId'],
    objectKind: 'cart',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.value', 'properties.total'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'consented',
    eventType: 'consent',
    id: 'sdk:consent',
    objectId: ['properties.purpose', 'properties.consentId'],
    objectKind: 'consent',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'completed',
    eventType: 'conversion',
    id: 'sdk:conversion',
    objectId: ['properties.conversionType', 'properties.name'],
    objectKind: 'event',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.value', 'properties.revenue'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'clicked',
    eventType: 'email_clicked',
    id: 'sdk:email_clicked',
    objectId: ['properties.messageId', 'properties.message_id'],
    objectKind: 'message',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'opened',
    eventType: 'email_opened',
    id: 'sdk:email_opened',
    objectId: ['properties.messageId', 'properties.message_id'],
    objectKind: 'message',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'granted',
    eventType: 'entitlement_granted',
    id: 'sdk:entitlement_granted',
    objectId: ['properties.entitlementId', 'properties.entitlement_id'],
    objectKind: 'entitlement',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'revoked',
    eventType: 'entitlement_revoked',
    id: 'sdk:entitlement_revoked',
    objectId: ['properties.entitlementId', 'properties.entitlement_id'],
    objectKind: 'entitlement',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'completed',
    eventType: 'feature_completed',
    id: 'sdk:feature_completed',
    objectId: ['properties.featureId', 'properties.feature_id'],
    objectKind: 'feature',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'started',
    eventType: 'feature_started',
    id: 'sdk:feature_started',
    objectId: ['properties.featureId', 'properties.feature_id'],
    objectKind: 'feature',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'abandoned',
    eventType: 'form_abandoned',
    id: 'sdk:form_abandoned',
    objectId: ['properties.formId', 'properties.form_id', 'properties.name'],
    objectKind: 'form',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'submitted',
    eventType: 'form_submitted',
    id: 'sdk:form_submitted',
    objectId: ['properties.formId', 'properties.form_id', 'properties.name'],
    objectKind: 'form',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'identified',
    eventType: 'identify',
    id: 'sdk:identify',
    objectId: ['userId'],
    objectKind: 'person',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'abandoned',
    eventType: 'journey_abandoned',
    id: 'sdk:journey_abandoned',
    objectId: ['properties.journeyId', 'properties.journey_id'],
    objectKind: 'journey',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'completed',
    eventType: 'journey_completed',
    id: 'sdk:journey_completed',
    objectId: ['properties.journeyId', 'properties.journey_id'],
    objectKind: 'journey',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'started',
    eventType: 'journey_started',
    id: 'sdk:journey_started',
    objectId: ['properties.journeyId', 'properties.journey_id'],
    objectKind: 'journey',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'logged_in',
    eventType: 'login_succeeded',
    id: 'sdk:login_succeeded',
    objectId: ['userId'],
    objectKind: 'person',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'logged_out',
    eventType: 'logout_observed',
    id: 'sdk:logout_observed',
    objectId: ['userId'],
    objectKind: 'person',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'opened',
    eventType: 'notification_opened',
    id: 'sdk:notification_opened',
    objectId: ['properties.notificationId', 'properties.messageId'],
    objectKind: 'message',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'viewed',
    eventType: 'offer_exposed',
    id: 'sdk:offer_exposed',
    objectId: ['properties.offerId', 'properties.offer_id'],
    objectKind: 'offer',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'cancelled',
    eventType: 'order_cancelled',
    id: 'sdk:order_cancelled',
    objectId: ['properties.commerceOrderRef', 'properties.orderId', 'properties.order_id'],
    objectKind: 'order',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'purchased',
    eventType: 'order_completed',
    id: 'sdk:order_completed',
    objectId: ['properties.commerceOrderRef', 'properties.orderId', 'properties.order_id'],
    objectKind: 'order',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.revenue', 'properties.total', 'properties.value'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'refunded',
    eventType: 'order_refunded',
    id: 'sdk:order_refunded',
    objectId: ['properties.commerceOrderRef', 'properties.orderId', 'properties.order_id'],
    objectKind: 'order',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.amount', 'properties.refund', 'properties.value'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'viewed',
    eventType: 'page',
    id: 'sdk:page',
    objectId: ['properties.url', 'context.page.url', 'properties.path', 'properties.name'],
    objectKind: 'page',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'paid',
    eventType: 'payment_completed',
    id: 'sdk:payment_completed',
    objectId: ['properties.paymentId', 'properties.payment_id'],
    objectKind: 'payment',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.amount', 'properties.value'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'failed',
    eventType: 'payment_failed',
    id: 'sdk:payment_failed',
    objectId: ['properties.paymentId', 'properties.payment_id'],
    objectKind: 'payment',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'viewed',
    eventType: 'product_viewed',
    id: 'sdk:product_viewed',
    objectId: ['properties.productId', 'properties.product_id'],
    objectKind: 'product',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.price'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'delivered',
    eventType: 'reward_delivered',
    id: 'sdk:reward_delivered',
    objectId: ['properties.rewardId', 'properties.reward_id'],
    objectKind: 'entitlement',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.amount', 'properties.value'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'viewed',
    eventType: 'screen',
    id: 'sdk:screen',
    objectId: ['properties.screen', 'properties.name', 'properties.screen_name', 'properties.screenName'],
    objectKind: 'screen',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'signed_up',
    eventType: 'signup_completed',
    id: 'sdk:signup_completed',
    objectId: ['userId'],
    objectKind: 'person',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'cancelled',
    eventType: 'subscription_cancelled',
    id: 'sdk:subscription_cancelled',
    objectId: ['properties.subscriptionId', 'properties.subscription_id'],
    objectKind: 'subscription',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  },
  {
    action: 'renewed',
    eventType: 'subscription_renewed',
    id: 'sdk:subscription_renewed',
    objectId: ['properties.subscriptionId', 'properties.subscription_id'],
    objectKind: 'subscription',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.amount', 'properties.value'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'subscribed',
    eventType: 'subscription_started',
    id: 'sdk:subscription_started',
    objectId: ['properties.subscriptionId', 'properties.subscription_id', 'properties.plan'],
    objectKind: 'subscription',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: ['properties.amount', 'properties.value'],
    valueCurrency: ['properties.currency']
  },
  {
    action: 'created',
    eventType: 'support_case_created',
    id: 'sdk:support_case_created',
    objectId: ['properties.caseId', 'properties.case_id'],
    objectKind: 'support_case',
    qualifyObjectId: false,
    source: 'sdk',
    valueAmount: [],
    valueCurrency: []
  }
] as const;
