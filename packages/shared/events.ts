// =============================================================================
// Aether SDK — Shared Event Envelope & Registry
// Canonical shapes every SDK emits and every ingestion validator accepts.
// See docs/reference/source-of-truth/EVENT_REGISTRY.md and INGESTION_CONTRACT.md.
// =============================================================================

import type { ConsentState } from './consent';
import type { ActorKind, Provenance } from './provenance';

// @generated-start
// @generated — DO NOT EDIT. Source: packages/shared/contracts/event-registry.json
// Contract version: 0.1.0-alpha.0 — Run: python scripts/generate_contracts.py

/** The canonical event-type string union the backend validates. */
export type EventType =
  // core
  | 'track'
  | 'page'
  | 'screen'
  | 'heartbeat'
  | 'error'
  | 'performance'
  | 'experiment'
  | 'sdk_loaded'
  | 'sdk_initialized'
  | 'sdk_init_failed'
  | 'sdk_config_loaded'
  | 'sdk_config_failed'
  | 'sdk_batch_sent'
  | 'sdk_batch_accepted'
  | 'sdk_batch_rejected'
  | 'sdk_version_deprecated'
  | 'sdk_version_unsupported'
  | 'session_started'
  // journey
  | 'journey_started'
  | 'journey_paused'
  | 'journey_resumed'
  | 'journey_continued'
  | 'journey_completed'
  | 'journey_abandoned'
  | 'journey_checkpoint'
  | 'navigation_intent'
  | 'navigation_arrival'
  | 'deep_link_opened'
  | 'app_install_attributed'
  | 'deferred_attribution_resolved'
  | 'qr_code_scanned'
  | 'nfc_tag_read'
  | 'app_clip_invoked'
  // identity
  | 'identify'
  // consent
  | 'consent'
  // commerce
  | 'conversion'
  | 'payment_initiated'
  | 'payment_completed'
  | 'payment_failed'
  | 'approval_requested'
  | 'approval_resolved'
  | 'entitlement_granted'
  | 'entitlement_revoked'
  | 'access_granted'
  | 'access_denied'
  // wallet
  | 'wallet'
  | 'transaction'
  | 'contract_action'
  // agent
  | 'agent_task'
  | 'agent_decision'
  | 'a2h_interaction'
  | 'agent_registered'
  | 'agent_updated'
  | 'agent_authorized'
  | 'agent_deauthorized'
  | 'agent_capability_granted'
  | 'agent_capability_revoked'
  | 'agent_task_created'
  | 'agent_task_decomposed'
  | 'agent_task_started'
  | 'agent_task_completed'
  | 'agent_task_failed'
  | 'agent_tool_called'
  | 'agent_resource_requested'
  | 'agent_delegated_task'
  | 'agent_subagent_spawned'
  | 'agent_policy_evaluated'
  | 'agent_handoff'
  | 'agent_escalated_to_human'
  | 'agent_outcome_recorded'
  | 'agentic_account_observed'
  | 'agentic_account_connected_observed'
  | 'agentic_account_disconnected_observed'
  | 'agent_budget_observed'
  | 'agent_budget_changed_observed'
  | 'agent_permission_observed'
  | 'agent_mcp_connection_observed'
  | 'agent_tool_observed'
  | 'agent_tool_invocation_observed'
  | 'agent_activity_observed'
  | 'agent_risk_signal_observed'
  | 'agent_notification_observed'
  | 'agent_strategy_observed'
  | 'agent_trade_intent_observed'
  | 'agent_trade_order_observed'
  | 'agent_trade_fill_observed'
  | 'agent_trade_rejection_observed'
  | 'agent_position_observed'
  | 'agent_portfolio_snapshot_observed'
  | 'agent_performance_snapshot_observed'
  | 'agent_disconnect_observed'
  | 'agent_inbox_observed'
  | 'agent_email_address_observed'
  | 'agent_thread_observed'
  | 'agent_message_received_observed'
  | 'agent_message_sent_observed'
  | 'agent_reply_observed'
  | 'agent_attachment_observed'
  | 'agent_attachment_parsed_observed'
  | 'agent_otp_detected_observed'
  | 'agent_invoice_detected_observed'
  | 'agent_receipt_detected_observed'
  | 'agent_calendar_intent_observed'
  | 'agent_support_route_observed'
  | 'agent_semantic_search_observed'
  | 'agent_data_extraction_observed'
  | 'agent_evaluation_observed'
  | 'agent_cost_observed'
  | 'ai_invocation_observed'
  | 'ai_invocation_client_observed'
  | 'agent_grounding_observed'
  | 'agent_guardrail_observed'
  | 'agent_human_override_observed'
  | 'agent_objective_created'
  | 'agent_objective_started'
  | 'agent_objective_modified'
  | 'agent_objective_completed'
  | 'agent_objective_failed'
  | 'agent_objective_abandoned'
  | 'agent_information_retrieved'
  | 'agent_source_consulted'
  | 'agent_context_received'
  | 'agent_decision_started'
  | 'agent_candidate_considered'
  | 'agent_candidate_rejected'
  | 'agent_action_selected'
  | 'agent_decision_completed'
  | 'agent_authorization_requested'
  | 'agent_authorization_granted'
  | 'agent_authorization_denied'
  | 'agent_tool_retried'
  | 'agent_tool_switched'
  | 'agent_terminated'
  | 'agent_task_returned'
  | 'agent_execution_started'
  | 'agent_execution_succeeded'
  | 'agent_execution_failed'
  | 'agent_execution_aborted'
  | 'agent_quote_received'
  | 'agent_price_evaluated'
  | 'agent_transaction_initiated'
  | 'agent_transaction_authorized'
  | 'agent_transaction_settled'
  | 'agent_transaction_failed'
  | 'agent_message_generated'
  | 'agent_memory_created'
  | 'agent_memory_retrieved'
  | 'agent_memory_updated'
  | 'agent_memory_invalidated'
  | 'agent_memory_expired'
  // reward
  | 'reward_action_queued'
  | 'reward_proof_generated'
  | 'reward_delivered'
  | 'reward_claim_submitted'
  // x402
  | 'x402_payment'
  | 'x402_resource_requested'
  | 'x402_payment_required'
  | 'x402_quote_received'
  | 'x402_authorization_requested'
  | 'x402_authorization_resolved'
  | 'x402_payment_intent_created'
  | 'x402_payment_submitted'
  | 'x402_payment_settled'
  | 'x402_payment_failed'
  | 'x402_payment_timeout'
  | 'x402_receipt_verified'
  | 'x402_access_granted'
  | 'x402_access_denied'
  | 'x402_refund_or_reversal'
  | 'x402_resource_request_observed'
  | 'x402_challenge_observed'
  | 'x402_payment_requirement_observed'
  | 'x402_signature_observed'
  | 'x402_verification_observed'
  | 'x402_settlement_observed'
  | 'x402_resource_access_observed'
  | 'x402_resource_access_denied_observed'
  | 'x402_failure_observed'
  | 'x402_replay_risk_observed'
  | 'x402_provider_observed'
  // exposure
  | 'content_impression'
  | 'recommendation_exposed'
  | 'offer_exposed'
  | 'feature_exposed'
  | 'search_result_exposed'
  | 'ad_exposed'
  | 'notification_presented'
  | 'decision_observed'
  // outcome
  | 'outcome_observed'
  | 'goal_achieved'
  | 'goal_failed'
  | 'recommendation_accepted'
  | 'recommendation_rejected'
  | 'feedback_submitted'
  | 'retention_observed'
  | 'churn_observed'
  | 'human_override_observed'
  // b2b
  | 'organization_observed'
  | 'workspace_created'
  | 'workspace_updated'
  | 'member_invited'
  | 'member_joined'
  | 'member_removed'
  | 'role_changed'
  | 'seat_assigned'
  | 'seat_released'
  | 'integration_connected'
  | 'integration_disconnected'
  | 'service_account_created'
  | 'service_account_revoked'
  | 'api_key_created'
  | 'api_key_revoked'
  | 'project_created'
  | 'project_archived'
  | 'workflow_started'
  | 'workflow_completed'
  | 'workflow_failed'
  // ecommerce
  | 'product_viewed'
  | 'cart_item_added'
  | 'cart_item_removed'
  | 'cart_updated'
  | 'coupon_applied'
  | 'checkout_started'
  | 'checkout_step_completed'
  | 'order_completed'
  | 'order_cancelled'
  | 'order_refunded'
  | 'chargeback_observed'
  | 'subscription_started'
  | 'trial_started'
  | 'trial_converted'
  | 'subscription_renewed'
  | 'subscription_upgrade_observed'
  | 'subscription_downgrade_observed'
  | 'subscription_cancelled'
  | 'invoice_issued'
  | 'invoice_paid'
  | 'invoice_failed'
  | 'dunning_started'
  | 'dunning_resolved'
  // friction
  | 'dead_click_observed'
  | 'rage_click_observed'
  | 'scroll_depth_observed'
  | 'form_started'
  | 'form_field_interaction'
  | 'form_validation_failed'
  | 'form_submitted'
  | 'form_abandoned'
  | 'search_reformulated'
  | 'retry_observed'
  | 'journey_stalled'
  | 'backtrack_observed'
  // interaction
  | 'surface_entered'
  | 'surface_exited'
  | 'interaction_observed'
  | 'ui_interaction_observed'
  | 'feature_started'
  | 'feature_completed'
  | 'feature_abandoned'
  | 'action_attempted'
  | 'action_succeeded'
  | 'action_failed'
  | 'action_cancelled'
  | 'active_interval_observed'
  // server
  | 'api_request_observed'
  | 'webhook_delivery_observed'
  | 'connector_sync_started'
  | 'connector_sync_completed'
  | 'connector_sync_failed'
  | 'job_started'
  | 'job_completed'
  | 'job_failed'
  | 'rate_limit_observed'
  | 'dependency_failure_observed'
  | 'export_completed'
  | 'sdk_heartbeat_received'
  | 'sdk_heartbeat_failed'
  // identity_lc
  | 'signup_started'
  | 'signup_completed'
  | 'login_succeeded'
  | 'login_failed'
  | 'logout_observed'
  | 'sso_observed'
  | 'mfa_challenge_observed'
  | 'identity_verified'
  | 'alias_link_requested'
  | 'alias_link_confirmed'
  | 'alias_revoked'
  | 'account_recovery_started'
  | 'account_recovery_completed'
  | 'device_registered'
  | 'device_revoked'
  // web3_lc
  | 'transaction_pending_observed'
  | 'transaction_confirmed_observed'
  | 'transaction_reverted_observed'
  | 'transaction_reorged_observed'
  | 'token_approval_observed'
  | 'allowance_changed_observed'
  | 'bridge_transfer_observed'
  | 'settlement_finality_observed'
  // comms
  | 'notification_delivered'
  | 'notification_opened'
  | 'notification_clicked'
  | 'email_delivered'
  | 'email_opened'
  | 'email_clicked'
  | 'email_bounced'
  | 'email_queued'
  | 'email_processed'
  | 'email_sent'
  | 'email_deferred'
  | 'email_dropped'
  | 'email_replied'
  | 'email_spam_complaint'
  | 'email_suppressed'
  | 'message_received_observed'
  | 'message_sent_observed'
  | 'message_replied_observed'
  | 'unsubscribe_observed'
  | 'support_case_created'
  | 'support_case_resolved'
  | 'support_case_escalated'
  | 'support_sla_breached'
  // credit
  | 'credit_signal_observed'
  | 'credit_account_observed'
  | 'credit_decision_observed'
  // location
  | 'location_observed'
  | 'geofence_transition_observed'
  // derivatives
  | 'trading_account_connected'
  | 'trading_account_disconnected'
  | 'trading_account_authorized'
  | 'trading_account_deauthorized'
  | 'trading_agent_enabled'
  | 'trading_agent_disabled'
  | 'trade_intent_created'
  | 'trade_approval_requested'
  | 'trade_approval_resolved'
  | 'risk_policy_updated'
  | 'human_trade_override_recorded'
  | 'derivatives_venue_registered'
  | 'derivatives_venue_deployment_registered'
  | 'derivatives_instrument_registered'
  | 'derivatives_market_registered'
  | 'derivatives_strategy_registered'
  | 'derivatives_strategy_version_registered'
  | 'derivatives_risk_policy_registered'
  | 'derivatives_account_linked'
  | 'derivatives_account_link_revoked'
  | 'derivatives_balance_snapshot_observed'
  | 'derivatives_collateral_change_observed'
  | 'derivatives_margin_snapshot_observed'
  | 'derivatives_order_observed'
  | 'derivatives_order_updated_observed'
  | 'derivatives_order_cancelled_observed'
  | 'derivatives_order_rejected_observed'
  | 'derivatives_order_expired_observed'
  | 'derivatives_fill_observed'
  | 'derivatives_fill_corrected'
  | 'derivatives_position_opened_observed'
  | 'derivatives_position_increased_observed'
  | 'derivatives_position_reduced_observed'
  | 'derivatives_position_closed_observed'
  | 'derivatives_position_liquidated_observed'
  | 'derivatives_position_adl_observed'
  | 'derivatives_position_settled_observed'
  | 'derivatives_position_corrected'
  | 'derivatives_funding_payment_observed'
  | 'derivatives_fee_observed'
  | 'derivatives_pnl_snapshot_materialized'
  | 'derivatives_exposure_snapshot_materialized'
  | 'derivatives_price_observation_recorded'
  | 'derivatives_market_status_changed'
  | 'derivatives_stream_gap_detected'
  | 'derivatives_stream_gap_recovered'
  | 'derivatives_stream_checkpoint_advanced'
  | 'derivatives_adapter_conformance_run'
  | 'derivatives_reconciliation_run_completed'
  | 'derivatives_reconciliation_variance_detected'
  | 'derivatives_reconciliation_variance_resolved'
  | 'derivatives_risk_threshold_breached'
  // stablecoin
  | 'stablecoin_transfer_observed'
  | 'stablecoin_payment_observed'
  | 'stablecoin_mint_observed'
  | 'stablecoin_burn_observed'
  | 'stablecoin_bridge_outbound_observed'
  | 'stablecoin_bridge_inbound_observed'
  | 'stablecoin_swap_observed'
  | 'stablecoin_x402_settlement_observed'
  | 'stablecoin_treasury_movement_observed'
  | 'stablecoin_payout_observed'
  | 'stablecoin_venue_deposit_observed'
  | 'stablecoin_venue_withdrawal_observed'
  | 'stablecoin_balance_snapshot_observed'
  | 'stablecoin_supply_snapshot_observed'
  | 'stablecoin_holder_concentration_observed'
  | 'stablecoin_valuation_observed'
  | 'stablecoin_depeg_detected'
  | 'stablecoin_depeg_resolved'
  | 'stablecoin_finality_confirmed'
  | 'stablecoin_reorg_detected'
  | 'stablecoin_observation_corrected'
  | 'stablecoin_reconciliation_run_completed'
  | 'stablecoin_reconciliation_variance_detected'
  | 'stablecoin_reconciliation_variance_resolved'
  | 'stablecoin_asset_registered'
  | 'stablecoin_deployment_registered'
  | 'stablecoin_support_asserted'
  | 'stablecoin_support_revoked'
  | 'stablecoin_flow_aggregate_materialized'
  | 'stablecoin_checkpoint_advanced'
  // interop
  | 'interop_provider_registered'
  | 'interop_gateway_registered'
  | 'interop_path_registered'
  | 'interop_application_registered'
  | 'interop_verification_actor_registered'
  | 'interop_message_discovered'
  | 'interop_message_sent_observed'
  | 'interop_message_source_confirmed'
  | 'interop_message_verification_observed'
  | 'interop_message_verified'
  | 'interop_message_delivery_attempt_observed'
  | 'interop_message_delivered'
  | 'interop_message_executed_observed'
  | 'interop_message_settled'
  | 'interop_message_failed'
  | 'interop_message_timeout'
  | 'interop_message_expired'
  | 'interop_message_cancelled'
  | 'interop_message_refunded_observed'
  | 'interop_message_recovered'
  | 'interop_message_reorged'
  | 'interop_message_corrected'
  | 'interop_message_correlated'
  | 'interop_intent_observed'
  | 'interop_intent_fulfilled_observed'
  | 'interop_asset_leg_locked_observed'
  | 'interop_asset_leg_burned_observed'
  | 'interop_asset_leg_minted_observed'
  | 'interop_asset_leg_released_observed'
  | 'interop_fee_observed'
  | 'interop_security_policy_snapshot_recorded'
  | 'interop_security_policy_changed'
  | 'interop_verification_quorum_observed'
  | 'interop_provider_checkpoint_advanced'
  | 'interop_stream_gap_detected'
  | 'interop_stream_gap_recovered'
  | 'interop_reconciliation_run_completed'
  | 'interop_reconciliation_variance_detected'
  | 'interop_reconciliation_variance_resolved'
  // privacy
  | 'data_subject_request_received'
  | 'data_subject_request_queued'
  | 'data_subject_request_denied'
  | 'erasure_completed'
  | 'erasure_failed'
  ;

