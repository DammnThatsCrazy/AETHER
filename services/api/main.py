"""
Aether Backend — Main Application
Mounts 65 service routers across all backend domains.
Applies middleware and serves the unified API.

Run:
    uvicorn main:app --reload --port 8000

Routes:
    GET  /                              Root
    GET  /v1/health                     Health check (deep probe)
    GET  /v1/metrics                    Internal metrics
    POST /v1/batch                    Canonical SDK batch events
    POST /v1/ingest/events[/batch]    Deprecated server-side connector aliases
    POST /v1/ingest/feed                External API feed
    POST /v1/kyber/ingest/replay/events Operator Bronze replay (dry-run default; real run flag-gated)
    GET  /v1/kyber/ingest/replay/status Ingestion replay service status
    GET  /v1/identity/profiles/{id}     Get profile
    PUT  /v1/identity/profiles/{id}     Upsert profile
    POST /v1/identity/merge             Merge identities
    GET  /v1/identity/profiles/{id}/graph  Profile graph
    POST /sdk/identity/resolve          Cross-device wallet identity resolution
    POST /v1/analytics/events/query     Query events
    GET  /v1/analytics/events/{id}      Get event
    GET  /v1/analytics/dashboard/summary  Dashboard
    POST /v1/analytics/export           Data export
    POST /v1/analytics/graphql          GraphQL endpoint
    WS   /v1/analytics/ws/events        Real-time stream (authenticated)
    GET  /v1/ml/models                  List ML models
    POST /v1/ml/predict                 Single prediction
    POST /v1/ml/predict/batch           Batch prediction
    GET  /v1/ml/features/{id}           Feature serving
    GET  /v1/agent/status               Agent status
    POST /v1/agent/tasks                Submit task
    GET  /v1/agent/tasks/{id}           Task status
    GET  /v1/agent/audit                Audit trail
    POST /v1/agent/kill-switch          Kill switch
    GET  /v1/campaigns                  List campaigns
    POST /v1/campaigns                  Create campaign
    GET  /v1/campaigns/{id}             Get campaign
    PATCH /v1/campaigns/{id}            Update campaign
    DELETE /v1/campaigns/{id}           Delete campaign
    GET  /v1/campaigns/{id}/attribution Attribution
    POST /v1/consent/records            Record consent
    GET  /v1/consent/records/{user_id}  Get consent
    POST /v1/consent/dsr                Submit DSR
    GET  /v1/consent/dsr                List DSRs
    POST   /v1/notifications/intelligence             Emit intelligence notification
    GET    /v1/notifications/intelligence             List intelligence notifications
    GET    /v1/notifications/intelligence/{id}        Get single notification
    PATCH  /v1/notifications/intelligence/{id}/approve    Operator approve
    PATCH  /v1/notifications/intelligence/{id}/suppress   Operator suppress
    PATCH  /v1/notifications/intelligence/{id}/escalate   Operator escalate
    PATCH  /v1/notifications/intelligence/{id}/annotate   Operator annotate
    POST   /v1/notifications/intelligence/{id}/replay     Re-deliver to channels
    GET    /v1/notifications/intelligence/{id}/audit       Full audit trail
    GET    /v1/notifications/config               Get tenant notification config
    PUT    /v1/notifications/config               Update tenant notification config
    GET    /v1/notifications/channels             List user notification channels
    POST   /v1/notifications/channels             Register channel
    PATCH  /v1/notifications/channels/{id}        Update channel
    DELETE /v1/notifications/channels/{id}        Remove channel
    POST   /v1/notifications/channels/{id}/test   Test channel delivery
    GET    /v1/notifications/channels/slack/connect  Initiate Slack OAuth
    GET    /v1/notifications/channels/slack/callback Slack OAuth callback
    POST   /v1/notifications/slack/callback       Slack interactive handler
    POST   /v1/notifications/telegram/callback    Telegram inline keyboard handler
    POST   /v1/notifications/webhooks             Create webhook (legacy)
    GET    /v1/notifications/webhooks             List webhooks (legacy)
    DELETE /v1/notifications/webhooks/{id}        Delete webhook (legacy)
    POST   /v1/notifications/alerts               Create alert (legacy)
    GET    /v1/notifications/alerts               List alerts (legacy)
    POST /v1/tenants                    Public sign-up (no auth)
    POST /v1/auth/recover               Recover lost API key via email (no auth)
    POST /v1/auth/register              Step 1 email sign-up: send OTP (no auth)
    POST /v1/auth/verify-email          Step 2: verify OTP, create tenant (no auth)
    POST /v1/auth/resend-verification   Resend OTP (no auth)
    POST /v1/auth/login                 Email+password login → API key (no auth)
    POST /v1/auth/sso/callback          SSO via Auth0 JWT → API key (no auth)
    GET  /v1/auth/sso/providers         List SSO providers (no auth)
    DELETE /v1/me/account               Self-service account deletion
    POST /v1/admin/tenants/{id}/deactivate  Deactivate tenant (admin)
    DELETE /v1/admin/tenants/{id}           GDPR delete tenant (admin)
    GET  /v1/me                         Caller profile + plan summary
    GET  /v1/me/usage                   Current-period usage stats (quota, RPM, days remaining)
    GET  /v1/me/api-keys                List caller's API keys (paginated)
    POST /v1/me/api-keys                Create API key (self-service)
    PATCH /v1/me/api-keys/{id}          Rename API key
    DELETE /v1/me/api-keys/{id}         Revoke API key
    POST /v1/contact/enterprise         Submit enterprise inquiry
    POST /v1/billing/checkout           Create Stripe Checkout session
    POST /v1/billing/portal             Create Stripe Billing Portal session
    GET  /v1/billing/invoices           List invoices
    GET  /v1/billing/invoices/{id}      Get invoice
    POST /v1/admin/billing/overage-cycle  Trigger overage invoice cycle (admin)
    POST /v1/admin/tenants              Create tenant
    GET  /v1/admin/tenants/{id}         Get tenant
    PATCH /v1/admin/tenants/{id}        Update tenant
    POST /v1/admin/tenants/{id}/api-keys  Create API key
    GET  /v1/admin/tenants/{id}/api-keys  List API keys
    DELETE /v1/admin/api-keys/{id}      Revoke API key
    GET  /v1/admin/tenants/{id}/billing Billing
    POST /v1/fraud/evaluate             Evaluate fraud
    POST /v1/fraud/evaluate/batch       Batch fraud evaluation
    GET  /v1/fraud/config               Fraud configuration
    PUT  /v1/fraud/config               Update fraud config
    GET  /v1/fraud/stats                Fraud statistics
    POST /v1/attribution/resolve        Resolve attribution
    POST /v1/attribution/touchpoints    Record touchpoint
    GET  /v1/attribution/journey/{id}   User journey
    GET  /v1/attribution/models         List attribution models
    POST /v1/rewards/evaluate               Evaluate reward eligibility (A6)
    POST /v1/rewards/evaluate/batch         Batch evaluate (max 50)
    GET  /v1/rewards/decisions              List eligibility decisions
    GET  /v1/rewards/decisions/{id}         Get decision
    POST /v1/rewards/campaigns              Create reward campaign
    GET  /v1/rewards/campaigns              List reward campaigns
    GET  /v1/rewards/campaigns/{id}         Get campaign
    PATCH /v1/rewards/campaigns/{id}        Update campaign
    POST /v1/rewards/campaigns/{id}/pause   Pause campaign
    POST /v1/rewards/campaigns/{id}/resume  Resume campaign
    POST /v1/rewards/campaigns/{id}/archive Archive campaign
    POST /v1/rewards/campaigns/{id}/rules   Add rule to campaign
    GET  /v1/rewards/campaigns/{id}/rules   List rules in campaign
    GET  /v1/rewards/rules/{id}             Get rule
    PATCH /v1/rewards/rules/{id}            Update rule
    POST /v1/rewards/rules/{id}/enable      Enable rule
    POST /v1/rewards/rules/{id}/disable     Disable rule
    GET  /v1/rewards/actions                List action payloads
    GET  /v1/rewards/actions/{id}           Get action payload
    POST /v1/rewards/actions/{id}/approve   Approve pending action
    POST /v1/rewards/actions/{id}/reject    Reject pending action
    POST /v1/rewards/actions/{id}/deliver   Deliver action payload
    POST /v1/rewards/actions/{id}/cancel    Cancel action
    GET  /v1/rewards/proofs                 List on-chain proofs
    GET  /v1/rewards/proofs/{id}            Get proof
    POST /v1/rewards/proofs/{id}/revoke     Revoke proof
    POST /v1/rewards/proofs/verify          Verify proof
    POST /v1/rewards/receipts               Record execution receipt
    GET  /v1/rewards/receipts               List receipts
    GET  /v1/rewards/receipts/{id}          Get receipt
    POST /v1/rewards/rails                  Configure delivery rail
    GET  /v1/rewards/rails                  List configured rails
    GET  /v1/rewards/rails/{id}             Get rail config
    PATCH /v1/rewards/rails/{id}            Update rail config
    POST /v1/rewards/rails/{id}/verify      Verify rail config
    POST /v1/rewards/rails/{id}/disable     Disable rail
    GET  /v1/rewards/queue/stats            Legacy queue stats
    POST /v1/oracle/proof/generate      Generate proof (internal)
    POST /v1/oracle/proof/verify        Verify proof
    GET  /v1/oracle/signer              Oracle signer info
    GET  /v1/oracle/config              Oracle configuration
    POST /v1/automation/ingest          Automation pipeline ingest
    GET  /v1/automation/metrics/{id}    Campaign metrics
    GET  /v1/automation/overview        Platform overview
    GET  /v1/automation/insights        Automated insights
    POST /v1/automation/report/{id}     Campaign report
    GET  /v1/diagnostics/health          Diagnostics health check
    GET  /v1/diagnostics/errors          List tracked errors
    GET  /v1/diagnostics/report          Diagnostics report
    POST /v1/diagnostics/errors/{fp}/resolve   Resolve error
    POST /v1/diagnostics/errors/{fp}/suppress  Suppress error
    GET  /v1/diagnostics/circuit-breakers      Circuit breaker states
    GET  /v1/conversions                       List canonical conversions
    GET  /v1/conversions/{id}/attribution      Conversion attribution run + credits
    GET  /v1/journeys/{id}                     Active journey version
    GET  /v1/attribution/runs                  List attribution runs
    POST /v1/attribution/runs                  Trigger attribution run
    POST /v1/attribution/backfills             Schedule attribution backfill
    POST /v1/attribution/markov/train          Train the tenant Markov attribution model
    GET  /v1/spend                             List spend records
    POST /v1/spend/imports                     Manual spend import
    GET  /v1/measurement/overview              Measurement quality overview
    GET  /v1/measurement/health                Connector health statuses
    GET  /v1/kyber/measurement/overview        Operator measurement overview
    POST /v1/kyber/measurement/tenants/{id}/recompute-all  Recompute all conversions
    POST /v1/providers/keys                    Store BYOK key
    GET  /v1/providers/keys                    List BYOK keys (masked)
    DELETE /v1/providers/keys/{provider}       Delete BYOK key
    GET  /v1/providers/usage                   Provider usage stats
    GET  /v1/providers/usage/summary           Tenant usage summary
    GET  /v1/providers/health                  Provider health + circuit breakers
    GET  /v1/providers/categories              List provider categories
    POST /v1/providers/test                    Test a provider call
"""

from __future__ import annotations

import asyncio
import sys
import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

# Ensure project root and repo root are on sys.path
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from config.settings import settings
from dependencies.providers import get_registry
from middleware.middleware import register_middleware
from governance.diagnostics.observability_middleware import register_observability_middleware
from shared.logger.logger import get_logger

logger = get_logger("aether.main")

