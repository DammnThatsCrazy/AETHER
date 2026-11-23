<!-- DO NOT EDIT — generated from packages/shared/contracts/semantic-core-registry.json -->
<!-- Run: python scripts/generate_platform_contracts.py -->

# Semantic Core

Contract version: `1.0.0`

Canonical semantic core: every fact Aether records, whatever its source, is one SemanticFact — an actor performed an action on an object, with a value, at a time, in a context, with provenance. Entity kinds, actor kinds, actions and fields are closed vocabularies; bindings map a source event type to an action and object kind and name the source paths that carry the object id and value. A source event with no binding still becomes a fact with action `observed` and binding `fallback`, so coverage is visible rather than silent. Bindings never grant rights, resolve identity or write the graph: they only describe meaning.

## Entity kinds

| Kind | Meaning |
|---|---|
| `person` | A known human (resolved user or customer). |
| `anonymous_visitor` | An unidentified visitor known only by an anonymous id. |
| `organization` | A company, tenant customer account or workspace. |
| `agent` | An AI agent acting on its own or for a person. |
| `service` | A non-agent automated service or integration. |
| `device` | A device or client installation. |
| `session` | A bounded visit or app session. |
| `product` | A catalog product. |
| `offer` | A sellable offer (variant, price or SKU) of a product. |
| `cart` | A shopping cart. |
| `order` | A commerce order. |
| `payment` | A payment or payment attempt. |
| `invoice` | An invoice. |
| `subscription` | A recurring subscription. |
| `campaign` | A marketing or communication campaign. |
| `message` | An email, notification or chat message. |
| `page` | A web page. |
| `screen` | An app screen. |
| `feature` | A product feature or surface. |
| `form` | A form. |
| `search` | A search query or result set. |
| `journey` | A tracked journey. |
| `task` | An agent task or workflow run. |
| `tool` | A tool or capability an agent invokes. |
| `wallet` | A blockchain wallet or account. |
| `transaction` | An on-chain or ledger transaction. |
| `entitlement` | An entitlement, reward or access grant. |
| `consent` | A consent record. |
| `support_case` | A support case. |
| `event` | A source event with no more specific object (fallback). |

## Actions

| Action | Meaning |
|---|---|
| `viewed` | Saw or was shown the object. |
| `added` | Added the object to a container (e.g. cart). |
| `removed` | Removed the object from a container. |
| `updated` | Changed the object. |
| `created` | Created the object. |
| `started` | Began a process on the object. |
| `completed` | Finished a process on the object. |
| `abandoned` | Left a process unfinished. |
| `failed` | A process on the object failed. |
| `purchased` | Bought the object (order placed). |
| `paid` | Paid for the object. |
| `refunded` | The object was refunded. |
| `cancelled` | The object was cancelled. |
| `subscribed` | Started a subscription. |
| `renewed` | Renewed a subscription. |
| `signed_up` | Created an account. |
| `logged_in` | Signed in. |
| `logged_out` | Signed out. |
| `identified` | Was identified (anonymous to known). |
| `consented` | Gave or changed consent. |
| `searched` | Searched. |
| `submitted` | Submitted the object (e.g. a form). |
| `sent` | Sent the object (e.g. a message). |
| `delivered` | The object was delivered. |
| `opened` | Opened the object. |
| `clicked` | Clicked the object. |
| `invoked` | Invoked a tool or capability. |
| `granted` | Was granted the object. |
| `revoked` | The object was revoked. |
| `transferred` | Transferred value. |
| `observed` | Generic observation (fallback for unbound event types). |

## Actor kinds

`person`, `anonymous_visitor`, `agent`, `service`, `system`, `unknown`

## Source types

`sdk`, `provider`, `import`, `webhook`, `mcp`, `cli`

## Fields

| Field | Type | Sensitivity | Meaning |
|---|---|---|---|
| `actor.kind` | enum | public | Actor kind. |
| `actor.on_behalf_of` | entity_ref | pii | Principal an agent acted for, when declared. |
| `actor.ref` | entity_ref | pii | Who acted (person, visitor, agent, service). |
| `context.campaign_id` | string | tenant_internal | Campaign in effect, when known. |
| `context.country` | string | tenant_internal | Country code, when known. |
| `context.device_id` | string | tenant_internal | Device the fact happened on. |
| `context.page_url` | string | tenant_internal | Page URL for web facts. |
| `context.session_id` | string | tenant_internal | Session the fact happened in. |
| `context.surface` | string | public | Surface (web, ios, android, server, provider). |
| `fact.action` | enum | public | Action from the action vocabulary. |
| `fact.binding` | enum | public | How the fact was interpreted: `registry` (a binding matched) or `fallback`. |
| `fact.id` | string | tenant_internal | Deterministic fact id (stable across replays of the same source record). |
| `fact.tenant_id` | string | tenant_internal | Owning tenant. |
| `object.ref` | entity_ref | tenant_internal | What the action was performed on. |
| `provenance.account_id` | string | tenant_internal | Provider account the fact came from. |
| `provenance.provider` | string | public | Provider family for provider facts. |
| `provenance.registry_version` | string | public | Semantic core contract version that interpreted the fact. |
| `provenance.source_event_type` | string | public | Source event type the fact was interpreted from. |
| `provenance.source_record_id` | string | tenant_internal | Exact source record (SDK message id or Bronze record id). |
| `provenance.source_type` | enum | public | sdk, provider, import, webhook, mcp or cli. |
| `time.observed_at` | datetime | public | When Aether learned of it (knowledge time). |
| `time.occurred_at` | datetime | public | When it happened in the world (valid time). |
| `value.amount` | number | tenant_internal | Monetary or numeric value, as a decimal string. |
| `value.currency` | string | public | ISO-4217 currency of value.amount. |