export type EventFamily =
  | 'agent'
  | 'b2b'
  | 'commerce'
  | 'comms'
  | 'consent'
  | 'core'
  | 'credit'
  | 'derivatives'
  | 'ecommerce'
  | 'exposure'
  | 'friction'
  | 'identity'
  | 'identity_lc'
  | 'interaction'
  | 'interop'
  | 'journey'
  | 'location'
  | 'outcome'
  | 'privacy'
  | 'reward'
  | 'server'
  | 'stablecoin'
  | 'wallet'
  | 'web3_lc'
  | 'x402'
  ;

/** Map from each event type to its family. */
export const EVENT_FAMILY: Record<EventType, EventFamily> = {
  track: 'core',
  page: 'core',
  screen: 'core',
  heartbeat: 'core',
  error: 'core',
  performance: 'core',
  experiment: 'core',
  sdk_loaded: 'core',
  sdk_initialized: 'core',
  sdk_init_failed: 'core',
  sdk_config_loaded: 'core',
  sdk_config_failed: 'core',
  sdk_batch_sent: 'core',
  sdk_batch_accepted: 'core',
  sdk_batch_rejected: 'core',
  sdk_version_deprecated: 'core',
  sdk_version_unsupported: 'core',
  session_started: 'core',
  journey_started: 'journey',
  journey_paused: 'journey',
  journey_resumed: 'journey',
  journey_continued: 'journey',
  journey_completed: 'journey',
  journey_abandoned: 'journey',
  journey_checkpoint: 'journey',
  navigation_intent: 'journey',
  navigation_arrival: 'journey',
  deep_link_opened: 'journey',
  app_install_attributed: 'journey',
  deferred_attribution_resolved: 'journey',
  qr_code_scanned: 'journey',
  nfc_tag_read: 'journey',
  app_clip_invoked: 'journey',
  identify: 'identity',
  consent: 'consent',
  conversion: 'commerce',
  payment_initiated: 'commerce',
  payment_completed: 'commerce',
  payment_failed: 'commerce',
  approval_requested: 'commerce',
  approval_resolved: 'commerce',
  entitlement_granted: 'commerce',
  entitlement_revoked: 'commerce',
  access_granted: 'commerce',
  access_denied: 'commerce',
  wallet: 'wallet',
  transaction: 'wallet',
  contract_action: 'wallet',
  agent_task: 'agent',
  agent_decision: 'agent',
  a2h_interaction: 'agent',
  agent_registered: 'agent',
  agent_updated: 'agent',
  agent_authorized: 'agent',
  agent_deauthorized: 'agent',
  agent_capability_granted: 'agent',
  agent_capability_revoked: 'agent',
  agent_task_created: 'agent',
  agent_task_decomposed: 'agent',
  agent_task_started: 'agent',
  agent_task_completed: 'agent',
  agent_task_failed: 'agent',
  agent_tool_called: 'agent',
  agent_resource_requested: 'agent',
  agent_delegated_task: 'agent',
  agent_subagent_spawned: 'agent',
  agent_policy_evaluated: 'agent',
  agent_handoff: 'agent',
  agent_escalated_to_human: 'agent',
  agent_outcome_recorded: 'agent',
  reward_action_queued: 'reward',
  reward_proof_generated: 'reward',
  reward_delivered: 'reward',
  reward_claim_submitted: 'reward',
  x402_payment: 'x402',
  x402_resource_requested: 'x402',
  x402_payment_required: 'x402',
  x402_quote_received: 'x402',
  x402_authorization_requested: 'x402',
  x402_authorization_resolved: 'x402',
  x402_payment_intent_created: 'x402',
  x402_payment_submitted: 'x402',
  x402_payment_settled: 'x402',
  x402_payment_failed: 'x402',
  x402_payment_timeout: 'x402',
  x402_receipt_verified: 'x402',
  x402_access_granted: 'x402',
  x402_access_denied: 'x402',
  x402_refund_or_reversal: 'x402',
  agentic_account_observed: 'agent',
  agentic_account_connected_observed: 'agent',
  agentic_account_disconnected_observed: 'agent',
  agent_budget_observed: 'agent',
  agent_budget_changed_observed: 'agent',
  agent_permission_observed: 'agent',
  agent_mcp_connection_observed: 'agent',
  agent_tool_observed: 'agent',
  agent_tool_invocation_observed: 'agent',
  agent_activity_observed: 'agent',
  agent_risk_signal_observed: 'agent',
  agent_notification_observed: 'agent',
  agent_strategy_observed: 'agent',
  agent_trade_intent_observed: 'agent',
  agent_trade_order_observed: 'agent',
  agent_trade_fill_observed: 'agent',
  agent_trade_rejection_observed: 'agent',
  agent_position_observed: 'agent',
  agent_portfolio_snapshot_observed: 'agent',
  agent_performance_snapshot_observed: 'agent',
  agent_disconnect_observed: 'agent',
  agent_inbox_observed: 'agent',
  agent_email_address_observed: 'agent',
  agent_thread_observed: 'agent',
  agent_message_received_observed: 'agent',
  agent_message_sent_observed: 'agent',
  agent_reply_observed: 'agent',
  agent_attachment_observed: 'agent',
  agent_attachment_parsed_observed: 'agent',
  agent_otp_detected_observed: 'agent',
  agent_invoice_detected_observed: 'agent',
  agent_receipt_detected_observed: 'agent',
  agent_calendar_intent_observed: 'agent',
  agent_support_route_observed: 'agent',
  agent_semantic_search_observed: 'agent',
  agent_data_extraction_observed: 'agent',
  x402_resource_request_observed: 'x402',
  x402_challenge_observed: 'x402',
  x402_payment_requirement_observed: 'x402',
  x402_signature_observed: 'x402',
  x402_verification_observed: 'x402',
  x402_settlement_observed: 'x402',
  x402_resource_access_observed: 'x402',
  x402_resource_access_denied_observed: 'x402',
  x402_failure_observed: 'x402',
  x402_replay_risk_observed: 'x402',
  x402_provider_observed: 'x402',
  content_impression: 'exposure',
  recommendation_exposed: 'exposure',
  offer_exposed: 'exposure',
  feature_exposed: 'exposure',
  search_result_exposed: 'exposure',
  ad_exposed: 'exposure',
  notification_presented: 'exposure',
  decision_observed: 'exposure',
  outcome_observed: 'outcome',
  goal_achieved: 'outcome',
  goal_failed: 'outcome',
  recommendation_accepted: 'outcome',
  recommendation_rejected: 'outcome',
  feedback_submitted: 'outcome',
  retention_observed: 'outcome',
  churn_observed: 'outcome',
  human_override_observed: 'outcome',
  organization_observed: 'b2b',
  workspace_created: 'b2b',
  workspace_updated: 'b2b',
  member_invited: 'b2b',
  member_joined: 'b2b',
  member_removed: 'b2b',
  role_changed: 'b2b',
  seat_assigned: 'b2b',
  seat_released: 'b2b',
  integration_connected: 'b2b',
  integration_disconnected: 'b2b',
  service_account_created: 'b2b',
  service_account_revoked: 'b2b',
  api_key_created: 'b2b',
  api_key_revoked: 'b2b',
  project_created: 'b2b',
  project_archived: 'b2b',
  workflow_started: 'b2b',
  workflow_completed: 'b2b',
  workflow_failed: 'b2b',
  product_viewed: 'ecommerce',
  cart_item_added: 'ecommerce',
  cart_item_removed: 'ecommerce',
  cart_updated: 'ecommerce',
  coupon_applied: 'ecommerce',
  checkout_started: 'ecommerce',
  checkout_step_completed: 'ecommerce',
  order_completed: 'ecommerce',
  order_cancelled: 'ecommerce',
  order_refunded: 'ecommerce',
  chargeback_observed: 'ecommerce',
  subscription_started: 'ecommerce',
  trial_started: 'ecommerce',
  trial_converted: 'ecommerce',
  subscription_renewed: 'ecommerce',
  subscription_upgrade_observed: 'ecommerce',
  subscription_downgrade_observed: 'ecommerce',
  subscription_cancelled: 'ecommerce',
  invoice_issued: 'ecommerce',
  invoice_paid: 'ecommerce',
  invoice_failed: 'ecommerce',
  dunning_started: 'ecommerce',
  dunning_resolved: 'ecommerce',
  dead_click_observed: 'friction',
  rage_click_observed: 'friction',
  scroll_depth_observed: 'friction',
  form_started: 'friction',
  form_field_interaction: 'friction',
  form_validation_failed: 'friction',
  form_submitted: 'friction',
  form_abandoned: 'friction',
  search_reformulated: 'friction',
  retry_observed: 'friction',
  journey_stalled: 'friction',
  backtrack_observed: 'friction',
  surface_entered: 'interaction',
  surface_exited: 'interaction',
  interaction_observed: 'interaction',
  ui_interaction_observed: 'interaction',
  feature_started: 'interaction',
  feature_completed: 'interaction',
  feature_abandoned: 'interaction',
  action_attempted: 'interaction',
  action_succeeded: 'interaction',
  action_failed: 'interaction',
  action_cancelled: 'interaction',
  active_interval_observed: 'interaction',
  api_request_observed: 'server',
  webhook_delivery_observed: 'server',
  connector_sync_started: 'server',
  connector_sync_completed: 'server',
  connector_sync_failed: 'server',
  job_started: 'server',
  job_completed: 'server',
  job_failed: 'server',
  rate_limit_observed: 'server',
  dependency_failure_observed: 'server',
  export_completed: 'server',
  sdk_heartbeat_received: 'server',
  sdk_heartbeat_failed: 'server',
  signup_started: 'identity_lc',
  signup_completed: 'identity_lc',
  login_succeeded: 'identity_lc',
  login_failed: 'identity_lc',
  logout_observed: 'identity_lc',
  sso_observed: 'identity_lc',
  mfa_challenge_observed: 'identity_lc',
  identity_verified: 'identity_lc',
  alias_link_requested: 'identity_lc',
  alias_link_confirmed: 'identity_lc',
  alias_revoked: 'identity_lc',
  account_recovery_started: 'identity_lc',
  account_recovery_completed: 'identity_lc',
  device_registered: 'identity_lc',
  device_revoked: 'identity_lc',
  agent_evaluation_observed: 'agent',
  agent_cost_observed: 'agent',
  ai_invocation_observed: 'agent',
  ai_invocation_client_observed: 'agent',
  agent_grounding_observed: 'agent',
  agent_guardrail_observed: 'agent',
  agent_human_override_observed: 'agent',
  agent_objective_created: 'agent',
  agent_objective_started: 'agent',
  agent_objective_modified: 'agent',
  agent_objective_completed: 'agent',
  agent_objective_failed: 'agent',
  agent_objective_abandoned: 'agent',
  agent_information_retrieved: 'agent',
  agent_source_consulted: 'agent',
  agent_context_received: 'agent',
  agent_decision_started: 'agent',
  agent_candidate_considered: 'agent',
  agent_candidate_rejected: 'agent',
  agent_action_selected: 'agent',
  agent_decision_completed: 'agent',
  agent_authorization_requested: 'agent',
  agent_authorization_granted: 'agent',
  agent_authorization_denied: 'agent',
  agent_tool_retried: 'agent',
  agent_tool_switched: 'agent',
  agent_terminated: 'agent',
  agent_task_returned: 'agent',
  agent_execution_started: 'agent',
  agent_execution_succeeded: 'agent',
  agent_execution_failed: 'agent',
  agent_execution_aborted: 'agent',
  agent_quote_received: 'agent',
  agent_price_evaluated: 'agent',
  agent_transaction_initiated: 'agent',
  agent_transaction_authorized: 'agent',
  agent_transaction_settled: 'agent',
  agent_transaction_failed: 'agent',
  agent_message_generated: 'agent',
  agent_memory_created: 'agent',
  agent_memory_retrieved: 'agent',
  agent_memory_updated: 'agent',
  agent_memory_invalidated: 'agent',
  agent_memory_expired: 'agent',
  transaction_pending_observed: 'web3_lc',
  transaction_confirmed_observed: 'web3_lc',
  transaction_reverted_observed: 'web3_lc',
  transaction_reorged_observed: 'web3_lc',
  token_approval_observed: 'web3_lc',
  allowance_changed_observed: 'web3_lc',
  bridge_transfer_observed: 'web3_lc',
  settlement_finality_observed: 'web3_lc',
  notification_delivered: 'comms',
  notification_opened: 'comms',
  notification_clicked: 'comms',
  email_delivered: 'comms',
  email_opened: 'comms',
  email_clicked: 'comms',
  email_bounced: 'comms',
  email_queued: 'comms',
  email_processed: 'comms',
  email_sent: 'comms',
  email_deferred: 'comms',
  email_dropped: 'comms',
  email_replied: 'comms',
  email_spam_complaint: 'comms',
  email_suppressed: 'comms',
  message_received_observed: 'comms',
  message_sent_observed: 'comms',
  message_replied_observed: 'comms',
  unsubscribe_observed: 'comms',
  support_case_created: 'comms',
  support_case_resolved: 'comms',
  support_case_escalated: 'comms',
  support_sla_breached: 'comms',
  credit_signal_observed: 'credit',
  credit_account_observed: 'credit',
  credit_decision_observed: 'credit',
  location_observed: 'location',
  geofence_transition_observed: 'location',
  trading_account_connected: 'derivatives',
  trading_account_disconnected: 'derivatives',
  trading_account_authorized: 'derivatives',
  trading_account_deauthorized: 'derivatives',
  trading_agent_enabled: 'derivatives',
  trading_agent_disabled: 'derivatives',
  trade_intent_created: 'derivatives',
  trade_approval_requested: 'derivatives',
  trade_approval_resolved: 'derivatives',
  risk_policy_updated: 'derivatives',
  human_trade_override_recorded: 'derivatives',
  stablecoin_transfer_observed: 'stablecoin',
  stablecoin_payment_observed: 'stablecoin',
  stablecoin_mint_observed: 'stablecoin',
  stablecoin_burn_observed: 'stablecoin',
  stablecoin_bridge_outbound_observed: 'stablecoin',
  stablecoin_bridge_inbound_observed: 'stablecoin',
  stablecoin_swap_observed: 'stablecoin',
  stablecoin_x402_settlement_observed: 'stablecoin',
  stablecoin_treasury_movement_observed: 'stablecoin',
  stablecoin_payout_observed: 'stablecoin',
  stablecoin_venue_deposit_observed: 'stablecoin',
  stablecoin_venue_withdrawal_observed: 'stablecoin',
  stablecoin_balance_snapshot_observed: 'stablecoin',
  stablecoin_supply_snapshot_observed: 'stablecoin',
  stablecoin_holder_concentration_observed: 'stablecoin',
  stablecoin_valuation_observed: 'stablecoin',
  stablecoin_depeg_detected: 'stablecoin',
  stablecoin_depeg_resolved: 'stablecoin',
  stablecoin_finality_confirmed: 'stablecoin',
  stablecoin_reorg_detected: 'stablecoin',
  stablecoin_observation_corrected: 'stablecoin',
  stablecoin_reconciliation_run_completed: 'stablecoin',
  stablecoin_reconciliation_variance_detected: 'stablecoin',
  stablecoin_reconciliation_variance_resolved: 'stablecoin',
  stablecoin_asset_registered: 'stablecoin',
  stablecoin_deployment_registered: 'stablecoin',
  stablecoin_support_asserted: 'stablecoin',
  stablecoin_support_revoked: 'stablecoin',
  stablecoin_flow_aggregate_materialized: 'stablecoin',
  stablecoin_checkpoint_advanced: 'stablecoin',
  derivatives_venue_registered: 'derivatives',
  derivatives_venue_deployment_registered: 'derivatives',
  derivatives_instrument_registered: 'derivatives',
  derivatives_market_registered: 'derivatives',
  derivatives_strategy_registered: 'derivatives',
  derivatives_strategy_version_registered: 'derivatives',
  derivatives_risk_policy_registered: 'derivatives',
  derivatives_account_linked: 'derivatives',
  derivatives_account_link_revoked: 'derivatives',
  derivatives_balance_snapshot_observed: 'derivatives',
  derivatives_collateral_change_observed: 'derivatives',
  derivatives_margin_snapshot_observed: 'derivatives',
  derivatives_order_observed: 'derivatives',
  derivatives_order_updated_observed: 'derivatives',
  derivatives_order_cancelled_observed: 'derivatives',
  derivatives_order_rejected_observed: 'derivatives',
  derivatives_order_expired_observed: 'derivatives',
  derivatives_fill_observed: 'derivatives',
  derivatives_fill_corrected: 'derivatives',
  derivatives_position_opened_observed: 'derivatives',
  derivatives_position_increased_observed: 'derivatives',
  derivatives_position_reduced_observed: 'derivatives',
  derivatives_position_closed_observed: 'derivatives',
  derivatives_position_liquidated_observed: 'derivatives',
  derivatives_position_adl_observed: 'derivatives',
  derivatives_position_settled_observed: 'derivatives',
  derivatives_position_corrected: 'derivatives',
  derivatives_funding_payment_observed: 'derivatives',
  derivatives_fee_observed: 'derivatives',
  derivatives_pnl_snapshot_materialized: 'derivatives',
  derivatives_exposure_snapshot_materialized: 'derivatives',
  derivatives_price_observation_recorded: 'derivatives',
  derivatives_market_status_changed: 'derivatives',
  derivatives_stream_gap_detected: 'derivatives',
  derivatives_stream_gap_recovered: 'derivatives',
  derivatives_stream_checkpoint_advanced: 'derivatives',
  derivatives_adapter_conformance_run: 'derivatives',
  derivatives_reconciliation_run_completed: 'derivatives',
  derivatives_reconciliation_variance_detected: 'derivatives',
  derivatives_reconciliation_variance_resolved: 'derivatives',
  derivatives_risk_threshold_breached: 'derivatives',
  interop_provider_registered: 'interop',
  interop_gateway_registered: 'interop',
  interop_path_registered: 'interop',
  interop_application_registered: 'interop',
  interop_verification_actor_registered: 'interop',
  interop_message_discovered: 'interop',
  interop_message_sent_observed: 'interop',
  interop_message_source_confirmed: 'interop',
  interop_message_verification_observed: 'interop',
  interop_message_verified: 'interop',
  interop_message_delivery_attempt_observed: 'interop',
  interop_message_delivered: 'interop',
  interop_message_executed_observed: 'interop',
  interop_message_settled: 'interop',
  interop_message_failed: 'interop',
  interop_message_timeout: 'interop',
  interop_message_expired: 'interop',
  interop_message_cancelled: 'interop',
  interop_message_refunded_observed: 'interop',
  interop_message_recovered: 'interop',
  interop_message_reorged: 'interop',
  interop_message_corrected: 'interop',
  interop_message_correlated: 'interop',
  interop_intent_observed: 'interop',
  interop_intent_fulfilled_observed: 'interop',
  interop_asset_leg_locked_observed: 'interop',
  interop_asset_leg_burned_observed: 'interop',
  interop_asset_leg_minted_observed: 'interop',
  interop_asset_leg_released_observed: 'interop',
  interop_fee_observed: 'interop',
  interop_security_policy_snapshot_recorded: 'interop',
  interop_security_policy_changed: 'interop',
  interop_verification_quorum_observed: 'interop',
  interop_provider_checkpoint_advanced: 'interop',
  interop_stream_gap_detected: 'interop',
  interop_stream_gap_recovered: 'interop',
  interop_reconciliation_run_completed: 'interop',
  interop_reconciliation_variance_detected: 'interop',
  interop_reconciliation_variance_resolved: 'interop',
  data_subject_request_received: 'privacy',
  data_subject_request_queued: 'privacy',
  data_subject_request_denied: 'privacy',
  erasure_completed: 'privacy',
  erasure_failed: 'privacy',
};

