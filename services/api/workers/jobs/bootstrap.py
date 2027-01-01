"""Durable job handler registration shared by every process that runs jobs.

Handlers live in a per-process registry (``workers.jobs.handlers``). The
``job_worker`` resolves each claimed job's type there and fails the job as
``unknown job_type`` when nothing registered it. Registration used to happen
only in the FastAPI lifespan (``main.py``), so a dedicated worker process
started by ``workers.runtime.run_role`` (for example the staging
``lean-worker``, which hosts the ``maintenance`` role and its ``job_worker``)
claimed jobs with an empty registry: every durable job the API enqueued —
DSR erasure, exports, imports — failed there without running.

Both entry points now call :func:`register_durable_job_handlers`. Every
registration below is idempotent, so calling it more than once per process is
safe. Flag-gated handlers keep their existing gates.
"""

from __future__ import annotations

from typing import Any, Optional


def register_durable_job_handlers(settings: Optional[Any] = None) -> None:
    """Register every durable job handler this build ships (idempotent)."""
    if settings is None:
        from config.settings import settings as _settings

        settings = _settings

    from actions.agent_lineage.jobs import register_agent_lineage_handlers
    from intelligence.pattern_discovery.jobs import register_pattern_discovery_handlers
    from governance.consent.erasure_jobs import register_consent_erasure_handler
    from ingestion.export import register_export_handlers
    from ingestion.ingestion.replay_jobs import register_ingestion_replay_handler
    from ingestion.imports.commit import register_import_handlers
    from replay.projections.projection_restatement_orchestrator import (
        register_projection_restatement_handler,
    )
    from intelligence.semantic_intelligence.jobs import register_semantic_replay_handler
    from journeys.handoff.continuation_jobs import register_handoff_continuation_handler
    from journeys.measurement.attribution_jobs import register_conversion_attribution_handler
    from journeys.traffic.repair import register_source_classification_repair_handler

    register_export_handlers()  # export.generate / export.expire_sweep
    register_import_handlers()  # import.commit / import.replay
    register_projection_restatement_handler()  # identity.projection_restatement
    register_source_classification_repair_handler()
    register_consent_erasure_handler()  # consent.erasure (durable DSR erasure)
    register_semantic_replay_handler()  # semantic.replay (flag-gated inside)
    register_ingestion_replay_handler()  # ingestion.replay (flag-gated inside, internal only)
    register_agent_lineage_handlers()  # agent_lineage.reconcile (rebuildable read model)
    register_pattern_discovery_handlers()  # pattern_discovery.run (flag-gated sweep enqueues it)
    register_handoff_continuation_handler()  # journey.handoff_continuation (internal only)
    register_conversion_attribution_handler()  # attribution.conversion_run (internal only)

    from value.commerce.catalog_backfill import register_catalog_backfill_handler

    register_catalog_backfill_handler()  # commerce.catalog_backfill (tenant's own catalog)

    from tenancy.surfaces.backfill import register_tenant_surface_backfill_handler

    register_tenant_surface_backfill_handler()  # tenant_surfaces.backfill (internal only)

    from graph.temporal360.parity import register_history_parity_handler

    register_history_parity_handler()  # graph.history_parity (internal only)
    from graph.temporal360.history_checkpoints import register_history_checkpoint_handler

    register_history_checkpoint_handler()  # graph.history_checkpoint (internal only)

    if settings.provider_runtime.enabled:
        from connectors.provider_runtime.replay import register_provider_raw_replay_handler

        register_provider_raw_replay_handler()  # provider.raw_replay (internal only)

    # Data Exchange Plane — durable jobs + canonical exporter registration
    # (flag-gated; the surfaces only exist when the matching flag is ON).
    dex = settings.data_exchange
    if dex.enabled:
        from ingestion.data_exchange.exporters import register_data_exchange_exporters
        from ingestion.data_exchange.jobs_migrate import (
            register as register_data_exchange_migrate_handlers,
        )
        from ingestion.data_exchange.jobs_ops import register as register_data_exchange_ops_jobs
        from ingestion.data_exchange.metrics import (
            register_metrics as register_data_exchange_metrics,
        )

        register_data_exchange_migrate_handlers()  # data_exchange.migrate_legacy_artifact
        register_data_exchange_exporters()  # canonical EXPORTERS += envelope exporters
        register_data_exchange_ops_jobs()  # M7 ops: expire / reconcile / cleanup / finalize
        register_data_exchange_metrics()  # M7 metric-family no-op seam
    if dex.reports_enabled:
        from ingestion.reports.jobs_reports import register_report_jobs

        register_report_jobs()  # report.generate (PDF report artifacts)
