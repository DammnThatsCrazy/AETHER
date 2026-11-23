# DO NOT EDIT — generated from packages/shared/contracts/semantic-core-registry.json
# Run: python scripts/generate_platform_contracts.py
"""Generated semantic core vocabulary and source bindings."""

from __future__ import annotations

SEMANTIC_CORE_CONTRACT_VERSION = "1.0.0"
SEMANTIC_FALLBACK_ACTION = "observed"

# Closed entity-kind vocabulary.
SEMANTIC_ENTITY_KINDS: tuple[str, ...] = (
    "person",
    "anonymous_visitor",
    "organization",
    "agent",
    "service",
    "device",
    "session",
    "product",
    "offer",
    "cart",
    "order",
    "payment",
    "invoice",
    "subscription",
    "campaign",
    "message",
    "page",
    "screen",
    "feature",
    "form",
    "search",
    "journey",
    "task",
    "tool",
    "wallet",
    "transaction",
    "entitlement",
    "consent",
    "support_case",
    "event",
)

# Who (or what) performed the action.
SEMANTIC_ACTOR_KINDS: tuple[str, ...] = (
    "person",
    "anonymous_visitor",
    "agent",
    "service",
    "system",
    "unknown",
)

# Closed action vocabulary.
SEMANTIC_ACTIONS: tuple[str, ...] = (
    "viewed",
    "added",
    "removed",
    "updated",
    "created",
    "started",
    "completed",
    "abandoned",
    "failed",
    "purchased",
    "paid",
    "refunded",
    "cancelled",
    "subscribed",
    "renewed",
    "signed_up",
    "logged_in",
    "logged_out",
    "identified",
    "consented",
    "searched",
    "submitted",
    "sent",
    "delivered",
    "opened",
    "clicked",
    "invoked",
    "granted",
    "revoked",
    "transferred",
    "observed",
)

# Where a fact came from.
SEMANTIC_SOURCE_TYPES: tuple[str, ...] = ("sdk", "provider", "import", "webhook", "mcp", "cli")

# Canonical semantic fields: id -> data type and sensitivity.
SEMANTIC_FIELDS: dict[str, dict[str, str]] = {
    "actor.kind": {
        "dataType": "enum",
        "sensitivity": "public"
    },
    "actor.on_behalf_of": {
        "dataType": "entity_ref",
        "sensitivity": "pii"
    },
    "actor.ref": {
        "dataType": "entity_ref",
        "sensitivity": "pii"
    },
    "context.campaign_id": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "context.country": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "context.device_id": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "context.page_url": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "context.session_id": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "context.surface": {
        "dataType": "string",
        "sensitivity": "public"
    },
    "fact.action": {
        "dataType": "enum",
        "sensitivity": "public"
    },
    "fact.binding": {
        "dataType": "enum",
        "sensitivity": "public"
    },
    "fact.id": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "fact.tenant_id": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "object.ref": {
        "dataType": "entity_ref",
        "sensitivity": "tenant_internal"
    },
    "provenance.account_id": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "provenance.provider": {
        "dataType": "string",
        "sensitivity": "public"
    },
    "provenance.registry_version": {
        "dataType": "string",
        "sensitivity": "public"
    },
    "provenance.source_event_type": {
        "dataType": "string",
        "sensitivity": "public"
    },
    "provenance.source_record_id": {
        "dataType": "string",
        "sensitivity": "tenant_internal"
    },
    "provenance.source_type": {
        "dataType": "enum",
        "sensitivity": "public"
    },
    "time.observed_at": {
        "dataType": "datetime",
        "sensitivity": "public"
    },
    "time.occurred_at": {
        "dataType": "datetime",
        "sensitivity": "public"
    },
    "value.amount": {
        "dataType": "number",
        "sensitivity": "tenant_internal"
    },
    "value.currency": {
        "dataType": "string",
        "sensitivity": "public"
    }
}