/**
 * Primary required consent purpose for each event type.
 * Compatibility map. Also check MULTI_PURPOSE_EVENTS before processing.
 */
export const EVENT_CONSENT_PURPOSE: Record<EventType, string> = {
  track: 'analytics',
  page: 'analytics',
  screen: 'analytics',
  heartbeat: 'analytics',
  error: 'analytics',
  performance: 'analytics',
  experiment: 'marketing',
  sdk_loaded: 'analytics',
  sdk_initialized: 'analytics',
  sdk_init_failed: 'analytics',
  sdk_config_loaded: 'analytics',
  sdk_config_failed: 'analytics',
  sdk_batch_sent: 'analytics',
  sdk_batch_accepted: 'analytics',
  sdk_batch_rejected: 'analytics',
  sdk_version_deprecated: 'analytics',
  sdk_version_unsupported: 'analytics',
  session_started: 'analytics',
  journey_started: 'analytics',
  journey_paused: 'analytics',
  journey_resumed: 'analytics',
  journey_continued: 'analytics',
  journey_completed: 'analytics',
  journey_abandoned: 'analytics',
  journey_checkpoint: 'analytics',
  navigation_intent: 'analytics',
  navigation_arrival: 'analytics',
  deep_link_opened: 'analytics',
  app_install_attributed: 'analytics',
  deferred_attribution_resolved: 'analytics',
  qr_code_scanned: 'analytics',
  nfc_tag_read: 'analytics',
  app_clip_invoked: 'analytics',
  identify: 'analytics',
  consent: 'analytics',
  conversion: 'marketing',
  payment_initiated: 'commerce',
  payment_completed: 'commerce',
  payment_failed: 'commerce',
  approval_requested: 'commerce',
  approval_resolved: 'commerce',
  entitlement_granted: 'commerce',
  entitlement_revoked: 'commerce',
  access_granted: 'commerce',
  access_denied: 'commerce',
  wallet: 'web3',
  transaction: 'web3',
  contract_action: 'web3',
  agent_task: 'agent',
  agent_decision: 'agent',
  a2h_interaction: 'agent',
  agent_registered: 'agent',
  agent_updated: 'agent',
  agent_authorized: 'agent',
  agent_deauthorized: 'agent',
  agent_capability_granted: 'agent',
  agent_capability_revoked: 'agent',
  agent_task_created: 'agent',
  agent_task_decomposed: 'agent',
  agent_task_started: 'agent',
  agent_task_completed: 'agent',
  agent_task_failed: 'agent',
  agent_tool_called: 'agent',
  agent_resource_requested: 'agent',
  agent_delegated_task: 'agent',
  agent_subagent_spawned: 'agent',
  agent_policy_evaluated: 'agent',
  agent_handoff: 'agent',
  agent_escalated_to_human: 'agent',
  agent_outcome_recorded: 'agent',
  reward_action_queued: 'commerce',
  reward_proof_generated: 'commerce',
  reward_delivered: 'commerce',
  reward_claim_submitted: 'commerce',
  x402_payment: 'commerce',
  x402_resource_requested: 'commerce',
  x402_payment_required: 'commerce',
  x402_quote_received: 'commerce',
  x402_authorization_requested: 'commerce',
  x402_authorization_resolved: 'commerce',
  x402_payment_intent_created: 'commerce',
  x402_payment_submitted: 'commerce',
  x402_payment_settled: 'commerce',
  x402_payment_failed: 'commerce',
  x402_payment_timeout: 'commerce',
  x402_receipt_verified: 'commerce',
  x402_access_granted: 'commerce',
  x402_access_denied: 'commerce',
  x402_refund_or_reversal: 'commerce',
  agentic_account_observed: 'agent',
  agentic_account_connected_observed: 'agent',
  agentic_account_disconnected_observed: 'agent',
  agent_budget_observed: 'agent',
  agent_budget_changed_observed: 'agent',
  agent_permission_observed: 'agent',
  agent_mcp_connection_observed: 'agent',
  agent_tool_observed: 'agent',
  agent_tool_invocation_observed: 'agent',
  agent_activity_observed: 'agent',
  agent_risk_signal_observed: 'agent',
  agent_notification_observed: 'agent',
  agent_strategy_observed: 'agent',
  agent_trade_intent_observed: 'agent',
  agent_trade_order_observed: 'financial_activity',
  agent_trade_fill_observed: 'financial_activity',
  agent_trade_rejection_observed: 'agent',
  agent_position_observed: 'financial_activity',
  agent_portfolio_snapshot_observed: 'financial_activity',
  agent_performance_snapshot_observed: 'financial_activity',
  agent_disconnect_observed: 'agent',
  agent_inbox_observed: 'agent',
  agent_email_address_observed: 'agent',
  agent_thread_observed: 'agent',
  agent_message_received_observed: 'agent',
  agent_message_sent_observed: 'agent',
  agent_reply_observed: 'agent',
  agent_attachment_observed: 'agent',
  agent_attachment_parsed_observed: 'agent',
  agent_otp_detected_observed: 'agent',
  agent_invoice_detected_observed: 'agent',
  agent_receipt_detected_observed: 'agent',
  agent_calendar_intent_observed: 'agent',
  agent_support_route_observed: 'agent',
  agent_semantic_search_observed: 'agent',
  agent_data_extraction_observed: 'agent',
  x402_resource_request_observed: 'commerce',
  x402_challenge_observed: 'commerce',
  x402_payment_requirement_observed: 'commerce',
  x402_signature_observed: 'commerce',
  x402_verification_observed: 'commerce',
  x402_settlement_observed: 'commerce',
  x402_resource_access_observed: 'commerce',
  x402_resource_access_denied_observed: 'commerce',
  x402_failure_observed: 'commerce',
  x402_replay_risk_observed: 'commerce',
  x402_provider_observed: 'commerce',
  content_impression: 'analytics',
  recommendation_exposed: 'analytics',
  offer_exposed: 'analytics',
  feature_exposed: 'analytics',
  search_result_exposed: 'analytics',
  ad_exposed: 'marketing',
  notification_presented: 'analytics',
  decision_observed: 'analytics',
  outcome_observed: 'analytics',
  goal_achieved: 'analytics',
  goal_failed: 'analytics',
  recommendation_accepted: 'analytics',
  recommendation_rejected: 'analytics',
  feedback_submitted: 'analytics',
  retention_observed: 'analytics',
  churn_observed: 'analytics',
  human_override_observed: 'analytics',
  organization_observed: 'analytics',
  workspace_created: 'analytics',
  workspace_updated: 'analytics',
  member_invited: 'analytics',
  member_joined: 'analytics',
  member_removed: 'analytics',
  role_changed: 'analytics',
  seat_assigned: 'analytics',
  seat_released: 'analytics',
  integration_connected: 'analytics',
  integration_disconnected: 'analytics',
  service_account_created: 'analytics',
  service_account_revoked: 'analytics',
  api_key_created: 'analytics',
  api_key_revoked: 'analytics',
  project_created: 'analytics',
  project_archived: 'analytics',
  workflow_started: 'analytics',
  workflow_completed: 'analytics',
  workflow_failed: 'analytics',
  product_viewed: 'commerce',
  cart_item_added: 'commerce',
  cart_item_removed: 'commerce',
  cart_updated: 'commerce',
  coupon_applied: 'commerce',
  checkout_started: 'commerce',
  checkout_step_completed: 'commerce',
  order_completed: 'commerce',
  order_cancelled: 'commerce',
  order_refunded: 'commerce',
  chargeback_observed: 'commerce',
  subscription_started: 'commerce',
  trial_started: 'commerce',
  trial_converted: 'commerce',
  subscription_renewed: 'commerce',
  subscription_upgrade_observed: 'commerce',
  subscription_downgrade_observed: 'commerce',
  subscription_cancelled: 'commerce',
  invoice_issued: 'commerce',
  invoice_paid: 'commerce',
  invoice_failed: 'commerce',
  dunning_started: 'commerce',
  dunning_resolved: 'commerce',
  dead_click_observed: 'analytics',
  rage_click_observed: 'analytics',
  scroll_depth_observed: 'analytics',
  form_started: 'analytics',
  form_field_interaction: 'analytics',
  form_validation_failed: 'analytics',
  form_submitted: 'analytics',
  form_abandoned: 'analytics',
  search_reformulated: 'analytics',
  retry_observed: 'analytics',
  journey_stalled: 'analytics',
  backtrack_observed: 'analytics',
  surface_entered: 'analytics',
  surface_exited: 'analytics',
  interaction_observed: 'analytics',
  ui_interaction_observed: 'analytics',
  feature_started: 'analytics',
  feature_completed: 'analytics',
  feature_abandoned: 'analytics',
  action_attempted: 'analytics',
  action_succeeded: 'analytics',
  action_failed: 'analytics',
  action_cancelled: 'analytics',
  active_interval_observed: 'analytics',
  api_request_observed: 'analytics',
  webhook_delivery_observed: 'analytics',
  connector_sync_started: 'analytics',
  connector_sync_completed: 'analytics',
  connector_sync_failed: 'analytics',
  job_started: 'analytics',
  job_completed: 'analytics',
  job_failed: 'analytics',
  rate_limit_observed: 'analytics',
  dependency_failure_observed: 'analytics',
  export_completed: 'analytics',
  sdk_heartbeat_received: 'analytics',
  sdk_heartbeat_failed: 'analytics',
  signup_started: 'analytics',
  signup_completed: 'analytics',
  login_succeeded: 'analytics',
  login_failed: 'analytics',
  logout_observed: 'analytics',
  sso_observed: 'analytics',
  mfa_challenge_observed: 'analytics',
  identity_verified: 'analytics',
  alias_link_requested: 'analytics',
  alias_link_confirmed: 'analytics',
  alias_revoked: 'analytics',
  account_recovery_started: 'analytics',
  account_recovery_completed: 'analytics',
  device_registered: 'analytics',
  device_revoked: 'analytics',
  agent_evaluation_observed: 'agent',
  agent_cost_observed: 'agent',
  ai_invocation_observed: 'agent',
  ai_invocation_client_observed: 'agent',
  agent_grounding_observed: 'agent',
  agent_guardrail_observed: 'agent',
  agent_human_override_observed: 'agent',
  agent_objective_created: 'agent',
  agent_objective_started: 'agent',
  agent_objective_modified: 'agent',
  agent_objective_completed: 'agent',
  agent_objective_failed: 'agent',
  agent_objective_abandoned: 'agent',
  agent_information_retrieved: 'agent',
  agent_source_consulted: 'agent',
  agent_context_received: 'agent',
  agent_decision_started: 'agent',
  agent_candidate_considered: 'agent',
  agent_candidate_rejected: 'agent',
  agent_action_selected: 'agent',
  agent_decision_completed: 'agent',
  agent_authorization_requested: 'agent',
  agent_authorization_granted: 'agent',
  agent_authorization_denied: 'agent',
  agent_tool_retried: 'agent',
  agent_tool_switched: 'agent',
  agent_terminated: 'agent',
  agent_task_returned: 'agent',
  agent_execution_started: 'agent',
  agent_execution_succeeded: 'agent',
  agent_execution_failed: 'agent',
  agent_execution_aborted: 'agent',
  agent_quote_received: 'financial_activity',
  agent_price_evaluated: 'financial_activity',
  agent_transaction_initiated: 'financial_activity',
  agent_transaction_authorized: 'financial_activity',
  agent_transaction_settled: 'financial_activity',
  agent_transaction_failed: 'financial_activity',
  agent_message_generated: 'agent',
  agent_memory_created: 'agent',
  agent_memory_retrieved: 'agent',
  agent_memory_updated: 'agent',
  agent_memory_invalidated: 'agent',
  agent_memory_expired: 'agent',
  transaction_pending_observed: 'web3',
  transaction_confirmed_observed: 'web3',
  transaction_reverted_observed: 'web3',
  transaction_reorged_observed: 'web3',
  token_approval_observed: 'web3',
  allowance_changed_observed: 'web3',
  bridge_transfer_observed: 'web3',
  settlement_finality_observed: 'web3',
  notification_delivered: 'analytics',
  notification_opened: 'analytics',
  notification_clicked: 'analytics',
  email_delivered: 'marketing',
  email_opened: 'marketing',
  email_clicked: 'marketing',
  email_bounced: 'marketing',
  email_queued: 'marketing',
  email_processed: 'marketing',
  email_sent: 'marketing',
  email_deferred: 'marketing',
  email_dropped: 'marketing',
  email_replied: 'marketing',
  email_spam_complaint: 'marketing',
  email_suppressed: 'marketing',
  message_received_observed: 'analytics',
  message_sent_observed: 'analytics',
  message_replied_observed: 'analytics',
  unsubscribe_observed: 'marketing',
  support_case_created: 'analytics',
  support_case_resolved: 'analytics',
  support_case_escalated: 'analytics',
  support_sla_breached: 'analytics',
  credit_signal_observed: 'credit',
  credit_account_observed: 'credit',
  credit_decision_observed: 'credit',
  location_observed: 'location',
  geofence_transition_observed: 'location',
  trading_account_connected: 'financial_activity',
  trading_account_disconnected: 'financial_activity',
  trading_account_authorized: 'financial_activity',
  trading_account_deauthorized: 'financial_activity',
  trading_agent_enabled: 'financial_activity',
  trading_agent_disabled: 'financial_activity',
  trade_intent_created: 'financial_activity',
  trade_approval_requested: 'financial_activity',
  trade_approval_resolved: 'financial_activity',
  risk_policy_updated: 'financial_activity',
  human_trade_override_recorded: 'financial_activity',
  stablecoin_transfer_observed: 'economic_observability',
  stablecoin_payment_observed: 'economic_observability',
  stablecoin_mint_observed: 'economic_observability',
  stablecoin_burn_observed: 'economic_observability',
  stablecoin_bridge_outbound_observed: 'economic_observability',
  stablecoin_bridge_inbound_observed: 'economic_observability',
  stablecoin_swap_observed: 'economic_observability',
  stablecoin_x402_settlement_observed: 'economic_observability',
  stablecoin_treasury_movement_observed: 'economic_observability',
  stablecoin_payout_observed: 'economic_observability',
  stablecoin_venue_deposit_observed: 'economic_observability',
  stablecoin_venue_withdrawal_observed: 'economic_observability',
  stablecoin_balance_snapshot_observed: 'economic_observability',
  stablecoin_supply_snapshot_observed: 'economic_observability',
  stablecoin_holder_concentration_observed: 'economic_observability',
  stablecoin_valuation_observed: 'economic_observability',
  stablecoin_depeg_detected: 'economic_observability',
  stablecoin_depeg_resolved: 'economic_observability',
  stablecoin_finality_confirmed: 'economic_observability',
  stablecoin_reorg_detected: 'economic_observability',
  stablecoin_observation_corrected: 'economic_observability',
  stablecoin_reconciliation_run_completed: 'economic_observability',
  stablecoin_reconciliation_variance_detected: 'economic_observability',
  stablecoin_reconciliation_variance_resolved: 'economic_observability',
  stablecoin_asset_registered: 'economic_observability',
  stablecoin_deployment_registered: 'economic_observability',
  stablecoin_support_asserted: 'economic_observability',
  stablecoin_support_revoked: 'economic_observability',
  stablecoin_flow_aggregate_materialized: 'economic_observability',
  stablecoin_checkpoint_advanced: 'economic_observability',
  derivatives_venue_registered: 'financial_activity',
  derivatives_venue_deployment_registered: 'financial_activity',
  derivatives_instrument_registered: 'financial_activity',
  derivatives_market_registered: 'financial_activity',
  derivatives_strategy_registered: 'financial_activity',
  derivatives_strategy_version_registered: 'financial_activity',
  derivatives_risk_policy_registered: 'financial_activity',
  derivatives_account_linked: 'financial_activity',
  derivatives_account_link_revoked: 'financial_activity',
  derivatives_balance_snapshot_observed: 'financial_activity',
  derivatives_collateral_change_observed: 'financial_activity',
  derivatives_margin_snapshot_observed: 'financial_activity',
  derivatives_order_observed: 'financial_activity',
  derivatives_order_updated_observed: 'financial_activity',
  derivatives_order_cancelled_observed: 'financial_activity',
  derivatives_order_rejected_observed: 'financial_activity',
  derivatives_order_expired_observed: 'financial_activity',
  derivatives_fill_observed: 'financial_activity',
  derivatives_fill_corrected: 'financial_activity',
  derivatives_position_opened_observed: 'financial_activity',
  derivatives_position_increased_observed: 'financial_activity',
  derivatives_position_reduced_observed: 'financial_activity',
  derivatives_position_closed_observed: 'financial_activity',
  derivatives_position_liquidated_observed: 'financial_activity',
  derivatives_position_adl_observed: 'financial_activity',
  derivatives_position_settled_observed: 'financial_activity',
  derivatives_position_corrected: 'financial_activity',
  derivatives_funding_payment_observed: 'financial_activity',
  derivatives_fee_observed: 'financial_activity',
  derivatives_pnl_snapshot_materialized: 'financial_activity',
  derivatives_exposure_snapshot_materialized: 'financial_activity',
  derivatives_price_observation_recorded: 'financial_activity',
  derivatives_market_status_changed: 'financial_activity',
  derivatives_stream_gap_detected: 'financial_activity',
  derivatives_stream_gap_recovered: 'financial_activity',
  derivatives_stream_checkpoint_advanced: 'financial_activity',
  derivatives_adapter_conformance_run: 'financial_activity',
  derivatives_reconciliation_run_completed: 'financial_activity',
  derivatives_reconciliation_variance_detected: 'financial_activity',
  derivatives_reconciliation_variance_resolved: 'financial_activity',
  derivatives_risk_threshold_breached: 'financial_activity',
  interop_provider_registered: 'cross_chain_observability',
  interop_gateway_registered: 'cross_chain_observability',
  interop_path_registered: 'cross_chain_observability',
  interop_application_registered: 'cross_chain_observability',
  interop_verification_actor_registered: 'cross_chain_observability',
  interop_message_discovered: 'cross_chain_observability',
  interop_message_sent_observed: 'cross_chain_observability',
  interop_message_source_confirmed: 'cross_chain_observability',
  interop_message_verification_observed: 'cross_chain_observability',
  interop_message_verified: 'cross_chain_observability',
  interop_message_delivery_attempt_observed: 'cross_chain_observability',
  interop_message_delivered: 'cross_chain_observability',
  interop_message_executed_observed: 'cross_chain_observability',
  interop_message_settled: 'cross_chain_observability',
  interop_message_failed: 'cross_chain_observability',
  interop_message_timeout: 'cross_chain_observability',
  interop_message_expired: 'cross_chain_observability',
  interop_message_cancelled: 'cross_chain_observability',
  interop_message_refunded_observed: 'cross_chain_observability',
  interop_message_recovered: 'cross_chain_observability',
  interop_message_reorged: 'cross_chain_observability',
  interop_message_corrected: 'cross_chain_observability',
  interop_message_correlated: 'cross_chain_observability',
  interop_intent_observed: 'cross_chain_observability',
  interop_intent_fulfilled_observed: 'cross_chain_observability',
  interop_asset_leg_locked_observed: 'cross_chain_observability',
  interop_asset_leg_burned_observed: 'cross_chain_observability',
  interop_asset_leg_minted_observed: 'cross_chain_observability',
  interop_asset_leg_released_observed: 'cross_chain_observability',
  interop_fee_observed: 'cross_chain_observability',
  interop_security_policy_snapshot_recorded: 'cross_chain_observability',
  interop_security_policy_changed: 'cross_chain_observability',
  interop_verification_quorum_observed: 'cross_chain_observability',
  interop_provider_checkpoint_advanced: 'cross_chain_observability',
  interop_stream_gap_detected: 'cross_chain_observability',
  interop_stream_gap_recovered: 'cross_chain_observability',
  interop_reconciliation_run_completed: 'cross_chain_observability',
  interop_reconciliation_variance_detected: 'cross_chain_observability',
  interop_reconciliation_variance_resolved: 'cross_chain_observability',
  data_subject_request_received: 'analytics',
  data_subject_request_queued: 'analytics',
  data_subject_request_denied: 'analytics',
  erasure_completed: 'analytics',
  erasure_failed: 'analytics',
};

