"""One tenant's investigations, fraud networks and fund traces, for an operator.

    GET    /v1/kyber/tenants/{tenant_id}/investigations
    POST   /v1/kyber/tenants/{tenant_id}/investigations
    GET    /v1/kyber/tenants/{tenant_id}/investigations/{case_id}
    PATCH  /v1/kyber/tenants/{tenant_id}/investigations/{case_id}/status
    POST   /v1/kyber/tenants/{tenant_id}/investigations/{case_id}/annotations
    POST   /v1/kyber/tenants/{tenant_id}/investigations/{case_id}/fraud-network
    GET    /v1/kyber/tenants/{tenant_id}/fraud-networks
    POST   /v1/kyber/tenants/{tenant_id}/fraud-networks
    GET    /v1/kyber/tenants/{tenant_id}/fraud-networks/{network_id}[/graph|/members|/evidence]
    POST   /v1/kyber/tenants/{tenant_id}/fraud-networks/{network_id}/open-investigation
    GET    /v1/kyber/tenants/{tenant_id}/flow-traces
    POST   /v1/kyber/tenants/{tenant_id}/flow-traces
    GET    /v1/kyber/tenants/{tenant_id}/flow-traces/{trace_id}[/paths]

Every route needs an active, purpose-bound scope for ``{tenant_id}``. Reading
needs what the Tenant Mirror needs, because an operator sees what the tenant
sees. Writing to a case needs ``kyber.incident.manage``; building a network or
running a trace is a bounded computation and needs ``kyber.command.recompute``.

Nothing is computed or stored here. Each route calls the handler behind the
tenant's own route, under a tenant context that holds only the permission that
one call needs. The operator is recorded as the author of a change; a body that
names an author or a tenant is refused.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Literal, Optional

from fastapi import APIRouter, Depends, Path, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from dependencies.providers import get_graph, get_producer
from governance.investigation import routes as cases
from intelligence.fraud_networks import routes as networks
from intelligence.fraud_networks.models import (
    FraudNetworkBuildRequest,
    NetworkOpenInvestigationRequest,
    NetworkType,
)
from shared.auth.auth import Role, TenantContext
from shared.common.common import APIResponse
from shared.events.events import EventProducer
from shared.graph.graph import GraphClient
from value.flow_trace import routes as traces
from value.flow_trace.models import FlowDirection, FlowTraceRequest

from ..access.capabilities import ACTION_CLASS_ANNOTATE, ACTION_CLASS_READ, ACTION_CLASS_RECOMPUTE
from ..access.dependencies import KyberAccessContext, require_kyber_access
from ..access.disclosure import DisclosureLevel

router = APIRouter(prefix="/v1/kyber/tenants/{tenant_id}", tags=["Kyber Tenant Cases"])

TenantId = Path(min_length=1, max_length=128)


def _access(capability: str, action_class: int) -> Any:
    return Depends(require_kyber_access(
        capability, disclosure=DisclosureLevel.D3_TENANT_VISIBLE,
        action_class=action_class, tenant_scope="required",
    ))


_READ = _access("kyber.tenant.mirror.read", ACTION_CLASS_READ)
_WRITE = _access("kyber.incident.manage", ACTION_CLASS_ANNOTATE)
_COMPUTE = _access("kyber.command.recompute", ACTION_CLASS_RECOMPUTE)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewCase(_Body):
    title: str = Field(min_length=1, max_length=300)


class CaseStatus(_Body):
    status: Literal["open", "triage", "active", "escalated", "closed"]
    reason: Optional[str] = Field(default=None, max_length=2000)


class CaseNote(_Body):
    body: str = Field(min_length=1, max_length=10000)


class CaseNetwork(_Body):
    network_id: str = Field(min_length=1)


class NewNetwork(_Body):
    anchor_entity_ids: list[str] = Field(min_length=1, max_length=100)
    network_type: Optional[NetworkType] = None
    label: Optional[str] = Field(default=None, max_length=300)
    metadata: dict[str, Any] = Field(default_factory=dict)


class NetworkCase(_Body):
    title: Optional[str] = Field(default=None, max_length=300)


class NewTrace(_Body):
    anchor_entity_id: str = Field(min_length=1)
    direction: FlowDirection = "downstream"
    max_hops: int = Field(default=6, ge=1, le=20)
    min_amount_usd: Optional[float] = Field(default=None, ge=0)


def _author(context: KyberAccessContext) -> str:
    """How the tenant sees who made a change: an operator, by opaque id."""
    return f"kyber:{context.operator_id}"


async def _answer(
    handler: Callable[..., Awaitable[Any]], tenant_id: str, permission: str, /, **arguments: Any
) -> dict[str, Any]:
    """Run a tenant route's handler and put what it returned in one envelope."""
    tenant = TenantContext(tenant_id=tenant_id, role=Role.VIEWER, permissions=[permission])
    request = SimpleNamespace(state=SimpleNamespace(tenant=tenant))
    body = jsonable_encoder(await handler(request=request, **arguments))
    enveloped = isinstance(body, dict) and "data" in body and "status" in body
    return APIResponse(data=body["data"] if enveloped else body).to_dict()