## Bindings

Unbound event types become `observed` facts on an `event` object.

| Source | Event type | Action | Object kind | Object id from |
|---|---|---|---|---|
| provider | `commerce.cart.updated` | `updated` | `cart` | `data.cart_id`, `data.id` |
| provider | `commerce.customer.created` | `created` | `person` | `data.customer_id`, `data.id` |
| provider | `commerce.customer.updated` | `updated` | `person` | `data.customer_id`, `data.id` |
| provider | `commerce.order.cancelled` | `cancelled` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.order.created` | `purchased` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.order.paid` | `paid` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.order.refunded` | `refunded` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.order.updated` | `updated` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.product.updated` | `updated` | `product` | `data.product_id` |
| sdk | `agent_task_completed` | `completed` | `task` | `properties.taskId`, `properties.task_id` |
| sdk | `agent_task_failed` | `failed` | `task` | `properties.taskId`, `properties.task_id` |
| sdk | `agent_task_started` | `started` | `task` | `properties.taskId`, `properties.task_id` |
| sdk | `agent_tool_called` | `invoked` | `tool` | `properties.toolName`, `properties.tool_name`, `properties.toolId` |
| sdk | `cart_item_added` | `added` | `product` | `properties.productId`, `properties.product_id` |
| sdk | `cart_item_removed` | `removed` | `product` | `properties.productId`, `properties.product_id` |
| sdk | `checkout_started` | `started` | `cart` | `properties.cartId`, `properties.cart_id`, `properties.checkoutId` |
| sdk | `consent` | `consented` | `consent` | `properties.purpose`, `properties.consentId` |
| sdk | `conversion` | `completed` | `event` | `properties.conversionType`, `properties.name` |
| sdk | `email_clicked` | `clicked` | `message` | `properties.messageId`, `properties.message_id` |
| sdk | `email_opened` | `opened` | `message` | `properties.messageId`, `properties.message_id` |
| sdk | `entitlement_granted` | `granted` | `entitlement` | `properties.entitlementId`, `properties.entitlement_id` |
| sdk | `entitlement_revoked` | `revoked` | `entitlement` | `properties.entitlementId`, `properties.entitlement_id` |
| sdk | `feature_completed` | `completed` | `feature` | `properties.featureId`, `properties.feature_id` |
| sdk | `feature_started` | `started` | `feature` | `properties.featureId`, `properties.feature_id` |
| sdk | `form_abandoned` | `abandoned` | `form` | `properties.formId`, `properties.form_id`, `properties.name` |
| sdk | `form_submitted` | `submitted` | `form` | `properties.formId`, `properties.form_id`, `properties.name` |
| sdk | `identify` | `identified` | `person` | `userId` |
| sdk | `journey_abandoned` | `abandoned` | `journey` | `properties.journeyId`, `properties.journey_id` |
| sdk | `journey_completed` | `completed` | `journey` | `properties.journeyId`, `properties.journey_id` |
| sdk | `journey_started` | `started` | `journey` | `properties.journeyId`, `properties.journey_id` |
| sdk | `login_succeeded` | `logged_in` | `person` | `userId` |
| sdk | `logout_observed` | `logged_out` | `person` | `userId` |
| sdk | `notification_opened` | `opened` | `message` | `properties.notificationId`, `properties.messageId` |
| sdk | `offer_exposed` | `viewed` | `offer` | `properties.offerId`, `properties.offer_id` |
| sdk | `order_cancelled` | `cancelled` | `order` | `properties.commerceOrderRef`, `properties.orderId`, `properties.order_id` |
| sdk | `order_completed` | `purchased` | `order` | `properties.commerceOrderRef`, `properties.orderId`, `properties.order_id` |
| sdk | `order_refunded` | `refunded` | `order` | `properties.commerceOrderRef`, `properties.orderId`, `properties.order_id` |
| sdk | `page` | `viewed` | `page` | `properties.url`, `context.page.url`, `properties.path`, `properties.name` |
| sdk | `payment_completed` | `paid` | `payment` | `properties.paymentId`, `properties.payment_id` |
| sdk | `payment_failed` | `failed` | `payment` | `properties.paymentId`, `properties.payment_id` |
| sdk | `product_viewed` | `viewed` | `product` | `properties.productId`, `properties.product_id` |
| sdk | `reward_delivered` | `delivered` | `entitlement` | `properties.rewardId`, `properties.reward_id` |
| sdk | `screen` | `viewed` | `screen` | `properties.screen`, `properties.name`, `properties.screen_name`, `properties.screenName` |
| sdk | `signup_completed` | `signed_up` | `person` | `userId` |
| sdk | `subscription_cancelled` | `cancelled` | `subscription` | `properties.subscriptionId`, `properties.subscription_id` |
| sdk | `subscription_renewed` | `renewed` | `subscription` | `properties.subscriptionId`, `properties.subscription_id` |
| sdk | `subscription_started` | `subscribed` | `subscription` | `properties.subscriptionId`, `properties.subscription_id`, `properties.plan` |
| sdk | `support_case_created` | `created` | `support_case` | `properties.caseId`, `properties.case_id` |