/** All required grants for multi-purpose events, including the primary. */
export const MULTI_PURPOSE_EVENTS: Readonly<Partial<Record<string, readonly string[]>>> = {
  "content_impression": [
    "analytics",
    "personalization"
  ],
  "recommendation_exposed": [
    "analytics",
    "personalization"
  ],
  "offer_exposed": [
    "analytics",
    "personalization"
  ],
  "recommendation_accepted": [
    "analytics",
    "personalization"
  ],
  "recommendation_rejected": [
    "analytics",
    "personalization"
  ],
  "seat_assigned": [
    "analytics",
    "commerce"
  ],
  "seat_released": [
    "analytics",
    "commerce"
  ],
  "trading_agent_enabled": [
    "financial_activity",
    "agent"
  ],
  "trading_agent_disabled": [
    "financial_activity",
    "agent"
  ]
};

/** Canonical field-trust taxonomy rank (low -> high authority). */
export const TRUST_CLASS_ORDER = [
  'OBSERVED',
  'SOURCE_ASSERTED',
  'SOURCE_REFERENCE',
  'CLIENT_HINT',
  'SERVER_STAMPED',
  'RESOLVED',
  'DERIVED',
  'INFERRED',
  'PREDICTED',
  'OPERATOR_ASSERTED',
] as const;

