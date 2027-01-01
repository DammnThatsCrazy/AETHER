"""
Agentic Observability Routes — POST endpoints for observing agent activity.

INVARIANT: These routes NEVER execute, originate, sign, or settle anything.
They receive observations from external sources and store/graph-mutate them.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from config.settings import settings
from repositories.agentic_observability_repos import (
    AgentActivityRepository, AgentConnectionRepository,
    AgentToolRepository, AgentRiskSignalRepository,
    ExternalAccountRepository,
)
from actions.agentic_observability.collector_health import CollectorHealthReport, forget, record
from actions.agentic_observability.event_normalizer import normalize, resolve_provider
from actions.agentic_observability.graph_mutations import build_mutations, build_account_mutations
from actions.agentic_observability.intelligence import EvidenceQuery, InvalidHistoryCursor, investigate
from actions.agentic_observability.pipeline import ingest_observation
from actions.agentic_observability.provenance import AgentEvidenceReference
from ingestion.ingestion.validation import SCHEMA_VERSION
from actions.agentic_observability.mcp_feed import (
    FeedSubject, MCPFeedObservation, delegation_context, evidence_summary, feed_rights_source, read_report,
    account_rights_source,
)
from actions.agentic_observability.models import (
    AgenticObservationRecord, MCPConnectionObserved,
    AgentToolInvocationObserved, AgentRiskSignalRecord,
)
from actions.agentic_observability.risk_signals import evaluate_risk
from actions.agentic_observability.schemas import (
    AgentEventRequest, AgentAccountRequest, AgentToolRequest,
    AgentMCPRequest, AgentRiskSignalRequest, ObservationResponse,
)
from actions.agentic_observability.foundation import (
    active_tenant_id as _tenant_id,
    check_no_execution as _check_no_execution,
    persist_mutations as _persist_mutations,
    require_permission as _require_perm,
    validate_event_name,
    validate_payload_tenant,
)
from governance.security.request_context import require_kyber_operator

router = APIRouter()
mcp_router = APIRouter()

_SCHEMA_VERSION = "1.0"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _use_canonical_spine(tenant_id: str) -> bool:
    """Route this observation through the canonical durable spine?

    Default OFF: only when the flag is enabled globally or the tenant is a
    declared canary. Every other tenant keeps the synchronous legacy path.
    """
    cfg = settings.agentic_observability_ingestion
    return cfg.canonical_spine_enabled or tenant_id in cfg.canary_tenant_ids


def _prune_none(props: dict) -> dict:
    return {k: v for k, v in props.items() if v is not None}


async def _delegate_to_spine(
    *,
    tenant_id: str,
    event_name: str,
    provider_id: str,
    properties: dict,
    agent_id: str | None = None,
    actor_id: str | None = None,
    provider_event_id: str | None = None,
    integration_id: str | None = None,
    environment_id: str | None = None,
    observed_at: str | None = None,
    agentic_evidence_reference: AgentEvidenceReference | None = None,
    evidence_repository: Any | None = None,
    evidence_record_id: str | None = None,
) -> ObservationResponse:
    """Delegate to the canonical spine and report an HONEST queued projection.

    Graph projection happens asynchronously via the relay, so the delegated
    response reports mutations as ``queued`` (== outbox rows written) with zero
    synchronously built/persisted — the truthful state for an async pipeline.
    """
    ingest = await ingest_observation(
        tenant_id=tenant_id,
        event_name=event_name,
        provider_id=provider_id,
        integration_id=integration_id,
        environment_id=environment_id,
        provider_event_id=provider_event_id,
        actor_id=actor_id,
        agent_id=agent_id,
        observed_at=observed_at,
        agentic_evidence_reference=agentic_evidence_reference,
        properties=_prune_none(properties),
    )
    if agentic_evidence_reference is not None:
        if evidence_repository is None or not evidence_record_id:
            raise ValueError("agentic provenance requires its exact compatibility row")
        if ingest.accepted:
            # The Bronze payload is the durable reciprocal link. This pointer
            # makes the compatibility row a bounded direct lookup into Bronze;
            # the provider revalidates both sides before returning provenance.
            await evidence_repository.update(
                evidence_record_id,
                {
                    "tenant_id": tenant_id,
                    "canonical_event_id": ingest.event_id,
                    "canonical_event_schema_version": SCHEMA_VERSION,
                },
            )
    return ObservationResponse(
        observation_id=ingest.event_id,
        received_at=_utc_now(),
        graph_mutations_queued=ingest.outbox_written,
        tenant_id=tenant_id,
        graph_mutations_built=0,
        graph_mutations_persisted=0,
        graph_projection_status="queued",
    )


@router.post("/v1/observability/agent/events", response_model=ObservationResponse, status_code=201)
async def observe_agent_event(req: AgentEventRequest, request: Request) -> ObservationResponse:
    """Observe a generic agent activity event."""
    _require_perm(request, "write")
    tenant_id = _tenant_id(request)
    validate_payload_tenant(req, tenant_id)
    validate_event_name(req.event_name)
    _check_no_execution(req)

    if req.mcp and not settings.agentic_observability.mcp_enabled:
        raise HTTPException(status_code=403, detail="MCP observability is disabled")

    # Normalize + evaluate risk on BOTH paths so derived signals
    # (autonomous_agent_without_known_id, unknown_mcp_server, large amount, …)
    # are computed for canary tenants too, not only the legacy path.
    raw = req.model_dump(mode="json")
    record = normalize(raw, req.source.provider.value, tenant_id, req.event_name)
    computed_risk = evaluate_risk(record)
    existing = record.risk
    if existing and computed_risk.risk_level:
        _SEVERITY = {"low": 0, "medium": 1, "high": 2, "critical": 3}
        ex_sev = _SEVERITY.get(existing.risk_level.value if existing.risk_level else "low", 0)
        co_sev = _SEVERITY.get(computed_risk.risk_level.value, 0)
        merged_level = computed_risk.risk_level if co_sev >= ex_sev else existing.risk_level
        merged_codes = list(dict.fromkeys((existing.reason_codes or []) + (computed_risk.reason_codes or [])))
        merged_flags = list(dict.fromkeys((existing.policy_flags or []) + (computed_risk.policy_flags or [])))
        merged_review = bool(existing.requires_review) or bool(computed_risk.requires_review)
        from actions.agentic_observability.models import ObservationRisk
        record.risk = ObservationRisk(
            risk_level=merged_level,
            reason_codes=merged_codes,
            policy_flags=merged_flags,
            requires_review=merged_review,
        )
    elif computed_risk.risk_level and computed_risk.risk_level.value != "low":
        record.risk = computed_risk

    # Legacy compat store (Kyber "activities" count) — written on BOTH paths.
    # Keep the source agent reference as a first-class tenant-filterable field
    # for Agent360; it is still a source ID, not a canonical Agent identity.
    agent_id = (
        req.agent.agent_id
        if req.agent and req.agent.agent_id
        else req.actor.actor_id
        if req.actor.actor_type.value == "agent"
        else None
    )
    activity_record = record.model_dump(mode="json")
    activity_record["agent_id"] = agent_id
    await AgentActivityRepository().insert(record.observation_id, activity_record)

    if _use_canonical_spine(tenant_id):
        provider_id = resolve_provider(raw)
        props: dict = {
            "agentId": agent_id,
            "actionType": req.action.name if req.source.provider.category else None,
            "objectType": req.object.object_type,
            "objectId": req.object.object_id,
            "status": req.action.status.value if req.action else None,
            "outcome": req.action.outcome if req.action else None,
            "provider": provider_id,
        }
        if record.risk:  # merged (client + derived) risk, not only client-supplied
            props["riskLevel"] = record.risk.risk_level.value if record.risk.risk_level else None
            props["reasonCodes"] = record.risk.reason_codes or None
            props["policyFlags"] = record.risk.policy_flags or None
        if req.mcp:
            props["serverName"] = req.mcp.server_name
            props["toolName"] = req.mcp.tool_name
            props["protocolVersion"] = req.mcp.protocol_version
        if req.economics:
            props["rail"] = req.economics.rail
            props["network"] = req.economics.network
            props["price"] = req.economics.price
            props["amountAtomic"] = req.economics.amount_atomic
            props["quantity"] = req.economics.quantity
            props["side"] = req.economics.side
            props["symbol"] = req.economics.asset
            props["amount"] = req.economics.amount  # decimal string
            props["currency"] = req.economics.currency
            props["asset"] = req.economics.asset
            props["direction"] = req.economics.direction
        evidence_reference = (
            AgentEvidenceReference(
                tenant_id=tenant_id,
                agent_id=agent_id,
                source="obs_agent_activities",
                id=record.observation_id,
                observed_at=record.observed_at,
                event_type=req.event_name,
            )
            if agent_id
            else None
        )
        return await _delegate_to_spine(
            tenant_id=tenant_id,
            event_name=req.event_name,
            provider_id=provider_id,
            properties=props,
            agent_id=agent_id,
            actor_id=req.actor.actor_id,
            provider_event_id=(req.source.provider_event_id if req.source else None),
            integration_id=(req.source.integration_id if req.source else None),
            observed_at=record.observed_at,
            agentic_evidence_reference=evidence_reference,
            evidence_repository=AgentActivityRepository() if evidence_reference else None,
            evidence_record_id=record.observation_id if evidence_reference else None,
        )

    mutations = build_mutations(record)
    projection = await _persist_mutations(mutations, tenant_id=tenant_id, trace_id=record.observation_id)
    return ObservationResponse(
        observation_id=record.observation_id,
        received_at=_utc_now(),
        graph_mutations_queued=projection.graph_mutations_persisted,
        tenant_id=tenant_id,
        graph_mutations_built=projection.graph_mutations_built,
        graph_mutations_persisted=projection.graph_mutations_persisted,
        graph_projection_status=projection.graph_projection_status,
    )


@router.post("/v1/observability/agent/accounts", response_model=ObservationResponse, status_code=201)
async def observe_agent_account(req: AgentAccountRequest, request: Request) -> ObservationResponse:
    """Observe an external agentic account."""
    _require_perm(request, "write")
    tenant_id = _tenant_id(request)
    validate_payload_tenant(req, tenant_id)
    _check_no_execution(req)
    obs_id = str(uuid.uuid4())
    repo = ExternalAccountRepository()
    record = req.model_dump(mode="json")
    record["observation_id"] = obs_id
    record["tenant_id"] = tenant_id
    record["received_at"] = _utc_now()
    await repo.insert(obs_id, record)

    mutations = build_account_mutations(tenant_id, req.agent_id, req.external_account_id)
    projection = await _persist_mutations(mutations, tenant_id=tenant_id, trace_id=obs_id)
    return ObservationResponse(
        observation_id=obs_id,
        received_at=record["received_at"],
        graph_mutations_queued=projection.graph_mutations_persisted,
        tenant_id=tenant_id,
        graph_mutations_built=projection.graph_mutations_built,
        graph_mutations_persisted=projection.graph_mutations_persisted,
        graph_projection_status=projection.graph_projection_status,
    )


@router.post("/v1/observability/agent/tools", response_model=ObservationResponse, status_code=201)
async def observe_agent_tool(req: AgentToolRequest, request: Request) -> ObservationResponse:
    """Observe an agent tool invocation."""
    _require_perm(request, "write")
    tenant_id = _tenant_id(request)
    validate_payload_tenant(req, tenant_id)
    _check_no_execution(req)

    obs_id = str(uuid.uuid4())
    record = req.model_dump(mode="json")
    record["observation_id"] = obs_id
    record["tenant_id"] = tenant_id
    record["received_at"] = _utc_now()
    # Legacy compat store (Kyber "tools" count) — written on BOTH paths.
    await AgentToolRepository().insert(obs_id, record)

    if _use_canonical_spine(tenant_id):
        provider_id = resolve_provider(req.model_dump())
        evidence_reference = (
            AgentEvidenceReference(
                tenant_id=tenant_id,
                agent_id=req.agent_id,
                source="obs_agent_tools",
                id=obs_id,
                observed_at=req.observed_at,
                event_type="agent_tool_invocation_observed",
            )
            if req.agent_id
            else None
        )
        return await _delegate_to_spine(
            tenant_id=tenant_id,
            event_name="agent_tool_invocation_observed",
            provider_id=provider_id,
            properties={
                "agentId": req.agent_id,
                "toolName": req.tool_name,
                "status": req.status,
                "durationMs": req.duration_ms,
                "provider": provider_id,
                "objectType": "tool",
                "objectId": req.tool_name,
            },
            agent_id=req.agent_id,
            provider_event_id=obs_id,
            observed_at=req.observed_at,
            agentic_evidence_reference=evidence_reference,
            evidence_repository=AgentToolRepository() if evidence_reference else None,
            evidence_record_id=obs_id if evidence_reference else None,
        )

    return ObservationResponse(
        observation_id=obs_id,
        received_at=record["received_at"],
        graph_mutations_queued=0,
        tenant_id=tenant_id,
    )


async def _govern_financial_read(request: Request, scope: str, subject: FeedSubject | None) -> None:
    """The rights decision for an answer built from stored financial reports, taken before they are read."""
    from tenancy.rights_authority.projection_shadow import require_governed_read, sources_named

    await require_governed_read(request, source_ids=sources_named(feed_rights_source(""), account_rights_source("")),
                                scope_id=f"financial:{scope}",
                                subject_kind=subject.kind if subject else "organization",
                                subject_id=subject.id if subject else _tenant_id(request))


@mcp_router.post("/v1/observability/mcp/intelligence")
async def query_financial_evidence(query: EvidenceQuery, request: Request, response: Response) -> dict:
    _require_perm(request, "read")
    if not settings.agentic_observability.mcp_enabled:
        raise HTTPException(status_code=403, detail="MCP observability is disabled")
    await _govern_financial_read(request, query.recipe, query.subject)
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return await investigate(_tenant_id(request), query)
    except InvalidHistoryCursor:
        raise HTTPException(status_code=422, detail="Expired or mismatched history cursor") from None


class SourceRightsRefused(HTTPException):
    """The tenant had granted rights to this source and no grant allows its use any more."""

    def __init__(self) -> None:
        super().__init__(status_code=403, detail="No active data-rights grant allows this source")


async def accept_observation(
    tenant_id: str, req: MCPFeedObservation, *, rights_source: str | None = None,
) -> ObservationResponse:
    """The one way a financial report enters Aether, from the API or from an account Aether reads itself."""
    if not settings.agentic_observability.mcp_enabled:
        raise HTTPException(status_code=403, detail="MCP observability is disabled")
    for subject in req.subjects().values():
        if not await subject.exists_in(tenant_id):
            raise HTTPException(status_code=422, detail="Unknown subject for this tenant and kind")
        if not await subject.permits_link(tenant_id):
            raise HTTPException(status_code=403, detail="Financial activity consent required")
    from ingestion.ingestion.feed_rights import current_source_rights

    rights = await current_source_rights(tenant_id, rights_source or feed_rights_source(req.integration_id))
    if not rights.allowed:
        raise SourceRightsRefused
    if req.prior_observation_id:
        previous = await read_report(tenant_id, req.prior_observation_id)
        if not previous or not req.subjects().keys() & previous[0].subjects().keys():
            raise HTTPException(status_code=422, detail="Expected an accessible prior report with a shared subject")

    # Keep provider labels out of metrics cardinality. Scope stable keys to the
    # configured feed, leaving subject attribution independent of replay identity.
    scoped_id = ":".join([req.provider, req.server_name, req.tool_name, req.activity, req.record_id])
    result = await _delegate_to_spine(
        tenant_id=tenant_id, event_name="agent_activity_observed", provider_id="mcp",
        integration_id=req.integration_id, provider_event_id=scoped_id,
        observed_at=req.observed_at.isoformat(),
        properties={
            "provider": "mcp", "objectType": "mcp_feed", "actionType": req.activity,
            "serverName": req.server_name if req.channel == "mcp" else None,
            "toolName": req.tool_name if req.channel == "mcp" else None,
            "mcpFeed": req.model_dump(mode="json", exclude_none=True),
            "sourceRights": rights.stamp(),
        },
    )
    if result.graph_mutations_queued == 0:
        previous = await read_report(tenant_id, result.observation_id)
        if not previous or previous[0] != req:
            raise HTTPException(status_code=409, detail="Record ID already used. Supply a distinct revision key.")
    return result


@mcp_router.post("/v1/observability/mcp/observations", response_model=ObservationResponse, status_code=201)
async def observe_mcp_feed(req: MCPFeedObservation, request: Request) -> ObservationResponse:
    """Queue a mapped read result. No remote calls or inferred actor identity."""
    _require_perm(request, "write")
    tenant_id = _tenant_id(request)
    validate_payload_tenant(req, tenant_id)
    return await accept_observation(tenant_id, req)


@mcp_router.post("/v1/observability/mcp/collector-health")
async def report_collector_health(req: CollectorHealthReport, request: Request) -> dict:
    """Keep what a collector at the tenant says about itself. It is shown, and decides nothing."""
    _require_perm(request, "write")
    tenant_id = _tenant_id(request)
    validate_payload_tenant(req, tenant_id)
    if not settings.agentic_observability.mcp_enabled:
        raise HTTPException(status_code=403, detail="MCP observability is disabled")
    return {"tenant_id": tenant_id, "recorded": await record(tenant_id, req), "received_at": _utc_now()}


@mcp_router.delete("/v1/observability/mcp/collector-health/{integration_id}")
async def forget_collector_health(integration_id: str, request: Request) -> dict:
    """Remove the statements of a collector that was taken down. Its reports stay."""
    _require_perm(request, "write")
    return {"removed": await forget(_tenant_id(request), integration_id)}


@mcp_router.get("/v1/observability/mcp/observations/{observation_id}")
async def get_feed_evidence(observation_id: str, request: Request, response: Response) -> dict:
    """A source-reported association has no authority to grant or settle anything."""
    _require_perm(request, "read")
    tenant_id = _tenant_id(request)
    if not settings.agentic_observability.mcp_enabled:
        raise HTTPException(status_code=403, detail="MCP observability is disabled")
    await _govern_financial_read(request, "receipt", None)
    report = await read_report(tenant_id, observation_id)
    if not report:
        raise HTTPException(status_code=404, detail="Observation unavailable")
    response.headers["Cache-Control"] = "private, no-store"
    feed, received_at = report
    data = evidence_summary(feed, received_at)
    data["delegation_context"] = await delegation_context(feed)
    if feed.prior_observation_id:
        previous = await read_report(tenant_id, feed.prior_observation_id)
        data["prior"] = evidence_summary(*previous) if previous else None
    return data


@mcp_router.post("/v1/observability/agent/mcp", response_model=ObservationResponse, status_code=201)
async def observe_mcp_connection(req: AgentMCPRequest, request: Request) -> ObservationResponse:
    """Observe an MCP server connection."""
    _require_perm(request, "write")
    tenant_id = _tenant_id(request)
    validate_payload_tenant(req, tenant_id)
    _check_no_execution(req)

    obs_id = str(uuid.uuid4())
    record = req.model_dump(mode="json")
    record["observation_id"] = obs_id
    record["tenant_id"] = tenant_id
    record["received_at"] = _utc_now()
    # Legacy compat store (Kyber "mcp_connections" count) — written on BOTH paths.
    await AgentConnectionRepository().insert(obs_id, record)

    if _use_canonical_spine(tenant_id):
        provider_id = resolve_provider(req.model_dump())
        first_tool = req.tools[0] if req.tools else None
        return await _delegate_to_spine(
            tenant_id=tenant_id,
            event_name="agent_mcp_connection_observed",
            provider_id=provider_id,
            properties={
                "agentId": req.agent_id,
                "serverName": req.server_name,
                "serverUrl": req.server_url,
                "toolName": first_tool,
                "provider": provider_id,
                "objectType": "mcp_connection",
                "objectId": req.server_name,
            },
            agent_id=req.agent_id,
            provider_event_id=obs_id,
            observed_at=req.connected_at,
        )

    return ObservationResponse(
        observation_id=obs_id,
        received_at=record["received_at"],
        graph_mutations_queued=0,
        tenant_id=tenant_id,
    )


@router.post("/v1/observability/agent/risk-signals", response_model=ObservationResponse, status_code=201)
async def observe_risk_signal(req: AgentRiskSignalRequest, request: Request) -> ObservationResponse:
    """Record an agent risk signal."""
    _require_perm(request, "write")
    tenant_id = _tenant_id(request)
    validate_payload_tenant(req, tenant_id)
    _check_no_execution(req)

    signal = AgentRiskSignalRecord(
        agent_id=req.agent_id,
        risk_level=req.risk_level,
        reason_codes=req.reason_codes,
        policy_flags=req.policy_flags,
        tenant_id=tenant_id,
    )
    # Legacy compat store (Kyber "risk_signals" count) — written on BOTH paths.
    await AgentRiskSignalRepository().insert(signal.signal_id, signal.model_dump(mode="json"))
    # The persisted report is observed agentic risk on the exact agent in
    # Risk360 (never a policy evaluation; never fails the observation).
    if req.agent_id:
        from intelligence.risk360.assessment_producer import assess_reported_agent_risk

        await assess_reported_agent_risk(
            tenant_id=tenant_id, record=signal.model_dump(mode="json"),
        )

    if _use_canonical_spine(tenant_id):
        provider_id = resolve_provider(req.model_dump())
        evidence_reference = (
            AgentEvidenceReference(
                tenant_id=tenant_id,
                agent_id=req.agent_id,
                source="obs_agent_risk_signals",
                id=signal.signal_id,
                observed_at=signal.detected_at,
                event_type="agent_risk_signal_observed",
            )
            if req.agent_id
            else None
        )
        return await _delegate_to_spine(
            tenant_id=tenant_id,
            event_name="agent_risk_signal_observed",
            provider_id=provider_id,
            properties={
                "agentId": req.agent_id,
                "riskLevel": req.risk_level.value if req.risk_level else None,
                "reasonCodes": req.reason_codes or None,
                "policyFlags": req.policy_flags or None,
                "provider": provider_id,
                "objectType": "risk_signal",
            },
            agent_id=req.agent_id,
            provider_event_id=signal.signal_id,
            observed_at=signal.detected_at,
            agentic_evidence_reference=evidence_reference,
            evidence_repository=AgentRiskSignalRepository() if evidence_reference else None,
            evidence_record_id=signal.signal_id if evidence_reference else None,
        )

    return ObservationResponse(
        observation_id=signal.signal_id,
        received_at=_utc_now(),
        graph_mutations_queued=0,
        tenant_id=tenant_id,
    )


# ---------------------------------------------------------------------------
# Kyber admin read routes
# ---------------------------------------------------------------------------

@router.get("/v1/admin/kyber/agentic-observability/overview", dependencies=[Depends(require_kyber_operator)])
async def kyber_agentic_overview(request: Request) -> dict:
    """Kyber operator: agentic observability overview."""
    _require_perm(request, "admin")
    tenant_id = _tenant_id(request)
    activity_repo = AgentActivityRepository()
    tool_repo = AgentToolRepository()
    connection_repo = AgentConnectionRepository()
    account_repo = ExternalAccountRepository()
    risk_repo = AgentRiskSignalRepository()
    return {
        "status": "ok",
        "tenant_id": tenant_id,
        "counts": {
            "activities": await activity_repo.count({"tenant_id": tenant_id}),
            "tools": await tool_repo.count({"tenant_id": tenant_id}),
            "mcp_connections": await connection_repo.count({"tenant_id": tenant_id}),
            "external_accounts": await account_repo.count({"tenant_id": tenant_id}),
            "risk_signals": await risk_repo.count({"tenant_id": tenant_id}),
        },
    }


@router.get("/v1/admin/kyber/agentic-observability/agents/{agent_id}", dependencies=[Depends(require_kyber_operator)])
async def kyber_agentic_agent(agent_id: str, request: Request) -> dict:
    """Kyber operator: single agent observability view."""
    _require_perm(request, "admin")
    tenant_id = _tenant_id(request)
    activity_repo = AgentActivityRepository()
    tool_repo = AgentToolRepository()
    connection_repo = AgentConnectionRepository()
    return {
        "agent_id": agent_id,
        "tenant_id": tenant_id,
        "status": "ok",
        "counts": {
            "activities": await activity_repo.count({"tenant_id": tenant_id, "agent_id": agent_id}),
            "tools": await tool_repo.count({"tenant_id": tenant_id, "agent_id": agent_id}),
            "mcp_connections": await connection_repo.count({"tenant_id": tenant_id, "agent_id": agent_id}),
        },
    }


@router.get("/v1/admin/kyber/agentic-observability/risk", dependencies=[Depends(require_kyber_operator)])
async def kyber_agentic_risk(request: Request) -> dict:
    """Kyber operator: risk signals overview."""
    _require_perm(request, "admin")
    tenant_id = _tenant_id(request)
    repo = AgentRiskSignalRepository()
    items = await repo.find_many(filters={"tenant_id": tenant_id}, limit=100)
    return {"status": "ok", "tenant_id": tenant_id, "risk_signals": items, "count": len(items)}