# Source event type -> action/object binding, keyed by `source:eventType`.
SEMANTIC_BINDINGS: dict[str, dict] = {
    "provider:commerce.cart.updated": {
        "action": "updated",
        "eventType": "commerce.cart.updated",
        "objectId": ("data.cart_id", "data.id"),
        "objectKind": "cart",
        "qualifyObjectId": False,
        "source": "provider",
        "valueAmount": [],
        "valueCurrency": []
    },
    "provider:commerce.customer.created": {
        "action": "created",
        "eventType": "commerce.customer.created",
        "objectId": ("data.customer_id", "data.id"),
        "objectKind": "person",
        "qualifyObjectId": True,
        "source": "provider",
        "valueAmount": [],
        "valueCurrency": []
    },
    "provider:commerce.customer.updated": {
        "action": "updated",
        "eventType": "commerce.customer.updated",
        "objectId": ("data.customer_id", "data.id"),
        "objectKind": "person",
        "qualifyObjectId": True,
        "source": "provider",
        "valueAmount": [],
        "valueCurrency": []
    },
    "provider:commerce.order.cancelled": {
        "action": "cancelled",
        "eventType": "commerce.order.cancelled",
        "objectId": ("context.commerce_order_ref", "data.order_id"),
        "objectKind": "order",
        "qualifyObjectId": False,
        "source": "provider",
        "valueAmount": [],
        "valueCurrency": []
    },
    "provider:commerce.order.created": {
        "action": "purchased",
        "eventType": "commerce.order.created",
        "objectId": ("context.commerce_order_ref", "data.order_id"),
        "objectKind": "order",
        "qualifyObjectId": False,
        "source": "provider",
        "valueAmount": ("data.totals.total.amount",),
        "valueCurrency": ("data.totals.total.currency", "data.currency")
    },
    "provider:commerce.order.paid": {
        "action": "paid",
        "eventType": "commerce.order.paid",
        "objectId": ("context.commerce_order_ref", "data.order_id"),
        "objectKind": "order",
        "qualifyObjectId": False,
        "source": "provider",
        "valueAmount": ("data.totals.total.amount",),
        "valueCurrency": ("data.totals.total.currency", "data.currency")
    },
    "provider:commerce.order.refunded": {
        "action": "refunded",
        "eventType": "commerce.order.refunded",
        "objectId": ("context.commerce_order_ref", "data.order_id"),
        "objectKind": "order",
        "qualifyObjectId": False,
        "source": "provider",
        "valueAmount": ("data.totals.total.amount",),
        "valueCurrency": ("data.totals.total.currency", "data.currency")
    },
    "provider:commerce.order.updated": {
        "action": "updated",
        "eventType": "commerce.order.updated",
        "objectId": ("context.commerce_order_ref", "data.order_id"),
        "objectKind": "order",
        "qualifyObjectId": False,
        "source": "provider",
        "valueAmount": ("data.totals.total.amount",),
        "valueCurrency": ("data.totals.total.currency", "data.currency")
    },
    "provider:commerce.product.updated": {
        "action": "updated",
        "eventType": "commerce.product.updated",
        "objectId": ("data.product_id",),
        "objectKind": "product",
        "qualifyObjectId": True,
        "source": "provider",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:agent_task_completed": {
        "action": "completed",
        "eventType": "agent_task_completed",
        "objectId": ("properties.taskId", "properties.task_id"),
        "objectKind": "task",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:agent_task_failed": {
        "action": "failed",
        "eventType": "agent_task_failed",
        "objectId": ("properties.taskId", "properties.task_id"),
        "objectKind": "task",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:agent_task_started": {
        "action": "started",
        "eventType": "agent_task_started",
        "objectId": ("properties.taskId", "properties.task_id"),
        "objectKind": "task",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:agent_tool_called": {
        "action": "invoked",
        "eventType": "agent_tool_called",
        "objectId": ("properties.toolName", "properties.tool_name", "properties.toolId"),
        "objectKind": "tool",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:cart_item_added": {
        "action": "added",
        "eventType": "cart_item_added",
        "objectId": ("properties.productId", "properties.product_id"),
        "objectKind": "product",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.price",),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:cart_item_removed": {
        "action": "removed",
        "eventType": "cart_item_removed",
        "objectId": ("properties.productId", "properties.product_id"),
        "objectKind": "product",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:checkout_started": {
        "action": "started",
        "eventType": "checkout_started",
        "objectId": ("properties.cartId", "properties.cart_id", "properties.checkoutId"),
        "objectKind": "cart",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.value", "properties.total"),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:consent": {
        "action": "consented",
        "eventType": "consent",
        "objectId": ("properties.purpose", "properties.consentId"),
        "objectKind": "consent",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:conversion": {
        "action": "completed",
        "eventType": "conversion",
        "objectId": ("properties.conversionType", "properties.name"),
        "objectKind": "event",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.value", "properties.revenue"),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:email_clicked": {
        "action": "clicked",
        "eventType": "email_clicked",
        "objectId": ("properties.messageId", "properties.message_id"),
        "objectKind": "message",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:email_opened": {
        "action": "opened",
        "eventType": "email_opened",
        "objectId": ("properties.messageId", "properties.message_id"),
        "objectKind": "message",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:entitlement_granted": {
        "action": "granted",
        "eventType": "entitlement_granted",
        "objectId": ("properties.entitlementId", "properties.entitlement_id"),
        "objectKind": "entitlement",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:entitlement_revoked": {
        "action": "revoked",
        "eventType": "entitlement_revoked",
        "objectId": ("properties.entitlementId", "properties.entitlement_id"),
        "objectKind": "entitlement",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:feature_completed": {
        "action": "completed",
        "eventType": "feature_completed",
        "objectId": ("properties.featureId", "properties.feature_id"),
        "objectKind": "feature",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:feature_started": {
        "action": "started",
        "eventType": "feature_started",
        "objectId": ("properties.featureId", "properties.feature_id"),
        "objectKind": "feature",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:form_abandoned": {
        "action": "abandoned",
        "eventType": "form_abandoned",
        "objectId": ("properties.formId", "properties.form_id", "properties.name"),
        "objectKind": "form",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:form_submitted": {
        "action": "submitted",
        "eventType": "form_submitted",
        "objectId": ("properties.formId", "properties.form_id", "properties.name"),
        "objectKind": "form",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:identify": {
        "action": "identified",
        "eventType": "identify",
        "objectId": ("userId",),
        "objectKind": "person",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:journey_abandoned": {
        "action": "abandoned",
        "eventType": "journey_abandoned",
        "objectId": ("properties.journeyId", "properties.journey_id"),
        "objectKind": "journey",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:journey_completed": {
        "action": "completed",
        "eventType": "journey_completed",
        "objectId": ("properties.journeyId", "properties.journey_id"),
        "objectKind": "journey",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:journey_started": {
        "action": "started",
        "eventType": "journey_started",
        "objectId": ("properties.journeyId", "properties.journey_id"),
        "objectKind": "journey",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:login_succeeded": {
        "action": "logged_in",
        "eventType": "login_succeeded",
        "objectId": ("userId",),
        "objectKind": "person",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:logout_observed": {
        "action": "logged_out",
        "eventType": "logout_observed",
        "objectId": ("userId",),
        "objectKind": "person",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:notification_opened": {
        "action": "opened",
        "eventType": "notification_opened",
        "objectId": ("properties.notificationId", "properties.messageId"),
        "objectKind": "message",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:offer_exposed": {
        "action": "viewed",
        "eventType": "offer_exposed",
        "objectId": ("properties.offerId", "properties.offer_id"),
        "objectKind": "offer",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:order_cancelled": {
        "action": "cancelled",
        "eventType": "order_cancelled",
        "objectId": ("properties.commerceOrderRef", "properties.orderId", "properties.order_id"),
        "objectKind": "order",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:order_completed": {
        "action": "purchased",
        "eventType": "order_completed",
        "objectId": ("properties.commerceOrderRef", "properties.orderId", "properties.order_id"),
        "objectKind": "order",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.revenue", "properties.total", "properties.value"),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:order_refunded": {
        "action": "refunded",
        "eventType": "order_refunded",
        "objectId": ("properties.commerceOrderRef", "properties.orderId", "properties.order_id"),
        "objectKind": "order",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.amount", "properties.refund", "properties.value"),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:page": {
        "action": "viewed",
        "eventType": "page",
        "objectId": ("properties.url", "context.page.url", "properties.path", "properties.name"),
        "objectKind": "page",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:payment_completed": {
        "action": "paid",
        "eventType": "payment_completed",
        "objectId": ("properties.paymentId", "properties.payment_id"),
        "objectKind": "payment",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.amount", "properties.value"),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:payment_failed": {
        "action": "failed",
        "eventType": "payment_failed",
        "objectId": ("properties.paymentId", "properties.payment_id"),
        "objectKind": "payment",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:product_viewed": {
        "action": "viewed",
        "eventType": "product_viewed",
        "objectId": ("properties.productId", "properties.product_id"),
        "objectKind": "product",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.price",),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:reward_delivered": {
        "action": "delivered",
        "eventType": "reward_delivered",
        "objectId": ("properties.rewardId", "properties.reward_id"),
        "objectKind": "entitlement",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.amount", "properties.value"),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:screen": {
        "action": "viewed",
        "eventType": "screen",
        "objectId": ("properties.screen", "properties.name", "properties.screen_name", "properties.screenName"),
        "objectKind": "screen",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:signup_completed": {
        "action": "signed_up",
        "eventType": "signup_completed",
        "objectId": ("userId",),
        "objectKind": "person",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:subscription_cancelled": {
        "action": "cancelled",
        "eventType": "subscription_cancelled",
        "objectId": ("properties.subscriptionId", "properties.subscription_id"),
        "objectKind": "subscription",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    },
    "sdk:subscription_renewed": {
        "action": "renewed",
        "eventType": "subscription_renewed",
        "objectId": ("properties.subscriptionId", "properties.subscription_id"),
        "objectKind": "subscription",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.amount", "properties.value"),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:subscription_started": {
        "action": "subscribed",
        "eventType": "subscription_started",
        "objectId": ("properties.subscriptionId", "properties.subscription_id", "properties.plan"),
        "objectKind": "subscription",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": ("properties.amount", "properties.value"),
        "valueCurrency": ("properties.currency",)
    },
    "sdk:support_case_created": {
        "action": "created",
        "eventType": "support_case_created",
        "objectId": ("properties.caseId", "properties.case_id"),
        "objectKind": "support_case",
        "qualifyObjectId": False,
        "source": "sdk",
        "valueAmount": [],
        "valueCurrency": []
    }
}

__all__ = [
    "SEMANTIC_ACTIONS",
    "SEMANTIC_ACTOR_KINDS",
    "SEMANTIC_BINDINGS",
    "SEMANTIC_CORE_CONTRACT_VERSION",
    "SEMANTIC_ENTITY_KINDS",
    "SEMANTIC_FALLBACK_ACTION",
    "SEMANTIC_FIELDS",
    "SEMANTIC_SOURCE_TYPES",
]