/** A Contract Spine field-trust class. */
export type TrustClass = typeof TRUST_CLASS_ORDER[number];

/** Per-field trust declaration on an Envelope-A (BaseEvent) dotted path. */
export interface FieldTrustSpec {
  trustClass: TrustClass;
  sourceEmit?: boolean;
  minimumTrust?: TrustClass;
  level?: 'A' | 'B' | 'C';
  privacyClass?: string;
  retentionClass?: string;
  introducedVersion?: string;
}

/**
 * Per-event field-trust declarations. Dotted paths are into the Envelope-A
 * (BaseEvent) payload; unlisted fields default per fieldTrustDefaults.
 */
export const EVENT_FIELD_TRUST: Partial<Record<EventType, Record<string, FieldTrustSpec>>> = {
  track: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  page: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.page.url": { trustClass: 'OBSERVED' } },
  screen: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  heartbeat: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  error: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  performance: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.page.url": { trustClass: 'OBSERVED' } },
  experiment: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.page.url": { trustClass: 'OBSERVED' } },
  sdk_loaded: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_initialized: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_init_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_config_loaded: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_config_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_batch_sent: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_batch_accepted: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_batch_rejected: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_version_deprecated: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_version_unsupported: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  session_started: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  journey_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  journey_paused: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  journey_resumed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  journey_continued: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  journey_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  journey_abandoned: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  journey_checkpoint: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  navigation_intent: { "userId": { trustClass: 'CLIENT_HINT' } },
  navigation_arrival: { "userId": { trustClass: 'CLIENT_HINT' } },
  deep_link_opened: { "userId": { trustClass: 'CLIENT_HINT' } },
  qr_code_scanned: { "userId": { trustClass: 'CLIENT_HINT' } },
  nfc_tag_read: { "userId": { trustClass: 'CLIENT_HINT' } },
  identify: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  consent: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  conversion: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  payment_initiated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.external_ref": { trustClass: 'SOURCE_REFERENCE' }, "userId": { trustClass: 'CLIENT_HINT' } },
  payment_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.external_ref": { trustClass: 'SOURCE_REFERENCE' }, "userId": { trustClass: 'CLIENT_HINT' } },
  payment_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.external_ref": { trustClass: 'SOURCE_REFERENCE' }, "userId": { trustClass: 'CLIENT_HINT' } },
  approval_requested: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  approval_resolved: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  entitlement_granted: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  entitlement_revoked: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  access_granted: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  access_denied: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  wallet: { "properties.address": { trustClass: 'SOURCE_REFERENCE' }, "properties.chainId": { trustClass: 'SOURCE_REFERENCE' }, "properties.vm": { trustClass: 'SOURCE_REFERENCE' }, "userId": { trustClass: 'CLIENT_HINT' } },
  transaction: { "properties.txHash": { trustClass: 'SOURCE_REFERENCE' }, "properties.walletAddress": { trustClass: 'SOURCE_REFERENCE' }, "properties.chainId": { trustClass: 'SOURCE_REFERENCE' }, "properties.vm": { trustClass: 'SOURCE_REFERENCE' }, "userId": { trustClass: 'CLIENT_HINT' } },
  contract_action: { "properties.contract": { trustClass: 'SOURCE_REFERENCE' }, "userId": { trustClass: 'CLIENT_HINT' } },
  agent_task_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.paymentIntentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.settlementEventId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegationId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegatedToAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegatedToNamespace": { trustClass: 'SOURCE_REFERENCE' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' }, "context.actor_context": { trustClass: 'SOURCE_ASSERTED' }, "context.authority_context": { trustClass: 'SOURCE_REFERENCE' }, "context.execution_context": { trustClass: 'SOURCE_REFERENCE' }, "context.protocol_context": { trustClass: 'SOURCE_ASSERTED' }, "properties.runId": { trustClass: 'SOURCE_REFERENCE' }, "properties.parentRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentDefinitionId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentInstanceId": { trustClass: 'SOURCE_REFERENCE' }, "properties.controlMode": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationDepth": { trustClass: 'SOURCE_ASSERTED' } },
  agent_task_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.paymentIntentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.settlementEventId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegationId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegatedToAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegatedToNamespace": { trustClass: 'SOURCE_REFERENCE' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' }, "context.actor_context": { trustClass: 'SOURCE_ASSERTED' }, "context.authority_context": { trustClass: 'SOURCE_REFERENCE' }, "context.execution_context": { trustClass: 'SOURCE_REFERENCE' }, "context.protocol_context": { trustClass: 'SOURCE_ASSERTED' }, "properties.runId": { trustClass: 'SOURCE_REFERENCE' }, "properties.parentRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentDefinitionId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentInstanceId": { trustClass: 'SOURCE_REFERENCE' }, "properties.controlMode": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationDepth": { trustClass: 'SOURCE_ASSERTED' } },
  agent_task_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.paymentIntentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.settlementEventId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegationId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegatedToAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegatedToNamespace": { trustClass: 'SOURCE_REFERENCE' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' }, "context.actor_context": { trustClass: 'SOURCE_ASSERTED' }, "context.authority_context": { trustClass: 'SOURCE_REFERENCE' }, "context.execution_context": { trustClass: 'SOURCE_REFERENCE' }, "context.protocol_context": { trustClass: 'SOURCE_ASSERTED' }, "properties.runId": { trustClass: 'SOURCE_REFERENCE' }, "properties.parentRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentDefinitionId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentInstanceId": { trustClass: 'SOURCE_REFERENCE' }, "properties.controlMode": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationDepth": { trustClass: 'SOURCE_ASSERTED' } },
  agent_delegated_task: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegatedToAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.delegatedToNamespace": { trustClass: 'SOURCE_REFERENCE' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' }, "context.actor_context": { trustClass: 'SOURCE_ASSERTED' }, "context.authority_context": { trustClass: 'SOURCE_REFERENCE' }, "context.execution_context": { trustClass: 'SOURCE_REFERENCE' }, "context.protocol_context": { trustClass: 'SOURCE_ASSERTED' }, "properties.runId": { trustClass: 'SOURCE_REFERENCE' }, "properties.parentRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentDefinitionId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentInstanceId": { trustClass: 'SOURCE_REFERENCE' }, "properties.controlMode": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationDepth": { trustClass: 'SOURCE_ASSERTED' }, "properties.parentAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.childAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootAgentId": { trustClass: 'SOURCE_REFERENCE' } },
  agent_subagent_spawned: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.actor_context": { trustClass: 'SOURCE_ASSERTED' }, "context.authority_context": { trustClass: 'SOURCE_REFERENCE' }, "context.execution_context": { trustClass: 'SOURCE_REFERENCE' }, "context.protocol_context": { trustClass: 'SOURCE_ASSERTED' }, "properties.runId": { trustClass: 'SOURCE_REFERENCE' }, "properties.parentRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentDefinitionId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentInstanceId": { trustClass: 'SOURCE_REFERENCE' }, "properties.controlMode": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationDepth": { trustClass: 'SOURCE_ASSERTED' }, "properties.parentAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.childAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootAgentId": { trustClass: 'SOURCE_REFERENCE' } },
  agent_policy_evaluated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' }, "context.actor_context": { trustClass: 'SOURCE_ASSERTED' }, "context.authority_context": { trustClass: 'SOURCE_REFERENCE' }, "context.execution_context": { trustClass: 'SOURCE_REFERENCE' }, "context.protocol_context": { trustClass: 'SOURCE_ASSERTED' }, "properties.runId": { trustClass: 'SOURCE_REFERENCE' }, "properties.parentRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentDefinitionId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentInstanceId": { trustClass: 'SOURCE_REFERENCE' }, "properties.controlMode": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationDepth": { trustClass: 'SOURCE_ASSERTED' } },
  agent_handoff: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.actor_context": { trustClass: 'SOURCE_ASSERTED' }, "context.authority_context": { trustClass: 'SOURCE_REFERENCE' }, "context.execution_context": { trustClass: 'SOURCE_REFERENCE' }, "context.protocol_context": { trustClass: 'SOURCE_ASSERTED' }, "properties.runId": { trustClass: 'SOURCE_REFERENCE' }, "properties.parentRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentDefinitionId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentInstanceId": { trustClass: 'SOURCE_REFERENCE' }, "properties.controlMode": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationDepth": { trustClass: 'SOURCE_ASSERTED' }, "properties.parentAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.childAgentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootAgentId": { trustClass: 'SOURCE_REFERENCE' } },
  agent_outcome_recorded: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.paymentIntentId": { trustClass: 'SOURCE_REFERENCE' }, "properties.settlementEventId": { trustClass: 'SOURCE_REFERENCE' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  x402_payment: { "userId": { trustClass: 'CLIENT_HINT' }, "properties.txHash": { trustClass: 'SOURCE_REFERENCE' } },
  x402_resource_requested: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  x402_payment_required: { "userId": { trustClass: 'CLIENT_HINT' } },
  x402_quote_received: { "userId": { trustClass: 'CLIENT_HINT' }, "properties.quoteId": { trustClass: 'SOURCE_REFERENCE' } },
  x402_authorization_requested: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  x402_authorization_resolved: { "userId": { trustClass: 'CLIENT_HINT' } },
  x402_payment_intent_created: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  x402_payment_submitted: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' }, "properties.txHash": { trustClass: 'SOURCE_REFERENCE' } },
  x402_payment_settled: { "userId": { trustClass: 'CLIENT_HINT' }, "properties.txHash": { trustClass: 'SOURCE_REFERENCE' } },
  x402_payment_failed: { "userId": { trustClass: 'CLIENT_HINT' } },
  x402_payment_timeout: { "userId": { trustClass: 'CLIENT_HINT' } },
  x402_receipt_verified: { "userId": { trustClass: 'CLIENT_HINT' } },
  x402_access_granted: { "userId": { trustClass: 'CLIENT_HINT' } },
  x402_access_denied: { "userId": { trustClass: 'CLIENT_HINT' } },
  x402_refund_or_reversal: { "userId": { trustClass: 'CLIENT_HINT' } },
  agent_tool_invocation_observed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' }, "context.actor_context": { trustClass: 'SOURCE_ASSERTED' }, "context.authority_context": { trustClass: 'SOURCE_REFERENCE' }, "context.execution_context": { trustClass: 'SOURCE_REFERENCE' }, "context.protocol_context": { trustClass: 'SOURCE_ASSERTED' }, "properties.runId": { trustClass: 'SOURCE_REFERENCE' }, "properties.parentRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.rootRunId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentDefinitionId": { trustClass: 'SOURCE_REFERENCE' }, "properties.agentInstanceId": { trustClass: 'SOURCE_REFERENCE' }, "properties.controlMode": { trustClass: 'SOURCE_ASSERTED' }, "properties.delegationDepth": { trustClass: 'SOURCE_ASSERTED' } },
  workspace_created: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  workspace_updated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  member_invited: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  member_joined: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  member_removed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  role_changed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  seat_assigned: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  seat_released: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  integration_connected: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  integration_disconnected: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  service_account_created: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  service_account_revoked: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  api_key_created: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  api_key_revoked: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  project_created: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  project_archived: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  workflow_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  workflow_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  workflow_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  product_viewed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  cart_item_added: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  cart_item_removed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  cart_updated: { "userId": { trustClass: 'CLIENT_HINT' } },
  coupon_applied: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  checkout_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  checkout_step_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  order_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  order_cancelled: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  order_refunded: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  subscription_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  trial_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  trial_converted: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  subscription_renewed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  subscription_cancelled: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  dead_click_observed: { "userId": { trustClass: 'CLIENT_HINT' } },
  rage_click_observed: { "userId": { trustClass: 'CLIENT_HINT' } },
  scroll_depth_observed: { "userId": { trustClass: 'CLIENT_HINT' } },
  form_started: { "userId": { trustClass: 'CLIENT_HINT' } },
  form_field_interaction: { "userId": { trustClass: 'CLIENT_HINT' } },
  form_validation_failed: { "userId": { trustClass: 'CLIENT_HINT' } },
  form_submitted: { "userId": { trustClass: 'CLIENT_HINT' } },
  form_abandoned: { "userId": { trustClass: 'CLIENT_HINT' } },
  search_reformulated: { "userId": { trustClass: 'CLIENT_HINT' } },
  retry_observed: { "userId": { trustClass: 'CLIENT_HINT' } },
  journey_stalled: { "userId": { trustClass: 'CLIENT_HINT' } },
  backtrack_observed: { "userId": { trustClass: 'CLIENT_HINT' } },
  feature_started: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  feature_completed: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  feature_abandoned: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  action_attempted: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  action_succeeded: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  action_failed: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  action_cancelled: { "userId": { trustClass: 'CLIENT_HINT' }, "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_heartbeat_received: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  sdk_heartbeat_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' } },
  signup_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  signup_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  login_succeeded: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  login_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  logout_observed: { "userId": { trustClass: 'CLIENT_HINT' } },
  sso_observed: { "userId": { trustClass: 'CLIENT_HINT' } },
  mfa_challenge_observed: { "userId": { trustClass: 'CLIENT_HINT' } },
  identity_verified: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  alias_link_requested: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  alias_link_confirmed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  alias_revoked: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  account_recovery_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  account_recovery_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "userId": { trustClass: 'CLIENT_HINT' } },
  device_registered: { "userId": { trustClass: 'CLIENT_HINT' } },
  device_revoked: { "userId": { trustClass: 'CLIENT_HINT' } },
  agent_objective_created: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_objective_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_objective_modified: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_objective_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_objective_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_objective_abandoned: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_information_retrieved: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_source_consulted: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_context_received: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_decision_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_candidate_considered: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_candidate_rejected: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_action_selected: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_decision_completed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_authorization_requested: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_authorization_granted: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_authorization_denied: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_tool_retried: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_tool_switched: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_terminated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_task_returned: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_execution_started: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_execution_succeeded: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_execution_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_execution_aborted: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_quote_received: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_price_evaluated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_transaction_initiated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_transaction_authorized: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_transaction_settled: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_transaction_failed: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_message_generated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_memory_created: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_memory_retrieved: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_memory_updated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_memory_invalidated: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
  agent_memory_expired: { "properties": { trustClass: 'SOURCE_ASSERTED' }, "context.agentDeployment": { trustClass: 'SOURCE_REFERENCE' } },
};