# Import all service routers
from ingestion.gateway.routes import router as gateway_router
from ingestion.ingestion.routes import router as ingestion_router
from ingestion.ingestion.batch import router as batch_router
from ingestion.ingestion.replay_routes import kyber_replay_router
from ingestion.ingestion.observability_routes import ingestion_observability_router
from identity.identity.routes import router as identity_router
from identity.identity.reconciliation_routes import router as identity_reconciliation_router
from identity.identity.staging_capture_routes import mount_if_staging as mount_staging_identity_proof_routes
from intelligence.analytics.routes import router as analytics_router
from intelligence.ml_serving.routes import router as ml_router
from intelligence.ml_serving.kyber_ml_admin import router as kyber_ml_admin_router
from journeys.campaign.routes import router as campaign_router, sources_router as campaign_sources_router, mapping_router as campaign_mapping_router, quality_router as campaign_quality_router
from journeys.comms.routes import router as comms_router, admin_router as comms_admin_router
from journeys.support360.routes import router as support_cases_router
from value.economic.routes import router as economic_router
from governance.consent.routes import router as consent_router
from journeys.notification_intelligence.routes import router as notification_router
from tenancy.account_organization.routes import router as account_organization_router
from tenancy.account_lifecycle.routes import router as account_lifecycle_router
from workers.jobs.routes import router as jobs_router
from workers.jobs.kyber_routes import router as jobs_kyber_router
from ingestion.export.routes import router as exports_router
from governance.admin.routes import router as admin_router
from journeys.traffic.routes import router as traffic_router
from journeys.traffic.deferred_attribution import router as deferred_attribution_router
from intelligence.fraud.routes import router as fraud_router
from value.attribution.routes import router as attribution_router
from value.attribution.apple_postbacks import router as apple_postbacks_router
from journeys.traffic.apple_ads_attribution import router as apple_ads_attribution_router
from value.rewards.routes import router as rewards_router
from value.rewards.operator_routes import router as rewards_operator_router
from graph.oracle.routes import router as oracle_router
from intelligence.analytics_automation.routes import router as automation_router
from governance.diagnostics.routes import router as diagnostics_router, commerce_diagnostics_router
from connectors.providers.routes import router as providers_router
from connectors.providers.credentials.routes import router as provider_credentials_router
from tenancy.capabilities.routes import router as capabilities_router, kyber_router as capabilities_kyber_router
from actions.agent_access_intelligence.routes import (
    catalog_router as aai_catalog_router,
    installations_router as aai_installations_router,
    kyber_router as aai_kyber_catalog_router,
)
from actions.agent_access_intelligence.authority_routes import (
    authorizations_router as aai_authorizations_router,
    policy_router as aai_capability_policy_router,
)
from actions.agent_access_intelligence.declaration_routes import (
    capability_declarations_router as aai_capability_declarations_router,
)
from actions.agent_access_intelligence.risk_routes import (
    capability_risk_router as aai_capability_risk_router,
)
from actions.agent_access_intelligence.provider_routes import (
    capability_providers_router as aai_capability_providers_router,
)
from actions.agent_access_intelligence.reconciliation_routes import (
    capability_reconciliation_router as aai_capability_reconciliation_router,
)
from actions.agent_access_intelligence.access_graph_routes import (
    capability_graph_router as aai_capability_graph_router,
)
from actions.agent_access_intelligence.profile_routes import (
    capability_profiles_router as aai_capability_profiles_router,
)
from actions.agent_access_intelligence.alert_routes import (
    capability_alerts_router as aai_capability_alerts_router,
)
from actions.agent_access_intelligence.kyber_ops_routes import (
    capability_kyber_ops_router as aai_capability_kyber_ops_router,
)
from ingestion.lake.routes import router as lake_router
from intelligence.intelligence.routes import kyber_admin_router, router as intelligence_router
from intelligence.intelligence.customer_success import admin_router as customer_success_admin_router, tenant_router as value_review_router
from intelligence.intelligence.extraction_intel import router as extraction_intel_router
from identity.profile.routes import router as profile_router, profile360_router
from shared.intelligence_projections.routes import router as experience360_router
from replay.reconciliation.coverage_routes import router as sdk_coverage_router
from identity.population.routes import router as population_router
from intelligence.semantic_intelligence.routes import (
    campaign_router as campaign_semantic_router,
    graph_router as graph_semantic_router,
    kyber_router as kyber_semantic_router,
    population_router as population_semantic_router,
    router as semantic_intelligence_router,
)
from intelligence.workflow.routes import router as workflow_definitions_router
from intelligence.expectations.routes import router as expectations_router
from intelligence.behavioral.routes import router as behavioral_router
from graph.rwa.routes import router as rwa_router
from graph.web3.routes import router as web3_router
from graph.crossdomain.routes import router as crossdomain_router
from actions.agent.teams_routes import router as agent_teams_router
from actions.agent.feedback_routes import router as agent_feedback_router
from actions.agent.scoring_routes import router as scoring_router
from governance.diagnostics.queue_routes import router as diagnostics_queue_router
from governance.diagnostics.observability_routes import router as diagnostics_observability_router
from governance.diagnostics.guardrails_routes import router as guardrails_router
from governance.consent.audit_routes import router as audit_router
from governance.admin.billing_subscription_routes import router as admin_billing_subscription_router
from governance.admin.webhook_routes import router as stripe_webhook_router
from tenancy.registration.routes import router as registration_router
from tenancy.me.routes import router as me_router
from billing.billing.routes import router as billing_router, admin_overage_router, kyber_revops_router
from tenancy.auth.routes import router as auth_router, admin_auth_router
from identity.contact.routes import router as contact_router
from intelligence.recommendations.routes import router as recommendations_router
# Legacy notification router retired: notification_intelligence is canonical and
# first-match-shadowed all its endpoints except POST /webhooks/{id}/test, which was
# migrated into notification_intelligence (with SSRF protection). See the route-
# conflict ratchet in tests/unit/test_route_conflicts.py.
from value.pnl.routes import router as pnl_router
from intelligence.signals.routes import router as signals_router
from graph.geo.routes import router as geo_router

# Profile 360 (additive — multi-entity identity, delegation, flows, behavior, realtime)
from identity.entities.routes import router as entities_router
from actions.delegation.routes import router as delegation_router
from value.flows.routes import router as flows_router
from intelligence.behavior.routes import router as behavior_router
from actions.agent.user_agents import router as user_agents_router
from ingestion.realtime.routes import router as realtime_router
from graph.operational_intelligence.routes import router as operational_graph_router
from identity.entity_intelligence.routes import router as entity_intelligence_router
from workers.profile360_workers import attach_profile360_workers
from governance.investigation.routes import router as investigation_router
from governance.governance.routes import router as governance_router
from governance.security.routes import router as security_router
from governance.security.admin_routes import admin_router as security_admin_router
from governance.integrity.routes import router as ledger_integrity_router
from governance.policy.routes import router as policy_router
from governance.dsr_propagation.routes import router as dsr_propagation_router
from tenancy.rights_authority.routes import router as rights_router
from tenancy.tenant_readiness.routes import router as tenant_readiness_router
from graph.readiness_graph.routes import (
    router as readiness_graph_router,
    kyber_router as readiness_graph_kyber_router,
)
from billing.metering_evidence.routes import router as metering_evidence_router
from ingestion.events.routes import router as events_router
from ingestion.sdk.routes import router as sdk_router
from ingestion.device_integrity.routes import router as device_integrity_router
from ingestion.sdk.lifecycle_routes import router_lifecycle as sdk_lifecycle_router
from journeys.journeys.routes import admin_router as journey_health_router
from ingestion.sdk_health.routes import router as sdk_health_router
from ingestion.sdk_distribution.routes import router as sdk_distribution_router
from ingestion.sdk_drift.routes import router as sdk_drift_router
from ingestion.sdk_config.routes import router as sdk_config_router
from intelligence.noesis.routes import router as noesis_router
from tenancy.onboarding.routes import router as onboarding_router, admin_router as onboarding_admin_router
from governance.reliability import admin_router as reliability_admin_router, tenant_router as reliability_status_router
from governance.data_quality import (
    admin_router as data_quality_admin_router,
    tenant_router as data_quality_tenant_router,
)

from governance.kyber_operator.routes import router as kyber_operator_router
from governance.kyber.aggregate import router as kyber_aggregate_router

# Kyber workforce plane — Olympus operator identity, BYOD device trust, durable
# sessions and purpose-bound tenant access scopes. Each router carries its own
# /v1/kyber prefix; do not add another here.
from governance.kyber.identity.routes import router as kyber_identity_router
from governance.kyber.devices.routes import router as kyber_devices_router
from governance.kyber.sessions.routes import router as kyber_sessions_router
from governance.kyber.access.routes import router as kyber_scopes_router
from governance.kyber.access.routes import emergency_router as kyber_emergency_router
from governance.kyber.graph.routes import router as kyber_graph_router
from governance.kyber.mirror.routes import router as kyber_mirror_router
from governance.kyber.cases.routes import router as kyber_cases_router
from governance.kyber.relay.changes import router as kyber_changes_router
from governance.kyber.relay.reads import router as kyber_reads_router
from governance.kyber.agent.routes import router as kyber_agent_router
from governance.kyber.ops.routes import router as kyber_ops_router
from governance.kyber.ops.mobile_actions import mobile_actions_router
from governance.kyber.devices.mobile_proof_routes import mobile_proof_router
from graph.cluster.routes import router as cluster_router

# Card-linked payment rails — Kyber graph-projection outbox operator plane.
# Mounted unconditionally; every route fail-closes via _require_kyber_enabled()
# when the rails are disabled, so the surface is registered even under default
# config while remaining unreachable.
from value.card_linked_payments.projection_routes import router as card_linked_projection_router

# Canonical Measurement (conversions, journeys, attribution, spend, quality, ops, experiments)
from journeys.measurement.routes.conversions import router as measurement_conversions_router
from journeys.measurement.routes.journeys import router as measurement_journeys_router, web3_router as measurement_web3_router
from journeys.measurement.routes.attribution import router as measurement_attribution_router
from journeys.measurement.routes.spend import router as measurement_spend_router
from journeys.measurement.routes.quality import router as measurement_quality_router
from journeys.measurement.routes.kyber import router as measurement_kyber_router
from journeys.measurement.routes.integrity import router as measurement_integrity_router
from journeys.measurement.routes.experiments import router as measurement_experiments_router
from intelligence.computation.routes import router as computation_router
from identity.relationship_intelligence.routes import router as relationship_intelligence_router  # GET /v1/relationships/* — Relationship Intelligence read surface
from ingestion.imports.routes import router as imports_router
from ingestion.imports.kyber_routes import router as imports_kyber_router

# ML predict routes — imported from the ML serving package when available.
# When ML_SERVING_INLINE=true (E2 consolidated image) the predict routes are
# served in-process. When unset/false the httpx proxy (ml_router above) handles
# them and the try-block below is a no-op.
_ml_predict_router = None
_ml_startup_fn = None
try:
    if os.getenv("ML_SERVING_INLINE", "false").lower() == "true":
        from serving.src.api import router as _ml_predict_router, startup_ml as _ml_startup_fn
except ImportError:
    pass


