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
| `fact.binding` | enum | public | How the fact was interpreted: `registry` (a curated binding matched), `derived` (a binding derived from the event name by the registry's derivation rules) or `fallback`. |
| `fact.id` | string | tenant_internal | Deterministic fact id (stable across replays of the same source record). |
| `fact.tenant_id` | string | tenant_internal | Owning tenant. |
| `object.ref` | entity_ref | tenant_internal | What the action was performed on. |
| `provenance.account_id` | string | tenant_internal | Provider account the fact came from. |
| `provenance.connection_id` | string | tenant_internal | Connection or collector that brought the source record in. Two connections to one provider stay apart. |
| `provenance.event_id` | string | tenant_internal | Canonical Bronze event the fact was interpreted from. |
| `provenance.provider` | string | public | Provider family for provider facts. |
| `provenance.registry_version` | string | public | Semantic core contract version that interpreted the fact. |
| `provenance.revision` | string | tenant_internal | Revision of the source record, when the source has revisions. |
| `provenance.rights_source` | string | tenant_internal | Data-rights source that governed the record when it was admitted. Use today is decided by the current grant, not by this value. |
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
| cli | `access.interaction` | `invoked` | `tool` | `capability_id` |
| import | `action` | `observed` | `event` | `fields.resource_ref`, `fields.entity_ref` |
| import | `entity` | `created` | `person` | `fields.external_id` |
| import | `identifier` | `identified` | `person` | `fields.entity_ref` |
| import | `resource` | `created` | `product` | `fields.external_id` |
| mcp | `access.interaction` | `invoked` | `tool` | `capability_id` |
| provider | `commerce.cart.updated` | `updated` | `cart` | `data.cart_id`, `data.id` |
| provider | `commerce.customer.created` | `created` | `person` | `data.customer_id`, `data.id` |
| provider | `commerce.customer.updated` | `updated` | `person` | `data.customer_id`, `data.id` |
| provider | `commerce.order.cancelled` | `cancelled` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.order.created` | `purchased` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.order.paid` | `paid` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.order.refunded` | `refunded` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.order.updated` | `updated` | `order` | `context.commerce_order_ref`, `data.order_id` |
| provider | `commerce.product.updated` | `updated` | `product` | `data.product_id` |
| sdk | `access_denied` | `observed` | `entitlement` | `properties.access_id`, `properties.accessId`, `properties.entitlement_id`, `properties.id` |
| sdk | `access_granted` | `granted` | `entitlement` | `properties.access_id`, `properties.accessId`, `properties.entitlement_id`, `properties.id` |
| sdk | `account_recovery_completed` | `completed` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `account_recovery_started` | `started` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `action_attempted` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `action_cancelled` | `cancelled` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `action_failed` | `failed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `action_succeeded` | `completed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `active_interval_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `ad_exposed` | `viewed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `agent_action_selected` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_activity_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_attachment_observed` | `observed` | `message` | `properties.attachment_id`, `properties.attachmentId`, `properties.message_id`, `properties.id` |
| sdk | `agent_attachment_parsed_observed` | `observed` | `message` | `properties.attachment_id`, `properties.attachmentId`, `properties.message_id`, `properties.id` |
| sdk | `agent_authorization_denied` | `observed` | `entitlement` | `properties.authorization_id`, `properties.authorizationId`, `properties.entitlement_id`, `properties.id` |
| sdk | `agent_authorization_granted` | `granted` | `entitlement` | `properties.authorization_id`, `properties.authorizationId`, `properties.entitlement_id`, `properties.id` |
| sdk | `agent_authorization_requested` | `observed` | `entitlement` | `properties.authorization_id`, `properties.authorizationId`, `properties.entitlement_id`, `properties.id` |
| sdk | `agent_authorized` | `granted` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_budget_changed_observed` | `updated` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_budget_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_calendar_intent_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_candidate_considered` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_candidate_rejected` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_capability_granted` | `granted` | `entitlement` | `properties.capability_id`, `properties.capabilityId`, `properties.entitlement_id`, `properties.id` |
| sdk | `agent_capability_revoked` | `revoked` | `entitlement` | `properties.capability_id`, `properties.capabilityId`, `properties.entitlement_id`, `properties.id` |
| sdk | `agent_context_received` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_cost_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_data_extraction_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_deauthorized` | `revoked` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_decision_completed` | `completed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_decision_started` | `started` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_delegated_task` | `observed` | `task` | `properties.task_id`, `properties.taskId`, `properties.id` |
| sdk | `agent_disconnect_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_email_address_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId` |
| sdk | `agent_escalated_to_human` | `observed` | `person` | `properties.human_id`, `properties.humanId`, `properties.person_id`, `properties.id` |
| sdk | `agent_evaluation_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_execution_aborted` | `observed` | `task` | `properties.execution_id`, `properties.executionId`, `properties.task_id`, `properties.id` |
| sdk | `agent_execution_failed` | `failed` | `task` | `properties.execution_id`, `properties.executionId`, `properties.task_id`, `properties.id` |
| sdk | `agent_execution_started` | `started` | `task` | `properties.execution_id`, `properties.executionId`, `properties.task_id`, `properties.id` |
| sdk | `agent_execution_succeeded` | `completed` | `task` | `properties.execution_id`, `properties.executionId`, `properties.task_id`, `properties.id` |
| sdk | `agent_grounding_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_guardrail_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_handoff` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_human_override_observed` | `observed` | `person` | `properties.human_id`, `properties.humanId`, `properties.person_id`, `properties.id` |
| sdk | `agent_inbox_observed` | `observed` | `message` | `properties.inbox_id`, `properties.inboxId`, `properties.message_id`, `properties.id` |
| sdk | `agent_information_retrieved` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_invoice_detected_observed` | `observed` | `invoice` | `properties.invoice_id`, `properties.invoiceId`, `properties.id` |
| sdk | `agent_mcp_connection_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_memory_created` | `created` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_memory_expired` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_memory_invalidated` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_memory_retrieved` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_memory_updated` | `updated` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_message_generated` | `created` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `agent_message_received_observed` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `agent_message_sent_observed` | `sent` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `agent_notification_observed` | `observed` | `message` | `properties.notification_id`, `properties.notificationId`, `properties.message_id`, `properties.id` |
| sdk | `agent_objective_abandoned` | `abandoned` | `task` | `properties.objective_id`, `properties.objectiveId`, `properties.task_id`, `properties.id` |
| sdk | `agent_objective_completed` | `completed` | `task` | `properties.objective_id`, `properties.objectiveId`, `properties.task_id`, `properties.id` |
| sdk | `agent_objective_created` | `created` | `task` | `properties.objective_id`, `properties.objectiveId`, `properties.task_id`, `properties.id` |
| sdk | `agent_objective_failed` | `failed` | `task` | `properties.objective_id`, `properties.objectiveId`, `properties.task_id`, `properties.id` |
| sdk | `agent_objective_modified` | `observed` | `task` | `properties.objective_id`, `properties.objectiveId`, `properties.task_id`, `properties.id` |
| sdk | `agent_objective_started` | `started` | `task` | `properties.objective_id`, `properties.objectiveId`, `properties.task_id`, `properties.id` |
| sdk | `agent_otp_detected_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_outcome_recorded` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_performance_snapshot_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_permission_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_policy_evaluated` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_portfolio_snapshot_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_position_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_price_evaluated` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_quote_received` | `observed` | `offer` | `properties.quote_id`, `properties.quoteId`, `properties.offer_id`, `properties.id` |
| sdk | `agent_receipt_detected_observed` | `observed` | `payment` | `properties.receipt_id`, `properties.receiptId`, `properties.payment_id`, `properties.id` |
| sdk | `agent_registered` | `created` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_reply_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_resource_requested` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_risk_signal_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_semantic_search_observed` | `observed` | `search` | `properties.search_id`, `properties.searchId`, `properties.id` |
| sdk | `agent_source_consulted` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_strategy_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_subagent_spawned` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_support_route_observed` | `observed` | `support_case` | `properties.support_id`, `properties.supportId`, `properties.support_case_id`, `properties.id` |
| sdk | `agent_task_completed` | `completed` | `task` | `properties.taskId`, `properties.task_id` |
| sdk | `agent_task_created` | `created` | `task` | `properties.task_id`, `properties.taskId`, `properties.id` |
| sdk | `agent_task_decomposed` | `observed` | `task` | `properties.task_id`, `properties.taskId`, `properties.id` |
| sdk | `agent_task_failed` | `failed` | `task` | `properties.taskId`, `properties.task_id` |
| sdk | `agent_task_returned` | `observed` | `task` | `properties.task_id`, `properties.taskId`, `properties.id` |
| sdk | `agent_task_started` | `started` | `task` | `properties.taskId`, `properties.task_id` |
| sdk | `agent_terminated` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_thread_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agent_tool_called` | `invoked` | `tool` | `properties.toolName`, `properties.tool_name`, `properties.toolId` |
| sdk | `agent_tool_invocation_observed` | `observed` | `tool` | `properties.tool_id`, `properties.toolId`, `properties.id` |
| sdk | `agent_tool_observed` | `observed` | `tool` | `properties.tool_id`, `properties.toolId`, `properties.id` |
| sdk | `agent_tool_retried` | `observed` | `tool` | `properties.tool_id`, `properties.toolId`, `properties.id` |
| sdk | `agent_tool_switched` | `observed` | `tool` | `properties.tool_id`, `properties.toolId`, `properties.id` |
| sdk | `agent_trade_fill_observed` | `observed` | `order` | `properties.trade_id`, `properties.tradeId`, `properties.order_id`, `properties.id` |
| sdk | `agent_trade_intent_observed` | `observed` | `order` | `properties.trade_id`, `properties.tradeId`, `properties.order_id`, `properties.id` |
| sdk | `agent_trade_order_observed` | `observed` | `order` | `properties.trade_id`, `properties.tradeId`, `properties.order_id`, `properties.id` |
| sdk | `agent_trade_rejection_observed` | `observed` | `order` | `properties.trade_id`, `properties.tradeId`, `properties.order_id`, `properties.id` |
| sdk | `agent_transaction_authorized` | `granted` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `agent_transaction_failed` | `failed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `agent_transaction_initiated` | `started` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `agent_transaction_settled` | `completed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `agent_updated` | `updated` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agentic_account_connected_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agentic_account_disconnected_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `agentic_account_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `ai_invocation_client_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `ai_invocation_observed` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `alias_link_confirmed` | `observed` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `alias_link_requested` | `observed` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `alias_revoked` | `revoked` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `allowance_changed_observed` | `updated` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `api_key_created` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `api_key_revoked` | `revoked` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `api_request_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `app_clip_invoked` | `invoked` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `app_install_attributed` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `approval_requested` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `approval_resolved` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `backtrack_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `bridge_transfer_observed` | `observed` | `transaction` | `properties.transfer_id`, `properties.transferId`, `properties.transaction_id`, `properties.id` |
| sdk | `cart_item_added` | `added` | `product` | `properties.productId`, `properties.product_id` |
| sdk | `cart_item_removed` | `removed` | `product` | `properties.productId`, `properties.product_id` |
| sdk | `cart_updated` | `updated` | `cart` | `properties.cart_id`, `properties.cartId`, `properties.id` |
| sdk | `chargeback_observed` | `observed` | `payment` | `properties.chargeback_id`, `properties.chargebackId`, `properties.payment_id`, `properties.id` |
| sdk | `checkout_started` | `started` | `cart` | `properties.cartId`, `properties.cart_id`, `properties.checkoutId` |
| sdk | `checkout_step_completed` | `completed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `churn_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `connector_sync_completed` | `completed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `connector_sync_failed` | `failed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `connector_sync_started` | `started` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `consent` | `consented` | `consent` | `properties.purpose`, `properties.consentId` |
| sdk | `content_impression` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `contract_action` | `observed` | `wallet` | `properties.wallet_id`, `properties.walletId`, `properties.id` |
| sdk | `conversion` | `completed` | `event` | `properties.conversionType`, `properties.name` |
| sdk | `coupon_applied` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `credit_account_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `credit_decision_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `credit_signal_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `data_subject_request_denied` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `data_subject_request_queued` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `data_subject_request_received` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `dead_click_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `decision_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `deep_link_opened` | `opened` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `deferred_attribution_resolved` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `dependency_failure_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `derivatives_account_link_revoked` | `revoked` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_account_linked` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_adapter_conformance_run` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_balance_snapshot_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_collateral_change_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_exposure_snapshot_materialized` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_fee_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_fill_corrected` | `updated` | `order` | `properties.fill_id`, `properties.fillId`, `properties.order_id`, `properties.id` |
| sdk | `derivatives_fill_observed` | `observed` | `order` | `properties.fill_id`, `properties.fillId`, `properties.order_id`, `properties.id` |
| sdk | `derivatives_funding_payment_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `derivatives_instrument_registered` | `created` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_margin_snapshot_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_market_registered` | `created` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_market_status_changed` | `updated` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_order_cancelled_observed` | `cancelled` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_order_expired_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_order_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_order_rejected_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_order_updated_observed` | `updated` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_pnl_snapshot_materialized` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_position_adl_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_position_closed_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_position_corrected` | `updated` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_position_increased_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_position_liquidated_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_position_opened_observed` | `opened` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_position_reduced_observed` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_position_settled_observed` | `completed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_price_observation_recorded` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_reconciliation_run_completed` | `completed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_reconciliation_variance_detected` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_reconciliation_variance_resolved` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_risk_policy_registered` | `created` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_risk_threshold_breached` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_strategy_registered` | `created` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_strategy_version_registered` | `created` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_stream_checkpoint_advanced` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_stream_gap_detected` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_stream_gap_recovered` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_venue_deployment_registered` | `created` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `derivatives_venue_registered` | `created` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `device_registered` | `created` | `device` | `properties.device_id`, `properties.deviceId`, `properties.id` |
| sdk | `device_revoked` | `revoked` | `device` | `properties.device_id`, `properties.deviceId`, `properties.id` |
| sdk | `dunning_resolved` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `dunning_started` | `started` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `email_bounced` | `observed` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_clicked` | `clicked` | `message` | `properties.messageId`, `properties.message_id` |
| sdk | `email_deferred` | `observed` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_delivered` | `delivered` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_dropped` | `observed` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_opened` | `opened` | `message` | `properties.messageId`, `properties.message_id` |
| sdk | `email_processed` | `observed` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_queued` | `observed` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_replied` | `sent` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_sent` | `sent` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_spam_complaint` | `observed` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `email_suppressed` | `observed` | `message` | `properties.email_id`, `properties.emailId`, `properties.message_id`, `properties.id` |
| sdk | `entitlement_granted` | `granted` | `entitlement` | `properties.entitlementId`, `properties.entitlement_id` |
| sdk | `entitlement_revoked` | `revoked` | `entitlement` | `properties.entitlementId`, `properties.entitlement_id` |
| sdk | `erasure_completed` | `completed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `erasure_failed` | `failed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `error` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `experiment` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `export_completed` | `completed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `feature_abandoned` | `abandoned` | `feature` | `properties.feature_id`, `properties.featureId`, `properties.id` |
| sdk | `feature_completed` | `completed` | `feature` | `properties.featureId`, `properties.feature_id` |
| sdk | `feature_exposed` | `viewed` | `feature` | `properties.feature_id`, `properties.featureId`, `properties.id` |
| sdk | `feature_started` | `started` | `feature` | `properties.featureId`, `properties.feature_id` |
| sdk | `feedback_submitted` | `submitted` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `form_abandoned` | `abandoned` | `form` | `properties.formId`, `properties.form_id`, `properties.name` |
| sdk | `form_field_interaction` | `observed` | `form` | `properties.form_id`, `properties.formId`, `properties.id` |
| sdk | `form_started` | `started` | `form` | `properties.form_id`, `properties.formId`, `properties.id` |
| sdk | `form_submitted` | `submitted` | `form` | `properties.formId`, `properties.form_id`, `properties.name` |
| sdk | `form_validation_failed` | `failed` | `form` | `properties.form_id`, `properties.formId`, `properties.id` |
| sdk | `geofence_transition_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `goal_achieved` | `observed` | `task` | `properties.goal_id`, `properties.goalId`, `properties.task_id`, `properties.id` |
| sdk | `goal_failed` | `failed` | `task` | `properties.goal_id`, `properties.goalId`, `properties.task_id`, `properties.id` |
| sdk | `heartbeat` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `human_override_observed` | `observed` | `person` | `properties.human_id`, `properties.humanId`, `properties.person_id`, `properties.id` |
| sdk | `human_trade_override_recorded` | `observed` | `person` | `properties.human_id`, `properties.humanId`, `properties.person_id`, `properties.id` |
| sdk | `identify` | `identified` | `person` | `userId` |
| sdk | `identity_verified` | `observed` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `integration_connected` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `integration_disconnected` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interaction_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_application_registered` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_asset_leg_burned_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_asset_leg_locked_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_asset_leg_minted_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_asset_leg_released_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_fee_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_gateway_registered` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_intent_fulfilled_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_intent_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_message_cancelled` | `cancelled` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_corrected` | `updated` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_correlated` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_delivered` | `delivered` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_delivery_attempt_observed` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_discovered` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_executed_observed` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_expired` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_failed` | `failed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_recovered` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_refunded_observed` | `refunded` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_reorged` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_sent_observed` | `sent` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_settled` | `completed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_source_confirmed` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_timeout` | `failed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_verification_observed` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_message_verified` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `interop_path_registered` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_provider_checkpoint_advanced` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_provider_registered` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_reconciliation_run_completed` | `completed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_reconciliation_variance_detected` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_reconciliation_variance_resolved` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_security_policy_changed` | `updated` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_security_policy_snapshot_recorded` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_stream_gap_detected` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_stream_gap_recovered` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_verification_actor_registered` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `interop_verification_quorum_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `invoice_failed` | `failed` | `invoice` | `properties.invoice_id`, `properties.invoiceId`, `properties.id` |
| sdk | `invoice_issued` | `observed` | `invoice` | `properties.invoice_id`, `properties.invoiceId`, `properties.id` |
| sdk | `invoice_paid` | `paid` | `invoice` | `properties.invoice_id`, `properties.invoiceId`, `properties.id` |
| sdk | `job_completed` | `completed` | `task` | `properties.job_id`, `properties.jobId`, `properties.task_id`, `properties.id` |
| sdk | `job_failed` | `failed` | `task` | `properties.job_id`, `properties.jobId`, `properties.task_id`, `properties.id` |
| sdk | `job_started` | `started` | `task` | `properties.job_id`, `properties.jobId`, `properties.task_id`, `properties.id` |
| sdk | `journey_abandoned` | `abandoned` | `journey` | `properties.journeyId`, `properties.journey_id` |
| sdk | `journey_checkpoint` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `journey_completed` | `completed` | `journey` | `properties.journeyId`, `properties.journey_id` |
| sdk | `journey_continued` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `journey_paused` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `journey_resumed` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `journey_stalled` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `journey_started` | `started` | `journey` | `properties.journeyId`, `properties.journey_id` |
| sdk | `location_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `login_failed` | `failed` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `login_succeeded` | `logged_in` | `person` | `userId` |
| sdk | `logout_observed` | `logged_out` | `person` | `userId` |
| sdk | `member_invited` | `observed` | `person` | `properties.member_id`, `properties.memberId`, `properties.person_id`, `properties.id` |
| sdk | `member_joined` | `observed` | `person` | `properties.member_id`, `properties.memberId`, `properties.person_id`, `properties.id` |
| sdk | `member_removed` | `removed` | `person` | `properties.member_id`, `properties.memberId`, `properties.person_id`, `properties.id` |
| sdk | `message_received_observed` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `message_replied_observed` | `sent` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `message_sent_observed` | `sent` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `mfa_challenge_observed` | `observed` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `navigation_arrival` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `navigation_intent` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `nfc_tag_read` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `notification_clicked` | `clicked` | `message` | `properties.notification_id`, `properties.notificationId`, `properties.message_id`, `properties.id` |
| sdk | `notification_delivered` | `delivered` | `message` | `properties.notification_id`, `properties.notificationId`, `properties.message_id`, `properties.id` |
| sdk | `notification_opened` | `opened` | `message` | `properties.notificationId`, `properties.messageId` |
| sdk | `notification_presented` | `observed` | `message` | `properties.notification_id`, `properties.notificationId`, `properties.message_id`, `properties.id` |
| sdk | `offer_exposed` | `viewed` | `offer` | `properties.offerId`, `properties.offer_id` |
| sdk | `order_cancelled` | `cancelled` | `order` | `properties.commerceOrderRef`, `properties.orderId`, `properties.order_id` |
| sdk | `order_completed` | `purchased` | `order` | `properties.commerceOrderRef`, `properties.orderId`, `properties.order_id` |
| sdk | `order_refunded` | `refunded` | `order` | `properties.commerceOrderRef`, `properties.orderId`, `properties.order_id` |
| sdk | `organization_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `outcome_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `page` | `viewed` | `page` | `properties.url`, `context.page.url`, `properties.path`, `properties.name` |
| sdk | `payment_completed` | `paid` | `payment` | `properties.paymentId`, `properties.payment_id` |
| sdk | `payment_failed` | `failed` | `payment` | `properties.paymentId`, `properties.payment_id` |
| sdk | `payment_initiated` | `started` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `performance` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `product_viewed` | `viewed` | `product` | `properties.productId`, `properties.product_id` |
| sdk | `project_archived` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `project_created` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `qr_code_scanned` | `observed` | `journey` | `properties.journey_id`, `properties.journeyId`, `properties.id` |
| sdk | `rage_click_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `rate_limit_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `recommendation_accepted` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `recommendation_exposed` | `viewed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `recommendation_rejected` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `retention_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `retry_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `reward_action_queued` | `observed` | `entitlement` | `properties.entitlement_id`, `properties.entitlementId`, `properties.id` |
| sdk | `reward_claim_submitted` | `submitted` | `entitlement` | `properties.entitlement_id`, `properties.entitlementId`, `properties.id` |
| sdk | `reward_delivered` | `delivered` | `entitlement` | `properties.rewardId`, `properties.reward_id` |
| sdk | `reward_proof_generated` | `created` | `entitlement` | `properties.entitlement_id`, `properties.entitlementId`, `properties.id` |
| sdk | `risk_policy_updated` | `updated` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `role_changed` | `updated` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `screen` | `viewed` | `screen` | `properties.screen`, `properties.name`, `properties.screen_name`, `properties.screenName` |
| sdk | `scroll_depth_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_batch_accepted` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_batch_rejected` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_batch_sent` | `sent` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_config_failed` | `failed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_config_loaded` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_heartbeat_failed` | `failed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_heartbeat_received` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_init_failed` | `failed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_initialized` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_loaded` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_version_deprecated` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `sdk_version_unsupported` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `search_reformulated` | `observed` | `search` | `properties.search_id`, `properties.searchId`, `properties.id` |
| sdk | `search_result_exposed` | `viewed` | `search` | `properties.search_id`, `properties.searchId`, `properties.id` |
| sdk | `seat_assigned` | `observed` | `entitlement` | `properties.seat_id`, `properties.seatId`, `properties.entitlement_id`, `properties.id` |
| sdk | `seat_released` | `observed` | `entitlement` | `properties.seat_id`, `properties.seatId`, `properties.entitlement_id`, `properties.id` |
| sdk | `service_account_created` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `service_account_revoked` | `revoked` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `session_started` | `started` | `session` | `properties.session_id`, `properties.sessionId`, `properties.id` |
| sdk | `settlement_finality_observed` | `observed` | `payment` | `properties.settlement_id`, `properties.settlementId`, `properties.payment_id`, `properties.id` |
| sdk | `signup_completed` | `signed_up` | `person` | `userId` |
| sdk | `signup_started` | `started` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `sso_observed` | `observed` | `person` | `properties.person_id`, `properties.personId`, `properties.id` |
| sdk | `stablecoin_asset_registered` | `created` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_balance_snapshot_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_bridge_inbound_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_bridge_outbound_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_burn_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_checkpoint_advanced` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_depeg_detected` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_depeg_resolved` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_deployment_registered` | `created` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_finality_confirmed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_flow_aggregate_materialized` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_holder_concentration_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_mint_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_observation_corrected` | `updated` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_payment_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `stablecoin_payout_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_reconciliation_run_completed` | `completed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_reconciliation_variance_detected` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_reconciliation_variance_resolved` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_reorg_detected` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_supply_snapshot_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_support_asserted` | `observed` | `support_case` | `properties.support_id`, `properties.supportId`, `properties.support_case_id`, `properties.id` |
| sdk | `stablecoin_support_revoked` | `revoked` | `support_case` | `properties.support_id`, `properties.supportId`, `properties.support_case_id`, `properties.id` |
| sdk | `stablecoin_swap_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_transfer_observed` | `observed` | `transaction` | `properties.transfer_id`, `properties.transferId`, `properties.transaction_id`, `properties.id` |
| sdk | `stablecoin_treasury_movement_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_valuation_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_venue_deposit_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_venue_withdrawal_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `stablecoin_x402_settlement_observed` | `observed` | `payment` | `properties.settlement_id`, `properties.settlementId`, `properties.payment_id`, `properties.id` |
| sdk | `subscription_cancelled` | `cancelled` | `subscription` | `properties.subscriptionId`, `properties.subscription_id` |
| sdk | `subscription_downgrade_observed` | `observed` | `subscription` | `properties.subscription_id`, `properties.subscriptionId`, `properties.id` |
| sdk | `subscription_renewed` | `renewed` | `subscription` | `properties.subscriptionId`, `properties.subscription_id` |
| sdk | `subscription_started` | `subscribed` | `subscription` | `properties.subscriptionId`, `properties.subscription_id`, `properties.plan` |
| sdk | `subscription_upgrade_observed` | `observed` | `subscription` | `properties.subscription_id`, `properties.subscriptionId`, `properties.id` |
| sdk | `support_case_created` | `created` | `support_case` | `properties.caseId`, `properties.case_id` |
| sdk | `support_case_escalated` | `observed` | `support_case` | `properties.support_id`, `properties.supportId`, `properties.support_case_id`, `properties.id` |
| sdk | `support_case_resolved` | `observed` | `support_case` | `properties.support_id`, `properties.supportId`, `properties.support_case_id`, `properties.id` |
| sdk | `support_sla_breached` | `observed` | `support_case` | `properties.support_id`, `properties.supportId`, `properties.support_case_id`, `properties.id` |
| sdk | `surface_entered` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `surface_exited` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `token_approval_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `track` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `trade_approval_requested` | `observed` | `order` | `properties.trade_id`, `properties.tradeId`, `properties.order_id`, `properties.id` |
| sdk | `trade_approval_resolved` | `observed` | `order` | `properties.trade_id`, `properties.tradeId`, `properties.order_id`, `properties.id` |
| sdk | `trade_intent_created` | `created` | `order` | `properties.trade_id`, `properties.tradeId`, `properties.order_id`, `properties.id` |
| sdk | `trading_account_authorized` | `granted` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `trading_account_connected` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `trading_account_deauthorized` | `revoked` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `trading_account_disconnected` | `observed` | `order` | `properties.order_id`, `properties.orderId`, `properties.id` |
| sdk | `trading_agent_disabled` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `trading_agent_enabled` | `observed` | `agent` | `properties.agent_id`, `properties.agentId`, `properties.id` |
| sdk | `transaction` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `transaction_confirmed_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `transaction_pending_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `transaction_reorged_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `transaction_reverted_observed` | `observed` | `transaction` | `properties.transaction_id`, `properties.transactionId`, `properties.id` |
| sdk | `trial_converted` | `observed` | `subscription` | `properties.trial_id`, `properties.trialId`, `properties.subscription_id`, `properties.id` |
| sdk | `trial_started` | `started` | `subscription` | `properties.trial_id`, `properties.trialId`, `properties.subscription_id`, `properties.id` |
| sdk | `ui_interaction_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `unsubscribe_observed` | `observed` | `message` | `properties.message_id`, `properties.messageId`, `properties.id` |
| sdk | `wallet` | `observed` | `wallet` | `properties.wallet_id`, `properties.walletId`, `properties.id` |
| sdk | `webhook_delivery_observed` | `observed` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `workflow_completed` | `completed` | `task` | `properties.workflow_id`, `properties.workflowId`, `properties.task_id`, `properties.id` |
| sdk | `workflow_failed` | `failed` | `task` | `properties.workflow_id`, `properties.workflowId`, `properties.task_id`, `properties.id` |
| sdk | `workflow_started` | `started` | `task` | `properties.workflow_id`, `properties.workflowId`, `properties.task_id`, `properties.id` |
| sdk | `workspace_created` | `created` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `workspace_updated` | `updated` | `event` | `properties.event_id`, `properties.eventId`, `properties.id` |
| sdk | `x402_access_denied` | `observed` | `entitlement` | `properties.access_id`, `properties.accessId`, `properties.entitlement_id`, `properties.id` |
| sdk | `x402_access_granted` | `granted` | `entitlement` | `properties.access_id`, `properties.accessId`, `properties.entitlement_id`, `properties.id` |
| sdk | `x402_authorization_requested` | `observed` | `entitlement` | `properties.authorization_id`, `properties.authorizationId`, `properties.entitlement_id`, `properties.id` |
| sdk | `x402_authorization_resolved` | `observed` | `entitlement` | `properties.authorization_id`, `properties.authorizationId`, `properties.entitlement_id`, `properties.id` |
| sdk | `x402_challenge_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_failure_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_payment_failed` | `failed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_payment_intent_created` | `created` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_payment_required` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_payment_requirement_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_payment_settled` | `completed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_payment_submitted` | `submitted` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_payment_timeout` | `failed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_provider_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_quote_received` | `observed` | `offer` | `properties.quote_id`, `properties.quoteId`, `properties.offer_id`, `properties.id` |
| sdk | `x402_receipt_verified` | `observed` | `payment` | `properties.receipt_id`, `properties.receiptId`, `properties.payment_id`, `properties.id` |
| sdk | `x402_refund_or_reversal` | `observed` | `payment` | `properties.refund_id`, `properties.refundId`, `properties.payment_id`, `properties.id` |
| sdk | `x402_replay_risk_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_resource_access_denied_observed` | `observed` | `entitlement` | `properties.access_id`, `properties.accessId`, `properties.entitlement_id`, `properties.id` |
| sdk | `x402_resource_access_observed` | `observed` | `entitlement` | `properties.access_id`, `properties.accessId`, `properties.entitlement_id`, `properties.id` |
| sdk | `x402_resource_request_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_resource_requested` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_settlement_observed` | `observed` | `payment` | `properties.settlement_id`, `properties.settlementId`, `properties.payment_id`, `properties.id` |
| sdk | `x402_signature_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
| sdk | `x402_verification_observed` | `observed` | `payment` | `properties.payment_id`, `properties.paymentId`, `properties.id` |