/** Semantic level A/B/C (primitive observation / typed source observation / derived Aether state). */
export const SEMANTIC_LEVEL_ORDER = [
  'A',
  'B',
  'C',
] as const;

/** A Contract Spine semantic level. */
export type SemanticLevel = typeof SEMANTIC_LEVEL_ORDER[number];

/** Per-event semantic level (WS-A3). */
export const EVENT_SEMANTIC_LEVEL: Record<EventType, SemanticLevel> = {
  track: 'A',
  page: 'A',
  screen: 'A',
  heartbeat: 'A',
  error: 'A',
  performance: 'A',
  experiment: 'A',
  sdk_loaded: 'A',
  sdk_initialized: 'A',
  sdk_init_failed: 'A',
  sdk_config_loaded: 'A',
  sdk_config_failed: 'A',
  sdk_batch_sent: 'A',
  sdk_batch_accepted: 'A',
  sdk_batch_rejected: 'A',
  sdk_version_deprecated: 'A',
  sdk_version_unsupported: 'A',
  session_started: 'A',
  journey_started: 'B',
  journey_paused: 'B',
  journey_resumed: 'B',
  journey_continued: 'B',
  journey_completed: 'C',
  journey_abandoned: 'B',
  journey_checkpoint: 'B',
  navigation_intent: 'B',
  navigation_arrival: 'B',
  deep_link_opened: 'B',
  app_install_attributed: 'C',
  deferred_attribution_resolved: 'C',
  qr_code_scanned: 'B',
  nfc_tag_read: 'B',
  app_clip_invoked: 'B',
  identify: 'A',
  consent: 'A',
  conversion: 'B',
  payment_initiated: 'B',
  payment_completed: 'B',
  payment_failed: 'B',
  approval_requested: 'B',
  approval_resolved: 'B',
  entitlement_granted: 'B',
  entitlement_revoked: 'B',
  access_granted: 'B',
  access_denied: 'B',
  wallet: 'B',
  transaction: 'B',
  contract_action: 'B',
  agent_task: 'B',
  agent_decision: 'B',
  a2h_interaction: 'B',
  agent_registered: 'B',
  agent_updated: 'B',
  agent_authorized: 'B',
  agent_deauthorized: 'B',
  agent_capability_granted: 'B',
  agent_capability_revoked: 'B',
  agent_task_created: 'B',
  agent_task_decomposed: 'B',
  agent_task_started: 'B',
  agent_task_completed: 'B',
  agent_task_failed: 'B',
  agent_tool_called: 'B',
  agent_resource_requested: 'B',
  agent_delegated_task: 'B',
  agent_subagent_spawned: 'B',
  agent_policy_evaluated: 'B',
  agent_handoff: 'B',
  agent_escalated_to_human: 'B',
  agent_outcome_recorded: 'B',
  reward_action_queued: 'B',
  reward_proof_generated: 'B',
  reward_delivered: 'B',
  reward_claim_submitted: 'B',
  x402_payment: 'B',
  x402_resource_requested: 'B',
  x402_payment_required: 'B',
  x402_quote_received: 'B',
  x402_authorization_requested: 'B',
  x402_authorization_resolved: 'B',
  x402_payment_intent_created: 'B',
  x402_payment_submitted: 'B',
  x402_payment_settled: 'B',
  x402_payment_failed: 'B',
  x402_payment_timeout: 'B',
  x402_receipt_verified: 'B',
  x402_access_granted: 'B',
  x402_access_denied: 'B',
  x402_refund_or_reversal: 'B',
  agentic_account_observed: 'B',
  agentic_account_connected_observed: 'B',
  agentic_account_disconnected_observed: 'B',
  agent_budget_observed: 'B',
  agent_budget_changed_observed: 'B',
  agent_permission_observed: 'B',
  agent_mcp_connection_observed: 'B',
  agent_tool_observed: 'B',
  agent_tool_invocation_observed: 'B',
  agent_activity_observed: 'B',
  agent_risk_signal_observed: 'B',
  agent_notification_observed: 'B',
  agent_strategy_observed: 'B',
  agent_trade_intent_observed: 'B',
  agent_trade_order_observed: 'B',
  agent_trade_fill_observed: 'B',
  agent_trade_rejection_observed: 'B',
  agent_position_observed: 'B',
  agent_portfolio_snapshot_observed: 'B',
  agent_performance_snapshot_observed: 'B',
  agent_disconnect_observed: 'B',
  agent_inbox_observed: 'B',
  agent_email_address_observed: 'B',
  agent_thread_observed: 'B',
  agent_message_received_observed: 'B',
  agent_message_sent_observed: 'B',
  agent_reply_observed: 'B',
  agent_attachment_observed: 'B',
  agent_attachment_parsed_observed: 'B',
  agent_otp_detected_observed: 'B',
  agent_invoice_detected_observed: 'B',
  agent_receipt_detected_observed: 'B',
  agent_calendar_intent_observed: 'B',
  agent_support_route_observed: 'B',
  agent_semantic_search_observed: 'B',
  agent_data_extraction_observed: 'B',
  x402_resource_request_observed: 'B',
  x402_challenge_observed: 'B',
  x402_payment_requirement_observed: 'B',
  x402_signature_observed: 'B',
  x402_verification_observed: 'B',
  x402_settlement_observed: 'B',
  x402_resource_access_observed: 'B',
  x402_resource_access_denied_observed: 'B',
  x402_failure_observed: 'B',
  x402_replay_risk_observed: 'B',
  x402_provider_observed: 'B',
  content_impression: 'B',
  recommendation_exposed: 'B',
  offer_exposed: 'B',
  feature_exposed: 'B',
  search_result_exposed: 'B',
  ad_exposed: 'B',
  notification_presented: 'B',
  decision_observed: 'B',
  outcome_observed: 'B',
  goal_achieved: 'B',
  goal_failed: 'B',
  recommendation_accepted: 'B',
  recommendation_rejected: 'B',
  feedback_submitted: 'B',
  retention_observed: 'B',
  churn_observed: 'B',
  human_override_observed: 'B',
  organization_observed: 'B',
  workspace_created: 'B',
  workspace_updated: 'B',
  member_invited: 'B',
  member_joined: 'B',
  member_removed: 'B',
  role_changed: 'B',
  seat_assigned: 'B',
  seat_released: 'B',
  integration_connected: 'B',
  integration_disconnected: 'B',
  service_account_created: 'B',
  service_account_revoked: 'B',
  api_key_created: 'B',
  api_key_revoked: 'B',
  project_created: 'B',
  project_archived: 'B',
  workflow_started: 'B',
  workflow_completed: 'B',
  workflow_failed: 'B',
  product_viewed: 'B',
  cart_item_added: 'B',
  cart_item_removed: 'B',
  cart_updated: 'B',
  coupon_applied: 'B',
  checkout_started: 'B',
  checkout_step_completed: 'B',
  order_completed: 'B',
  order_cancelled: 'B',
  order_refunded: 'B',
  chargeback_observed: 'B',
  subscription_started: 'B',
  trial_started: 'B',
  trial_converted: 'B',
  subscription_renewed: 'B',
  subscription_upgrade_observed: 'B',
  subscription_downgrade_observed: 'B',
  subscription_cancelled: 'B',
  invoice_issued: 'B',
  invoice_paid: 'B',
  invoice_failed: 'B',
  dunning_started: 'B',
  dunning_resolved: 'B',
  dead_click_observed: 'B',
  rage_click_observed: 'B',
  scroll_depth_observed: 'B',
  form_started: 'B',
  form_field_interaction: 'B',
  form_validation_failed: 'B',
  form_submitted: 'B',
  form_abandoned: 'B',
  search_reformulated: 'B',
  retry_observed: 'B',
  journey_stalled: 'B',
  backtrack_observed: 'B',
  surface_entered: 'B',
  surface_exited: 'B',
  interaction_observed: 'A',
  ui_interaction_observed: 'A',
  feature_started: 'B',
  feature_completed: 'B',
  feature_abandoned: 'B',
  action_attempted: 'A',
  action_succeeded: 'A',
  action_failed: 'A',
  action_cancelled: 'A',
  active_interval_observed: 'A',
  api_request_observed: 'A',
  webhook_delivery_observed: 'B',
  connector_sync_started: 'B',
  connector_sync_completed: 'B',
  connector_sync_failed: 'B',
  job_started: 'B',
  job_completed: 'B',
  job_failed: 'B',
  rate_limit_observed: 'B',
  dependency_failure_observed: 'B',
  export_completed: 'B',
  sdk_heartbeat_received: 'A',
  sdk_heartbeat_failed: 'A',
  signup_started: 'B',
  signup_completed: 'B',
  login_succeeded: 'B',
  login_failed: 'B',
  logout_observed: 'B',
  sso_observed: 'B',
  mfa_challenge_observed: 'B',
  identity_verified: 'B',
  alias_link_requested: 'B',
  alias_link_confirmed: 'B',
  alias_revoked: 'B',
  account_recovery_started: 'B',
  account_recovery_completed: 'B',
  device_registered: 'B',
  device_revoked: 'B',
  agent_evaluation_observed: 'B',
  agent_cost_observed: 'B',
  ai_invocation_observed: 'B',
  ai_invocation_client_observed: 'B',
  agent_grounding_observed: 'B',
  agent_guardrail_observed: 'B',
  agent_human_override_observed: 'B',
  agent_objective_created: 'B',
  agent_objective_started: 'B',
  agent_objective_modified: 'B',
  agent_objective_completed: 'B',
  agent_objective_failed: 'B',
  agent_objective_abandoned: 'B',
  agent_information_retrieved: 'B',
  agent_source_consulted: 'B',
  agent_context_received: 'B',
  agent_decision_started: 'B',
  agent_candidate_considered: 'B',
  agent_candidate_rejected: 'B',
  agent_action_selected: 'B',
  agent_decision_completed: 'B',
  agent_authorization_requested: 'B',
  agent_authorization_granted: 'B',
  agent_authorization_denied: 'B',
  agent_tool_retried: 'B',
  agent_tool_switched: 'B',
  agent_terminated: 'B',
  agent_task_returned: 'B',
  agent_execution_started: 'B',
  agent_execution_succeeded: 'B',
  agent_execution_failed: 'B',
  agent_execution_aborted: 'B',
  agent_quote_received: 'B',
  agent_price_evaluated: 'B',
  agent_transaction_initiated: 'B',
  agent_transaction_authorized: 'B',
  agent_transaction_settled: 'B',
  agent_transaction_failed: 'B',
  agent_message_generated: 'B',
  agent_memory_created: 'B',
  agent_memory_retrieved: 'B',
  agent_memory_updated: 'B',
  agent_memory_invalidated: 'B',
  agent_memory_expired: 'B',
  transaction_pending_observed: 'B',
  transaction_confirmed_observed: 'B',
  transaction_reverted_observed: 'B',
  transaction_reorged_observed: 'B',
  token_approval_observed: 'B',
  allowance_changed_observed: 'B',
  bridge_transfer_observed: 'B',
  settlement_finality_observed: 'B',
  notification_delivered: 'B',
  notification_opened: 'B',
  notification_clicked: 'B',
  email_delivered: 'B',
  email_opened: 'B',
  email_clicked: 'B',
  email_bounced: 'B',
  email_queued: 'B',
  email_processed: 'B',
  email_sent: 'B',
  email_deferred: 'B',
  email_dropped: 'B',
  email_replied: 'B',
  email_spam_complaint: 'B',
  email_suppressed: 'B',
  message_received_observed: 'B',
  message_sent_observed: 'B',
  message_replied_observed: 'B',
  unsubscribe_observed: 'B',
  support_case_created: 'B',
  support_case_resolved: 'B',
  support_case_escalated: 'B',
  support_sla_breached: 'B',
  credit_signal_observed: 'B',
  credit_account_observed: 'B',
  credit_decision_observed: 'B',
  location_observed: 'B',
  geofence_transition_observed: 'B',
  trading_account_connected: 'B',
  trading_account_disconnected: 'B',
  trading_account_authorized: 'B',
  trading_account_deauthorized: 'B',
  trading_agent_enabled: 'B',
  trading_agent_disabled: 'B',
  trade_intent_created: 'B',
  trade_approval_requested: 'B',
  trade_approval_resolved: 'B',
  risk_policy_updated: 'B',
  human_trade_override_recorded: 'B',
  stablecoin_transfer_observed: 'B',
  stablecoin_payment_observed: 'B',
  stablecoin_mint_observed: 'B',
  stablecoin_burn_observed: 'B',
  stablecoin_bridge_outbound_observed: 'B',
  stablecoin_bridge_inbound_observed: 'B',
  stablecoin_swap_observed: 'B',
  stablecoin_x402_settlement_observed: 'B',
  stablecoin_treasury_movement_observed: 'B',
  stablecoin_payout_observed: 'B',
  stablecoin_venue_deposit_observed: 'B',
  stablecoin_venue_withdrawal_observed: 'B',
  stablecoin_balance_snapshot_observed: 'B',
  stablecoin_supply_snapshot_observed: 'B',
  stablecoin_holder_concentration_observed: 'B',
  stablecoin_valuation_observed: 'B',
  stablecoin_depeg_detected: 'B',
  stablecoin_depeg_resolved: 'B',
  stablecoin_finality_confirmed: 'B',
  stablecoin_reorg_detected: 'B',
  stablecoin_observation_corrected: 'B',
  stablecoin_reconciliation_run_completed: 'C',
  stablecoin_reconciliation_variance_detected: 'C',
  stablecoin_reconciliation_variance_resolved: 'C',
  stablecoin_asset_registered: 'B',
  stablecoin_deployment_registered: 'B',
  stablecoin_support_asserted: 'B',
  stablecoin_support_revoked: 'B',
  stablecoin_flow_aggregate_materialized: 'C',
  stablecoin_checkpoint_advanced: 'B',
  derivatives_venue_registered: 'B',
  derivatives_venue_deployment_registered: 'B',
  derivatives_instrument_registered: 'B',
  derivatives_market_registered: 'B',
  derivatives_strategy_registered: 'B',
  derivatives_strategy_version_registered: 'B',
  derivatives_risk_policy_registered: 'B',
  derivatives_account_linked: 'B',
  derivatives_account_link_revoked: 'B',
  derivatives_balance_snapshot_observed: 'B',
  derivatives_collateral_change_observed: 'B',
  derivatives_margin_snapshot_observed: 'B',
  derivatives_order_observed: 'B',
  derivatives_order_updated_observed: 'B',
  derivatives_order_cancelled_observed: 'B',
  derivatives_order_rejected_observed: 'B',
  derivatives_order_expired_observed: 'B',
  derivatives_fill_observed: 'B',
  derivatives_fill_corrected: 'B',
  derivatives_position_opened_observed: 'B',
  derivatives_position_increased_observed: 'B',
  derivatives_position_reduced_observed: 'B',
  derivatives_position_closed_observed: 'B',
  derivatives_position_liquidated_observed: 'B',
  derivatives_position_adl_observed: 'B',
  derivatives_position_settled_observed: 'B',
  derivatives_position_corrected: 'B',
  derivatives_funding_payment_observed: 'B',
  derivatives_fee_observed: 'B',
  derivatives_pnl_snapshot_materialized: 'C',
  derivatives_exposure_snapshot_materialized: 'C',
  derivatives_price_observation_recorded: 'B',
  derivatives_market_status_changed: 'B',
  derivatives_stream_gap_detected: 'B',
  derivatives_stream_gap_recovered: 'B',
  derivatives_stream_checkpoint_advanced: 'B',
  derivatives_adapter_conformance_run: 'B',
  derivatives_reconciliation_run_completed: 'C',
  derivatives_reconciliation_variance_detected: 'C',
  derivatives_reconciliation_variance_resolved: 'C',
  derivatives_risk_threshold_breached: 'B',
  interop_provider_registered: 'B',
  interop_gateway_registered: 'B',
  interop_path_registered: 'B',
  interop_application_registered: 'B',
  interop_verification_actor_registered: 'B',
  interop_message_discovered: 'B',
  interop_message_sent_observed: 'B',
  interop_message_source_confirmed: 'B',
  interop_message_verification_observed: 'B',
  interop_message_verified: 'B',
  interop_message_delivery_attempt_observed: 'B',
  interop_message_delivered: 'B',
  interop_message_executed_observed: 'B',
  interop_message_settled: 'B',
  interop_message_failed: 'B',
  interop_message_timeout: 'B',
  interop_message_expired: 'B',
  interop_message_cancelled: 'B',
  interop_message_refunded_observed: 'B',
  interop_message_recovered: 'B',
  interop_message_reorged: 'B',
  interop_message_corrected: 'B',
  interop_message_correlated: 'B',
  interop_intent_observed: 'B',
  interop_intent_fulfilled_observed: 'B',
  interop_asset_leg_locked_observed: 'B',
  interop_asset_leg_burned_observed: 'B',
  interop_asset_leg_minted_observed: 'B',
  interop_asset_leg_released_observed: 'B',
  interop_fee_observed: 'B',
  interop_security_policy_snapshot_recorded: 'B',
  interop_security_policy_changed: 'B',
  interop_verification_quorum_observed: 'B',
  interop_provider_checkpoint_advanced: 'B',
  interop_stream_gap_detected: 'B',
  interop_stream_gap_recovered: 'B',
  interop_reconciliation_run_completed: 'C',
  interop_reconciliation_variance_detected: 'C',
  interop_reconciliation_variance_resolved: 'C',
  data_subject_request_received: 'B',
  data_subject_request_queued: 'B',
  data_subject_request_denied: 'B',
  erasure_completed: 'B',
  erasure_failed: 'B',
};