# ═══════════════════════════════════════════════════════════════════════
# LIFESPAN — startup / shutdown hooks
# ═══════════════════════════════════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Manages the full lifecycle of shared resources:
      - startup:  connect cache, graph DB, event producer; wire consumer
                  attachments; start supervised background workers
      - shutdown: stop all supervised workers, gracefully close connections
    """
    from config.settings import Environment
    from workers.runtime import (
        WorkerSupervisor,
        attach_consumer_specs,
        build_worker_specs,
        consumer_specs_for_role,
    )
    from workers.runtime.roles import should_start_consumers, should_start_workers
    from governance.security.route_registry import validate_mounted_routes

    # Resolve the actual post-feature-flag route set.  Unknown routes abort
    # non-local startup before any database/broker connections are opened.
    if settings.route_registry.route_registry_enforced:
        app.state.route_policy_inventory = validate_mounted_routes(app.routes)
    from shared.auth.platform_operator import warn_if_no_platform_operator_tenants
    warn_if_no_platform_operator_tenants()

    # Coherence guard (AAI PR-1): the canonical agentic-observability spine only
    # PROJECTS while the FT-6 outbox relay drains event_outbox. If delegation is
    # enabled without the relay, delegated observations durably queue in
    # event_outbox but are never projected. Fail closed in staging/production;
    # warn in local/dev.
    _aoi = settings.agentic_observability_ingestion
    if (
        (_aoi.canonical_spine_enabled or _aoi.canary_tenant_ids)
        and not settings.ingestion_v2.outbox_relay_enabled
    ):
        _spine_msg = (
            "AGENTIC_OBS_CANONICAL_SPINE_ENABLED (or canary tenants) is set but "
            "OUTBOX_RELAY_ENABLED is false: delegated agentic observations will "
            "durably queue in event_outbox and never project until the relay runs."
        )
        if settings.env in (Environment.STAGING, Environment.PRODUCTION):
            raise RuntimeError(f"fail-closed: {_spine_msg}")
        logger.warning(_spine_msg)

    # Provider ingress now commits canonical Bronze + event_outbox together.
    # Its public webhook and authenticated sync routes are mounted under the
    # provider-runtime master flag, so a non-local deployment needs the relay
    # before it can acknowledge new provider events.
    from connectors.provider_runtime.outbox_guard import validate_provider_outbox_delivery

    validate_provider_outbox_delivery(settings, logger=logger)

    # Runtime-role gating (PR 4 / FT-4). With WORKER_ROLES_ENABLED off, both
    # gates are True → this lifespan is byte-identical to before. With it on, a
    # pure "api" process starts neither the stream consumers nor the supervised
    # workers — those run in dedicated role processes via
    # `python -m workers.runtime.run_role <role>`; the "all" role still starts
    # everything.
    _role = settings.runtime.aether_role
    _roles_gated = settings.runtime.worker_roles_enabled
    # ``api`` is always pure, even during a staged flag rollout.  The flag may
    # keep legacy single-process ``all`` behaviour, but must never turn an API
    # deployment into an implicit worker deployment.
    _start_consumers = _role != "api" and (
        (not _roles_gated) or should_start_consumers(_role)
    )
    _start_workers = _role != "api" and (
        (not _roles_gated) or should_start_workers(_role)
    )

    registry = get_registry()
    await registry.startup()

    # Announce ML model artifacts when running inline (E2 consolidated image).
    if _ml_startup_fn is not None:
        _ml_startup_fn()

    # Consumer-attach wiring is fail-closed in staging/production: a broken
    # attachment means silently dropped events, so abort startup there.
    # Local/dev keep the historical warn-and-continue behaviour.
    _attach_fail_closed = settings.env in (Environment.STAGING, Environment.PRODUCTION)

    def _attach_step(label: str, attach_fn) -> None:
        try:
            attach_fn()
        except Exception as e:
            if _attach_fail_closed:
                logger.error(f"{label} wiring failed: {e}")
                raise RuntimeError(
                    f"{label} wiring failed in {settings.env.value}"
                ) from e
            logger.warning(f"{label} wiring skipped: {e}")

    # Inject the durable semantic store for non-local deployment profiles. Local
    # and CI keep the deterministic in-memory store (durable_store_enabled is OFF
    # in local), so this is a no-op there and unit tests see no behaviour change.
    if settings.semantic.durable_store_enabled:
        def _wire_semantic_store() -> None:
            from intelligence.semantic_intelligence.engine import set_store
            from intelligence.semantic_intelligence.store import DurableSemanticSentimentStore

            set_store(DurableSemanticSentimentStore())

        _attach_step("semantic durable store", _wire_semantic_store)

    # Canonical consumer registry: dedicated roles attach only owned pipelines;
    # local ``all`` retains the complete single-process topology.
    if _start_consumers:
        _consumer_specs = consumer_specs_for_role(_role, settings)
        _attach_step(
            f"{_role} consumer registry",
            lambda: attach_consumer_specs(registry, _consumer_specs),
        )

    # Measurement — register algorithmic attribution models (markov, shapley_heuristic).
    # Model registration also serves API attribution queries, so it is
    # unconditional (independent of the stream-consumer role gate).
    try:
        from journeys.measurement.engine.algorithmic_attribution import register_algorithmic_models
        from value.attribution.resolver import AttributionResolver, AttributionConfig
        _resolver = AttributionResolver(AttributionConfig())
        register_algorithmic_models(_resolver)
        app.state.algorithmic_attribution_resolver = _resolver
    except Exception as e:  # pragma: no cover — defensive
        logger.warning(f"Algorithmic attribution model registration skipped: {e}")

    if _start_consumers:
        try:
            await registry.consumer.start()
            app.state.consumer_readiness = {
                "role": _role,
                "attached": [spec.name for spec in _consumer_specs],
                "required_attached": all(
                    not spec.required or spec.topics for spec in _consumer_specs
                ),
                "broker_mode": registry.consumer._mode,
                "draining": False,
            }
        except Exception as e:  # pragma: no cover — defensive
            if _attach_fail_closed and any(spec.required for spec in _consumer_specs):
                raise RuntimeError(f"required {_role} consumer failed to start") from e
            logger.warning(f"Kafka consumer start skipped: {e}")

    # Local in-memory event-bus delivery bridge.
    # In AETHER_ENV=local the EventProducer connects in-memory and the
    # EventConsumer.receive_loop returns immediately, so a published event was
    # never delivered to a consumer without this pump: Bronze-validated events
    # (e.g. POST /v1/batch) reached Bronze and stopped before Silver
    # projection. When the producer is actually in-memory, drain its list into
    # the canonical consumer.process() path so the local single-process stack
    # mirrors the broker topology. Skipped when a real broker is connected
    # (never double-delivered) or when this process attaches no consumers.
    app.state.local_bus_pump_task = None
    if _start_consumers and registry.producer.mode == "in-memory":
        app.state.local_bus_pump_task = asyncio.create_task(
            registry.producer.pump_local(registry.consumer, asyncio.Event()),
            name="aether-local-bus-pump",
        )
        logger.info(
            "Local in-memory event bus pump started "
            "(Bronze→Silver delivery bridge, role=%s)",
            _role,
        )

    # Provider Gateway (feature-flagged)
    from dependencies.providers import _init_provider_gateway
    provider_gateway = _init_provider_gateway()
    if provider_gateway:
        await provider_gateway.startup()
        app.state.provider_gateway = provider_gateway
        logger.info("Provider Gateway initialised")

    # Intelligence Projection Plane (plane-live seam): register the plane's
    # implemented providers on the global projection_registry at boot. Provider
    # modules never auto-register at import — this lifespan startup is the
    # production call site that makes projection surfaces answer live instead
    # of degrading to provider_unavailable.
    from dependencies.projection_plane import register_implemented_projection_providers

    register_implemented_projection_providers()
    logger.info("Intelligence Projection Plane: implemented providers registered")

    # Credential-encryption fail-closed validation: staging/production must run
    # the approved KMS envelope cipher with a key id (never the local cipher).
    from connectors.providers.credentials.startup import CredentialCipherStartupValidator

    cred_cipher_errors = CredentialCipherStartupValidator().validate()
    if cred_cipher_errors:
        for err in cred_cipher_errors:
            logger.error("Credential cipher startup validation failed: %s", err)
        raise RuntimeError(
            f"Credential cipher startup validation failed: {'; '.join(cred_cipher_errors)}"
        )

    # Noesis startup validation
    try:
        from intelligence.noesis.startup import NoesisStartupValidator
        noesis_errors = NoesisStartupValidator().validate()
        if noesis_errors:
            for err in noesis_errors:
                logger.error("Noesis startup validation failed: %s", err)
            raise RuntimeError(f"Noesis startup validation failed: {'; '.join(noesis_errors)}")
    except ImportError:
        pass  # Noesis module not present in this build

    # Job handlers must be registered before the supervised job worker starts
    # claiming, or already-enqueued jobs would fail as unknown types. The same
    # registration runs in dedicated worker processes (services/api/workers/runtime/run_role.py).
    from workers.jobs.bootstrap import register_durable_job_handlers

    register_durable_job_handlers(settings)

    # Supervised long-running loop workers: event replay, billing overage
    # cron, notification SLA expiry, Dune polling (canonical scheduler only —
    # the legacy connectors.integrations.dune_feeder loop is no longer started),
    # retention sweep, delivery worker, and webhook inbox processor.
    # Crash → log + metric + exponential-backoff restart; required workers
    # abort startup in staging/production if their first start fails.
    # Gated by runtime role: a pure "api" process starts no supervised workers
    # (they run in dedicated role processes via run_role). Flag off →
    # _start_workers True → identical to before.
    supervisor: WorkerSupervisor | None = None
    if _start_workers:
        supervisor = WorkerSupervisor()
        for spec in build_worker_specs(registry=registry, settings=settings):
            supervisor.register(spec)
        app.state.worker_supervisor = supervisor
        await supervisor.start_all()

    # ── Kyber Missions monitoring loop (feature-flagged, OFF by default) ──
    # Periodically invokes MonitoringService.check_due() to evaluate due
    # MonitoringConditions and escalate breaches. The service module is imported
    # lazily *inside* the flag block. Signature confirmed against the landed
    # missions wave: MonitoringService() takes no required args and
    # check_due(now=None) is a coroutine. The task is supervised via
    # app.state.kyber_mission_monitor_task and cancelled on shutdown (below).
    app.state.kyber_mission_monitor_task = None
    if settings.kyber_missions.monitoring_loop_enabled:
        _mission_monitor_interval = float(
            os.getenv("KYBER_MISSION_MONITORING_INTERVAL_SECONDS", "60").strip() or "60"
        )

        async def _kyber_mission_monitor_loop() -> None:
            from governance.kyber.ops.monitoring_service import MonitoringService

            monitor = MonitoringService()
            while True:
                try:
                    await monitor.check_due()
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 — loop must survive one bad tick
                    logger.exception("Kyber Missions: monitoring tick failed")
                await asyncio.sleep(_mission_monitor_interval)

        app.state.kyber_mission_monitor_task = asyncio.create_task(
            _kyber_mission_monitor_loop()
        )
        logger.info(
            "Kyber Missions: monitoring loop started (interval=%ss)",
            _mission_monitor_interval,
        )
    else:
        logger.info(
            "Kyber Missions: monitoring loop disabled "
            "(set KYBER_MISSION_MONITORING_ENABLED=true to enable)"
        )

    # AI visibility cadence scheduler: question sets run on their cadence
    # through the same entitled, capped, metered probe path as manual runs.
    app.state.ai_visibility_scheduler_task = None
    if (settings.ai_visibility.enabled and settings.ai_visibility.probes_enabled
            and settings.ai_visibility.scheduler_enabled):
        from intelligence.ai_visibility.scheduler import run_forever as _ai_visibility_scheduler

        app.state.ai_visibility_scheduler_task = asyncio.create_task(
            _ai_visibility_scheduler(settings.ai_visibility.scheduler_interval_seconds)
        )
        logger.info("AI visibility: scheduler started (interval=%ss)",
                    settings.ai_visibility.scheduler_interval_seconds)

    from governance.demo_seed.startup import maybe_seed_demo_on_start

    if await maybe_seed_demo_on_start(app, environment=settings.env.value):
        logger.warning(
            "Explicit backend demo seed completed | tenant=%s | namespace=%s",
            os.getenv("AETHER_DEMO_TENANT_ID", "").strip(),
            os.getenv("AETHER_DEMO_SEED_NAMESPACE", "").strip(),
        )

    from middleware.middleware import prepare_routes
    prepare_routes(app)
    logger.info(
        f"Aether Backend started | env={settings.env.value} "
        f"| debug={settings.debug} | version={settings.api.version}"
    )

    yield  # --- app runs here ---

    # Graceful shutdown: stop workers, drain connections, close backends
    logger.info("Initiating graceful shutdown...")
    _mission_monitor_task = getattr(app.state, "kyber_mission_monitor_task", None)
    if _mission_monitor_task is not None:
        _mission_monitor_task.cancel()
        try:
            await _mission_monitor_task
        except asyncio.CancelledError:
            pass
    _ai_visibility_task = getattr(app.state, "ai_visibility_scheduler_task", None)
    if _ai_visibility_task is not None:
        _ai_visibility_task.cancel()
        try:
            await _ai_visibility_task
        except asyncio.CancelledError:
            pass
    if supervisor is not None:
        await supervisor.stop_all()
    # Stop the local in-memory bus pump before the registry closes so no
    # in-flight local delivery is left against torn-down resources.
    _pump_task = getattr(app.state, "local_bus_pump_task", None)
    if _pump_task is not None:
        _pump_task.cancel()
        try:
            await _pump_task
        except asyncio.CancelledError:
            pass
    if provider_gateway:
        await provider_gateway.shutdown()
    await registry.shutdown()
    logger.info("Aether Backend shut down gracefully")


# ═══════════════════════════════════════════════════════════════════════
# APP FACTORY
# ═══════════════════════════════════════════════════════════════════════

def _mount_development_auth(app: FastAPI, environment: str) -> None:
    """Mount loopback development auth only in explicitly local profiles."""
    from tenancy.auth.dev_routes import mount_development_auth
    mount_development_auth(app, environment)


def _mount_demo_seed_routes(app: FastAPI, environment: str) -> None:
    """Mount disclosure everywhere and mutations only in explicit local mode."""
    from governance.demo_seed.routes import build_demo_seed_status_router

    app.include_router(build_demo_seed_status_router())
    if environment in {"local", "test"} and os.getenv(
        "AETHER_DEMO_ROUTE_TOKEN", ""
    ).strip():
        from governance.demo_seed.routes import build_demo_seed_mutation_router

        app.include_router(build_demo_seed_mutation_router())


def _model_runtime_disabled_router() -> APIRouter:
    """Build the fail-closed HTTP 503 surface for ``/v1/model-runtime/*``.

    Serves the documented ``model_runtime_disabled`` contract (ADR-008 D9) while
    the feature gate is OFF or the harness package is unavailable — the same
    shape ``intelligence.model_runtime.routes._gate_guard`` raises for an enabled
    surface whose gate is closed. Mounting this instead of leaving the prefix
    unrouted means callers receive the public 503 rather than a bare FastAPI
    404. Deliberately imports nothing from ``intelligence.model_runtime`` so the
    disabled path can never fail at startup on a harness import.
    """
    router = APIRouter(prefix="/v1/model-runtime", tags=["Model Runtime"])

    @router.api_route(
        "/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def _model_runtime_disabled_handler(path: str) -> None:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "disabled",
                "code": "model_runtime_disabled",
                "message": "model-runtime HTTP surface is disabled "
                "(MODEL_RUNTIME_ENABLED=false)",
            },
        )

    return router


def create_app() -> FastAPI:
    _docs = None if settings.is_production else "/docs"
    _redoc = None if settings.is_production else "/redoc"
    app = FastAPI(
        title=settings.api.title,
        description=settings.api.description,
        version=settings.api.version,
        docs_url=_docs,
        redoc_url=_redoc,
        lifespan=lifespan,
    )

    # ── CORS ──────────────────────────────────────────────────────
    from shared.security.cors import CORS_ALLOW_HEADERS, preview_origin_regex

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.api.cors_origins,
        # Per-PR frontend previews (staging only); None leaves it off.
        allow_origin_regex=preview_origin_regex(
            settings.api.cors_preview_origin_suffix, settings.env.value
        ),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=list(CORS_ALLOW_HEADERS),
        expose_headers=[
            "X-Request-ID",
            "X-Response-Time",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
            "X-Access-Tier",
            "X-Quota-Limit",
            "X-Quota-Used",
            "X-Quota-Remaining",
            "X-Quota-Reset",
            "X-Quota-Overage",
            "X-Aether-Audit-Event-ID",
            "X-Aether-Usage-Event-ID",
            "X-Aether-Origin-Receipt",
        ],
    )

    # ── Auth / Logging / Rate Limit / Error Handling Middleware ────
    # ObservabilityTraceMiddleware must dispatch AFTER the auth middleware (it
    # needs request.state.tenant). Starlette's add_middleware inserts at the
    # FRONT of the chain (last-added = outermost = runs first), so the trace
    # middleware is registered BEFORE register_middleware() here: that leaves
    # request_lifecycle (auth) outermost, which sets request.state.tenant before
    # the trace middleware's dispatch reads it. Fail-open: it only observes and
    # never mutates request/response behaviour.
    register_observability_middleware(app)
    register_middleware(app)

    # ── Mount all 17 core service routers ──────────────────────────
    app.include_router(gateway_router)
    app.include_router(batch_router)      # POST /v1/batch — canonical SDK ingestion
    app.include_router(ingestion_router)  # POST /v1/ingest/feed (server-side feed)
    app.include_router(kyber_replay_router)  # /v1/kyber/ingest/replay — operator Bronze replay (WS-B4)
    app.include_router(ingestion_observability_router)  # /v1/kyber/ingest/observability — funnel + Observation Inspector (WS-E)
    app.include_router(identity_router)
    app.include_router(identity_reconciliation_router)
    # Staging-only identity proof evidence (tenant admin, own tenant).
    mount_staging_identity_proof_routes(app, settings.env.value)
    app.include_router(analytics_router)
    app.include_router(ml_router)
    app.include_router(kyber_ml_admin_router)  # Kyber ML command center admin hooks
    app.include_router(campaign_router)
    app.include_router(campaign_sources_router)   # /v1/campaign-sources
    app.include_router(campaign_mapping_router)   # /v1/mapping-review
    app.include_router(campaign_quality_router)   # /v1/campaign-quality
    app.include_router(comms_router)              # /v1/comms — webhook, replies, click tokens, health
    app.include_router(support_cases_router)      # /v1/support/cases — tenant-scoped case lifecycle ingest
    app.include_router(comms_admin_router)        # /v1/comms/admin — Kyber comms fleet health
    app.include_router(economic_router)
    app.include_router(consent_router)
    app.include_router(notification_router)
    app.include_router(jobs_router)          # /v1/jobs — durable job control plane
    app.include_router(jobs_kyber_router)    # /v1/kyber/jobs — operator job timeline
    from graph.temporal360.kyber_routes import router as graph_history_kyber_router
    app.include_router(graph_history_kyber_router)  # /v1/kyber/graph-history — parity and enforce health
    app.include_router(exports_router)       # /v1/exports — durable artifact exports
    app.include_router(admin_router)
    app.include_router(traffic_router)
    app.include_router(fraud_router)
    app.include_router(attribution_router)
    app.include_router(deferred_attribution_router)  # /v1/attribution/deferred — deterministic iOS handoffs
    app.include_router(apple_postbacks_router)       # /v1/attribution/apple-postbacks — campaign-level platform evidence
    app.include_router(apple_ads_attribution_router) # /v1/attribution/apple-ads — user-level Apple Ads token exchange (flag-gated)
    app.include_router(rewards_router)
    # Kyber operator reward surfaces (/v1/admin/kyber/rewards/health +
    # /v1/admin/kyber/tenants/{tenant_id}/{campaigns,decisions,actions,audit}).
    # Read-only, fail-closed operator pages consumed by the Kyber UI.
    app.include_router(rewards_operator_router)
    app.include_router(oracle_router)
    app.include_router(automation_router)
    app.include_router(diagnostics_router)
    app.include_router(commerce_diagnostics_router)
    app.include_router(providers_router)
    app.include_router(provider_credentials_router)  # /v1/providers/credentials (multi-slot)
    app.include_router(capabilities_router)
    app.include_router(capabilities_kyber_router)  # /v1/kyber/capabilities (operator)
    app.include_router(aai_catalog_router)              # /v1/capability-catalog (tenant)
    app.include_router(aai_installations_router)        # /v1/capability-installations (tenant)
    app.include_router(aai_kyber_catalog_router)        # /v1/kyber/capability-catalog (operator)
    app.include_router(aai_authorizations_router)       # /v1/capability-authorizations (tenant)
    app.include_router(aai_capability_policy_router)    # /v1/capability-policy (tenant)
    app.include_router(aai_capability_declarations_router)  # /v1/capability-declarations (tenant)
    app.include_router(aai_capability_risk_router)      # /v1/capability-risk (tenant)
    app.include_router(aai_capability_providers_router)      # /v1/capability-providers (tenant)
    app.include_router(aai_capability_reconciliation_router)  # /v1/capability-reconciliation (tenant)
    app.include_router(aai_capability_graph_router)          # /v1/capability-graph (tenant)
    app.include_router(aai_capability_profiles_router)       # /v1/capability-profiles (tenant)
    app.include_router(aai_capability_alerts_router)         # /v1/capability-alerts (tenant)
    app.include_router(aai_capability_kyber_ops_router)      # /v1/kyber/capability-ops (operator)
    app.include_router(lake_router)
    app.include_router(intelligence_router)
    app.include_router(kyber_admin_router)
    app.include_router(kyber_operator_router)
    app.include_router(kyber_aggregate_router)               # /v1/kyber/aggregate/fleet (operator)
    # Kyber workforce plane. Mounted before the remaining operator surfaces so a
    # Kyber session can be established and inspected even when a downstream
    # operator router is disabled by its own feature flag.
    app.include_router(kyber_identity_router)
    app.include_router(kyber_devices_router)
    app.include_router(kyber_sessions_router)
    app.include_router(kyber_scopes_router)
    app.include_router(kyber_emergency_router)
    # Kyber Graph. Mounted after the workforce plane because every one of its
    # routes resolves an authenticated Kyber context, and the tenant-scoped
    # routes additionally require a live access scope established through
    # kyber_scopes_router.
    app.include_router(kyber_graph_router)
    # Tenant Mirror. Reads tenant data only through the scoped graph gateway, so
    # it is mounted after it for the same reason: every route needs an active
    # access scope, and the mirror's whole value is that it adds operator
    # diagnostics without recomputing a single tenant-visible number.
    app.include_router(kyber_mirror_router)
    app.include_router(kyber_cases_router)                   # /v1/kyber/tenants/{tenant_id}/{investigations,fraud-networks,flow-traces}
    app.include_router(kyber_changes_router)                 # /v1/kyber/tenants/{tenant_id}/…: one route per operator change
    app.include_router(kyber_reads_router)                   # /v1/kyber/tenants, /v1/kyber/tenants/{tenant_id}/{read,ask}, /v1/kyber/platform/read
    # Exceptions, incidents and the governed command plane. The four command
    # lifecycle routes authorize twice on purpose — see _authorize_command in
    # services/api/governance/kyber/ops/routes.py: a command's capability and action class come
    # from its own spec, which is not known until the body has been read.
    app.include_router(kyber_ops_router)
    app.include_router(kyber_agent_router)                   # /v1/kyber/agent (owner + platform agent)
    # M6 — Kyber mobile governed-action surfaces. READ-ONLY action-availability
    # digest (reuses the ops command plane — never a second plane) and mobile-bound
    # device proof-key attestation (reuses DeviceProofService/DeviceProofKey). Both
    # are guarded per-call by require_kyber_access(SELF_CAPABILITY) like the ops and
    # devices routers above; no new feature flag, since the Kyber workforce plane is
    # the established product surface and every route here authorizes individually.
    app.include_router(mobile_actions_router)
    app.include_router(mobile_proof_router)

    # ── Kyber Missions control plane (feature-flagged, OFF by default) ──
    if settings.kyber_missions.missions_enabled:
        from governance.kyber.ops.mission_routes import router as kyber_mission_router
        app.include_router(kyber_mission_router)   # /v1/kyber missions
        logger.info("Kyber Missions: routes mounted (/v1/kyber)")
    else:
        logger.info("Kyber Missions: disabled (set KYBER_MISSIONS_ENABLED=true to enable)")

    app.include_router(customer_success_admin_router)
    app.include_router(value_review_router)
    app.include_router(extraction_intel_router)
    app.include_router(pnl_router)
    app.include_router(profile_router)
    app.include_router(profile360_router)
    app.include_router(experience360_router)  # /v1/experience360 — all catalogued frame surfaces
    from services.social360.routes import router as social360_evidence_router

    app.include_router(social360_evidence_router)
    from services.social360.routes import records_router as social360_records_router

    app.include_router(social360_records_router)  # /v1/social360/records
    from intelligence.propagation.routes import router as propagation_router

    app.include_router(propagation_router)  # /v1/social360/propagation — flag-gated
    app.include_router(sdk_coverage_router)
    app.include_router(population_router)
    app.include_router(semantic_intelligence_router)
    app.include_router(workflow_definitions_router)
    app.include_router(kyber_semantic_router)
    app.include_router(campaign_semantic_router)
    app.include_router(graph_semantic_router)
    app.include_router(population_semantic_router)
    app.include_router(expectations_router)
    app.include_router(behavioral_router)
    app.include_router(rwa_router)
    app.include_router(web3_router)
    app.include_router(crossdomain_router)
    # agent sub-routers are only mounted when agent layer is enabled (see below)
    app.include_router(diagnostics_queue_router)
    app.include_router(diagnostics_observability_router)
    app.include_router(guardrails_router)
    app.include_router(audit_router)
    app.include_router(admin_billing_subscription_router)
    app.include_router(stripe_webhook_router)
    app.include_router(registration_router)
    app.include_router(me_router)
    app.include_router(account_organization_router)
    app.include_router(account_lifecycle_router)
    app.include_router(billing_router)
    app.include_router(admin_overage_router)
    app.include_router(kyber_revops_router)
    app.include_router(auth_router)
    app.include_router(admin_auth_router)
    _mount_development_auth(app, settings.env.value)
    _mount_demo_seed_routes(app, settings.env.value)
    app.include_router(contact_router)
    app.include_router(recommendations_router)
    app.include_router(signals_router)
    app.include_router(geo_router)

    # ── Profile 360 (additive) ─────────────────────────────────────────
    app.include_router(entities_router)
    app.include_router(delegation_router)
    app.include_router(flows_router)
    app.include_router(behavior_router)
    app.include_router(realtime_router)
    app.include_router(operational_graph_router)
    app.include_router(entity_intelligence_router)
    app.include_router(cluster_router)         # Cluster360: /v1/clusters
    app.include_router(investigation_router)
    app.include_router(governance_router)
    app.include_router(security_router)
    app.include_router(security_admin_router)
    app.include_router(ledger_integrity_router)    # /v1/security/ledger -- Bronze truth-chain verification status (LEDGER M3)
    app.include_router(policy_router)
    app.include_router(dsr_propagation_router)     # /v1/dsr — DSR propagation records + impact indexes
    app.include_router(rights_router)              # /v1/rights — Rights Authority tenant surface (blueprint §16/§17/§66)
    app.include_router(tenant_readiness_router)    # /v1/tenant/readiness — launch readiness + trust states
    # Capability readiness graph — read-only dependency graph for one capability.
    # Tenant surface /v1/tenant/readiness-graph/{capability}; operator surface
    # /v1/kyber/readiness-graph/{capability} (Kyber-gated, tenant_id optional).
    app.include_router(readiness_graph_router)
    app.include_router(readiness_graph_kyber_router)
    app.include_router(metering_evidence_router)   # /v1/metering/evidence — usage metering evidence
    app.include_router(events_router)
    app.include_router(user_agents_router)  # Profile 360: user/org-owned agents (always-on)
    app.include_router(sdk_router)          # SDK utilities: cross-device identity resolution
    app.include_router(device_integrity_router)  # Mobile app attestation (App Attest / Play Integrity)
    if settings.identity_continuity.journey_handoff_enabled:
        from journeys.handoff.routes import router as journey_handoff_router
        app.include_router(journey_handoff_router)  # SDK + tenant: /sdk/journey-handoff
    app.include_router(sdk_lifecycle_router)  # SDK lifecycle: heartbeat/identify/alias/reset/consent (SourceIdentityRegistry wired)
    # /v1/journeys is owned solely by the persisted measurement journey
    # authority (measurement_journeys_router, mounted below). The in-memory
    # stitcher router was retired from mounting here — registered first, it
    # shadowed the durable authority's GET /v1/journeys/{id} and /summary with
    # an always-empty in-process store. JourneyStitchingService is preserved as
    # the journey compiler's confidence scorer (services/api/journeys/measurement/engine).
    app.include_router(journey_health_router) # Kyber journey health diagnostics

    # ── Canonical Measurement domain ──────────────────────────────────────
    # Per-conversion attribution, durable journeys, spend ledger, ROAS, quality
    app.include_router(measurement_conversions_router)   # GET/POST /v1/conversions
    app.include_router(measurement_journeys_router)      # GET/POST /v1/journeys
    app.include_router(measurement_web3_router)          # POST /v1/web3/status-change
    app.include_router(measurement_attribution_router)   # GET/POST /v1/attribution/runs|backfills|configurations|models
    app.include_router(measurement_spend_router)         # GET/POST /v1/spend
    app.include_router(measurement_quality_router)       # GET /v1/measurement/*
    app.include_router(measurement_integrity_router)     # GET /v1/measurement/definitions|results|results/{id}/explain
    app.include_router(computation_router)               # GET /v1/computations/definitions|results|results/{id}/explain|runs/{id}
    # Records (C5): registered before the relationship/profile routers' catch-alls.
    from identity.records.routes import profile_records_router, relationship_records_router
    app.include_router(profile_records_router)        # GET /v1/profile/{id}/record
    app.include_router(relationship_records_router)   # GET /v1/relationships/{a}/{b}/record
    from intelligence.governed_reads.routes import router as governed_reads_router
    app.include_router(governed_reads_router)         # /v1/governed-reads — WO-09 governed reads
    from actions.agent_interface.routes import router as agent_interface_router
    app.include_router(agent_interface_router)        # GET /v1/agent-interface/activity
    app.include_router(relationship_intelligence_router) # GET /v1/relationships/{source}/{target}/fidelity|explain|influence
    app.include_router(measurement_kyber_router)         # GET/POST /v1/kyber/measurement/*
    app.include_router(measurement_experiments_router)   # GET/POST /v1/experiments
    logger.info("Canonical Measurement: 6 routers mounted")
    app.include_router(imports_router)                   # /v1/imports: upload/analyze/map/validate/templates
    app.include_router(imports_kyber_router)             # /v1/kyber/imports: operator timeline/detail/requeue
    app.include_router(sdk_distribution_router)  # SDK sites: install snippets + publishable install keys
    app.include_router(sdk_health_router)   # SDK health monitoring: heartbeats + fleet status
    app.include_router(sdk_drift_router)    # SDK drift detection: schema, stale, replay storm
    app.include_router(sdk_config_router)   # SDK remote config: signed manifests + rollouts
    app.include_router(noesis_router)        # Noesis: graph-native natural-language intelligence
    app.include_router(onboarding_router)      # Customer onboarding center
    app.include_router(onboarding_admin_router) # Kyber implementation lifecycle

    # ── Tenant Activation (feature-flagged, OFF by default) ─────────────
    # One readiness chain: mounted whatever the activation flag, because Home,
    # Explore and onboarding read it in every environment.
    from tenancy.activation.routes import readiness_router as activation_readiness_router
    app.include_router(activation_readiness_router)  # GET /v1/activation/readiness
    if settings.activation.activation_enabled:
        from tenancy.activation.routes import router as activation_router
        app.include_router(activation_router)   # /v1/activation
        logger.info("Tenant Activation: routes mounted (/v1/activation)")
    else:
        logger.info("Tenant Activation: disabled (set AETHER_ACTIVATION_ENABLED=true to enable)")

    # ── Tenant Command Center (feature-flagged, OFF by default) ─────────
    if settings.command_center.command_center_enabled:
        from governance.command_center.routes import router as command_center_router
        app.include_router(command_center_router)   # /v1/command-center
        logger.info("Tenant Command Center: routes mounted (/v1/command-center)")
    else:
        logger.info("Tenant Command Center: disabled (set AETHER_COMMAND_CENTER_ENABLED=true to enable)")
    app.include_router(reliability_admin_router)  # Kyber reliability command center
    app.include_router(reliability_status_router) # Tenant-safe system status

    # ── ML serving inline (E2 consolidated image) ───────────────────────
    # When ML_SERVING_INLINE=true the predict routes are handled in-process
    # rather than proxied by the ml_router httpx client above.
    if _ml_predict_router is not None:
        app.include_router(_ml_predict_router)
        logger.info("ML serving routes mounted inline (E2)")

    # ── Intelligence Graph services (feature-flagged) ───────────
    ig = settings.intelligence_graph

    if ig.enable_agent_layer:
        from actions.agent.routes import router as agent_router
        app.include_router(agent_router)
        app.include_router(agent_teams_router)
        app.include_router(agent_feedback_router)
        app.include_router(scoring_router)
        logger.info("Intelligence Graph: Agent layer (L2) mounted")
    else:
        logger.info(
            "Intelligence Graph: Agent layer disabled (set IG_AGENT_LAYER=true to enable)"
        )

    # Workstream E runtime reads. Read-only and safe to mount always: each
    # source that is switched off is reported as unavailable, never guessed.
    from actions.agent.execution_explain_routes import router as runtime_reads_router
    from intelligence.model_governance.observed_routes import router as observed_models_router
    app.include_router(runtime_reads_router)  # /v1/executions/{id}/explain, /v1/devices
    app.include_router(observed_models_router)  # /v1/observed-models/{namespace}

    if ig.enable_commerce_layer:
        from value.commerce.routes import router as commerce_router
        app.include_router(commerce_router)
        logger.info("Intelligence Graph: Commerce service (L3a) mounted")

    if ig.enable_onchain_layer:
        from graph.onchain.routes import router as onchain_router
        app.include_router(onchain_router)
        logger.info("Intelligence Graph: On-Chain Action service (L0) mounted")

    # ── Cognitive Integrity System (feature-flagged) ────────────────────
    if settings.cis.enabled:
        from intelligence.cis.routes import router as cis_router
        app.include_router(cis_router)
        logger.info("Cognitive Integrity System (CIS) routes mounted")

    # ── Data Quality / Intelligence Quality (feature-flagged) ───────────
    dq = settings.data_quality
    if dq.enabled:
        app.include_router(data_quality_tenant_router)
        logger.info("Data Quality: tenant routes mounted (/v1/data-quality)")
    else:
        logger.info("Data Quality: tenant routes disabled (set AETHER_DATA_QUALITY_ENABLED=true)")
    if dq.kyber_intelligence_quality_enabled:
        app.include_router(data_quality_admin_router)
        logger.info("Intelligence Quality: Kyber admin routes mounted (/v1/admin/kyber/intelligence-quality)")

    # ── Data Exchange Plane (governed tenant import/export layer) ─────────
    # Flag-gated envelope: DATA_EXCHANGE_ENABLED gates the M3 import +
    # M4 export/artifact + read-adapter routers; DATA_EXCHANGE_SIGNED_
    # TRANSFERS_ENABLED and DATA_EXCHANGE_REPORTS_ENABLED gate their own M2/M5
    # surfaces. Sub-routers mount lazily so a disabled plane imports nothing.
    dex = settings.data_exchange
    if dex.enabled:
        from ingestion.data_exchange.routes_import import router as data_exchange_import_router
        from ingestion.data_exchange.saved_mappings import router as data_exchange_saved_mappings_router
        from ingestion.data_exchange.capabilities import router as data_exchange_capabilities_router
        from ingestion.data_exchange.routes_export import router as data_exchange_export_router
        from ingestion.data_exchange.history import router as data_exchange_artifacts_router

        app.include_router(data_exchange_capabilities_router)   # /v1/data-exchange/settings|capabilities|usage
        app.include_router(data_exchange_import_router)         # /v1/data-exchange/imports
        app.include_router(data_exchange_saved_mappings_router) # /v1/data-exchange/import-mappings
        app.include_router(data_exchange_export_router)         # /v1/data-exchange/exports
        app.include_router(data_exchange_artifacts_router)      # /v1/data-exchange/artifacts
        logger.info("Data Exchange: envelope routes mounted (/v1/data-exchange)")
    else:
        logger.info("Data Exchange: envelope routes disabled (set DATA_EXCHANGE_ENABLED=true)")
    if dex.signed_transfers_enabled:
        from ingestion.data_exchange.routes_transfer import router as data_exchange_transfer_router

        app.include_router(data_exchange_transfer_router)
        logger.info("Data Exchange: signed-transfer routes mounted (/v1/data-exchange/transfers)")
    if dex.reports_enabled:
        from ingestion.reports.routes import router as data_exchange_reports_router

        app.include_router(data_exchange_reports_router)
        logger.info("Data Exchange: report routes mounted (/v1/data-exchange/reports)")

    # ── Dune Analytics feeder (admin-only, always mounted) ──────────────
    from connectors.dune_feeder.routes import router as dune_feeder_router
    app.include_router(dune_feeder_router)
    logger.info("Dune feeder: admin routes mounted (/v1/admin/dune-feeder)")

    # ── Provider Source Catalog (Kyber admin, feature-flagged) ─────────
    pc = settings.provider_corpus
    if pc.kyber_provider_source_catalog_enabled:
        from connectors.provider_catalog.routes import (
            providers_router as kyber_providers_router,
            dune_router as kyber_dune_router,
            lake_router as kyber_lake_router,
            features_router as kyber_features_router,
            intelligence_router as kyber_intelligence_router,
        )
        app.include_router(kyber_providers_router)
        app.include_router(kyber_dune_router)
        app.include_router(kyber_lake_router)
        app.include_router(kyber_features_router)
        app.include_router(kyber_intelligence_router)
        logger.info("Provider Source Catalog: Kyber admin routes mounted (/v1/admin/kyber/providers + /dune + /lake + /features + /intelligence)")
    else:
        logger.info("Provider Source Catalog: disabled (set KYBER_PROVIDER_SOURCE_CATALOG_ENABLED=true to enable)")

    # ── Reconciled Control Plane operator surface (feature-flagged, read-only) ──
    # Phase 0 exposes ONLY read-only operator GETs over managed-integration
    # registration + reconcile evidence. No live reconcile trigger and no
    # actuator exist in Phase 0 (CP-08 boundary): drift classification is
    # exercised by tests only until a later phase mounts a scheduler.
    rcp = settings.reconciled_control
    if rcp.enabled and rcp.kyber_route_enabled:
        from connectors.managed_integrations.routes import (
            admin_router as reconciled_control_admin_router,
        )

        app.include_router(reconciled_control_admin_router)
        logger.info(
            "Reconciled Control Plane: read-only operator routes mounted "
            "(/v1/admin/kyber/managed-integrations)"
        )
    else:
        logger.info(
            "Reconciled Control Plane: disabled (set "
            "AETHER_RECONCILED_CONTROL_PLANE_ENABLED=true and "
            "AETHER_RECONCILED_CONTROL_KYBER_ROUTE_ENABLED=true to enable)"
        )

    # ── Data Rights Ledger (feature-flagged) ───────────────────────────
    if pc.connector_data_rights_enabled:
        from connectors.integrations.data_rights.routes import (
            router as data_rights_router,
            admin_router as data_rights_admin_router,
        )
        app.include_router(data_rights_router)
        app.include_router(data_rights_admin_router)
        logger.info("Data Rights Ledger: routes mounted (/v1/integrations/data-rights + /v1/admin/kyber/data-rights)")
    else:
        logger.info("Data Rights Ledger: disabled (set AETHER_CONNECTOR_DATA_RIGHTS_ENABLED=true to enable)")

    # ── Sources and source authority (every intake path, connectors or not) ──
    from connectors.integrations.connectors.catalog_endpoints import sources_router
    from connectors.integrations.connectors.routes import sources_admin_router
    # Before the catalog router, whose /tenant-integrations/{integration_id} would match these paths.
    app.include_router(sources_router)
    app.include_router(sources_admin_router)

    # ── Inbound connector ingestion (feature-flagged, master switch) ────
    if settings.connectors.enabled:
        from connectors.integrations.connectors import (
            admin_router as connectors_admin_router,
            router as connectors_router,
        )
        from connectors.integrations.connectors.routes import webhook_public_router, slack_notify_router
        from connectors.integrations.connectors.catalog_endpoints import catalog_router
        from graph.readiness_graph.tenant_integration_readiness_routes import router as tenant_integration_readiness_router
        app.include_router(connectors_router)
        # Public webhook route always mounted when connectors are enabled;
        # security is enforced by HMAC verification inside the handler.
        app.include_router(webhook_public_router)
        app.include_router(slack_notify_router)
        # Unified catalog read model (/v1/integration-catalog,
        # /v1/tenant-integrations, /v1/integration-readiness).
        app.include_router(catalog_router)
        # Tenant-contextual joined readiness (/v1/tenant/integration-readiness):
        # the catalog matrix joined with the tenant's connection-record facts
        # (deferred from the catalog_endpoints docstring; router declares its
        # own prefix, so no prefix is passed at mount).
        app.include_router(tenant_integration_readiness_router)
        if settings.connectors.kyber_connector_health_enabled:
            app.include_router(connectors_admin_router)
        logger.info("Connectors: ingestion routes mounted (/v1/integrations/connectors + /v1/integrations/webhooks + /v1/integrations/slack-notify + /v1/integration-catalog + /v1/tenant/integration-readiness)")
    else:
        logger.info("Connectors: disabled (set AETHER_CONNECTORS_ENABLED=true to enable)")
        if (
            settings.integration_consent.control_plane_v2_enabled
            and settings.integration_consent.integration_discovery_enabled
        ):
            from connectors.integrations.connectors.routes import discovery_router
            app.include_router(discovery_router)

    # ── Universal Provider Runtime (feature-flagged, additive to connectors) ──
    if settings.provider_runtime.enabled:
        # Aliased names: this function already binds a module-level
        # ``admin_router`` (Kyber admin) earlier, and ``router`` is used for
        # other core routers; a bare import here would shadow both.
        from connectors.provider_runtime import (
            admin_router as provider_runtime_admin_router,
            provider_registry,
            router as provider_runtime_router,
            webhook_public_router as provider_webhook_public_router,
        )
        provider_registry.load_all()
        app.include_router(provider_runtime_router)
        # Public provider webhook route always mounted when the runtime is
        # enabled; security is enforced by provider signature verification
        # inside the handler.
        app.include_router(provider_webhook_public_router)
        # The S3 providers/certify/tenants admin routes are the Kyber provider
        # console's data surface, so they mount under the UI flag OR the health
        # flag (DECISION 3): enabling the UI without also enabling the legacy
        # health view must not 404 the console's data routes.
        if settings.provider_runtime.kyber_health_enabled or settings.provider_runtime.kyber_runtime_ui_enabled:
            app.include_router(provider_runtime_admin_router)
        logger.info(
            "Provider Runtime: routes mounted (/v1/provider-connections + /v1/provider-webhooks)"
        )
    else:
        logger.info(
            "Provider Runtime: disabled (set AETHER_PROVIDER_RUNTIME_ENABLED=true to enable)"
        )

    if ig.enable_x402_layer:
        # Observation only (ADR-012): capture x402 payments a tenant's server saw
        # and verify their settlement on-chain. Aether issues no 402 challenge,
        # approves no spend and grants no entitlement.
        from value.x402.routes import router as x402_router
        app.include_router(x402_router)
        logger.info("Intelligence Graph: x402 capture and settlement observation (L3b) mounted")

    # ── Suggestion Intelligence (OODA) ────────────────────────────────────
    sug = settings.suggestions
    if sug.enabled:
        from intelligence.suggestions.routes import (
            router as suggestions_router,
            admin_router as suggestions_admin_router,
            aether_router as suggestions_aether_router,
        )
        app.include_router(suggestions_router)
        if sug.kyber_enabled:
            app.include_router(suggestions_admin_router)
        if sug.tenant_enabled:
            app.include_router(suggestions_aether_router)
        logger.info("Suggestion Intelligence: routes mounted (/v1/suggestions + /v1/admin/kyber/suggestions + /v1/aether/suggestions)")
    else:
        logger.info("Suggestion Intelligence: disabled (set AETHER_SUGGESTIONS_ENABLED=true to enable)")

    # ── Fraud Network Intelligence + Flow-of-Funds (feature-flagged) ────
    fi = settings.fraud_intelligence
    if fi.fraud_networks_enabled:
        from intelligence.fraud_networks.routes import router as fraud_networks_router
        app.include_router(fraud_networks_router)
        from intelligence.fraud_networks.fleet_routes import router as fleet_hypothesis_router
        app.include_router(fleet_hypothesis_router)
        logger.info("Fraud Network Intelligence: routes mounted (/v1/fraud/networks)")
    else:
        logger.info("Fraud Network Intelligence: disabled (set FEATURE_FRAUD_NETWORKS=true to enable)")

    # ── Pattern Discovery & Unstructured Evidence Intelligence (flagged) ──
    if settings.pattern_discovery.enabled:
        from intelligence.pattern_discovery.routes import (
            agent_router as pattern_agent_router,
            kyber_router as pattern_kyber_router,
            profile_router as pattern_profile_router,
            risk_router as pattern_risk_router,
            router as pattern_discovery_router,
        )
        app.include_router(pattern_discovery_router)
        app.include_router(pattern_kyber_router)
        app.include_router(pattern_profile_router)
        app.include_router(pattern_agent_router)
        app.include_router(pattern_risk_router)
        logger.info("Pattern Discovery: routes mounted (/v1/intelligence/patterns + /v1/kyber/patterns)")
    else:
        logger.info("Pattern Discovery: disabled (set AETHER_PATTERN_DISCOVERY_ENABLED=true to enable)")

    if fi.flow_trace_enabled:
        from value.flow_trace.routes import router as flow_trace_router
        app.include_router(flow_trace_router)
        logger.info("Flow-of-Funds Trace: routes mounted (/v1/flow-trace)")
    else:
        logger.info("Flow-of-Funds Trace: disabled (set FEATURE_FLOW_TRACE=true to enable)")

    if fi.risk_overlays_enabled:
        from graph.risk_overlay.routes import router as risk_overlay_router
        app.include_router(risk_overlay_router)
        logger.info("Risk Overlays: routes mounted (/v1/risk-overlays)")
    else:
        logger.info("Risk Overlays: disabled (set FEATURE_RISK_OVERLAYS=true to enable)")

    if settings.tenant_surface_communication.tenant_surfaces_enabled:
        from tenancy.surfaces.routes import router as tenant_surfaces_router
        app.include_router(tenant_surfaces_router)
        logger.info("Tenant surfaces: routes mounted (/v1/tenant-surfaces)")
    else:
        logger.info("Tenant surfaces: disabled (set FEATURE_TENANT_SURFACES=true to enable)")

    if settings.tenant_surface_communication.agent_communications_enabled:
        from actions.agent_communication.routes import router as agent_communication_router
        app.include_router(agent_communication_router)
        logger.info("Agent communication: routes mounted (/v1/agent-communications)")
    else:
        logger.info("Agent communication: disabled (set FEATURE_AGENT_COMMUNICATIONS=true to enable)")

    if settings.ai_visibility.enabled:
        from intelligence.ai_visibility.routes import router as ai_visibility_router
        app.include_router(ai_visibility_router)
        logger.info("AI visibility: routes mounted (/v1/ai-visibility)")
    else:
        logger.info("AI visibility: disabled (set FEATURE_AI_VISIBILITY=true to enable)")

    if settings.trading_observability.enabled:
        from connectors.external_account_observability.trading_routes import (
            admin_router as trading_platforms_admin_router,
            router as trading_observability_router,
        )
        app.include_router(trading_observability_router)
        app.include_router(trading_platforms_admin_router)
        logger.info("Trading observability: routes mounted (trading observations, platform labels)")
    else:
        logger.info("Trading observability: disabled (set FEATURE_TRADING_OBSERVABILITY=true to enable)")

    if settings.work_evidence.enabled:
        from intelligence.work_evidence.routes import router as work_evidence_router
        app.include_router(work_evidence_router)
        logger.info("Work evidence: routes mounted (/v1/work-evidence)")
        if settings.work_evidence.economics_enabled:
            from intelligence.work_evidence.economics.routes import router as agent_economics_router
            app.include_router(agent_economics_router)
            logger.info("Agent economics: routes mounted for %d allowed tenants",
                        len(settings.work_evidence.economics_tenants))
    else:
        logger.info("Work evidence: disabled (set FEATURE_WORK_EVIDENCE=true to enable)")

    # ── Risk360 / Fraud360 intelligence-projection convergence (flag-gated) ──
    # Read-only projection planes over the shipped fraud/risk subsystems
    # (services/api/intelligence/risk360, services/api/intelligence/fraud360). Each plane's provider is registered
    # on the global projection_registry so /v1/explore + Noesis projection reads
    # can serve it, and its thin read-only router is mounted. Default OFF.
    rf = settings.risk_fraud_360
    if rf.risk360_enabled:
        from shared.intelligence_projections.registry import projection_registry
        from intelligence.risk360.provider import register_provider as register_risk360
        from intelligence.risk360.routes import router as risk360_router
        register_risk360(projection_registry)
        app.include_router(risk360_router)
        logger.info("Risk360: provider registered + routes mounted (/v1/risk360)")
    else:
        logger.info("Risk360: disabled (set AETHER_RISK360_ENABLED=true to enable)")

    if rf.fraud360_enabled:
        from shared.intelligence_projections.registry import projection_registry
        from intelligence.fraud360.provider import register_provider as register_fraud360
        from intelligence.fraud360.routes import router as fraud360_router
        register_fraud360(projection_registry)
        app.include_router(fraud360_router)
        logger.info("Fraud360: provider registered + routes mounted (/v1/fraud360)")
    else:
        logger.info("Fraud360: disabled (set AETHER_FRAUD360_ENABLED=true to enable)")

    if settings.agent_session_import.enabled:
        from actions.agent_sessions.routes import router as agent_sessions_router
        app.include_router(agent_sessions_router)

    if settings.choice360.enabled:
        from shared.agents.pause import reads_running
        from intelligence.agent_choice.routes import router as choice360_router
        app.include_router(choice360_router, dependencies=[Depends(reads_running)])
        from intelligence.agent_choice.case_file_routes import router as case_file_router
        app.include_router(case_file_router, dependencies=[Depends(reads_running)])
        from intelligence.agent_choice.ghost_routes import router as ghost_router
        app.include_router(ghost_router, dependencies=[Depends(reads_running)])
        from intelligence.agent_choice.weather_routes import router as weather_router
        app.include_router(weather_router, dependencies=[Depends(reads_running)])
        from intelligence.agent_choice.world_routes import router as world_router
        app.include_router(world_router, dependencies=[Depends(reads_running)])
        from intelligence.agent_choice.held_routes import router as held_router
        app.include_router(held_router, dependencies=[Depends(reads_running)])
        from intelligence.agent_choice.pattern_routes import router as pattern_router
        app.include_router(pattern_router, dependencies=[Depends(reads_running)])

    if settings.agent_city.enabled:
        from governance.demo_seed.agent_city_routes import router as agent_city_router
        app.include_router(agent_city_router)

    # Agentic Observability Layer — observation-only; AETHER never executes.
    agentic_flags = settings.agentic_observability
    if agentic_flags.enabled:
        from actions.agentic_observability.routes import router as agentic_obs_router
        app.include_router(agentic_obs_router, tags=["Agentic Observability"])
        if agentic_flags.mcp_enabled:
            from actions.agentic_observability.routes import mcp_router as agentic_mcp_router
            app.include_router(agentic_mcp_router, tags=["Agentic MCP Observability"])
            from actions.agentic_observability.financial_account_routes import router as financial_account_router
            app.include_router(financial_account_router, tags=["Agentic MCP Observability"])
        if agentic_flags.protocol_enabled:
            from graph.protocol_observability.routes import router as protocol_obs_router
            app.include_router(protocol_obs_router, tags=["Protocol Observability"])
        if agentic_flags.communication_enabled:
            from actions.agent_comm_observability.routes import router as comm_obs_router
            app.include_router(comm_obs_router, tags=["Agent Comm Observability"])
        if settings.agent_correlation.enabled:
            from actions.agent_correlation.routes import router as agent_correlation_router
            app.include_router(agent_correlation_router, tags=["Agent Correlation"])
            from actions.origin.routes import router as origin_router
            app.include_router(origin_router)  # /v1/observability/agent/origins/*
        if agentic_flags.external_accounts_enabled:
            from connectors.external_account_observability.routes import router as ext_account_obs_router
            app.include_router(ext_account_obs_router, tags=["External Account Observability"])
        logger.info("Agentic Observability Layer mounted according to AGENTIC_* feature flags")
    else:
        logger.info("Agentic Observability Layer disabled (AGENTIC_OBSERVABILITY_ENABLED=false)")

    # ── Delivery API (durable provider dispatch + outcome tracking) ──────
    try:
        from actions.delivery.routes import router as delivery_router, admin_router as delivery_admin_router
        app.include_router(delivery_router)
        app.include_router(delivery_admin_router)
        logger.info("Delivery: routes mounted (/v1/delivery + /v1/admin/delivery)")
    except Exception as e:  # pragma: no cover — defensive
        logger.warning(f"Delivery routes mount skipped: {e}")

    # ── Stablecoin Intelligence (feature-flagged, all surfaces off by default) ──
    try:
        from value.stablecoins.routes import (
            router as stablecoin_router,
            kyber_router as stablecoin_kyber_router,
            profile_router as stablecoin_profile_router,
        )
        app.include_router(stablecoin_router)
        app.include_router(stablecoin_kyber_router)
        app.include_router(stablecoin_profile_router)
        logger.info("Stablecoin Intelligence: routes mounted (/v1/stablecoin + /v1/admin/kyber/stablecoin + profile360)")
    except Exception as e:  # pragma: no cover — defensive
        logger.warning(f"Stablecoin Intelligence routes mount skipped: {e}")

    # ── Derivatives Intelligence (observation-only product surfaces) ──
    try:
        from value.derivatives.routes import router as derivatives_router, kyber_router as derivatives_kyber_router
        app.include_router(derivatives_router)
        app.include_router(derivatives_kyber_router)
        logger.info("Derivatives Intelligence: routes mounted (/v1/derivatives + /v1/admin/kyber/derivatives)")
    except Exception as e:  # pragma: no cover — defensive
        logger.warning(f"Derivatives Intelligence routes mount skipped: {e}")

    # ── Payment Rail Observability (named providers only; observation-only) ──
    rails_flags = settings.payment_rails
    if rails_flags.enabled:
        from connectors.integrations.providers.payment_rails.routes import (
            router as payment_rails_router,
            webhook_router as payment_rails_webhook_router,
        )
        app.include_router(payment_rails_router)
        app.include_router(payment_rails_webhook_router)
        logger.info(
            "Payment Rails: routes mounted (/v1/integrations/providers + "
            "/v1/integrations/webhooks/payment-rails)"
        )
    if rails_flags.enabled or rails_flags.kyber_enabled:
        from connectors.integrations.providers.payment_rails.kyber_routes import (
            kyber_router as payment_rails_kyber_router,
        )
        app.include_router(payment_rails_kyber_router)
        logger.info("Payment Rails: Kyber diagnostics mounted (/v1/admin/kyber/payment-rails)")
    if not (rails_flags.enabled or rails_flags.kyber_enabled):
        logger.info("Payment Rails: disabled (AETHER_PAYMENT_RAILS_ENABLED=false)")

    # ── Card-Linked Payment Rails (observation-only; nested under payment rails) ──
    card_linked_flags = settings.card_linked_payment_rails
    if card_linked_flags.enabled:
        from value.card_linked_payments.routes import router as card_linked_router
        app.include_router(card_linked_router)
        logger.info(
            "Card-Linked Payment Rails: routes mounted "
            "(/v1/integrations/providers/payment-rails/card-linked)"
        )
    if card_linked_flags.enabled or card_linked_flags.kyber_enabled:
        from value.card_linked_payments.kyber_routes import card_linked_kyber_router
        app.include_router(card_linked_kyber_router)
        logger.info(
            "Card-Linked Payment Rails: Kyber diagnostics mounted "
            "(/v1/admin/kyber/payment-rails/card-linked)"
        )
    if not (card_linked_flags.enabled or card_linked_flags.kyber_enabled):
        logger.info(
            "Card-Linked Payment Rails: disabled "
            "(AETHER_CARD_LINKED_PAYMENT_RAILS_ENABLED=false)"
        )
    # Card-linked graph-projection OUTBOX operator plane (drain/reconcile/repair).
    # Mounted unconditionally — each route fail-closes via _require_kyber_enabled()
    # when the rails are disabled, so the surface registers under default config
    # while remaining unreachable.
    app.include_router(card_linked_projection_router)
    logger.info(
        "Card-Linked Payment Rails: graph-projection operator plane mounted "
        "(/v1/kyber/card-linked/graph-projection)"
    )

    # ── AI Outcome Efficiency / AI Economics (observe + recommend; never executes changes) ──
    ai_econ_flags = settings.ai_economics
    if ai_econ_flags.enabled:
        from value.economic.ai_routes import ai_router as ai_economics_router
        app.include_router(ai_economics_router)
        logger.info("AI Economics: routes mounted (/v1/economic/ai)")
    if ai_econ_flags.enabled or ai_econ_flags.kyber_enabled:
        from value.economic.ai_routes import kyber_router as ai_efficiency_kyber_router
        app.include_router(ai_efficiency_kyber_router)
        logger.info("AI Economics: Kyber health mounted (/v1/admin/kyber/ai-efficiency)")
    if not (ai_econ_flags.enabled or ai_econ_flags.kyber_enabled):
        logger.info("AI Economics: disabled (AETHER_AI_OUTCOME_EFFICIENCY_ENABLED=false)")

    # ── Cluster Targeting Intelligence (observation-first; never executes campaigns) ──
    targeting_flags = settings.targeting_intelligence
    if targeting_flags.enabled:
        from intelligence.targeting_intelligence.routes import (
            router as targeting_router,
            scoped_router as targeting_scoped_router,
        )
        app.include_router(targeting_router)
        app.include_router(targeting_scoped_router)
        logger.info(
            "Targeting Intelligence: routes mounted (/v1/targeting-intelligence + "
            "campaign/cluster scoped reads)"
        )
    if targeting_flags.enabled or targeting_flags.kyber_enabled:
        from intelligence.targeting_intelligence.kyber_routes import (
            kyber_router as targeting_kyber_router,
        )
        app.include_router(targeting_kyber_router)
        logger.info("Targeting Intelligence: Kyber routes mounted (/v1/admin/kyber/targeting)")
    if not (targeting_flags.enabled or targeting_flags.kyber_enabled):
        logger.info(
            "Targeting Intelligence: disabled "
            "(AETHER_CLUSTER_TARGETING_INTELLIGENCE_ENABLED=false)"
        )

    # ── External Agent observations (no hosting or execution) ──
    telemetry_flags = settings.external_agent_telemetry
    if telemetry_flags.registry_enabled or telemetry_flags.marketplace_catalog_enabled:
        from actions.agent.deployment_routes import deployments_router, lineage_router
        app.include_router(deployments_router)
        app.include_router(lineage_router)
        if telemetry_flags.registry_enabled:
            from actions.agent_lineage.routes import router as agent_lineage_router
            app.include_router(agent_lineage_router)
        logger.info(
            "External Agent Telemetry: deployment/catalog routes mounted "
            "(/v1/agent/deployments)"
        )
    if telemetry_flags.kyber_enabled:
        from actions.agent.deployment_routes import kyber_router as agent_telemetry_kyber_router
        from actions.agent_lineage.routes import kyber_router as agent_lineage_kyber_router
        app.include_router(agent_lineage_kyber_router)
        app.include_router(agent_telemetry_kyber_router)
        logger.info("External Agent Telemetry: Kyber diagnostics mounted (/v1/admin/kyber/agent-telemetry)")
    if not (
        telemetry_flags.registry_enabled
        or telemetry_flags.marketplace_catalog_enabled
        or telemetry_flags.kyber_enabled
    ):
        logger.info("External Agent Telemetry: disabled (AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED=false)")

    # ── One-Person Ops runtime (worker bridge, briefings, ops alerts; approval gates never removed) ──
    ops_flags = settings.one_person_ops
    if ops_flags.worker_bridge_enabled:
        from actions.agent.worker_routes import worker_router
        app.include_router(worker_router)
        logger.info("One-Person Ops: worker run routes mounted (/v1/agent/runs)")
    if ops_flags.one_person_ops_enabled or ops_flags.command_center_enabled:
        from actions.agent.briefings import briefings_router
        from actions.agent.ops_alerts import ops_router as agent_ops_router
        app.include_router(briefings_router)
        app.include_router(agent_ops_router)
        logger.info("One-Person Ops: briefings + ops alerts mounted (/v1/agent/briefings, /v1/agent/ops)")
    if not (
        ops_flags.worker_bridge_enabled
        or ops_flags.one_person_ops_enabled
        or ops_flags.command_center_enabled
    ):
        logger.info("One-Person Ops: disabled (KYBER_ONE_PERSON_OPS_ENABLED=false)")
    # ── Prediction markets — observation-only; AETHER never places orders ──
    if settings.prediction_markets.ingestion_enabled:
        from value.prediction_markets.routes import router as prediction_markets_router
        app.include_router(prediction_markets_router, tags=["Prediction Markets"])
        logger.info("Prediction Markets API mounted (/v1/prediction-markets)")
    else:
        logger.info("Prediction Markets API disabled (AETHER_PREDICTION_MARKET_INGESTION_ENABLED=false)")
    # ── Stablecoin Intelligence — observation-only; AETHER never executes ──
    if settings.stablecoin.api_enabled:
        from value.stablecoin.routes import router as stablecoin_router
        app.include_router(stablecoin_router, tags=["Stablecoin Intelligence"])
        logger.info("Stablecoin Intelligence API mounted (/v1/stablecoins)")
    else:
        logger.info("Stablecoin Intelligence API disabled (AETHER_STABLECOIN_API_ENABLED=false)")
    if settings.stablecoin.kyber_enabled:
        from value.stablecoin.admin_routes import admin_router as stablecoin_admin_router
        app.include_router(stablecoin_admin_router, tags=["Kyber Stablecoin Ops"])
        logger.info("Kyber Stablecoin Ops mounted (/v1/admin/kyber/stablecoins)")
    else:
        logger.info("Kyber Stablecoin Ops disabled (KYBER_STABLECOIN_OPS_ENABLED=false)")

    # ── Derivatives Intelligence — observation-only; no execution exists ───
    if settings.derivatives.api_enabled:
        from value.derivatives.runtime_routes import router as derivatives_router
        app.include_router(derivatives_router, tags=["Derivatives Intelligence"])
        logger.info("Derivatives Intelligence runtime API mounted (/v1/derivatives/runtime)")
    else:
        logger.info("Derivatives Intelligence API disabled (AETHER_DERIVATIVES_API_ENABLED=false)")
    if settings.derivatives.kyber_enabled:
        from value.derivatives.admin_routes import admin_router as derivatives_admin_router
        app.include_router(derivatives_admin_router, tags=["Kyber Derivatives Ops"])
        logger.info("Kyber Derivatives runtime Ops mounted (/v1/admin/kyber/derivatives/runtime)")
    else:
        logger.info("Kyber Derivatives Ops disabled (KYBER_DERIVATIVES_OPS_ENABLED=false)")

    # ── Interoperability Intelligence — observation-only; AETHER never
    #    relays, routes, or recovers cross-network messages ─────────────────
    if settings.interop.api_enabled:
        from graph.interop.routes import router as interop_router
        app.include_router(interop_router, tags=["Interoperability Intelligence"])
        logger.info("Interoperability Intelligence API mounted (/v1/interoperability)")
    else:
        logger.info("Interoperability Intelligence API disabled (AETHER_INTEROP_API_ENABLED=false)")
    if settings.interop.kyber_enabled:
        from graph.interop.admin_routes import admin_router as interop_admin_router
        app.include_router(interop_admin_router, tags=["Kyber Interop Ops"])
        logger.info("Kyber Interop Ops mounted (/v1/admin/kyber/interop)")
    else:
        logger.info("Kyber Interop Ops disabled (KYBER_INTEROP_OPS_ENABLED=false)")

    # ── Universal asset registry — canonical reference data; the registry
    #    observes and records; it never executes (financial-normalization
    #    WP2/WP3) ──────────────────────────────────────────────────────────
    if settings.assets.api_enabled:
        from graph.assets.routes import router as assets_router
        app.include_router(assets_router, tags=["Universal Asset Registry"])
        logger.info("Universal Asset Registry API mounted (/v1/assets)")
    else:
        logger.info("Universal Asset Registry API disabled (AETHER_ASSETS_API_ENABLED=false)")

    # ── Universal asset registry admin + automated discovery — data-integrity
    #    scaffolding (unresolved→candidate→verified→active with human apply);
    #    observation-only, global-ADMIN gated, never executes
    #    (financial-normalization W5 C5-ADMIN) ─────────────────────────────
    if settings.assets.admin_enabled:
        from graph.assets.admin_routes import admin_router as assets_admin_router
        app.include_router(assets_admin_router, tags=["Universal Asset Registry Admin"])
        logger.info("Universal Asset Registry admin mounted (/v1/admin/assets)")
    else:
        logger.info("Universal Asset Registry admin disabled (AETHER_ASSETS_ADMIN_ENABLED=false)")

    # ── Event-time valuation — observe/report tenant valuation snapshots over
    #    the asset registry; Aether observes and reports, it never executes
    #    (financial-normalization WP2/WP3 lane C3) ─────────────────────────
    if settings.valuation.api_enabled:
        from value.valuation.routes import router as valuation_router
        app.include_router(valuation_router, tags=["Event-time Valuation"])
        logger.info("Event-time Valuation API mounted (/v1/valuation)")
    else:
        logger.info("Event-time Valuation API disabled (AETHER_VALUATION_API_ENABLED=false)")

    # ═══════════════════════════════════════════════════════════════════════
    # Unified Intelligence Plane — all routers in this block are flag-gated
    # (default OFF) and lazily imported: zero startup cost while disabled.
    # ═══════════════════════════════════════════════════════════════════════
    if settings.temporal_integrity.viewer_preferences_enabled:
        from tenancy.temporal_preferences.routes import (
            router as temporal_prefs_router,
            tenant_router as tenant_temporal_router,
        )
        app.include_router(temporal_prefs_router, tags=["Temporal Preferences"])
        app.include_router(tenant_temporal_router, tags=["Temporal Preferences"])
        logger.info("Temporal preferences mounted (/v1/preferences/temporal)")
    else:
        logger.info("Temporal preferences disabled (AETHER_VIEWER_TIMEZONE_ENABLED=false)")

    if settings.product_intelligence.catalog_enabled:
        from billing.product_catalog.routes import router as product_catalog_router
        app.include_router(product_catalog_router, tags=["Product Catalog"])
        logger.info("Product Catalog mounted (/v1/product-catalog)")
    else:
        logger.info("Product Catalog disabled (AETHER_PRODUCT_CATALOG_ENABLED=false)")

    if settings.comparison.enabled:
        from intelligence.intelligence.comparison.jobs import register_comparison_handlers
        from intelligence.intelligence.comparison.routes import router as comparison_router
        register_comparison_handlers()  # comparison.run on the jobs plane
        app.include_router(comparison_router, tags=["Comparison Intelligence"])
        logger.info("Comparison Intelligence mounted (/v1/intelligence/comparisons)")
    else:
        logger.info(
            "Comparison Intelligence disabled (AETHER_COMPARISON_INTELLIGENCE_ENABLED=false)"
        )

    if settings.exploration.enabled:
        from journeys.exploration.routes import router as exploration_router
        app.include_router(exploration_router, tags=["Exploration Fabric"])
        logger.info("Exploration Fabric mounted (/v1/explore)")
    else:
        logger.info("Exploration Fabric disabled (AETHER_EXPLORATION_ENABLED=false)")

    # Infrastructure 360 — classified read-only routes (the infrastructure360
    # vertical-slice precedent). Mounted unconditionally; the router resolves
    # the infrastructure360 provider from the plane registry populated at
    # lifespan startup above.
    from graph.infrastructure.routes import router as infrastructure_router

    app.include_router(infrastructure_router, tags=["Infrastructure 360"])
    logger.info("Infrastructure 360 mounted (/v1/infrastructure)")

    if settings.continuation.enabled:
        from journeys.continuation.routes import router as continuation_router
        from journeys.continuation.operator_routes import operator_router as kyber_continuation_router
        app.include_router(continuation_router, tags=["Continuation Plane"])
        app.include_router(kyber_continuation_router, tags=["Kyber Continuations"])
        logger.info(
            "Continuation plane mounted (/v1/continuations, /v1/kyber/continuations)"
        )
    else:
        logger.info("Continuation plane disabled (AETHER_CONTINUATION_ENABLED=false)")

    if settings.client_sync.enabled:
        from ingestion.client_sync.routes import router as client_sync_router
        app.include_router(client_sync_router, tags=["Client Sync"])
        from ingestion.client_sync.operator_routes import operator_router as kyber_client_sync_router
        app.include_router(kyber_client_sync_router, tags=["Kyber Client Sync"])
        logger.info("Client-sync feed mounted (/v1/client-sync, /v1/kyber/client-sync)")
    else:
        logger.info("Client-sync feed disabled (AETHER_CLIENT_SYNC_ENABLED=false)")

    if settings.mobile.enabled:
        from ingestion.mobile.routes import router as mobile_router
        app.include_router(mobile_router, tags=["Mobile Gateway"])
        logger.info("Mobile gateway mounted (/v1/mobile)")
    else:
        logger.info("Mobile gateway disabled (AETHER_MOBILE_ENABLED=false)")

    # Model Runtime — provider-neutral multi-model harness (ADR-008). The gate
    # lives in services/api/intelligence/model_runtime/config.py (MODEL_RUNTIME_ENABLED, default
    # OFF per D9), not in config/settings.py. The import is lazy so the feature
    # costs nothing while disabled; the whole block is guarded against
    # ImportError so main stays importable while the package's remaining
    # surfaces land in the same integration commit.
    #
    # The /v1/model-runtime surface is ALWAYS mounted so the documented
    # fail-closed contract holds at the app boundary: when the gate is ON it is
    # the real guarded router (which 503s via _gate_guard while the gate is
    # closed); when the gate is OFF — or the harness package is not yet
    # importable — a lightweight disabled-prefix router serves the same
    # ``model_runtime_disabled`` HTTP 503 instead of a bare FastAPI 404.
    try:
        from intelligence.model_runtime.config import ModelRuntimeSettings

        if ModelRuntimeSettings().enabled:
            from intelligence.model_runtime.routes import router as model_runtime_router

            app.include_router(model_runtime_router, tags=["Model Runtime"])
            logger.info("Model runtime mounted (/v1/model-runtime)")
        else:
            app.include_router(_model_runtime_disabled_router(), tags=["Model Runtime"])
            logger.info(
                "Model runtime disabled — /v1/model-runtime serves 503 "
                "model_runtime_disabled (MODEL_RUNTIME_ENABLED=false)"
            )
    except ImportError:
        app.include_router(_model_runtime_disabled_router(), tags=["Model Runtime"])
        logger.warning(
            "Model runtime not mounted (intelligence.model_runtime unavailable — "
            "concurrent integration guard); /v1/model-runtime serves 503"
        )

    return app


app = create_app()

# A dependency raises Python's recursion limit when it is imported. The standard
# limit is what makes the JSON parser refuse a deeply nested body.
sys.setrecursionlimit(1000)


# ═══════════════════════════════════════════════════════════════════════
# ENTRYPOINT
# ═══════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
    )