# ── Investigations ───────────────────────────────────────────────────────────


@router.get("/investigations")
async def list_cases(
    tenant_id: str = TenantId,
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(cases.list_cases, tenant_id, "read", tenantId=tenant_id, status=status, limit=limit)


@router.post("/investigations")
async def create_case(
    body: NewCase,
    tenant_id: str = TenantId,
    producer: EventProducer = Depends(get_producer),
    context: KyberAccessContext = _WRITE,
) -> dict[str, Any]:
    # Not through the tenant's route: that meters the tenant for the case.
    case = await cases.open_case(
        cases.CreateCaseRequest(tenantId=tenant_id, title=body.title, createdBy=_author(context)), producer,
    )
    return APIResponse(data=jsonable_encoder(case)).to_dict()


@router.get("/investigations/{case_id}")
async def get_case(
    case_id: str, tenant_id: str = TenantId, context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(cases.get_case, tenant_id, "read", case_id=case_id, tenantId=tenant_id)


@router.patch("/investigations/{case_id}/status")
async def change_case_status(
    case_id: str,
    body: CaseStatus,
    tenant_id: str = TenantId,
    producer: EventProducer = Depends(get_producer),
    context: KyberAccessContext = _WRITE,
) -> dict[str, Any]:
    return await _answer(
        cases.transition_status, tenant_id, "write", case_id=case_id, producer=producer,
        body=cases.StatusTransitionRequest(tenantId=tenant_id, status=body.status, reason=body.reason),
    )


@router.post("/investigations/{case_id}/annotations")
async def add_case_note(
    case_id: str,
    body: CaseNote,
    tenant_id: str = TenantId,
    producer: EventProducer = Depends(get_producer),
    context: KyberAccessContext = _WRITE,
) -> dict[str, Any]:
    return await _answer(
        cases.add_annotation, tenant_id, "write", case_id=case_id, producer=producer,
        body=cases.AddAnnotationRequest(tenantId=tenant_id, body=body.body, authorId=_author(context)),
    )


@router.post("/investigations/{case_id}/fraud-network")
async def attach_case_network(
    case_id: str,
    body: CaseNetwork,
    tenant_id: str = TenantId,
    producer: EventProducer = Depends(get_producer),
    context: KyberAccessContext = _WRITE,
) -> dict[str, Any]:
    return await _answer(
        cases.attach_fraud_network, tenant_id, "write", case_id=case_id, producer=producer,
        body=cases.AttachFraudNetworkRequest(tenantId=tenant_id, network_id=body.network_id),
    )


# ── Fraud networks ───────────────────────────────────────────────────────────


@router.get("/fraud-networks")
async def list_networks(
    tenant_id: str = TenantId,
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(
        networks.list_networks, tenant_id, "fraud:read", tenant_id=tenant_id, status=status, limit=limit)


@router.post("/fraud-networks")
async def build_network(
    body: NewNetwork,
    tenant_id: str = TenantId,
    graph: GraphClient = Depends(get_graph),
    producer: EventProducer = Depends(get_producer),
    context: KyberAccessContext = _COMPUTE,
) -> dict[str, Any]:
    return await _answer(
        networks.build_network, tenant_id, "fraud:evaluate", graph=graph, producer=producer,
        body=FraudNetworkBuildRequest(tenant_id=tenant_id, **body.model_dump()),
    )


@router.get("/fraud-networks/{network_id}")
async def get_network(
    network_id: str, tenant_id: str = TenantId, context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(networks.get_network, tenant_id, "fraud:read", network_id=network_id, tenant_id=tenant_id)


@router.get("/fraud-networks/{network_id}/graph")
async def get_network_graph(
    network_id: str, tenant_id: str = TenantId, context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(
        networks.get_network_graph, tenant_id, "fraud:read", network_id=network_id, tenant_id=tenant_id)


@router.get("/fraud-networks/{network_id}/members")
async def get_network_members(
    network_id: str, tenant_id: str = TenantId, context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(networks.get_members, tenant_id, "fraud:read", network_id=network_id, tenant_id=tenant_id)


@router.get("/fraud-networks/{network_id}/evidence")
async def get_network_evidence(
    network_id: str, tenant_id: str = TenantId, context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(networks.get_evidence, tenant_id, "fraud:read", network_id=network_id, tenant_id=tenant_id)


@router.post("/fraud-networks/{network_id}/open-investigation")
async def open_network_case(
    network_id: str,
    body: NetworkCase,
    tenant_id: str = TenantId,
    graph: GraphClient = Depends(get_graph),
    producer: EventProducer = Depends(get_producer),
    context: KyberAccessContext = _WRITE,
) -> dict[str, Any]:
    return await _answer(
        networks.open_investigation, tenant_id, "fraud:evaluate", network_id=network_id, graph=graph,
        producer=producer,
        body=NetworkOpenInvestigationRequest(tenant_id=tenant_id, title=body.title, created_by=_author(context)),
    )


# ── Fund traces ──────────────────────────────────────────────────────────────


@router.get("/flow-traces")
async def list_traces(
    tenant_id: str = TenantId,
    limit: int = Query(default=50, ge=1, le=200),
    context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(traces.list_traces, tenant_id, "fraud:read", tenant_id=tenant_id, limit=limit)


@router.post("/flow-traces")
async def run_trace(
    body: NewTrace,
    tenant_id: str = TenantId,
    graph: GraphClient = Depends(get_graph),
    producer: EventProducer = Depends(get_producer),
    context: KyberAccessContext = _COMPUTE,
) -> dict[str, Any]:
    return await _answer(
        traces.create_trace, tenant_id, "fraud:evaluate", graph=graph, producer=producer,
        body=FlowTraceRequest(tenant_id=tenant_id, **body.model_dump()),
    )


@router.get("/flow-traces/{trace_id}")
async def get_trace(
    trace_id: str, tenant_id: str = TenantId, context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(traces.get_trace, tenant_id, "fraud:read", trace_id=trace_id, tenant_id=tenant_id)


@router.get("/flow-traces/{trace_id}/paths")
async def get_trace_paths(
    trace_id: str,
    tenant_id: str = TenantId,
    limit: int = Query(default=100, ge=1, le=1000),
    context: KyberAccessContext = _READ,
) -> dict[str, Any]:
    return await _answer(
        traces.get_paths, tenant_id, "fraud:read", trace_id=trace_id, tenant_id=tenant_id, limit=limit)