/** Trust classes a public SDK key may originate (WS-A3 boundary = a class SET, not a rank cut). */
export const SDK_ASSERTABLE_TRUST_CLASSES: readonly TrustClass[] = [
  'OBSERVED',
  'SOURCE_ASSERTED',
  'SOURCE_REFERENCE',
  'CLIENT_HINT',
];

/** Semantic levels a public SDK key may emit. */
export const SDK_EMITTABLE_SEMANTIC_LEVELS: readonly SemanticLevel[] = [
  'A',
  'B',
];

/** Event types a public SDK key may emit (per-event sdkEmitable, WS-A3). */
export const SDK_EMITTABLE_EVENT_TYPES: readonly EventType[] = [
  'track',
  'page',
  'screen',
  'heartbeat',
  'error',
  'performance',
  'experiment',
  'sdk_loaded',
  'sdk_initialized',
  'sdk_init_failed',
  'sdk_config_loaded',
  'sdk_config_failed',
  'sdk_batch_sent',
  'sdk_batch_accepted',
  'sdk_batch_rejected',
  'sdk_version_deprecated',
  'sdk_version_unsupported',
  'session_started',
  'journey_started',
  'journey_paused',
  'journey_resumed',
  'journey_continued',
  'journey_abandoned',
  'journey_checkpoint',
  'navigation_intent',
  'navigation_arrival',
  'deep_link_opened',
  'qr_code_scanned',
  'nfc_tag_read',
  'app_clip_invoked',
  'identify',
  'consent',
  'conversion',
  'payment_initiated',
  'payment_completed',
  'payment_failed',
  'approval_requested',
  'approval_resolved',
  'entitlement_granted',
  'entitlement_revoked',
  'access_granted',
  'access_denied',
  'wallet',
  'transaction',
  'contract_action',
  'agent_task_started',
  'agent_task_completed',
  'agent_task_failed',
  'agent_delegated_task',
  'agent_policy_evaluated',
  'agent_outcome_recorded',
  'reward_proof_generated',
  'reward_delivered',
  'reward_claim_submitted',
  'x402_payment',
  'x402_resource_requested',
  'x402_payment_required',
  'x402_quote_received',
  'x402_authorization_requested',
  'x402_authorization_resolved',
  'x402_payment_intent_created',
  'x402_payment_submitted',
  'x402_payment_settled',
  'x402_payment_failed',
  'x402_payment_timeout',
  'x402_receipt_verified',
  'x402_access_granted',
  'x402_access_denied',
  'x402_refund_or_reversal',
  'agent_tool_invocation_observed',
  'x402_resource_request_observed',
  'x402_challenge_observed',
  'x402_payment_requirement_observed',
  'x402_signature_observed',
  'x402_verification_observed',
  'x402_settlement_observed',
  'x402_resource_access_observed',
  'x402_resource_access_denied_observed',
  'x402_failure_observed',
  'x402_replay_risk_observed',
  'x402_provider_observed',
  'content_impression',
  'recommendation_exposed',
  'offer_exposed',
  'feature_exposed',
  'search_result_exposed',
  'ad_exposed',
  'notification_presented',
  'decision_observed',
  'organization_observed',
  'workspace_created',
  'workspace_updated',
  'member_invited',
  'member_joined',
  'member_removed',
  'role_changed',
  'seat_assigned',
  'seat_released',
  'integration_connected',
  'integration_disconnected',
  'service_account_created',
  'service_account_revoked',
  'api_key_created',
  'api_key_revoked',
  'project_created',
  'project_archived',
  'workflow_started',
  'workflow_completed',
  'workflow_failed',
  'product_viewed',
  'cart_item_added',
  'cart_item_removed',
  'cart_updated',
  'coupon_applied',
  'checkout_started',
  'checkout_step_completed',
  'order_completed',
  'order_cancelled',
  'order_refunded',
  'chargeback_observed',
  'subscription_started',
  'trial_started',
  'trial_converted',
  'subscription_renewed',
  'subscription_upgrade_observed',
  'subscription_downgrade_observed',
  'subscription_cancelled',
  'invoice_issued',
  'invoice_paid',
  'invoice_failed',
  'dunning_started',
  'dunning_resolved',
  'dead_click_observed',
  'rage_click_observed',
  'scroll_depth_observed',
  'form_started',
  'form_field_interaction',
  'form_validation_failed',
  'form_submitted',
  'form_abandoned',
  'search_reformulated',
  'retry_observed',
  'journey_stalled',
  'backtrack_observed',
  'surface_entered',
  'surface_exited',
  'interaction_observed',
  'ui_interaction_observed',
  'feature_started',
  'feature_completed',
  'feature_abandoned',
  'action_attempted',
  'action_succeeded',
  'action_failed',
  'action_cancelled',
  'active_interval_observed',
  'signup_started',
  'signup_completed',
  'login_succeeded',
  'login_failed',
  'logout_observed',
  'sso_observed',
  'mfa_challenge_observed',
  'identity_verified',
  'alias_link_requested',
  'alias_link_confirmed',
  'alias_revoked',
  'account_recovery_started',
  'account_recovery_completed',
  'device_registered',
  'device_revoked',
  'ai_invocation_client_observed',
  'agent_objective_created',
  'agent_objective_started',
  'agent_objective_modified',
  'agent_objective_completed',
  'agent_objective_failed',
  'agent_objective_abandoned',
  'agent_information_retrieved',
  'agent_source_consulted',
  'agent_context_received',
  'agent_decision_started',
  'agent_candidate_considered',
  'agent_candidate_rejected',
  'agent_action_selected',
  'agent_decision_completed',
  'agent_authorization_requested',
  'agent_authorization_granted',
  'agent_authorization_denied',
  'agent_tool_retried',
  'agent_tool_switched',
  'agent_terminated',
  'agent_task_returned',
  'agent_execution_started',
  'agent_execution_succeeded',
  'agent_execution_failed',
  'agent_execution_aborted',
  'agent_quote_received',
  'agent_price_evaluated',
  'agent_transaction_initiated',
  'agent_transaction_authorized',
  'agent_transaction_settled',
  'agent_transaction_failed',
  'agent_message_generated',
  'agent_memory_created',
  'agent_memory_retrieved',
  'agent_memory_updated',
  'agent_memory_invalidated',
  'agent_memory_expired',
];
// @generated-end

// ---------------------------------------------------------------------------
// Envelope
// ---------------------------------------------------------------------------

export interface PageContext {
  url: string;
  path: string;
  title: string;
  referrer: string;
  search?: string;
  hash?: string;
}

export interface DeviceContext {
  type: 'desktop' | 'mobile' | 'tablet';
  os?: string;
  osVersion?: string;
  browser?: string;
  browserVersion?: string;
  screenWidth?: number;
  screenHeight?: number;
  viewportWidth?: number;
  viewportHeight?: number;
  pixelRatio?: number;
  language?: string;
  /**
   * Presence-only automation evidence. Web: `webdriver`, `trustedInputSeen`.
   * Mobile: `testHarness`, `emulator`. Accessibility state is never collected.
   */
  automation?: {
    webdriver?: boolean;
    trustedInputSeen?: boolean;
    testHarness?: boolean;
    emulator?: boolean;
  };
  /**
   * Mobile device integrity: the token Aether issued after App Attest / Play
   * Integrity. Verified at ingestion and removed before storage.
   */
  integrity?: { token: string };
}

