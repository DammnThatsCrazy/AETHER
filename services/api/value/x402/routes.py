"""
Aether Service — x402 Routes (L3b)
x402 payment capture, on-chain settlement observation, economic graph querying.

Observation only (ADR-012): a tenant's own server reports the x402 exchange it
saw; Aether records it and, when the report carries a payment proof, checks the
chain to see whether the payment actually settled. Aether never issues a 402
challenge, approves a spend or grants access.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from governance.security.request_context import require_platform_operator
from shared.common.common import APIResponse
from shared.logger.logger import get_logger

from .economic_graph import X402EconomicGraph
from .interceptor import X402Interceptor
from .models import CapturedX402Transaction
from .settlement_observer import observe_settlement

logger = get_logger("aether.service.x402.routes")
router = APIRouter(prefix="/v1/x402", tags=["x402"])

_interceptor = X402Interceptor()
_economic_graph = X402EconomicGraph()


@router.post("/capture")
async def capture_payment(body: CapturedX402Transaction, request: Request):
    """Ingest an x402 exchange a tenant's server observed, and check settlement.

    The response carries ``settlement`` with state ``settled`` / ``failed``
    (on-chain verdict), ``pending`` (not final yet; checked again for three days)
    or ``not_observable`` (no proof, or an asset/chain Aether cannot verify).
    """
    request.state.tenant.require_permission("x402:write")

    # Re-capture through the interceptor for event publishing
    tx = await _interceptor.capture(
        payer_agent_id=body.payer_agent_id,
        payee_service_id=body.payee_service_id,
        terms=body.terms,
        proof=body.proof,
        response=body.response,
        request_url=body.request_url,
        request_method=body.request_method,
    )

    # Add to economic graph (tenant-isolated)
    tenant_id = request.state.tenant.tenant_id
    await _economic_graph.add_payment(tx, tenant_id=tenant_id)

    settlement = await observe_settlement(tenant_id, tx)
    return APIResponse(data={**tx.model_dump(), "settlement": settlement}).to_dict()


@router.get("/graph")
async def get_economic_graph(request: Request):
    """Get the current x402 economic graph snapshot."""
    request.state.tenant.require_permission("x402:read")
    tenant_id = request.state.tenant.tenant_id
    snapshot = _economic_graph.get_graph_snapshot(tenant_id=tenant_id)
    return APIResponse(data=snapshot).to_dict()


@router.get("/agent/{agent_id}")
async def get_agent_x402_history(agent_id: str, request: Request):
    """Get an agent's x402 payment history and spending patterns."""
    request.state.tenant.require_permission("x402:read")
    tenant_id = request.state.tenant.tenant_id
    summary = _economic_graph.get_spending_patterns(agent_id, tenant_id=tenant_id)
    return APIResponse(data=summary.model_dump()).to_dict()


@router.post("/graph/snapshot")
async def trigger_snapshot(request: Request):
    """Manually trigger a snapshot of the economic graph to Neptune."""
    request.state.tenant.require_permission("admin")
    require_platform_operator(request)
    edges = await _economic_graph.snapshot_to_graph()
    return APIResponse(data={"edges_created": edges}).to_dict()
