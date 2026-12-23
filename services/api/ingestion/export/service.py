"""
Aether Service — Canonical Export Service

One export path for artifact-producing exports: a durable job on the jobs
platform generates the artifact, verifies its checksum, persists a manifest,
and only then reports success. No export is "ready" without a verified,
durable artifact — inline row responses (the legacy audit-export mode) remain
available on their original routes, but downloads always come from here.

Exporters are registered in EXPORTERS: an async callable
``(tenant_id, params) -> ExportPayload`` returning the rows plus metadata.
The first (reference) domain is the audit log, reusing the exact source
readers behind ``/v1/audit/exports`` so both paths share one implementation.

CSV serialization applies formula-injection protection: any cell beginning
with ``= + - @`` is prefixed with a single quote so spreadsheet clients never
execute attacker-controlled formulas.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

from repositories.artifacts import get_artifact_repository
from shared.common.common import BadRequestError
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.export")

# Artifacts default to a 7-day life; the expiry sweep then physically deletes
# content and leaves a tombstone (id, sha256, manifest).
DEFAULT_ARTIFACT_TTL_DAYS = 7

#: Structured formats the canonical engine can serialize.  ``parquet`` joined in
#: M4 of the Data Exchange Plane (typed columnar binary; pyarrow is an optional
#: extra imported lazily, never at module load).
SUPPORTED_FORMATS = ("json", "csv", "ndjson", "parquet")

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@")


@dataclass
class ExportPayload:
    """What an exporter returns: rows plus manifest metadata."""

    rows: list[dict]
    columns: Optional[list[str]] = None
    per_source: dict[str, int] = field(default_factory=dict)


Exporter = Callable[[str, dict], Awaitable[ExportPayload]]

# Registered exporters keyed by export_type.
EXPORTERS: dict[str, Exporter] = {}
# PC-07: why each export exists. The purpose travels in the artifact manifest,
# so a recipient (and an auditor) can see what the data may be used for. A
# purpose is a consent-registry purpose key, a controller activity from
# config/privacy_processing.yaml for Aether's own records, or
# "tenant-instruction" for a tenant exporting its own data (GDPR Art. 28(3)(a)).
EXPORT_PURPOSES: dict[str, str] = {}


def register_exporter(export_type: str, *, purpose: str) -> Callable:
    if not purpose:
        raise ValueError(f"exporter {export_type!r} must declare a purpose")

    def decorator(fn: Exporter) -> Exporter:
        if export_type in EXPORTERS:
            raise ValueError(f"Exporter already registered for {export_type!r}")
        EXPORTERS[export_type] = fn
        EXPORT_PURPOSES[export_type] = purpose
        return fn

    return decorator


# ── serialization ─────────────────────────────────────────────────────────


def _csv_safe(value: Any) -> Any:
    """Neutralize spreadsheet formula injection on string cells."""
    if isinstance(value, str) and value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


def serialize_rows(rows: list[dict], fmt: str, columns: Optional[list[str]] = None) -> tuple[bytes, str, list[str]]:
    """Serialize rows; returns (bytes, content_type, columns_used)."""
    if fmt == "json":
        return (
            json.dumps(rows, default=str, sort_keys=True).encode("utf-8"),
            "application/json",
            columns or [],
        )
    if fmt == "ndjson":
        body = "\n".join(json.dumps(r, default=str, sort_keys=True) for r in rows)
        return body.encode("utf-8"), "application/x-ndjson", columns or []
    if fmt == "csv":
        cols = columns or sorted({k for r in rows for k in r})
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: _csv_safe(row.get(c, "")) for c in cols})
        return buf.getvalue().encode("utf-8"), "text/csv", cols
    if fmt == "parquet":
        # M4 addition (Data Exchange Plane): typed columnar binary delegated to
        # services/api/ingestion/data_exchange/parquet.py.  Pyarrow is imported lazily at call
        # time only, so a deployment without the parquet extra still imports this
        # module and fails loudly on the actual parquet request.  No CSV-style
        # formula escaping applies — no spreadsheet cell-evaluator runs over a
        # parquet file.
        from ingestion.data_exchange.parquet import PARQUET_CONTENT_TYPE
        from ingestion.data_exchange.parquet import rows_to_parquet_bytes

        content = rows_to_parquet_bytes(rows, columns=columns)
        return content, PARQUET_CONTENT_TYPE, columns or []
    raise BadRequestError(f"Unsupported export format {fmt!r}. Valid: {list(SUPPORTED_FORMATS)}")


# ── events ───────────────────────────────────────────────────────────────


async def _emit(topic_name: str, tenant_id: str, payload: dict) -> None:
    """Best-effort bus publish; export flow never fails on telemetry."""
    try:
        from shared.events.events import Event, Topic

        topic = getattr(Topic, topic_name, None)
        if topic is None:
            return
        from dependencies.providers import get_producer

        producer = get_producer()
        await producer.publish(Event(topic=topic, tenant_id=tenant_id, payload=payload))
    except Exception as exc:  # pragma: no cover — defensive
        logger.debug(f"export event publish skipped: {exc}")


# ── public API ───────────────────────────────────────────────────────────


async def request_export(
    tenant_id: str,
    *,
    export_type: str,
    params: dict,
    requested_by: Optional[str],
    correlation_id: Optional[str],
) -> dict:
    """Validate + enqueue a durable export job; returns {job_id, status, status_url}."""
    if export_type not in EXPORTERS:
        raise BadRequestError(
            f"Unknown export_type {export_type!r}. Registered: {sorted(EXPORTERS)}"
        )
    fmt = (params or {}).get("format", "json")
    if fmt not in SUPPORTED_FORMATS:
        raise BadRequestError(
            f"Unsupported export format {fmt!r}. Valid: {list(SUPPORTED_FORMATS)}"
        )
    from workers.jobs.service import get_jobs_service

    # Same tenant+type+params within the hour replays the same job, unless a
    # revocation happened since: the epoch is part of the key, so "generate it
    # again" after a refused download builds a new artifact.
    from governance.policy.revocation_epoch import RevocationEpochError, revocation_epochs
    from shared.common.common import ServiceUnavailableError

    try:
        epoch = await revocation_epochs.current(tenant_id)
    except RevocationEpochError as exc:
        raise ServiceUnavailableError("export freshness cannot be checked right now") from exc
    hour_bucket = datetime.now(timezone.utc).strftime("%Y%m%d%H")
    idem_raw = (
        f"{tenant_id}:{export_type}:{json.dumps(params, sort_keys=True, default=str)}"
        f":{hour_bucket}:{epoch}"
    )
    idempotency_key = hashlib.sha256(idem_raw.encode()).hexdigest()[:40]

    job = await get_jobs_service().enqueue(
        tenant_id,
        "export.generate",
        {"export_type": export_type, "params": params or {}},
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        requested_by=requested_by,
    )
    metrics.increment("export_requested_total", labels={"export_type": export_type})
    await _emit("EXPORT_REQUESTED", tenant_id, {"job_id": job["id"], "export_type": export_type})
    return {
        "job_id": job["id"],
        "status": job.get("status", "queued"),
        "status_url": f"/v1/jobs/{job['id']}",
        "replayed": bool(job.get("replayed")),
    }


# ── job handlers ─────────────────────────────────────────────────────────


async def generate_export_artifact(payload: dict, ctx: Any) -> Any:
    """Job handler: run an exporter, persist + verify the artifact, notify."""
    from ingestion.export.manifest import build_manifest
    from workers.jobs.handlers import JobOutcome

    export_type = payload.get("export_type", "")
    params = payload.get("params", {}) or {}
    exporter = EXPORTERS.get(export_type)
    if exporter is None:
        return JobOutcome(
            status="failed",
            result={},
            error=f"no exporter registered for {export_type!r}",
        )

    # PC-05: note the revocation epoch this export is built under. A fence
    # raise or erasure request during generation fails the job (below), and one
    # after it makes the artifact refuse download.
    from governance.policy.revocation_epoch import (
        RevocationEpochError,
        StaleAfterRevocation,
        revocation_epochs,
    )

    try:
        built_under = await revocation_epochs.current(ctx.tenant_id)
    except RevocationEpochError as exc:
        return JobOutcome(status="failed", result={}, error=f"revocation_epoch_unreadable: {exc}")
    # A fence raise is published before its epoch advance, so dropping this
    # worker's cached fences here means the exporter reads fences at least as
    # new as the epoch just noted, never an older boundary under a newer epoch.
    from governance.policy.fences import fence_resolver

    fence_resolver.clear_cache(ctx.tenant_id)

    result = await exporter(ctx.tenant_id, params)
    await ctx.heartbeat()

    try:
        await revocation_epochs.assert_fresh(ctx.tenant_id, built_under)
    except (StaleAfterRevocation, RevocationEpochError) as exc:
        metrics.increment("export_revoked_during_generation_total", labels={"export_type": export_type})
        return JobOutcome(status="failed", result={}, error=f"revoked_during_generation: {exc}")

    # WO-01: with RIGHTS_EXPORT_ROLLOUT=enforce, a source denied the export use
    # (or undecidable) stops the export before any artifact is written.
    from tenancy.rights_authority.projection_shadow import RightsRestricted, enforce_export

    try:
        await enforce_export(tenant_id=ctx.tenant_id, export_type=export_type,
                             job_id=str(ctx.job_id), actor=None, per_source=result.per_source)
    except RightsRestricted as exc:
        metrics.increment("export_rights_restricted_total", labels={"export_type": export_type})
        return JobOutcome(status="failed", result=exc.detail(), error="rights_restricted")

    fmt = params.get("format", "json")
    content, content_type, columns = serialize_rows(result.rows, fmt, result.columns)
    manifest = build_manifest(
        content,
        export_type=export_type,
        tenant_id=ctx.tenant_id,
        params=params,
        correlation_id=ctx.correlation_id,
        row_count=len(result.rows),
        columns=columns or None,
        per_source=result.per_source or None,
    )
    manifest["revocation_epoch"] = built_under
    from tenancy.rights_authority.projection_shadow import EXPORT, rollout_mode

    manifest["purpose"] = EXPORT_PURPOSES.get(export_type)
    manifest["data_use"] = {"use": "export", "rights_rollout": rollout_mode(EXPORT)}
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=DEFAULT_ARTIFACT_TTL_DAYS)
    ).isoformat()

    repo = get_artifact_repository()
    artifact = await repo.put(
        ctx.tenant_id,
        export_type=export_type,
        filename=f"{export_type.replace('.', '-')}-{manifest['generated_at'][:10]}.{fmt}",
        content=content,
        content_type=content_type,
        manifest=manifest,
        job_id=ctx.job_id,
        expires_at=expires_at,
    )
    # Never report success without verified durable bytes.
    if not await repo.verify(ctx.tenant_id, artifact["id"]):
        return JobOutcome(
            status="failed",
            result={"artifact_id": artifact["id"]},
            error="artifact checksum verification failed after write",
        )

    # WO-01: record the export rights decision per source, in shadow. It
    # changes nothing and never fails the export (it never raises). In enforce
    # the decision was taken above, before the write.
    from tenancy.rights_authority.projection_shadow import EXPORT, rollout_mode, shadow_export

    if rollout_mode(EXPORT) == "shadow":
        await shadow_export(
            tenant_id=ctx.tenant_id, export_type=export_type, artifact_id=artifact["id"],
            actor=None, per_source=result.per_source,
        )

    # Data Exchange Plane M4 egress bridge (coordinator delta): when this
    # canonical export was requested through the envelope
    # (``/v1/data-exchange/exports`` → ``export.generate`` with an ``export_id``
    # marker), mirror the now-verified bytes onto the envelope's own tenant-scoped
    # object key and flip its ``generating`` row to ``available``.  Best-effort:
    # the durable canonical artifact is already verified above, so a bridge
    # failure is logged and left for the M7 ``finalize_pending_egress`` reconcile
    # job — it never fails the export that already succeeded.
    if (params or {}).get("export_id"):
        from ingestion.data_exchange.egress import try_finalize_egress_envelope

        await try_finalize_egress_envelope(
            ctx.tenant_id,
            str(params["export_id"]),
            content=content,
            content_type=content_type,
            canonical_artifact_id=artifact["id"],
        )

    metrics.increment("export_ready_total", labels={"export_type": export_type})
    await ctx.emit_event(
        "export.ready",
        {"artifact_id": artifact["id"], "sha256": artifact["sha256"], "size_bytes": artifact["size_bytes"]},
    )
    await _emit(
        "EXPORT_READY",
        ctx.tenant_id,
        {"job_id": ctx.job_id, "artifact_id": artifact["id"], "export_type": export_type},
    )
    # Best-effort in-app notification; the durable artifact is the record.
    try:
        from journeys.notification_intelligence.inbox import create_inbox_notification

        await create_inbox_notification(
            ctx.tenant_id,
            category="export_ready",
            severity="info",
            title=f"Export ready: {export_type}",
            body=f"{artifact['filename']} ({artifact['size_bytes']} bytes) is ready to download.",
            link=f"/v1/exports/{artifact['id']}/download",
            correlation_id=ctx.correlation_id,
            dedupe_key=f"export:{artifact['id']}",
        )
    except Exception as exc:  # pragma: no cover — defensive
        logger.debug(f"export inbox notification skipped: {exc}")

    return JobOutcome(
        status="succeeded",
        result={
            "artifact_id": artifact["id"],
            "sha256": artifact["sha256"],
            "size_bytes": artifact["size_bytes"],
            "download_url": f"/v1/exports/{artifact['id']}/download",
        },
    )


async def expire_export_artifacts(payload: dict, ctx: Any) -> Any:
    """Job handler: physically delete expired artifact content (tombstone stays)."""
    from workers.jobs.handlers import JobOutcome

    swept = await get_artifact_repository().expire_sweep()
    if swept.get("swept"):
        metrics.increment("export_artifact_deleted_total", value=swept["swept"])
        await _emit("EXPORT_EXPIRED", ctx.tenant_id, {"swept": swept["swept"]})
    return JobOutcome(status="succeeded", result=swept)


def register_export_handlers() -> None:
    """Register export job handlers with the jobs platform (idempotent)."""
    from workers.jobs.handlers import HANDLER_REGISTRY, register_handler

    if "export.generate" not in HANDLER_REGISTRY:
        register_handler("export.generate")(generate_export_artifact)
    if "export.expire_sweep" not in HANDLER_REGISTRY:
        register_handler("export.expire_sweep")(expire_export_artifacts)


async def run_export_expiry_sweep_loop(interval_seconds: int = 3600) -> None:
    """Supervised periodic sweep — physical deletion of expired artifacts."""
    import asyncio

    while True:
        try:
            swept = await get_artifact_repository().expire_sweep()
            if swept.get("swept"):
                metrics.increment("export_artifact_deleted_total", value=swept["swept"])
                logger.info(f"export expiry sweep removed {swept['swept']} artifact(s)")
        except Exception as exc:
            logger.warning(f"export expiry sweep failed: {exc}")
        await asyncio.sleep(interval_seconds)


def build_export_expiry_sweep_coro():
    return run_export_expiry_sweep_loop()


# ── reference exporter: audit log ────────────────────────────────────────


@register_exporter("audit_log", purpose="security-logging")
async def _audit_log_exporter(tenant_id: str, params: dict) -> ExportPayload:
    """Audit-trail export reusing the exact source readers behind /v1/audit."""
    from governance.consent.audit_routes import (
        AUDIT_SOURCES,
        _filter_by_time,
        _read_source,
        _sort_key,
    )

    sources = params.get("sources") or AUDIT_SOURCES
    unknown = [s for s in sources if s not in AUDIT_SOURCES]
    if unknown:
        raise BadRequestError(f"Unknown audit sources {unknown}. Valid: {AUDIT_SOURCES}")

    rows: list[dict] = []
    per_source: dict[str, int] = {}
    for source in sources:
        records = await _read_source(source, tenant_id)
        records = _filter_by_time(records, params.get("from_ts"), params.get("to_ts"))
        for record in records:
            record.setdefault("source", source)
        per_source[source] = len(records)
        rows.extend(records)
    rows.sort(key=_sort_key)
    return ExportPayload(rows=rows, per_source=per_source)


# ── cross-surface exporters: targeting packages + evidence packs ─────────────
#
# Registered by decorator on module import (like audit_log above) so every
# fresh module identity in the test suite's sys.modules churn carries all
# exporters — an explicit registration call would populate one identity's
# EXPORTERS while a test reads another's. Both are strictly READ-ONLY over
# already-persisted, tenant-scoped records — they never build or mutate.
# Producing a new package/pack stays on its originating route (which persists +
# audits); this path turns an existing record into a durable, verified artifact.
# Tenant isolation is absolute: every read is scoped to the requesting tenant,
# so a durable export can never cross tenants (operator cross-tenant views stay
# on their admin routes).


@register_exporter("targeting_package", purpose="marketing")
async def _targeting_package_exporter(tenant_id: str, params: dict) -> ExportPayload:
    """Export persisted targeting recommendation packages as a durable artifact.

    ``params.export_id`` selects a single package (404 if it does not belong to
    the tenant); otherwise the tenant's recent packages are exported (bounded by
    ``params.limit``, default 100).
    """
    from intelligence.targeting_intelligence.repository import get_targeting_repositories

    repos = get_targeting_repositories()
    export_id = params.get("export_id") or params.get("exportId")
    if export_id:
        # ``get`` is tenant-scoped and raises NotFoundError for a missing record
        # or one owned by another tenant — no cross-tenant read is possible.
        rows = [await repos.exports.get(tenant_id, export_id)]
    else:
        limit = int(params.get("limit", 100))
        rows = await repos.exports.list_for_tenant(tenant_id, limit=limit)
    return ExportPayload(rows=rows, per_source={"targeting_export_packages": len(rows)})


@register_exporter("governance_evidence_pack", purpose="security-logging")
async def _governance_evidence_pack_exporter(tenant_id: str, params: dict) -> ExportPayload:
    """Export a tenant's own governance evidence packs as a durable artifact.

    Only the requesting tenant's packs are ever read. ``params.evidence_pack_id``
    selects one (404 if absent for the tenant); ``params.pack_type`` filters by
    control area. Platform-wide (tenant-less) packs and the operator cross-tenant
    listing stay on the admin route — never exposed through this tenant-scoped
    durable export.
    """
    from shared.common.common import NotFoundError

    from governance.security.evidence_packs import evidence_pack_service

    limit = int(params.get("limit", 100))
    packs = await evidence_pack_service.list_packs(tenant_id, limit=limit)

    pack_id = params.get("evidence_pack_id") or params.get("packId")
    if pack_id:
        packs = [
            p for p in packs
            if p.get("evidence_pack_id") == pack_id or p.get("id") == pack_id
        ]
        if not packs:
            raise NotFoundError("Governance evidence pack")

    pack_type = params.get("pack_type")
    if pack_type:
        packs = [p for p in packs if p.get("pack_type") == pack_type]

    return ExportPayload(rows=packs, per_source={"governance_evidence_packs": len(packs)})


@register_exporter("agent_lineage", purpose="agent")
async def _agent_lineage_exporter(tenant_id: str, params: dict) -> ExportPayload:
    """Full principal lineage as a durable artifact; only this tenant's rows are read."""
    from actions.agent_lineage.service import get_service

    principal = params.get("principal_entity_id")
    if not principal:
        raise BadRequestError("agent_lineage export requires principal_entity_id")
    service = await get_service()
    filters = {key: params.get(key) for key in ("relationship", "attribution_class")}
    part = await service.export_part(tenant_id, str(principal), filters=filters, after=params.get("after"))
    # ``rows_remaining`` tells the caller to request the next part, after the last row's agent.
    return ExportPayload(rows=part["rows"], per_source={
        "principal_agent_lineage": len(part["rows"]), "rows_remaining": 0 if part["complete"] else 1,
    })