export interface CampaignContext {
  source?: string;
  medium?: string;
  campaign?: string;
  content?: string;
  term?: string;
  /** utm_id — highest-confidence UTM alias token. */
  utmId?: string;
  clickId?: string;
  referrerDomain?: string;
  referrerType?: 'direct' | 'organic' | 'paid' | 'social' | 'email' | 'referral' | 'unknown';
  /** Provider campaign ID (e.g. Google, Meta). Never treated as canonical Aether UUID. */
  externalCampaignId?: string;
  externalAccountId?: string;
  platform?: string;
  /** Aether canonical campaign UUID. Validated server-side before use. */
  canonicalCampaignId?: string;
}

export interface LibraryContext {
  name: string;
  version: string;
}

// ---------------------------------------------------------------------------
// Multi-actor journey v1 — optional event-completeness fields.
// All optional → existing SDKs keep working unchanged.
// ---------------------------------------------------------------------------

export type { ActorKind };

export interface ImpressionRecord {
  surface: string;          // e.g. 'home_feed', 'product_grid'
  itemId: string;
  position?: number;
  viewableMs?: number;
  viewportPct?: number;
  clicked?: boolean;
}

export interface IntentHint {
  predictedGoal: string;
  confidence: number;       // 0..1
}

export interface FrictionRecord {
  errorCode?: string;
  retryCount?: number;
  latencyMs?: number;
  [k: string]: string | number | undefined;
}

export interface EngagementRecord {
  depth?: number;
  dwellMs?: number;
  scrollPct?: number;
  [k: string]: number | undefined;
}

export interface DataQualityRecord {
  completeness?: number;    // 0..1
  freshness?: number;       // 0..1
  sourceTrust?: number;     // 0..1
  [k: string]: number | undefined;
}

// ---------------------------------------------------------------------------
// Canonical envelope context v1 — optional, additive fields every SDK MAY
// stamp so the backend can attribute, correlate, order, and quality-score any
// event without bespoke per-surface parsing. All optional → existing SDKs and
// stored events keep validating unchanged. camelCase mirrors the rest of
// EventContext; the backend persists context as flexible JSONB.
// ---------------------------------------------------------------------------

/** Identity of the emitting product/application (distinct from the SDK library). */
export interface ApplicationContext {
  /** Human product name, e.g. 'Acme Checkout'. */
  name?: string;
  /** Product version (not the Aether SDK version — that is `library.version`). */
  version?: string;
  /** Build/commit identifier. */
  build?: string;
  /** Deployment environment, e.g. 'production', 'staging'. */
  environment?: string;
  /** Bundle id / package name, e.g. 'com.acme.app'. */
  namespace?: string;
}

/** Operating system of the emitting device or host. */
export interface OperatingSystemContext {
  /** OS name, e.g. 'iOS', 'Android', 'macOS', 'Linux'. */
  name?: string;
  version?: string;
}

/**
 * Network conditions at event occurrence. Web mirrors the Network Information
 * API; mobile fills the coarser `connectionType`/`carrier`. All optional.
 */
export interface NetworkContext {
  /** 'slow-2g' | '2g' | '3g' | '4g' (Network Information API effectiveType). */
  effectiveType?: string;
  /** Estimated downlink bandwidth in Mbit/s. */
  downlink?: number;
  /** Estimated round-trip time in ms. */
  rtt?: number;
  /** Data-saver preference is active. */
  saveData?: boolean;
  /** Coarse connection class, e.g. 'wifi' | 'cellular' | 'ethernet'. */
  connectionType?: string;
  /** Mobile carrier name, when available and consented. */
  carrier?: string;
}

/**
 * Client-declared semantic input the backend MAY enrich. It is a hint, never
 * authoritative — the backend classifier and consent gate always run first.
 */
export interface SemanticInputContext {
  /** Short free-text the user produced (subject to scrubbing/consent). */
  text?: string;
  /** Client BCP-47 language guess for `text`. */
  language?: string;
  /** Opaque reference to text captured/stored elsewhere, in lieu of inlining it. */
  contentRef?: string;
  /** True when the client already redacted sensitive spans from `text`. */
  redacted?: boolean;
}

/** Advisory client semantic hints the backend reducers MAY weight. */
export interface SemanticHints {
  intent?: IntentHint;
  friction?: FrictionRecord;
  engagement?: EngagementRecord;
}

/** Sampling decision applied at the client before the event was sent. */
export interface SamplingContext {
  /** Whether this event survived client-side sampling. */
  sampled?: boolean;
  /** Sampling rate in effect, 0..1. */
  rate?: number;
  /** Why this sampling outcome was chosen, e.g. 'default', 'debug_override'. */
  reason?: string;
}

/** Distributed-tracing / causation linkage across events and requests. */
export interface CorrelationContext {
  /** Groups events belonging to one logical operation. */
  correlationId?: string;
  /** The event/operation that caused this one. */
  causationId?: string;
  /** W3C trace id, when the emitter participates in a trace. */
  traceId?: string;
  spanId?: string;
}

/** Monotonic ordering counters for gap/reorder detection at ingest. */
export interface SequenceContext {
  /** Per-session monotonic event counter. */
  event?: number;
  /** Per-install monotonic session counter. */
  session?: number;
}


// ---------------------------------------------------------------------------
// Cross-device journey continuity
// ---------------------------------------------------------------------------

export type JourneyLifecycleEventType =
  | 'journey_started'
  | 'journey_paused'
  | 'journey_resumed'
  | 'journey_continued'
  | 'journey_completed'
  | 'journey_abandoned'
  | 'journey_checkpoint';

export type JourneyStatus =
  | 'started'
  | 'paused'
  | 'resumed'
  | 'continued'
  | 'completed'
  | 'abandoned'
  | 'checkpoint';

export interface JourneyAttributionContext {
  source?: string;
  medium?: string;
  campaign?: string;
  content?: string;
  term?: string;
  clickId?: string;
  referrer?: string;
  deepLink?: string;
  [key: string]: unknown;
}

export interface JourneyPayload {
  journeyId?: string;
  journeyName?: string;
  journeyType?: string;
  stepId?: string;
  stepName?: string;
  previousStepId?: string;
  nextExpectedStepId?: string;
  journeyStatus?: JourneyStatus;
  pauseReason?: string;
  resumeReason?: string;
  completionReason?: string;
  abandonmentReason?: string;
  handoffFromSessionId?: string;
  handoffFromDeviceId?: string;
  handoffToDeviceId?: string;
  handoffLatencyMs?: number;
  confidence?: number;
  confidenceSignals?: string[];
  sourceSessionId?: string;
  sourceAnonymousId?: string;
  sourceUserId?: string;
  targetSessionId?: string;
  targetAnonymousId?: string;
  targetUserId?: string;
  campaignAttribution?: JourneyAttributionContext;
  referrerAttribution?: JourneyAttributionContext;
  metadata?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface JourneyLifecycleEvent extends BaseEvent {
  type: JourneyLifecycleEventType;
  properties: JourneyPayload;
}

export interface JourneyContext {
  journeyId?: string;
  journeyName?: string;
  journeyType?: string;
  currentStepId?: string;
  currentStepName?: string;
  status?: JourneyStatus;
  lastLifecycleEvent?: JourneyLifecycleEventType;
  confidence?: number;
  confidenceSignals?: string[];
}

/**
 * Evidence about an incoming request, captured by a server SDK on the
 * customer's server (captureRequestEvidence) and forwarded with an event.
 * Ingestion verifies it (provider IP ranges, Web Bot Auth signatures) and
 * removes it before storage: the raw IP and headers are never persisted.
 */
export interface RequestEvidence {
  /** ISO-8601 time the customer's server received the request. */
  receivedAt: string;
  userAgent?: string;
  /** Client IP as the customer's server resolved it. Not stored by Aether. */
  clientIp?: string;
  method?: string;
  /** host[:port] the request was addressed to. */
  authority?: string;
  path?: string;
  query?: string;
  scheme?: string;
  /** Raw HTTP Message Signature headers (RFC 9421), if present. */
  signature?: string;
  signatureInput?: string;
  signatureAgent?: string;
}

/**
 * Agent identity from an agent protocol, observed by the customer's MCP server
 * or A2A agent and forwarded by a server SDK (captureMcpClientIdentity /
 * captureA2aCallerIdentity). Graded at ingestion and replaced by the verdict.
 * Never carries tokens; the OAuth subject is a SHA-256 hex digest.
 */
export interface AgentProtocolEvidence {
  protocol: 'mcp' | 'a2a';
  mcp?: {
    clientInfo?: { name?: string; version?: string };
    protocolVersion?: string;
    oauth?: {
      /** True only when the server's auth middleware verified the bearer token. */
      verified: boolean;
      clientId?: string;
      issuer?: string;
      scopes?: string[];
      /** SHA-256 hex of the token subject (the user who authorized the client). */
      subjectHash?: string;
    };
  };
  a2a?: {
    /** Identity fields of the caller's Agent Card. */
    agentCard?: {
      name?: string;
      url?: string;
      version?: string;
      protocolVersion?: string;
      provider?: { organization?: string; url?: string };
    };
    agentCardUrl?: string;
    /** The caller satisfied the security scheme your Agent Card declares. */
    authenticated?: boolean;
    /** Your server verified the caller's Agent Card signature (JWS). */
    cardSignatureVerified?: boolean;
    authScheme?: string;
  };
}

export interface EventContext {
  library: LibraryContext;
  page?: PageContext;
  device?: DeviceContext;
  campaign?: CampaignContext;
  /** Full acquisition evidence envelope captured at landing; superset of CampaignContext. */
  acquisitionEvidence?: import('./acquisition-evidence').AcquisitionEvidence;
  fingerprint?: { id: string };
  ip?: string;
  locale?: string;
  timezone?: string;
  /** UTC offset in minutes AT EVENT OCCURRENCE (not SDK init): -new Date().getTimezoneOffset(). */
  utcOffsetMinutes?: number;
  /** Where the timezone claim came from (canonical vocabulary in temporal.ts). */
  timeZoneSource?: import('./temporal').TimeZoneSource;
  /** Which clock produced the event timestamp (canonical vocabulary in temporal.ts). */
  clockSource?: import('./temporal').ClockSource;
  userAgent?: string;
  consent?: ConsentState;
  provenance?: Provenance;
  journey?: JourneyContext;
  /** Optional tenant/org binding for B2B + hybrid companies. */
  tenantId?: string;
  orgId?: string;

  // -- multi-actor journey v1 ------------------------------------------------
  /** Resolved or SDK-provided actor performing the event. */
  actorId?: string;
  actorKind?: ActorKind;
  /** When an actor acts on behalf of another (e.g. agent → human owner). */
  beneficiaryActorId?: string;

  /** Active delegation grant covering this action, if any. */
  delegationId?: string;
  delegationScope?: string[];
  /** Server SDK: evidence about the request being handled (verified, then dropped at ingestion). */
  requestEvidence?: RequestEvidence;
  /** Server SDK: MCP client / A2A caller identity (graded, then replaced at ingestion). */
  agentProtocol?: AgentProtocolEvidence;

  /** Identity-stitching metadata. */
  identityConfidence?: number;          // 0..1
  identitySignals?: string[];           // e.g. ['login','wallet_match','cookie']

  /** Impressions seen but not necessarily clicked (exposure-aware attribution). */
  impressions?: ImpressionRecord[];

  // -- A6: reward enablement -------------------------------------------------
  /** Campaign this event is attributed to for reward eligibility evaluation. */
  rewardCampaignId?: string;
  /** Rule within the campaign matched for this event. */
  rewardRuleId?: string;
  /** Idempotency key for the reward eligibility decision. */
  rewardIdempotencyKey?: string;
  /** Wallet address of the reward recipient (EVM or other VM). */
  rewardWalletAddress?: string;
  /** Attribution result ID from the attribution service. */
  attributionResultId?: string;
  /** Fraud decision ID from the fraud service. */
  fraudDecisionId?: string;
  /** Consent snapshot ID at the time of event. */
  consentSnapshotId?: string;

  // -- canonical envelope context v1 (all optional, additive) ----------------
  /** Envelope schema version the emitter conforms to, e.g. '1.0.0'. */
  schemaVersion?: string;
  /** Emitting product/application identity (distinct from `library`). */
  application?: ApplicationContext;
  /**
   * Emitting surface / origin plane, e.g. 'web', 'server', 'ios', 'home_feed'.
   * Lets the backend attribute every event to where it originated.
   */
  surface?: string;
  /** Operating system of the emitting device/host. */
  operatingSystem?: OperatingSystemContext;
  /** Network conditions at event occurrence. */
  network?: NetworkContext;
  /** Client-declared semantic input (a hint the backend may enrich). */
  semanticInput?: SemanticInputContext;
  /** Advisory client semantic hints (intent/friction/engagement). */
  semanticHints?: SemanticHints;
  /** Client-side sampling decision for this event. */
  sampling?: SamplingContext;
  /** Tracing / causation linkage across events. */
  correlation?: CorrelationContext;
  /** Client-declared data-quality signals for this event. */
  dataQuality?: DataQualityRecord;
  /** Monotonic ordering counters for gap/reorder detection. */
  sequence?: SequenceContext;
}

/** The canonical event envelope every SDK emits. */
export interface BaseEvent {
  id: string;
  type: EventType;
  timestamp: string;
  sessionId: string;
  anonymousId: string;
  userId?: string;
  properties?: Record<string, unknown>;
  context: EventContext;
}

/** Ingestion batch envelope POSTed to /v1/batch. */
export interface BatchPayload {
  batch: BaseEvent[];
  sentAt: string;
  context?: { library: LibraryContext };
}
