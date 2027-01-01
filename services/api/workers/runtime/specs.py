"""Aether Runtime — Worker specs for the application lifespan.

``build_worker_specs`` maps every long-running loop worker that main.py's
lifespan previously started ad-hoc onto a supervised :class:`WorkerSpec`.
Each factory returns a FRESH coroutine per (re)start and performs its own
imports so a broken optional module surfaces as a supervised crash instead
of an import error at spec-build time.

Consumer-attach style wiring (ingestion workers, profile360 workers,
measurement identity consumer, notification consumers) is NOT represented
here — those stay as direct attach calls in the lifespan.

Adding a new supervised worker later (e.g. the jobs platform's
``build_job_worker_coro`` / ``build_lease_sweeper_coro`` /
``build_schedule_tick_coro`` or the notifications outbox worker) is a
one-line ``specs.append(WorkerSpec(...))`` in this function.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Coroutine

from workers.runtime.supervisor import WorkerSpec


def build_worker_specs(*, registry: Any, settings: Any) -> list[WorkerSpec]:
    """Build the supervised worker specs for the current lifespan workers.

    Args:
        registry: the ResourceRegistry (shared cache / producer / consumer).
        settings: the config.settings.Settings singleton.

    required=True workers (event replay, notification SLA, retention sweep)
    abort startup in staging/production if their first start fails; the
    supervisor only enforces ``required`` in those environments.
    """

    # ── factories (fresh coroutine per call) ──────────────────────────────

    def _event_replay() -> Coroutine[Any, Any, None]:
        from ingestion.events.worker import start_replay_worker

        return start_replay_worker()

    def _overage_cron() -> Coroutine[Any, Any, None]:
        from billing.billing.cron import run_monthly_overage_cron

        return run_monthly_overage_cron()

    def _access_reconciliation() -> Coroutine[Any, Any, None]:
        from billing.billing.access_reconciliation import run_access_reconciliation_cron

        return run_access_reconciliation_cron()

    def _notification_sla() -> Coroutine[Any, Any, None]:
        from journeys.notification_intelligence.lifecycle import start_sla_worker

        return start_sla_worker(producer=registry.producer)

    def _dune_polling() -> Coroutine[Any, Any, None]:
        # Canonical Dune worker: governed scheduler with schedule store +
        # admin routes. The legacy connectors.integrations.dune_feeder loop is
        # intentionally NOT started (it previously leaked an orphaned task).
        from connectors.dune_feeder.scheduler import start_dune_polling_worker

        return start_dune_polling_worker()

    def _retention_sweep() -> Coroutine[Any, Any, None]:
        from governance.security.retention_worker import retention_sweep_loop

        return retention_sweep_loop()

    def _semantic_reconciler() -> Coroutine[Any, Any, None]:
        """Recompute Gold semantic projections from Silver evidence + repair drift.

        Phase-B semantic worker: a periodic safety-net that re-derives each
        subject's Gold entity/sentiment state from the immutable Silver
        observations and repairs projections that no longer match. Gated on
        ``settings.semantic.reconciler_enabled`` (default OFF).
        """
        from intelligence.semantic_intelligence.reconciler import (
            build_semantic_reconciler_coro,
        )

        return build_semantic_reconciler_coro()

    def _semantic_retention() -> Coroutine[Any, Any, None]:
        """Age out Silver semantic evidence + Gold projections past their window.

        Phase-B semantic worker: tombstones aged Silver observations and deletes
        aged (recomputable) Gold rows per ``retention_class`` window. Gated on
        ``settings.semantic.retention_enabled`` (default OFF).
        """
        from intelligence.semantic_intelligence.retention import (
            build_semantic_retention_coro,
        )

        return build_semantic_retention_coro()

    def _semantic_graph_projector() -> Coroutine[Any, Any, None]:
        """Project Gold relationship state into the intelligence graph.

        Phase-B semantic worker: per tenant, projects each
        ``gold_relationship_semantic_state`` row as a governed
        ``SEMANTIC_RELATES_TO`` edge through the canonical mutation gateway
        (never a direct graph write). Idempotent. Gated on
        ``settings.semantic.graph_projector_enabled`` (default OFF).
        """
        from intelligence.semantic_intelligence.graph_projector import (
            build_semantic_graph_projector_coro,
        )

        return build_semantic_graph_projector_coro()

    def _kyber_directory_sync() -> Coroutine[Any, Any, None]:
        """Reconcile Kyber workforce principals against Google Workspace.

        Runs under the existing ``maintenance`` role rather than a dedicated
        runtime role: it is a single periodic loop, and a new role would fan out
        across roles.py, RUNTIME_ROLES, deploy profiles, compose, Terraform and
        two topology validators for no operational benefit. Staleness is what
        matters here, not throughput — a principal whose directory state is
        older than the configured window fails closed for privileged access.
        """
        from governance.kyber.identity.directory_sync import build_directory_sync_coro

        return build_directory_sync_coro()

    def _kyber_retention_sweep() -> Coroutine[Any, Any, None]:
        """Delete terminal, aged-out rows from Kyber's short-lived tables.

        The storage-plane lifecycle resolves the correct ``short_lived`` window
        but can only reach externalized objects and Bronze rows; Kyber's
        session / step-up / challenge tables are plain JSONB rows, so nothing
        acted on that window. This loop is the executor. It rides the existing
        ``maintenance`` role alongside ``retention_sweep`` for the same reason
        directory sync does — one periodic loop does not justify a new runtime
        role and its deploy-profile/compose/Terraform fan-out.
        """
        from governance.kyber.retention import build_kyber_retention_coro

        return build_kyber_retention_coro()

    def _kyber_graph_projector() -> Coroutine[Any, Any, None]:
        """Project the graph mutation ledger into Kyber Graph topology.

        Rides the existing ``graph-writer`` role, which owns no loop specs today
        and is otherwise consumer-attached. A projection whose only input is the
        graph mutation ledger belongs with the graph writers by definition, and
        a new runtime role would fan out across roles.py, RUNTIME_ROLES, deploy
        profiles, compose, Terraform and two topology validators for one loop.
        """
        from governance.kyber.graph.projector import build_kyber_graph_projector_coro

        return build_kyber_graph_projector_coro()

    def _kyber_incident_correlation() -> Coroutine[Any, Any, None]:
        """Attach loose incident signals, then merge same-release incidents.

        Rides the existing ``maintenance`` role alongside ``kyber_directory_sync``
        and ``kyber_retention_sweep``, for the same reason both of those do: one
        periodic loop does not justify a new runtime role and the deploy-profile,
        compose, Terraform and topology-validator fan-out that comes with one.
        Not ``graph-writer`` — this reads no ledger.
        """
        from governance.kyber.ops.correlation import build_incident_correlator_coro

        return build_incident_correlator_coro()

    async def _run_delivery_worker() -> None:
        """Own a DeliveryWorker instance for the lifetime of this coroutine.

        DeliveryWorker.start() spawns its own internal poll task; awaiting it
        here ties that task's lifetime to the supervised coroutine, and
        worker.stop() in the finally block guarantees the internal task is
        cancelled and drained on shutdown or crash-restart.
        """
        from actions.delivery.worker import DeliveryWorker

        worker = DeliveryWorker(
            batch_size=getattr(settings.delivery, "batch_size", 10),
            poll_interval_seconds=getattr(settings.delivery, "poll_interval_seconds", 5),
        )
        await worker.start()
        try:
            if worker._task is not None:
                await asyncio.shield(worker._task)
        finally:
            await worker.stop()

    def _delivery_worker() -> Coroutine[Any, Any, None]:
        return _run_delivery_worker()

    def _webhook_inbox() -> Coroutine[Any, Any, None]:
        from repositories.delivery_repos import (
            WebhookInboxRepository,
            ExternalOutcomeEventRepository,
            ExternalResourceLinkRepository,
        )
        from repositories.repos import (
            NotificationIntelligenceRepository,
        )
        from intelligence.suggestions.repository import SuggestionRepository
        from actions.delivery.outcome_processor import (
            OutcomeRouter,
            WebhookInboxProcessor,
        )

        processor = WebhookInboxProcessor(
            inbox_repo=WebhookInboxRepository(),
            outcome_repo=ExternalOutcomeEventRepository(),
            link_repo=ExternalResourceLinkRepository(),
            router=OutcomeRouter(
                outcome_repo=ExternalOutcomeEventRepository(),
                link_repo=ExternalResourceLinkRepository(),
                suggestion_repo=SuggestionRepository(),
                notification_repo=NotificationIntelligenceRepository(),
            ),
        )
        return processor.run()

    # ── Durable job control plane (services/api/workers/jobs) ────────────────────────
    def _job_worker() -> Coroutine[Any, Any, None]:
        from workers.jobs.worker import build_job_worker_coro

        return build_job_worker_coro()

    def _job_lease_sweeper() -> Coroutine[Any, Any, None]:
        from workers.jobs.worker import build_lease_sweeper_coro

        return build_lease_sweeper_coro()

    def _job_scheduler() -> Coroutine[Any, Any, None]:
        from workers.jobs.scheduler import build_schedule_tick_coro

        return build_schedule_tick_coro()

    def _notification_outbox() -> Coroutine[Any, Any, None]:
        from journeys.notification_intelligence.delivery_outbox import (
            build_notification_outbox_worker,
        )

        return build_notification_outbox_worker()

    def _export_expiry_sweep() -> Coroutine[Any, Any, None]:
        from ingestion.export import build_export_expiry_sweep_coro

        return build_export_expiry_sweep_coro()

    def _agent_lineage_reconcile_sweep() -> Coroutine[Any, Any, None]:
        from actions.agent_lineage.jobs import build_reconcile_sweep_coro

        return build_reconcile_sweep_coro()

    def _pattern_discovery_sweep() -> Coroutine[Any, Any, None]:
        from intelligence.pattern_discovery.jobs import build_sweep_coro

        return build_sweep_coro()

    def _agent_behavior_jobs() -> Coroutine[Any, Any, None]:
        """Snapshot, drift and Risk360 evidence for deployment agents (default OFF)."""
        from intelligence.agent_behavior.scheduler import build_agent_behavior_coro

        return build_agent_behavior_coro()

    def _agent_correlation_repair() -> Coroutine[Any, Any, None]:
        from actions.agent_correlation.repair import run_correlation_repair_loop

        return run_correlation_repair_loop()

    def _attribution_run_repair() -> Coroutine[Any, Any, None]:
        from journeys.measurement.attribution_repair import run_attribution_repair_loop

        return run_attribution_repair_loop()

    def _campaign_source_sync() -> Coroutine[Any, Any, None]:
        from journeys.measurement.source_sync import run_source_sync_loop

        return run_source_sync_loop()

    def _observed_model_refresh() -> Coroutine[Any, Any, None]:
        from intelligence.model_governance.observed_models import run_observed_model_refresh_loop

        return run_observed_model_refresh_loop()

    def _journey_handoff_sweep() -> Coroutine[Any, Any, None]:
        from journeys.handoff.sweep import build_journey_handoff_sweep_coro

        return build_journey_handoff_sweep_coro()

    def _account_deletion() -> Coroutine[Any, Any, None]:
        from tenancy.account_lifecycle.worker import run_account_deletion_loop

        return run_account_deletion_loop()

    def _x402_recheck() -> Coroutine[Any, Any, None]:
        from value.x402.recheck import run_x402_recheck_loop

        return run_x402_recheck_loop()

    def _web3_campaign_refresh() -> Coroutine[Any, Any, None]:
        from journeys.measurement.web3_policy import run_web3_campaign_loop

        return run_web3_campaign_loop()

    def _financial_account_sync() -> Coroutine[Any, Any, None]:
        from actions.agentic_observability.financial_accounts import run_financial_account_loop

        return run_financial_account_loop()

    def _source_snapshots() -> Coroutine[Any, Any, None]:
        from connectors.integrations.source_operations import run_source_snapshot_loop

        return run_source_snapshot_loop()

    def _rights_deletion_executor() -> Coroutine[Any, Any, None]:
        """Execute the deletions the Rights Authority retention seam schedules.

        The retention seam (``tenancy.rights_authority.retention``) computes an
        expiry and persists a pending ``delete_at_expiry`` impact item but never
        deletes anything. This loop is the missing other half: it sweeps those
        pending rows and deletes through a registered deletion adapter. Gated on
        ``settings.rights_authority.deletion_executor_enabled`` (default OFF) AND
        on the rights rollout phase being ``enforce`` AND on an adapter existing
        for the row's ``component_type`` — all three are re-read every pass, so
        the loop goes inert the moment any gate closes.
        """
        from tenancy.rights_authority.deletion_executor import (
            build_rights_deletion_executor_coro,
        )

        return build_rights_deletion_executor_coro()

    def _event_outbox_relay() -> Coroutine[Any, Any, None]:
        from ingestion.ingestion.outbox_relay import build_event_outbox_relay_coro

        return build_event_outbox_relay_coro()

    def _payment_rail_sync() -> Coroutine[Any, Any, None]:
        from connectors.integrations.providers.payment_rails.sync_worker import (
            build_payment_rail_sync_coro,
        )

        return build_payment_rail_sync_coro()

    def _payment_canonical_repair() -> Coroutine[Any, Any, None]:
        from connectors.integrations.providers.payment_rails.repair_worker import (
            build_payment_canonical_repair_coro,
        )

        return build_payment_canonical_repair_coro()

    def _payment_alert_eval() -> Coroutine[Any, Any, None]:
        from connectors.integrations.providers.payment_rails.alert_worker import (
            build_payment_alert_eval_coro,
        )

        return build_payment_alert_eval_coro()

    def _bronze_object_compaction() -> Coroutine[Any, Any, None]:
        from ingestion.storage_lifecycle.worker import build_bronze_compaction_coro

        return build_bronze_compaction_coro()

    # ── Reward plane + x402 + credential maintenance loops ────────────────
    # These close the mission gap where the reward delivery outbox, x402
    # settlement reconciliation, and credential/reservation sweeps existed as
    # loop builders but were never supervised — reward deliveries only fired on
    # a manual drain route, and settlements never advanced past PENDING without
    # an operator action.
    def _reward_delivery_outbox() -> Coroutine[Any, Any, None]:
        from value.rewards.delivery_outbox import (
            build_reward_delivery_outbox_worker,
        )

        return build_reward_delivery_outbox_worker()

    def _reward_reservation_release() -> Coroutine[Any, Any, None]:
        from value.rewards.workers import (
            build_reward_reservation_release_worker,
        )

        return build_reward_reservation_release_worker()

    def _reward_dlq_sweeper() -> Coroutine[Any, Any, None]:
        from value.rewards.workers import build_reward_dlq_sweeper

        return build_reward_dlq_sweeper()

    def _credential_expiry_sweep() -> Coroutine[Any, Any, None]:
        from value.rewards.workers import build_credential_expiry_sweep

        return build_credential_expiry_sweep()

    # ── Ported credential-turnkey workers (re-cut onto main) ──────────────
    # Supervised loops ported from the credential-turnkey program (commit
    # 4ce7e0fc) and registered here so the no-orphan topology invariant holds on
    # main. Each is gate-OFF by default (its plane or a runtime kill-switch must
    # be enabled) so a real deployment cannot crash-loop a slot before the
    # feature is live.
    def _card_linked_graph_outbox() -> Coroutine[Any, Any, None]:
        from value.card_linked_payments.graph_outbox import (
            CardLinkedGraphOutboxWorker,
        )

        return CardLinkedGraphOutboxWorker().build_coro()

    def _agent_marketplace_graph_outbox() -> Coroutine[Any, Any, None]:
        from actions.agent_marketplace.projection import AgentMarketplaceGraphOutboxWorker

        return AgentMarketplaceGraphOutboxWorker().build_coro()

    def _agent_marketplace_catalog_observer() -> Coroutine[Any, Any, None]:
        from actions.agent_marketplace.catalog import build_public_marketplace_catalog_loop

        return build_public_marketplace_catalog_loop()

    def _stablecoin_provider_polling() -> Coroutine[Any, Any, None]:
        from value.stablecoins.polling import build_stablecoin_polling_loop

        return build_stablecoin_polling_loop()

    def _interop_scan() -> Coroutine[Any, Any, None]:
        from graph.interop.scan_worker import build_interop_scan_coro

        return build_interop_scan_coro()

    def _derivatives_venue_sweep() -> Coroutine[Any, Any, None]:
        from value.derivatives.multi_venue import build_venue_sweep_coro

        return build_venue_sweep_coro()

    def _derivatives_position_materializer() -> Coroutine[Any, Any, None]:
        from value.derivatives.materializer import build_materializer_coro

        return build_materializer_coro()

    def _readiness_revalidation() -> Coroutine[Any, Any, None]:
        from graph.readiness_graph.revalidation_worker import (
            build_readiness_revalidation_worker,
        )

        return build_readiness_revalidation_worker()

    def _dead_letter_sweeper() -> Coroutine[Any, Any, None]:
        from workers.runtime.dead_letter_sweeper import (
            build_dead_letter_sweeper_coro,
        )

        return build_dead_letter_sweeper_coro()

    def _reward_claim_reconciliation() -> Coroutine[Any, Any, None]:
        from value.rewards.reconcile import (
            ALL_TENANTS,
            get_reward_claim_reconciler,
        )

        # ALL_TENANTS: the worker enumerates the tenants that own delivery
        # receipts on every pass. Binding to DEFAULT_TENANT_ID here would leave
        # every other tenant's confirmed claims permanently unreconciled.
        return get_reward_claim_reconciler().build_reconcile_loop(
            tenant_id=ALL_TENANTS,
            interval_s=300,
        )()

    def _reward_receipt_evidence() -> Coroutine[Any, Any, None]:
        from value.rewards.receipt_evidence import (
            get_receipt_evidence_service,
        )

        return get_receipt_evidence_service().build_evidence_loop()()

    # ── Truth-chain ledger verifier (LEDGER M3) ──────────────────────────
    # Periodically re-walks each tenant's bronze_sdk_events hash chain (written
    # by M2 in services/api/ingestion/ingestion/bronze_bulk.py) and alerts through the ops/
    # security alert path on any break. Opt-in (default OFF) via
    # LEDGER_CHAIN_VERIFIER_ENABLED -- a safety-net sweep, not a hot path.
    def _ledger_chain_verifier() -> Coroutine[Any, Any, None]:
        from governance.integrity.chain_verifier import build_chain_verifier_coro

        return build_chain_verifier_coro()

    def _ledger_chain_verifier_enabled() -> bool:
        try:
            from governance.integrity.chain_verifier import is_enabled

            return is_enabled()
        except Exception:  # noqa: BLE001 - a broken import must not abort spec build
            return False

    def _audit_archive() -> Coroutine[Any, Any, None]:
        """Copy new security audit events into the write-once archive (PC-03)."""
        from governance.security.audit_archive import build_audit_archive_coro

        return build_audit_archive_coro()

    def _audit_archive_enabled() -> bool:
        try:
            from governance.security.audit_archive import is_enabled

            return is_enabled()
        except Exception:  # noqa: BLE001 - a broken import must not abort spec build
            return False

    def _provider_sync_scheduler() -> Coroutine[Any, Any, None]:
        """Scheduled due-connection sweep for the Universal Provider Runtime (WS5).

        Rides the existing ``materializer`` role (exact precedent:
        ``payment_rail_sync`` and ``bronze_object_compaction``, plus the four
        Kyber loops that ride existing roles with a written rationale): one
        periodic loop does not justify the deploy-profile/compose/Terraform
        fan-out of a new runtime role.
        """
        from connectors.provider_runtime.sync_worker import build_provider_sync_coro

        return build_provider_sync_coro()


    def _rcp_reconcile_scheduler() -> Coroutine[Any, Any, None]:
        """Continuously reconcile managed integrations (Reconciled Control Plane).

        Closes the §32 loop on a cadence: stale managed integrations are
        reconciled, actionable drift is planned, and planned changes ride the
        §34/§35 governed execution path. The Provider Runtime is the one admitted
        authority: it registers its connections, reports their state and can test
        a failed one again for an approved change. Every other actuator still
        fails closed. The loop self-stops when the flags flip OFF. Rides the existing
        ``maintenance`` role like the other single periodic loops; gated on the
        plane master switch AND the scheduler kill-switch (default OFF).
        """
        from connectors.managed_integrations.scheduler import (
            build_reconcile_scheduler_coro,
        )

        from connectors.managed_integrations.actuators import registry_with_authorities
        from connectors.provider_runtime.control_plane import (
            ConnectionRecovery,
            connection_evidence,
            register_missing_connections,
        )

        return build_reconcile_scheduler_coro(
            registry=registry_with_authorities({"provider_runtime_change": ConnectionRecovery()}),
            evidence_loader=connection_evidence,
            register_missing=register_missing_connections,
        )()

    # ── specs (registration order mirrors the old lifespan start order) ───

    return [
        WorkerSpec(
            name="event_replay",
            factory=_event_replay,
            required=True,
        ),
        WorkerSpec(
            name="billing_overage_cron",
            factory=_overage_cron,
        ),
        WorkerSpec(
            name="access_reconciliation",
            factory=_access_reconciliation,
        ),
        WorkerSpec(
            name="notification_sla",
            factory=_notification_sla,
            required=True,
        ),
        WorkerSpec(
            name="dune_polling",
            factory=_dune_polling,
        ),
        WorkerSpec(
            name="retention_sweep",
            factory=_retention_sweep,
            required=True,
        ),
        # Phase-B semantic workers: both ride the existing ``semantic-worker``
        # role (they operate the same Silver→Gold plane the classifier feeds)
        # and are gated on their own kill-switch flags, default OFF. Not
        # required=True: a stalled reconciler/retention sweep degrades a
        # maintenance function, it must never abort startup.
        WorkerSpec(
            name="semantic_reconciler",
            factory=_semantic_reconciler,
            role="semantic-worker",
            enabled=lambda: bool(settings.semantic.reconciler_enabled),
        ),
        WorkerSpec(
            name="semantic_retention",
            factory=_semantic_retention,
            role="semantic-worker",
            enabled=lambda: bool(settings.semantic.retention_enabled),
        ),
        WorkerSpec(
            name="semantic_graph_projector",
            factory=_semantic_graph_projector,
            role="semantic-worker",
            enabled=lambda: bool(settings.semantic.graph_projector_enabled),
        ),
        WorkerSpec(
            name="kyber_directory_sync",
            factory=_kyber_directory_sync,
            enabled=lambda: bool(settings.kyber_workforce.directory_sync_enabled),
        ),
        # Gated by the same master switch as the storage-plane retention sweep:
        # this worker is the Kyber half of FT-8 retention, not a second policy.
        WorkerSpec(
            name="kyber_retention_sweep",
            factory=_kyber_retention_sweep,
            enabled=lambda: bool(settings.storage_plane.lifecycle_retention_enabled),
        ),
        # The Kyber Graph is a projection: if this loop stops, the operational
        # graph freezes at whatever it had already built and keeps answering.
        # `required=False` is deliberate — a frozen graph must degrade the Kyber
        # console, not take the API process down with it.
        WorkerSpec(
            name="kyber_graph_projector",
            factory=_kyber_graph_projector,
            # Gated on the workforce plane because the Kyber Graph is only
            # readable through it: projecting topology no one can read would
            # burn ledger reads for nothing.
            enabled=lambda: bool(settings.kyber_workforce.workforce_identity_enabled),
        ),
        # Not required=True: a stalled correlator degrades the incident view, it
        # must not abort startup. Same gate as the projector — the ops plane is
        # only readable through the workforce plane, so correlating what nobody
        # can read would burn writes for nothing.
        WorkerSpec(
            name="kyber_incident_correlation",
            factory=_kyber_incident_correlation,
            enabled=lambda: bool(settings.kyber_workforce.workforce_identity_enabled),
        ),
        WorkerSpec(
            name="delivery_worker",
            factory=_delivery_worker,
            enabled=lambda: bool(settings.delivery.enabled),
        ),
        WorkerSpec(
            name="webhook_inbox",
            factory=_webhook_inbox,
            enabled=lambda: bool(settings.delivery.enabled),
        ),
        # Durable job control plane: worker leases + runs jobs, sweeper recovers
        # expired leases/expired jobs, scheduler fires cron schedules. Required
        # in staging/prod — a durable job platform with no worker silently never
        # runs submitted work.
        WorkerSpec(
            name="job_worker",
            factory=_job_worker,
            required=True,
        ),
        WorkerSpec(
            name="job_lease_sweeper",
            factory=_job_lease_sweeper,
            required=True,
        ),
        WorkerSpec(
            name="job_scheduler",
            factory=_job_scheduler,
            required=True,
        ),
        WorkerSpec(
            name="notification_outbox",
            factory=_notification_outbox,
        ),
        # Ingestion V2 event-outbox relay (FT-6): drains event_outbox to the
        # bus so downstream Bronze→Silver/identity/measurement work runs in a
        # replayable worker instead of the request. Gated on the V2 relay flag
        # so it never runs when the transactional ingest path is off.
        WorkerSpec(
            name="event_outbox_relay",
            factory=_event_outbox_relay,
            enabled=lambda: bool(settings.ingestion_v2.outbox_relay_enabled),
        ),
        # Physical deletion of expired export artifacts (tombstones remain).
        WorkerSpec(
            name="export_expiry_sweep",
            factory=_export_expiry_sweep,
        ),
        # Hourly reconcile of the derived agent lineage read model; inert unless
        # the deployment registry flag is on (re-read every pass).
        WorkerSpec(
            name="agent_lineage_reconcile_sweep",
            factory=_agent_lineage_reconcile_sweep,
        ),
        # Scheduled pattern discovery: enqueues one pattern_discovery.run job per
        # tenant each interval. Inert unless AETHER_PATTERN_DISCOVERY_ENABLED and
        # PATTERN_DISCOVERY_SCHEDULER_ENABLED (re-read every pass).
        WorkerSpec(
            name="pattern_discovery_sweep",
            factory=_pattern_discovery_sweep,
        ),
        # Retention for journey handoff rows (they hold anonymous IDs): hard
        # deletes rows past their retention window. Runs even when the handoff
        # flag is off so disabling the feature never strands data.
        WorkerSpec(
            name="journey_handoff_sweep",
            factory=_journey_handoff_sweep,
        ),
        # Erases workspaces whose 30-day recovery window has ended. No flag: a
        # customer's deletion must finish whatever else is switched off.
        WorkerSpec(
            name="account_deletion",
            factory=_account_deletion,
        ),
        # Checks pending x402 payments again until the chain decides. Read-only
        # RPC calls with the tenant's own credential. Follows the capture route's flag.
        WorkerSpec(
            name="x402_recheck",
            factory=_x402_recheck,
            enabled=lambda: bool(settings.intelligence_graph.enable_x402_layer),
        ),
        # Rechecks the campaign actions each tenant approved against the chain.
        # Read-only RPC calls. OFF unless AETHER_WEB3_CAMPAIGN_REFRESH_ENABLED.
        WorkerSpec(
            name="web3_campaign_refresh",
            factory=_web3_campaign_refresh,
            enabled=lambda: bool(settings.measurement_attribution.web3_refresh_enabled),
        ),
        # Reads the financial accounts that workspaces connected. Read-only provider
        # calls. OFF unless AETHER_FINANCIAL_ACCOUNT_SYNC_ENABLED.
        WorkerSpec(
            name="financial_account_sync",
            factory=_financial_account_sync,
            enabled=lambda: bool(settings.agentic_observability.financial_account_sync_enabled),
        ),
        # Keeps one source inventory per workspace and day, so as-of reads have a past
        # to show. Internal reads only. OFF unless AETHER_SOURCE_SNAPSHOTS_ENABLED.
        WorkerSpec(
            name="source_snapshots",
            factory=_source_snapshots,
            enabled=lambda: bool(settings.provider_runtime.source_snapshots_enabled),
        ),
        # Agent behavior snapshots, drift and Risk360 evidence assembly. Derived
        # caches only; OFF unless AETHER_AGENT_BEHAVIOR_JOBS_ENABLED. Not required:
        # a stalled pass leaves the last stored snapshots in place.
        WorkerSpec(
            name="agent_behavior_jobs",
            factory=_agent_behavior_jobs,
            enabled=lambda: bool(settings.external_agent_telemetry.behavior_jobs_enabled),
        ),
        # Finishes agent correlation work that stopped part way: links whose graph
        # write failed, and records saved but never joined.
        WorkerSpec(
            name="agent_correlation_repair",
            factory=_agent_correlation_repair,
            enabled=lambda: bool(settings.agent_correlation.enabled),
        ),
        # Queues attribution again for conversions that never got a run.
        WorkerSpec(
            name="attribution_run_repair",
            factory=_attribution_run_repair,
            enabled=lambda: bool(settings.measurement_attribution.auto_on_conversion_enabled),
        ),
        # Pulls spend from connected ad accounts when due or requested.
        WorkerSpec(
            name="campaign_source_sync",
            factory=_campaign_source_sync,
            enabled=lambda: bool(settings.campaign_source_sync.enabled),
        ),
        # Reads public descriptions of the named models once a day; no named models, no requests.
        WorkerSpec(
            name="observed_model_refresh",
            factory=_observed_model_refresh,
            enabled=lambda: bool(settings.observed_models.hub_ids or settings.observed_models.vendors),
        ),
        # Rights Authority retention DELETION EXECUTOR: the sweep that actually
        # deletes artifacts whose retention expiry has passed (before it, only
        # pending rows were ever produced and nothing acted on them). Deletion is
        # irreversible, so it is OFF by default and requires an explicit opt-in
        # flag PLUS rollout=enforce PLUS a registered adapter for the dimension.
        # Not required=True: a stalled sweep leaves rows pending and surfaced, it
        # must never abort a fresh process's startup.
        WorkerSpec(
            name="rights_deletion_executor",
            factory=_rights_deletion_executor,
            enabled=lambda: bool(
                settings.rights_authority.deletion_executor_enabled
            ),
        ),
        # Payment Rail Observability: periodic provider-truth pull + staleness
        # reconciliation + card-linked Gold materialization. Gated on the
        # payment-rails flag so it never runs when the plane is off.
        WorkerSpec(
            name="payment_rail_sync",
            factory=_payment_rail_sync,
            enabled=lambda: bool(settings.payment_rails.enabled),
        ),
        # Financial canonical-repair safety net: scans the durable receipt ledger
        # for incomplete deliveries and idempotently re-drives canonical emission
        # / outbox enqueue. Gated on both the payment-rails master flag and the
        # canonical-repair flag (default ON outside local) so it self-heals
        # delivery gaps in staging/production but stays off in local dev.
        WorkerSpec(
            name="payment_canonical_repair",
            factory=_payment_canonical_repair,
            enabled=lambda: bool(
                settings.payment_rails.enabled
                and settings.payment_rails.canonical_repair_enabled
            ),
        ),
        # Derived-condition alert evaluator: runs alert_eval.py on a timer so the
        # payment-rail conditions with no single-series PromQL form
        # (reconciliation-conflict backlog, backlog growth, outbox stalling,
        # provider silence) actually fire instead of being present-but-inert.
        # Gated on the payment-rails master flag AND its own eval flag (default
        # off) so it never runs when the plane is off or the operator has not
        # opted in. Not required=True: a stalled evaluator degrades alerting, it
        # must not abort startup.
        WorkerSpec(
            name="payment_alert_eval",
            factory=_payment_alert_eval,
            enabled=lambda: bool(
                settings.payment_rails.enabled
                and settings.payment_rails.alert_eval_enabled
            ),
        ),
        # Object-backed Bronze compaction (FT-8): packs cold Bronze payloads
        # into externalized objects (hot searchable metadata stays in Postgres)
        # and schedules the FT-7 storage reconciler. Gated on the storage-plane
        # flags so it never runs while the object write path is off.
        WorkerSpec(
            name="bronze_object_compaction",
            factory=_bronze_object_compaction,
            enabled=lambda: bool(
                (
                    settings.storage_plane.bronze_compaction_enabled
                    and settings.storage_plane.externalization_enabled
                )
                or settings.storage_plane.reconciler_enabled
            ),
        ),
        # Reward webhook/credit delivery: drains reward_delivery_jobs through the
        # rail-sender registry each tick. This is the at-least-once delivery path
        # for the reward plane — before it was supervised, a reward only left the
        # outbox when an operator manually hit the drain route. Rides outbox-relay
        # alongside notification_outbox/event_outbox_relay. Not required=True: a
        # stalled relay exhausting its restart budget fails the outbox-relay
        # readiness fold (see roles.RELEASE_CRITICAL_ROLES) without aborting a
        # fresh process's startup.
        WorkerSpec(
            name="reward_delivery_outbox",
            factory=_reward_delivery_outbox,
        ),
        # Reward budget reservation release: returns stale, never-committed budget
        # reservations to the tenant's available balance so a crashed delivery
        # cannot permanently strand a tenant's reward budget.
        WorkerSpec(
            name="reward_reservation_release",
            factory=_reward_reservation_release,
        ),
        # Reward DLQ visibility: samples dead-letter depth for the reward delivery
        # outbox so a stuck delivery is observable. Replay stays an explicit
        # operator action, so this only publishes the gauge.
        WorkerSpec(
            name="reward_dlq_sweeper",
            factory=_reward_dlq_sweeper,
        ),
        # Credential rotation-overlap sweep: tombstones expired PREVIOUS-version
        # credentials across tenants once their rotation-overlap window closes,
        # so a superseded secret does not linger decryptable indefinitely.
        WorkerSpec(
            name="credential_expiry_sweep",
            factory=_credential_expiry_sweep,
        ),
        # Truth-chain ledger verifier (LEDGER M3): re-verifies each tenant's
        # Bronze hash chain on a cadence and alerts on any break. Not required=True
        # -- a stalled verifier degrades tamper-evidence monitoring, it must not
        # abort startup. Opt-in via LEDGER_CHAIN_VERIFIER_ENABLED (default OFF).
        WorkerSpec(
            name="ledger_chain_verifier",
            factory=_ledger_chain_verifier,
            enabled=_ledger_chain_verifier_enabled,
        ),
        WorkerSpec(
            name="audit_archive",
            factory=_audit_archive,
            enabled=_audit_archive_enabled,
        ),
        # Provider Runtime scheduled sync (WS5). The scheduler rides the
        # existing materializer role — a single periodic loop does not justify
        # the deploy-profile/compose/Terraform/topology-validator fan-out of a
        # new runtime role (same rationale as payment_rail_sync,
        # bronze_object_compaction, and the Kyber loops above). Gated on the
        # provider-runtime master flag AND the scheduler follow-on flag so it
        # never runs when the plane is off or the operator has not opted in.
        WorkerSpec(
            name="provider_sync_scheduler",
            factory=_provider_sync_scheduler,
            enabled=lambda: bool(
                settings.provider_runtime.enabled
                and settings.provider_runtime.provider_sync_scheduler_enabled
            ),
        ),
        # ── Ported credential-turnkey workers (re-cut onto main) ──────────
        # Card-linked graph projection outbox: drains the card-linked graph
        # projection outbox so card-linked Graph topology stays materialized.
        # Gated on the card-linked payment-rails plane; nothing to project when
        # it is off.
        WorkerSpec(
            name="card_linked_graph_outbox",
            factory=_card_linked_graph_outbox,
            enabled=lambda: bool(settings.card_linked_payment_rails.enabled),
        ),
        WorkerSpec(
            name="agent_marketplace_graph_outbox",
            factory=_agent_marketplace_graph_outbox,
            enabled=lambda: bool(settings.external_agent_telemetry.graph_enabled),
        ),
        WorkerSpec(
            name="agent_marketplace_catalog_observer",
            factory=_agent_marketplace_catalog_observer,
            enabled=lambda: bool(
                settings.external_agent_telemetry.marketplace_catalog_enabled
            ),
        ),
        # Stablecoin provider/finality polling: polls stablecoin providers and
        # confirms finality on a cooldown cadence. Gated on the stablecoin
        # intelligence plane.
        WorkerSpec(
            name="stablecoin_provider_polling",
            factory=_stablecoin_provider_polling,
            enabled=lambda: bool(settings.stablecoin_intelligence.enabled),
        ),
        # Cross-chain adapter scan: runs every registered interop adapter's scan
        # cycle on a poll cadence. Gated on the interop adapter framework flag so
        # it stays inert while the interop plane is off.
        WorkerSpec(
            name="interop_scan",
            factory=_interop_scan,
            enabled=lambda: bool(settings.interop.adapters_enabled),
        ),
        # Derivatives venue reconciliation sweep. Gated on the derivatives
        # reconciliation flag.
        WorkerSpec(
            name="derivatives_venue_sweep",
            factory=_derivatives_venue_sweep,
            enabled=lambda: bool(settings.derivatives.reconciliation_enabled),
        ),
        # Replays raw fills into closed position epochs, P&L snapshots and
        # venue-position variances. Observation only; each output is gated by
        # its own flag inside the pass, the worker runs if either is on.
        WorkerSpec(
            name="derivatives_position_materializer",
            factory=_derivatives_position_materializer,
            enabled=lambda: bool(
                settings.derivatives.runtime_enabled
                and (settings.derivatives.pnl_enabled or settings.derivatives.reconciliation_enabled)
            ),
        ),
        # Capability-readiness revalidation: re-walks the readiness graph and
        # re-checks capability credentials on a cadence. Gated off by default
        # via the RuntimeConfig flag so it stays inert until the flag is live.
        WorkerSpec(
            name="readiness_revalidation",
            factory=_readiness_revalidation,
            enabled=lambda: bool(
                getattr(
                    settings.runtime,
                    "capability_readiness_revalidation_enabled",
                    False,
                )
            ),
        ),
        # Dead-letter requeue sweeper: drains the platform's durable dead-letter
        # stores (rewards DLQ requeue + payment dead-letter tenant repair pass).
        # Gated off by default via the RuntimeConfig flag.
        WorkerSpec(
            name="dead_letter_sweeper",
            factory=_dead_letter_sweeper,
            enabled=lambda: bool(
                getattr(settings.runtime, "dead_letter_sweeper_enabled", False)
            ),
        ),
        # Reward claim-state reconciliation: reconciles reward claims against
        # receipts/transfers on a cadence. Gated on the proposed rewards-config
        # flag; idle until the flag is live.
        WorkerSpec(
            name="reward_claim_reconciliation",
            factory=_reward_claim_reconciliation,
            enabled=lambda: bool(
                getattr(
                    getattr(settings, "rewards", None),
                    "claim_reconciliation_enabled",
                    False,
                )
            ),
        ),
        # Reward receipt-evidence recording: retries reward receipt-evidence
        # appends to the audit ledger. Gated on the same proposed rewards-config
        # block; idle until the flag is live.
        WorkerSpec(
            name="reward_receipt_evidence",
            factory=_reward_receipt_evidence,
            enabled=lambda: bool(
                getattr(
                    getattr(settings, "rewards", None),
                    "receipt_evidence_enabled",
                    False,
                )
            ),
        ),
        # Reconciled Control Plane continuous reconcile scheduler (§32/§35/§39):
        # periodically reconciles managed integrations, plans actionable drift
        # and rides the governed execution path. Rides the existing
        # ``maintenance`` role like the other single periodic loops (registered
        # in ROLE_TO_SPEC_NAMES); gated on the plane master switch AND the
        # scheduler kill-switch, both default OFF.
        WorkerSpec(
            name="reconciled_control_scheduler",
            factory=_rcp_reconcile_scheduler,
            enabled=lambda: bool(
                settings.reconciled_control.enabled
                and settings.reconciled_control.scheduler_enabled
            ),
        ),
    ]
