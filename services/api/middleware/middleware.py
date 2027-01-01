"""
Aether Backend — Middleware Stack

Layered request processing in this order:
    1. Lifecycle (correlation ID, tracing, timing)
    2. Body size check (POST/PUT/PATCH only)
    3. Auth (API key or JWT)        — sets request.state.tenant
    4. Burst RPM (per-plan)         — 429 with Retry-After
    5. Feature gate (per-plan)      — 403 with upgrade message
    6. Monthly quota (meters only)  — sets X-Quota-* headers
    7. Extraction Defense Mesh      — ML routes only (unchanged)
    8. Route handler

Public paths (health, docs) bypass everything from step 3 onward.
"""

from __future__ import annotations

import asyncio
import hashlib
import base64
import json
import re
import threading
import time
import uuid
from typing import Any, Callable, Optional

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from shared.common.common import (
    AetherError,
    ForbiddenError,
    ServiceUnavailableError,
    UnauthorizedError,
    problem_dict,
    problem_response,
)
from shared.context.request_context import (
    CORRELATION_HEADER,
    LEGACY_REQUEST_ID_HEADER,
    context_from_request,
)
from shared.auth import agent_run_pass
from shared.auth.auth import (
    APIKeyTier, APIKeyValidator, JWTHandler, PlanTier, Role, TenantContext,
    legacy_tier_to_plan,
    CREDENTIAL_CLASS_PUBLISHABLE,
)
from shared.auth.platform_operator import is_platform_operator
from shared.logger.logger import get_logger, set_request_context, metrics
from shared.plans.catalog import PLAN_CATALOG
from shared.rate_limit.feature_gate import (
    PUBLIC_PATHS as _GATE_PUBLIC_PATHS,
    PUBLIC_PATH_PREFIXES as _GATE_PUBLIC_PATH_PREFIXES,
)
from config.settings import settings
from dependencies.providers import get_registry

logger = get_logger("aether.middleware")

_ACCESS_KIT_CAPABILITIES = {
    ("GET", "/v1/me"): "account.context.read",
    ("GET", "/v1/me/sessions"): "auth.sessions.list",
    ("DELETE", "/v1/me/sessions/{session_id}"): "auth.sessions.revoke",
    ("GET", "/v1/entities"): "entities.list",
    ("GET", "/v1/entities/{entity_id}"): "entities.get",
    ("GET", "/v1/entities/{entity_id}/neighborhood"): "entities.neighborhood.read",
    ("GET", "/v1/capability-catalog"): "agent_access.capabilities.list",
    ("GET", "/v1/capability-catalog/overview"): "agent_access.capabilities.overview",
    ("GET", "/v1/capability-catalog/{capability_id}"): "agent_access.capabilities.get",
    ("GET", "/v1/billing/usage/summary"): "billing.usage.summary.read",
    ("POST", "/v1/continuations"): "continuations.create",
    ("GET", "/v1/continuations/{continuation_id}"): "continuations.get",
    ("POST", "/v1/experience360/frames"): "experience360.frame.read",
    ("POST", "/v1/profile/resolve"): "profile360.identifier.resolve",
    # Entity / agent and Relationship Records (WO-06), composed from governed frames.
    ("GET", "/v1/profile/{entity_id:path}/record"): "records.entity.read",
    ("GET", "/v1/relationships/{source_entity_id}/{target_entity_id}/record"): "records.relationship.read",
    # Governed intelligence reads (WO-09).
    ("GET", "/v1/governed-reads/sources"): "governed.sources.read",
    ("GET", "/v1/governed-reads/sources/{connection_id}"): "governed.connection.read",
    ("GET", "/v1/governed-reads/coverage"): "governed.coverage.read",
    ("GET", "/v1/governed-reads/lineage/agents/{agent_id:path}"): "governed.lineage.read",
    ("GET", "/v1/governed-reads/graph/changes"): "governed.graph_changes.read",
    # WO-13 agent attribution reads (decision 4): a model the customer brings
    # investigates the human -> delegation -> agent -> action graph read-only.
    # Opening or reviewing a finding, registering a task, reporting an
    # observation and the agents' own correlation MCP endpoint are not named,
    # so a CLI- or MCP-marked call to them is refused.
    ("GET", "/v1/observability/agent/correlation/timeline"): "attribution.timeline.read",
    ("GET", "/v1/observability/agent/correlation/tasks/{task_ref}/chain"): "attribution.task_chain.read",
    ("GET", "/v1/observability/agent/correlation/findings"): "attribution.findings.list",
    ("GET", "/v1/observability/agent/correlation/findings/{finding_id}"): "attribution.finding.read",
    # Origin attribution reads (Workstream B): explain one request's graded
    # origin chain and the window's origin coverage. Ingesting records and
    # account mappings are not named, so the CLI and MCP cannot write them.
    ("GET", "/v1/observability/agent/origins/requests/{request_ref:path}/explain"): "origins.explain.read",
    ("GET", "/v1/observability/agent/origins/coverage"): "origins.coverage.read",
    # WO-15 agent communication metadata reads. Never a body: the payload,
    # render and translate routes are not named, nor are ingest, analysis runs,
    # interpretation review or retention, so a CLI- or MCP-marked call to them
    # is refused.
    ("GET", "/v1/agent-communications/observations"): "communications.observations.list",
    ("GET", "/v1/agent-communications/observations/{observation_id}"): "communications.observation.read",
    ("GET", "/v1/agent-communications/observations/{observation_id}/detail"): "communications.message.read",
    ("GET", "/v1/agent-communications/agents/{agent_entity_id}/contacts"): "communications.contacts.read",
    ("GET", "/v1/agent-communications/runs/{run_id}"): "communications.run.read",
    ("GET", "/v1/agent-communications/analysis"): "communications.analysis.read",
    ("GET", "/v1/agent-communications/interpretations"): "communications.interpretations.list",
    # Workstream C domain reads. Each needs a permission beyond ``read``
    # (campaign:read or analytics), so none is on the delegated OAuth allowlist.
    ("GET", "/v1/campaign-sources/overview"): "ads.sources.read",
    ("GET", "/v1/campaigns"): "campaigns.list",
    ("GET", "/v1/ai-visibility/overview"): "visibility.overview.read",
    ("GET", "/v1/ai-visibility/gaps"): "visibility.gaps.read",
    # Workstream E runtime reads: one action's graded runtime story and the
    # caller's own installations. Both need only ``read``, so delegated
    # sessions reach them through the read allowlist.
    ("GET", "/v1/executions/{action_id}/explain"): "executions.explain.read",
    ("GET", "/v1/devices"): "devices.list.read",
    # Workstream D attribution reads, through the one shared conversion reader.
    # The graph route is a POST query (a body of limits), never a write.
    ("GET", "/v1/campaigns/{campaign_id}/attribution/conversions"): "attribution.conversions.list",
    ("GET", "/v1/campaigns/{campaign_id}/attribution/conversions/{conversion_id}"): "attribution.explain.read",
    ("GET", "/v1/campaigns/{campaign_id}/attribution/coverage"): "attribution.coverage.read",
    ("POST", "/v1/campaigns/{campaign_id}/graph"): "attribution.graph.read",
    ("GET", "/v1/campaigns/{campaign_id}/web3"): "campaigns.web3.read",
    ("GET", "/v1/campaigns/{campaign_id}/web3/finance"): "campaigns.web3_finance.read",
    # WO-18 trading observability reads. Aether observes trading done elsewhere
    # and never trades. Submitting observations, the tenant registry and the
    # Dune label feed are not named, so a CLI- or MCP-marked call to them is
    # refused. Classification is a POST query (a route in the body).
    ("GET", "/v1/profile/{entity_id}/trading-activity"): "trading.activity.read",
    ("GET", "/v1/profile/{entity_id}/agent/trading"): "trading.agent.read",
    ("GET", "/v1/profile/{entity_id}/trading-reconciliation"): "trading.reconciliation.read",
    ("GET", "/v1/observability/external-accounts/trading-observations/coverage"): "trading.coverage.read",
    ("GET", "/v1/web3/trading-platforms"): "trading.platforms.read",
    ("POST", "/v1/observability/mcp/intelligence"): "financial.intelligence.read",
    ("POST", "/v1/web3/classify/trading-platform"): "trading.classify.read",
}
# Capabilities whose owning route needs more than ``read``. A delegated MCP
# OAuth token carries only ``read``, so these routes are never accepted for it:
# naming a read for the CLI or MCP must not widen what a delegated session reaches.
_NOT_DELEGATED_CAPABILITIES = frozenset({
    "financial.intelligence.read",
    "ads.sources.read", "campaigns.list", "visibility.overview.read", "visibility.gaps.read",
    "attribution.conversions.list", "attribution.explain.read", "attribution.coverage.read",
    "attribution.graph.read", "campaigns.web3.read", "campaigns.web3_finance.read",
    # Reported trading is consent-gated financial activity: kept off delegated
    # sessions until a delegated audit exists, like Campaign 360.
    "trading.activity.read", "trading.agent.read", "trading.coverage.read", "trading.reconciliation.read",
    "trading.platforms.read", "trading.classify.read",
})
# Further Access Kit capabilities kept out of ``_ACCESS_KIT_CAPABILITIES`` on
# purpose: that map drives the per-credential operation cap, which follows the
# route for every caller (the Aether app and every SDK included). These are
# recognised by the kernel and audited when the CLI or MCP calls them, never
# capped here; observations are metered by ingestion itself.
_ACCESS_KIT_UNCAPPED_ROUTES = {
    ("POST", "/v1/batch"): "observations.submit",
    ("GET", "/v1/agent/agents/{agent_ref}/behavior"): "agents.behavior.read",
    ("GET", "/v1/agent/agents/{agent_ref}/decisions/{decision_id}"): "agents.decision.read",
    ("GET", "/v1/agent/agents/work"): "agents.work.read",
    ("GET", "/v1/choice360/decisions/{decision_ref}"): "agents.decision.read",
    ("GET", "/v1/choice360/patterns/{about}"): "agents.choices.read",
}
# The Access Kit kernel's capability classes. ``act`` (changing something in the
# world: sending a message, pausing a campaign) is deliberately not offered by
# the CLI or MCP yet; a call classed ``act`` is refused even if it is named.
_ACCESS_KIT_CAPABILITY_CLASS = {
    "observations.submit": "observe",
    "continuations.create": "write",
    "auth.sessions.list": "auth",
    "auth.sessions.revoke": "auth",
}
_ACCESS_KIT_ALLOWED_CLASSES = frozenset({"query", "observe", "write", "auth"})
_ACCESS_KIT_PROTOCOL = {"cli": "cli", "mcp_stdio": "mcp", "mcp_http": "mcp", "access_sdk": "sdk"}



#: The route that starts a self-serve plan upgrade (Stripe Checkout for the
#: requested ``plan_tier``): ``POST /v1/billing/checkout``.
PLAN_UPGRADE_URL = "/v1/billing/checkout"
_SELF_SERVE_UPGRADE_ORDER = (PlanTier.ALPHA, PlanTier.BETA, PlanTier.GAMMA, PlanTier.DELTA)


def next_self_serve_plan(current: PlanTier) -> PlanTier | None:
    """The next self-serve tier above ``current``; None at or above Delta."""
    if current not in _SELF_SERVE_UPGRADE_ORDER:
        return None
    position = _SELF_SERVE_UPGRADE_ORDER.index(current)
    return _SELF_SERVE_UPGRADE_ORDER[position + 1] if position + 1 < len(_SELF_SERVE_UPGRADE_ORDER) else None


def plan_upgrade_extensions(target: PlanTier | None) -> dict[str, str]:
    """Problem-details fields that point at a real upgrade route, or nothing.

    Only self-serve tiers can be bought through checkout; contract tiers
    (Epsilon and above) offer no upgrade link rather than a broken one.
    """
    if target is None or target not in _SELF_SERVE_UPGRADE_ORDER[1:]:
        return {}
    return {"upgrade_url": PLAN_UPGRADE_URL, "upgrade_method": "POST", "upgrade_plan_tier": target.value}

def _access_kit_capability(method: str, route_template: Optional[str]) -> Optional[str]:
    key = (method.upper(), route_template)
    return _ACCESS_KIT_CAPABILITIES.get(key) or _ACCESS_KIT_UNCAPPED_ROUTES.get(key)


def _access_kit_class(capability_id: str) -> str:
    return _ACCESS_KIT_CAPABILITY_CLASS.get(capability_id, "query")


def _access_kit_refusal(request: Request, route_template: str) -> Optional[AetherError]:
    """Refuse a CLI/MCP-marked call that is not a named, offered kernel capability."""
    surface = request.headers.get("x-aether-access-surface", "")
    if surface not in _ACCESS_KIT_SURFACES or _is_public_path(route_template):
        return None
    capability = _access_kit_capability(request.method, route_template)
    if capability is not None and _access_kit_class(capability) in _ACCESS_KIT_ALLOWED_CLASSES:
        return None
    from shared.common.common import ForbiddenError
    return ForbiddenError("ACCESS_KIT_CAPABILITY_UNAVAILABLE")
# POST routes that carry a read body but have no write effect. They are checked
# against the ``read`` permission, attributed as reads, and (for delegated MCP
# tokens) eligible for the read-route allowlist. Keep this set exact: a route
# belongs here only if its handler performs no mutation.
_READ_SEMANTIC_POST_ROUTES = frozenset({
    ("POST", "/v1/observability/mcp/intelligence"),
    ("POST", "/v1/experience360/frames"),
    # Eligibility composes the same governed frame and evaluates it; it
    # changes nothing.
    ("POST", "/v1/experience360/frames/eligibility"),
    ("POST", "/v1/profile/resolve"),
    # Campaign graph (legacy and the attribution_v1 view): a bounded query
    # whose limits sit in the body; it changes nothing.
    ("POST", "/v1/campaigns/{campaign_id}/graph"),
    # WO-18 trading route classification: the route travels in the body and
    # the handler only resolves labels; it changes nothing.
    ("POST", "/v1/web3/classify/trading-platform"),
})
# A signed-in person's own account security: two-step verification and their
# own sessions. These handlers change only the caller's own user record or the
# caller's own sessions (tenancy/me/routes.py scopes both to the session's
# user), so a view-only member needs ``read`` here, not ``write``, as long as
# the caller is a human session with a user. API keys and service credentials
# still need ``write``. Keep this set exact.
_SELF_SECURITY_ROUTES = frozenset({
    ("POST", "/v1/me/mfa/enroll"),
    ("POST", "/v1/me/mfa/enroll/confirm"),
    ("POST", "/v1/me/mfa/disable"),
    ("POST", "/v1/me/mfa/recovery-codes"),
    ("DELETE", "/v1/me/sessions/{session_id}"),
    ("POST", "/v1/me/sessions/revoke-others"),
})
# The agent worker's own routes. Its key sits on every worker machine, so a key
# holding only ``agent:run_update`` reaches these and nothing else: it needs no
# ``write`` here, and it cannot read tenant data elsewhere. The handlers check
# the permission and that the run belongs to the key's tenant.
_AGENT_WORKER_PERMISSION = "agent:run_update"
_AGENT_WORKER_ROUTES = frozenset({
    ("GET", "/v1/agent/runs/{run_id}/stop-check"),
    ("POST", "/v1/agent/runs/{run_id}/status"),
})
_UNMETERED_ACCESS_CAPABILITIES = frozenset({"billing.usage.summary.read"})
_ACCESS_KIT_SURFACES = frozenset({"cli", "mcp_stdio", "mcp_http", "access_sdk"})
# A delegated MCP token is accepted only for these named read routes. The
# request header selects this path only when a per-request assertion from the
# hosted MCP service is valid. The token is also checked for issuer, audience,
# scope, user, membership, and tenant status.
_MCP_OAUTH_READ_ROUTES = frozenset(
    path for (method, path), capability in _ACCESS_KIT_CAPABILITIES.items()
    if capability not in _NOT_DELEGATED_CAPABILITIES
    and ((method == "GET" and capability not in {"auth.sessions.list", "continuations.get"})
         or (method, path) in _READ_SEMANTIC_POST_ROUTES)
)


class _SkipMetering(Exception):
    """Internal control flow: this capability is audited but never metered."""


async def _access_credential_denial(request: Request, context: Any, registry: Any):
    """Return a denied RateLimitResult when this credential exceeds its operation cap.

    Uses the existing burst limiter (``registry.rate_limiter.check_scoped``) so the
    cap shares its Redis/in-memory machinery. It follows the authenticated route,
    not a client-supplied label: any call to a named Access Kit route is counted,
    whatever surface header it sends. The bucket is keyed on the credential the
    authenticator actually validated (``request.state.validated_credential``),
    never on raw request headers; if that is unavailable it falls back to the
    authenticated principal, never to client input.
    """
    capability_id = _ACCESS_KIT_CAPABILITIES.get(
        (request.method.upper(), getattr(request.state, "access_route_template", None))
    )
    limiter = getattr(registry, "rate_limiter", None)
    if not capability_id or limiter is None or not hasattr(limiter, "check_scoped"):
        return None
    limit = settings.rate_limit.access_kit_credential_rpm
    principal = "|".join((
        str(getattr(context, "user_id", "") or ""),
        str(getattr(context, "credential_class", "") or ""),
    ))
    try:
        result = await limiter.check_scoped(
            limiter.credential_scope(
                context.tenant_id,
                getattr(request.state, "validated_credential", "") or "",
                principal,
                capability_id,
            ),
            limit,
        )
    except Exception as exc:  # noqa: BLE001 - the cap must never take reads down
        logger.warning(f"Access credential limiter error: {exc}")
        return None
    return None if result.allowed else result


class McpReadScopeDeniedError(ForbiddenError):
    """Machine-readable missing-scope denial for the MCP OAuth challenge."""


def _token_declares_mcp_audience(token: str) -> bool:
    """Prevent MCP-audience tokens from falling through to legacy JWT auth."""
    audience = settings.auth0.mcp_audience
    if not audience or len(token) > 8192 or token.count(".") != 2:
        return False
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        declared = claims.get("aud")
        return declared == audience or (isinstance(declared, list) and audience in declared)
    except (ValueError, TypeError, AttributeError):
        return False


_ACCESS_CLIENT_RE = re.compile(r"^[\x20-\x7e]{1,128}$")


def _access_client_label(value: Optional[str]) -> Optional[str]:
    """A printable, bounded client label (the harness User-Agent), or None."""
    if not value:
        return None
    label = " ".join(value.split())[:128]
    return label if _ACCESS_CLIENT_RE.match(label) else None


_pending_semantic_facts: set[asyncio.Task] = set()


def _schedule_access_semantic_fact(metadata: dict[str, Any], tenant_id: str, record_id: str,
                                   actor_id: Any, actor_type: Any) -> None:
    """Record the MCP / CLI interaction's semantic fact off the request path (WO-03)."""
    if metadata.get("protocol") not in ("mcp", "cli"):
        return

    async def _write() -> None:
        try:
            from datetime import datetime, timezone

            from shared.semantic.store import record_access_interaction

            await record_access_interaction(
                metadata, tenant_id=tenant_id, record_id=record_id,
                actor_id=str(actor_id) if actor_id else None,
                actor_type=str(actor_type) if actor_type else None,
                occurred_at=datetime.now(timezone.utc).isoformat())
        except Exception as exc:  # noqa: BLE001 - derived store; the audit row is the record
            logger.warning("access interaction semantic fact not written (%s)", type(exc).__name__)

    try:
        task = asyncio.get_running_loop().create_task(_write())
    except RuntimeError:
        return
    _pending_semantic_facts.add(task)
    task.add_done_callback(_pending_semantic_facts.discard)


async def _record_access_interaction(request: Request, response: Response) -> dict[str, str]:
    """Best-effort audit, non-billable metering, and event publication for Access Kit calls."""
    surface = request.headers.get("x-aether-access-surface", "")
    route_template = getattr(request.state, "access_route_template", None)
    capability_id = _access_kit_capability(request.method, route_template)
    tenant = getattr(request.state, "tenant", None)
    if surface not in _ACCESS_KIT_SURFACES or not capability_id or tenant is None:
        return {}
    interaction_class = _access_kit_class(capability_id)

    request_id = getattr(request.state, "request_id", "")
    if not isinstance(request_id, str) or not request_id:
        return {}
    status = int(response.status_code)
    if status in {401, 403, 423, 429}:
        outcome = "blocked"
    elif status >= 400:
        outcome = "failed"
    else:
        outcome = "allowed"
    # Reading the interaction count must not change the count it reports, so a
    # successful read is not recorded. A denied or failed read still gets its
    # audit row and event; only the metering write is skipped for these reads.
    unmetered = capability_id in _UNMETERED_ACCESS_CAPABILITIES
    if unmetered and outcome == "allowed":
        return {}
    # Observations are metered by ingestion; the interaction is audited only.
    audit_only = interaction_class == "observe"
    event_type = {
        "allowed": "access.interaction.completed",
        "blocked": "access.interaction.blocked",
        "failed": "access.interaction.failed",
    }[outcome]
    if (request.method.upper(), route_template) in _READ_SEMANTIC_POST_ROUTES:
        operation = "read"
    else:
        operation = {
            "DELETE": "revoke",
            "POST": "write",
        }.get(request.method.upper(), "read")
    metadata = {
        "surface": surface,
        # Protocol-neutral interaction record: the same fields whichever
        # protocol (CLI, MCP, SDK) carried the call.
        "protocol": _ACCESS_KIT_PROTOCOL.get(surface, surface),
        "interaction_class": interaction_class,
        "capability_id": capability_id,
        "operation": operation,
        "outcome": outcome,
        "http_status": status,
        "request_id": request_id,
        "credential_class": str(getattr(tenant, "credential_class", "") or "legacy"),
    }
    client = _access_client_label(request.headers.get("x-aether-access-client"))
    if client:
        # Self-reported by the calling agent client; evidence, never identity.
        metadata["client_reported"] = client
    references: dict[str, str] = {}

    if outcome == "allowed":
        # Per-call origin receipt: proves which accepted call a later origin
        # record refers to. Minted before the audit write so the receipt ID
        # lands in the same ledger row. Never changes the response.
        try:
            from actions.origin.receipts import RECEIPT_HEADER, mint_for_access_call

            # The authenticated principal is bound as a keyed fingerprint, so
            # an entry's caller is confirmed only when it names this principal.
            principal = getattr(tenant, "user_id", None)
            receipt = await mint_for_access_call(
                str(tenant.tenant_id), request_id, request.headers.get("x-aether-task-ref"),
                principal=str(principal) if principal else None,
            )
            if receipt is not None:
                references[RECEIPT_HEADER] = receipt.token
                metadata["origin_receipt_id"] = receipt.receipt_id
        except Exception as exc:  # telemetry must not change an authorized result
            logger.warning("origin receipt mint failed (%s)", type(exc).__name__)

    try:
        from governance.security.audit_ledger import AuditLedger
        from governance.security.request_context import tenant_actor

        actor = tenant_actor(request)
        audit_event = await AuditLedger().record(
            actor_id=actor.actor_id,
            actor_type=actor.actor_type,
            tenant_id=tenant.tenant_id,
            event_type="access.interaction",
            resource_type="access_capability",
            resource_id=capability_id,
            action=operation,
            outcome=outcome,
            metadata=metadata,
        )
        references["X-Aether-Audit-Event-ID"] = str(audit_event.audit_event_id)
        _schedule_access_semantic_fact(metadata, tenant.tenant_id, str(audit_event.audit_event_id),
                                       actor.actor_id, actor.actor_type)
    except Exception as exc:  # telemetry must not change an authorized result
        logger.warning("access interaction audit write failed (%s)", type(exc).__name__)

    try:
        if unmetered or audit_only:
            raise _SkipMetering
        from billing.billing.revops import MeteringService, UsageMeteringEvent

        metering_event = UsageMeteringEvent(
            tenant_id=tenant.tenant_id,
            event_type="access_interaction",
            quantity=1,
            source_type="access_kit",
            source_id=request_id,
            billable=False,
            metadata=metadata,
        )
        saved_event = await MeteringService().record_event(metering_event)
        if saved_event and saved_event.get("metering_event_id"):
            references["X-Aether-Usage-Event-ID"] = str(saved_event["metering_event_id"])
    except _SkipMetering:
        pass
    except Exception as exc:  # telemetry must not change an authorized result
        logger.warning("access interaction metering write failed (%s)", type(exc).__name__)

    try:
        from journeys.notification_intelligence.delivery_outbox import queue_access_interaction_event
        from shared.common.common import utc_now

        await queue_access_interaction_event(tenant.tenant_id, {
            "schema_version": "1.0",
            "id": request_id,
            "type": event_type,
            "occurred_at": utc_now().isoformat(),
            "surface": surface,
            "capability_id": capability_id,
            "outcome": outcome,
            "http_status": status,
            "request_id": request_id,
            "api_request_id": request_id,
            "audit_event_id": references.get("X-Aether-Audit-Event-ID"),
            "usage_event_id": references.get("X-Aether-Usage-Event-ID"),
        })
    except Exception as exc:  # outbound notification is asynchronous and fail-open
        logger.warning("access interaction event enqueue failed (%s)", type(exc).__name__)
    return references


async def _finalize_access_response(request: Request, response: Response) -> Response:
    for name, value in (await _record_access_interaction(request, response)).items():
        response.headers[name] = value
    return response

# ---------------------------------------------------------------------------
# Extraction defense — lazy import to avoid hard dependency
# ---------------------------------------------------------------------------
_defense_layer = None


def _get_backend_defense_layer():
    """Lazy-init the extraction defense layer for backend ML routes."""
    global _defense_layer
    if _defense_layer is not None:
        return _defense_layer
    if not settings.extraction_defense.enabled:
        return None
    try:
        from governance.model_extraction_defense import ExtractionDefenseLayer
        _defense_layer = ExtractionDefenseLayer.from_env()
        logger.info("Backend extraction defense layer loaded")
    except ImportError:
        logger.debug("Extraction defense module not available at backend — skipping")
        _defense_layer = None
    return _defense_layer


# ---------------------------------------------------------------------------
# Extraction Defense Mesh — lazy-init components
# ---------------------------------------------------------------------------
_mesh_budget_engine = None
_mesh_expectation_engine = None
_mesh_scorer = None
_mesh_policy_engine = None
_mesh_attribution = None
_mesh_initialized = False
_mesh_init_lock = threading.Lock()


def _init_extraction_mesh():
    """Lazy-init the extraction defense mesh components (thread-safe)."""
    global _mesh_budget_engine, _mesh_expectation_engine, _mesh_scorer
    global _mesh_policy_engine, _mesh_attribution, _mesh_initialized

    if _mesh_initialized:
        return

    with _mesh_init_lock:
        if _mesh_initialized:
            return
        _mesh_initialized = True

    if not settings.extraction_mesh.enabled:
        return

    try:
        from shared.rate_limit.distributed_budget import DistributedBudgetEngine
        from intelligence.expectations.extraction_expectations import ExtractionExpectationEngine
        from shared.scoring.extraction_score import ExtractionRiskScorer
        from shared.scoring.extraction_policy import ExtractionPolicyEngine
        from intelligence.intelligence.extraction_attribution import ExtractionAttributionService

        _mesh_budget_engine = DistributedBudgetEngine()
        _mesh_expectation_engine = ExtractionExpectationEngine()
        _mesh_scorer = ExtractionRiskScorer()
        _mesh_policy_engine = ExtractionPolicyEngine(
            privileged_tenants=set(settings.extraction_mesh.privileged_tenants),
            privileged_api_keys=set(settings.extraction_mesh.privileged_api_keys),
        )
        _mesh_attribution = ExtractionAttributionService(
            canary_secret=settings.extraction_mesh.canary_secret_seed,
        )
        logger.info("Extraction Defense Mesh initialized")
    except Exception as e:
        logger.warning(f"Extraction Defense Mesh init failed: {e}")


def _get_mesh_components():
    """Return mesh components tuple, initializing if needed."""
    if not _mesh_initialized:
        _init_extraction_mesh()
    return (
        _mesh_budget_engine,
        _mesh_expectation_engine,
        _mesh_scorer,
        _mesh_policy_engine,
        _mesh_attribution,
    )


# ---------------------------------------------------------------------------
# Extraction defense mode resolution
#
# Protected ML prediction routes ("/v1/ml/predict*") are guarded by either the
# Extraction Defense Mesh (preferred) or the legacy ExtractionDefenseLayer.
# Resolving an explicit mode makes the "mesh, else legacy, else fail-closed"
# policy observable and correct, instead of depending on branch ordering.
# Historically an ``if``/``elif`` pair tested the same path predicate, so the
# legacy fallback was dead code and disabling the (default-off) mesh left the
# route entirely unprotected.
# ---------------------------------------------------------------------------
EXTRACTION_MODE_MESH = "mesh_active"
EXTRACTION_MODE_LEGACY = "legacy_active"
EXTRACTION_MODE_MESH_WITH_LEGACY_FALLBACK = "mesh_with_legacy_fallback"
EXTRACTION_MODE_FAIL_CLOSED = "degraded_fail_closed"
EXTRACTION_MODE_DISABLED = "disabled_by_profile"

_PROTECTED_ML_PREFIX = "/v1/ml/predict"


def _mesh_available() -> bool:
    """True when the Extraction Defense Mesh is enabled and initialized."""
    if not settings.extraction_mesh.enabled:
        return False
    return _get_mesh_components()[0] is not None


def _legacy_defense_available() -> bool:
    """True when the legacy extraction defense layer is enabled and loadable."""
    return _get_backend_defense_layer() is not None


def _extraction_defense_required() -> bool:
    """True when a protected ML route must fail closed if no defense is available.

    Reads the settings singleton through the module attribute at call time
    rather than the import-time binding: several test suites reload
    config.settings, which replaces the singleton, and a resolver holding the
    stale object would answer from configuration nothing else can see. In a
    process that never reloads (production) the two are identical.
    """
    import config.settings as _config_settings

    return _config_settings.settings.extraction_defense.require_defense


def resolve_extraction_defense_mode() -> str:
    """Resolve the active extraction-defense enforcement mode for protected ML routes.

    Precedence: mesh (with legacy standby) > mesh > legacy > fail-closed (when
    required) > disabled. The returned value is stored on ``request.state`` and
    surfaced to operator diagnostics via :func:`get_extraction_defense_status`.
    """
    mesh = _mesh_available()
    legacy = _legacy_defense_available()
    if mesh and legacy:
        return EXTRACTION_MODE_MESH_WITH_LEGACY_FALLBACK
    if mesh:
        return EXTRACTION_MODE_MESH
    if legacy:
        return EXTRACTION_MODE_LEGACY
    if _extraction_defense_required():
        return EXTRACTION_MODE_FAIL_CLOSED
    return EXTRACTION_MODE_DISABLED


def get_extraction_defense_status() -> dict:
    """Operator diagnostics: the resolved gateway extraction-defense posture."""
    return {
        "mode": resolve_extraction_defense_mode(),
        "mesh_enabled": settings.extraction_mesh.enabled,
        "mesh_available": _mesh_available(),
        "legacy_enabled": settings.extraction_defense.enabled,
        "legacy_available": _legacy_defense_available(),
        "fail_closed_required": _extraction_defense_required(),
        "protected_prefix": _PROTECTED_ML_PREFIX,
    }


async def _apply_legacy_extraction_defense(
    request: Request, api_key: str, request_id: str
) -> Optional[JSONResponse]:
    """Legacy extraction defense for protected ML routes.

    Returns a block response when the request should be denied, otherwise None
    (and records the assessed risk on ``request.state``).
    """
    defense = _get_backend_defense_layer()
    if defense is None:
        return None

    ip_address = request.client.host if request.client else "0.0.0.0"
    features: dict = {}
    body: dict = {}
    batch_size = 1
    try:
        body_bytes = await request.body()
        body = json.loads(body_bytes) if body_bytes else {}
        features = body.get("features", {})
        entities = body.get("entities", [])
        if entities:
            batch_size = len(entities)
            features = entities[0] if entities else {}
    except (json.JSONDecodeError, IndexError, TypeError):
        pass

    pre_result = defense.pre_request(
        api_key=api_key,
        ip_address=ip_address,
        features=features,
        model_name=body.get("model_name", ""),
        batch_size=batch_size,
    )
    if pre_result.blocked:
        status = (
            429 if "rate limit" in pre_result.block_reason.lower() else 403
        )
        metrics.increment("extraction_defense_blocked")
        headers = {}
        if pre_result.retry_after_seconds:
            headers["Retry-After"] = str(pre_result.retry_after_seconds)
        return problem_response(
            status,
            "Request Blocked",
            pre_result.block_reason,
            code="EXTRACTION_DEFENSE_BLOCKED",
            retryable=status == 429,
            request_id=request_id,
            headers=headers,
        )
    request.state.extraction_risk = (
        pre_result.risk_assessment.risk_score
        if pre_result.risk_assessment
        else 0.0
    )
    return None


# Paths that skip auth and all rate limiting / gating layers.
# Sourced from the feature_gate constant so both layers stay consistent,
# with /v1/metrics included (internal scrape endpoint).
_PUBLIC_PATHS = set(_GATE_PUBLIC_PATHS) | {"/v1/metrics"}


def _is_public_path(path: str) -> bool:
    """True if the path is exact-matched in PUBLIC_PATHS or prefix-matched in PUBLIC_PATH_PREFIXES."""
    if path in _PUBLIC_PATHS:
        return True
    return any(path.startswith(prefix) for prefix in _GATE_PUBLIC_PATH_PREFIXES)


def _resolve_plan_tier(context: TenantContext) -> PlanTier:
    """Pick the PlanTier for a tenant context.

    Prefers the explicit plan_tier set during auth, falling back to a
    legacy APIKeyTier mapping, and finally P1 for unknown values.
    """
    plan = getattr(context, "plan_tier", None)
    if isinstance(plan, PlanTier):
        return plan
    legacy = getattr(context, "api_key_tier", None)
    if isinstance(legacy, APIKeyTier):
        return legacy_tier_to_plan(legacy)
    return PlanTier.ALPHA


# ---------------------------------------------------------------------------
# Security response headers
#
# Deliberately a MINIMAL, low-risk subset. The CSP carries `frame-ancestors`
# only (clickjacking) — `script-src`/`style-src` are NOT set here because a
# wrong directive silently breaks the frontend bundle in production; that
# audit is a separate change.
#
# Two hard constraints encoded below:
#   * Permissions-Policy must NOT deny `publickey-credentials-get` — Kyber's
#     WebAuthn device trust depends on it, and denying it silently breaks
#     enrollment and step-up.
#   * No `X-Frame-Options` (redundant with, and able to conflict with,
#     `frame-ancestors`) and no `Cross-Origin-*` isolation headers (they break
#     third-party embeds and SDK flows).
# ---------------------------------------------------------------------------

SECURITY_CSP = "frame-ancestors 'none'"
SECURITY_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURITY_PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
)
SECURITY_HSTS = "max-age=31536000; includeSubDomains"


def _apply_security_headers(response: Response, *, is_production: bool) -> Response:
    """Attach the baseline security headers to an outgoing response.

    ``is_production`` gates HSTS only: sending Strict-Transport-Security from
    a local/dev origin would pin developers' browsers to HTTPS for a year.

    An existing ``Content-Security-Policy`` is never overwritten — a route or
    downstream middleware that sets its own (stricter) policy wins.
    """
    headers = response.headers
    if "Content-Security-Policy" not in headers:
        headers["Content-Security-Policy"] = SECURITY_CSP
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Referrer-Policy"] = SECURITY_REFERRER_POLICY
    headers["Permissions-Policy"] = SECURITY_PERMISSIONS_POLICY
    if is_production:
        headers["Strict-Transport-Security"] = SECURITY_HSTS
    return response


def register_middleware(app: FastAPI) -> None:
    """Register all middleware on the FastAPI app."""

    # ── Error handler ─────────────────────────────────────────────────
    @app.exception_handler(AetherError)
    async def aether_error_handler(request: Request, exc: AetherError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.code.value,
            content=exc.to_dict(),
        )

    @app.exception_handler(Exception)
    async def generic_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error(f"Unhandled exception: {exc}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=problem_dict(
                500,
                "Internal Server Error",
                "Internal server error",
                code="INTERNAL",
                retryable=True,
                request_id=getattr(request.state, "request_id", ""),
            ),
        )

    # ── Request lifecycle middleware ──────────────────────────────────
    @app.middleware("http")
    async def request_lifecycle(request: Request, call_next: Callable) -> Response:
        # --- Correlation ID & tracing ---
        # Canonical inbound header is X-Correlation-ID (what the frontends
        # send); X-Request-ID stays accepted for older clients. One ID per
        # operation — request.state.request_id remains the compat alias.
        req_context = context_from_request(request)
        request_id = req_context.correlation_id
        request.state.request_id = request_id
        request.state.context = req_context
        set_request_context(correlation_id=request_id)

        start = time.perf_counter()
        metrics.increment("http_requests_total", labels={
            "method": request.method, "path": request.url.path,
        })

        # --- Body size check (skip for GET/HEAD/OPTIONS) ---
        if request.method in ("POST", "PUT", "PATCH"):
            content_length = request.headers.get("content-length")
            if content_length:
                try:
                    cl = int(content_length)
                except (ValueError, TypeError):
                    return problem_response(
                        400,
                        "Bad Request",
                        "Invalid Content-Length header",
                        code="INVALID_CONTENT_LENGTH",
                        request_id=request_id,
                    )
                if cl > settings.api.max_request_body_bytes:
                    return problem_response(
                        413,
                        "Payload Too Large",
                        "Request body too large",
                        code="REQUEST_BODY_TOO_LARGE",
                        request_id=request_id,
                        extensions={
                            "max_bytes": settings.api.max_request_body_bytes,
                        },
                    )

        # Headers we accumulate from each enforcement layer to attach on the
        # final response (or the early-exit error response).
        rate_headers: dict[str, str] = {}
        quota_headers: dict[str, str] = {}
        access_tier_header: Optional[str] = None

        # Valid CORS preflights (OPTIONS + Origin + Access-Control-Request-Method)
        # carry no credentials by design and are answered by the inner
        # CORSMiddleware. Route templates never declare OPTIONS, so route-policy
        # matching would 403 every preflight before CORS could reply. Only real
        # preflights bypass; plain OPTIONS requests stay fully enforced, and the
        # actual (non-preflight) request that follows is enforced as usual.
        if (
            request.method == "OPTIONS"
            and "origin" in request.headers
            and "access-control-request-method" in request.headers
        ):
            return await call_next(request)

        # Resolve the matched FastAPI template when available. Starlette sets
        # this before the inner application executes; unit/direct invocation
        # falls back to the literal path and remains fail closed.
        route_template = _matched_route_template(app, request.scope)
        if route_template is None and settings.route_registry.route_registry_enforced:
            from shared.common.common import ForbiddenError
            denial = ForbiddenError("ROUTE_POLICY_UNKNOWN_ROUTE")
            return JSONResponse(status_code=denial.code.value, content=denial.to_dict())
        route_template = route_template or request.url.path
        request.state.access_route_template = route_template

        # Access Kit kernel: a call the CLI or MCP marks as theirs must be one
        # of the kernel's named capabilities, and never an ``act`` capability.
        # (A signed-in user can still call their own API directly; delegated
        # MCP tokens are separately limited to named reads.)
        access_refusal = _access_kit_refusal(request, route_template)
        if access_refusal is not None:
            return JSONResponse(status_code=access_refusal.code.value, content=access_refusal.to_dict())

        # Bind the request for service-layer code that authorizes against the
        # Kyber workforce plane but is not handed a Request (Noesis). The
        # ContextVar is set on this request's own task context, so it is never
        # visible to another request and needs no teardown here.
        from governance.security.request_context import bind_current_request
        bind_current_request(request)

        # Graph reads in this request return agent communication metadata only
        # to a caller holding its permission (set again once authenticated).
        from shared.graph.graph import set_communication_graph_access
        set_communication_graph_access(False)

        from governance.kyber.agent import gate as kyber_gate

        # --- Auth (skip public paths) ---
        if (
            not _is_public_path(route_template)
            and (request.method, route_template) not in kyber_gate.PREAUTH_ROUTES
        ):
            try:
                registry = get_registry()
                # A Kyber session or the platform agent's key is its own
                # credential; neither is an Aether tenant's API key.
                kyber_caller = await kyber_gate.admit(request, route_template)
                context = kyber_caller or await _authenticate_async(
                    request, registry.jwt_handler, registry.api_key_validator
                )
            except AetherError as e:
                return JSONResponse(status_code=e.code.value, content=e.to_dict())
            request.state.tenant = context
            # On Kyber routes a tenant is only ever the one a scope names.
            request.state.tenant_id = (
                None if kyber_caller is not None and "/kyber" in route_template else context.tenant_id
            )
            from shared.agent_communication.contracts import METADATA_PERMISSION
            try:
                set_communication_graph_access(bool(context.has_permission(METADATA_PERMISSION)))
            except Exception:  # noqa: BLE001 - a context that cannot answer is a denial
                set_communication_graph_access(False)
            platform_operator = kyber_caller is not None or await is_platform_operator(
                context.tenant_id
            )
            request.state.platform_operator = platform_operator
            # PR 2 route policy hook (observe by default; enforced mode denies
            # unclassified / Kyber-mismatch / platform-operator routes). Never raises.
            _policy_denial = _evaluate_route_policy(
                request, route_template, context, platform_operator=platform_operator
            )
            if _policy_denial is not None:
                return await _finalize_access_response(request, JSONResponse(
                    status_code=_policy_denial.code.value, content=_policy_denial.to_dict()
                ))
            plan_tier = _resolve_plan_tier(context)
            # Platform operators run Aether; they are not billed customers.
            # They get every service and skip the customer controls below
            # (burst limit, monthly quota/overage metering, ML extraction
            # budget). External tenants are unaffected.
            # The same goes for a worker's per-run pass: its stop checks and
            # reports are Aether's own calls, and a limit reached there would
            # halt the customer's job.
            aether_call = platform_operator or context.credential_class == agent_run_pass.CREDENTIAL_CLASS
            if aether_call:
                plan_tier = PlanTier.OMEGA
            if platform_operator:
                context.plan_tier = PlanTier.OMEGA
                metrics.increment("platform_operator_request_total")
            request.state.plan_tier = plan_tier
            request.state.context = req_context.with_tenant(
                context.tenant_id,
                actor_id=getattr(context, "user_id", None),
                plan_tier=plan_tier.value,
            )
            set_request_context(
                correlation_id=request_id,
                tenant_id=context.tenant_id,
            )

            api_key = (
                request.headers.get("X-API-Key", "")
                or request.headers.get("Authorization", "").replace("Bearer ", "")
            )

            # --- Burst RPM (per-plan, per-tenant) ---
            rl_result = None
            if not aether_call:
                try:
                    rl_result = await registry.rate_limiter.check(
                        context.tenant_id, plan_tier,
                    )
                except (ConnectionError, TimeoutError) as e:
                    logger.warning(f"Burst limiter Redis unreachable: {e}")
                    metrics.increment("redis_fallback", labels={"layer": "burst"})
                    rl_result = None

            if rl_result is not None:
                rate_headers = {
                    "X-RateLimit-Limit": str(rl_result.limit),
                    "X-RateLimit-Remaining": str(max(0, rl_result.remaining)),
                    "X-RateLimit-Reset": str(int(rl_result.reset_at)),
                }
                if not rl_result.allowed:
                    metrics.increment("http_rate_limited")
                    retry_after = (
                        rl_result.retry_after
                        if rl_result.retry_after is not None
                        else max(1, int(rl_result.reset_at - time.time()))
                    )
                    return await _finalize_access_response(request, problem_response(
                        429,
                        "Rate Limit Exceeded",
                        (
                            f"Burst rate limit exceeded. "
                            f"Limit: {rl_result.limit} RPM."
                        ),
                        code="RATE_LIMIT_EXCEEDED",
                        retryable=True,
                        request_id=request_id,
                        extensions={
                            "retry_after_seconds": retry_after,
                            "plan_tier": plan_tier.value,
                            **plan_upgrade_extensions(next_self_serve_plan(plan_tier)),
                        },
                        headers={
                            **rate_headers,
                            "Retry-After": str(retry_after),
                            "X-RateLimit-Remaining": "0",
                        },
                    ))

            # --- Per-credential Access Kit cap (under the tenant burst pool) ---
            if not platform_operator:
                cap_denial = await _access_credential_denial(request, context, registry)
                if cap_denial is not None:
                    metrics.increment("access_credential_rate_limited")
                    return await _finalize_access_response(request, problem_response(
                        429,
                        "Rate Limit Exceeded",
                        f"This credential reached its limit of {cap_denial.limit} requests per minute for this operation.",
                        code="ACCESS_CREDENTIAL_RATE_LIMIT_EXCEEDED",
                        retryable=True,
                        request_id=request_id,
                        extensions={"retry_after_seconds": cap_denial.retry_after},
                        headers={**rate_headers, "Retry-After": str(cap_denial.retry_after)},
                    ))

            # --- Feature Gate (per-plan service access control) ---
            feature_gate = getattr(registry, "feature_gate", None)
            if feature_gate is not None:
                gate_result = feature_gate.check_access(
                    plan_tier, request.url.path,
                )
                if not gate_result.allowed:
                    metrics.increment(
                        "feature_gate_blocked",
                        labels={
                            "plan": plan_tier.value,
                            "service": gate_result.service_name or "unknown",
                        },
                    )
                    min_plan_tier = (
                        gate_result.minimum_plan or PlanTier.DELTA
                    )
                    min_plan = PLAN_CATALOG[min_plan_tier]
                    current_plan = PLAN_CATALOG[plan_tier]
                    return await _finalize_access_response(request, problem_response(
                        403,
                        "Service Not Available On Plan",
                        (
                            f"The {gate_result.service_name} service "
                            f"requires {min_plan.display_name} "
                            f"({min_plan.plan_id}) or higher."
                        ),
                        code="SERVICE_NOT_AVAILABLE",
                        type_slug="entitlement/service-not-available",
                        request_id=request_id,
                        extensions={
                            "current_plan": (
                                f"{current_plan.plan_id}: "
                                f"{current_plan.display_name}"
                            ),
                            "required_plan": (
                                f"{min_plan.plan_id}: {min_plan.display_name}"
                            ),
                            **plan_upgrade_extensions(min_plan_tier),
                            "service": gate_result.service_name,
                            "endpoint": request.url.path,
                        },
                        headers=rate_headers,
                    ))
                access_tier_header = gate_result.access_tier

            # --- Monthly Quota (meters only, never blocks) ---
            quota_engine = None if aether_call else getattr(registry, "quota_engine", None)
            if quota_engine is not None:
                try:
                    quota_result = await quota_engine.check_and_increment(
                        context.tenant_id, plan_tier, request.url.path,
                    )
                    quota_headers = {
                        "X-Quota-Limit": str(quota_result.quota_limit),
                        "X-Quota-Used": str(quota_result.quota_used),
                        "X-Quota-Remaining": str(quota_result.remaining),
                        "X-Quota-Reset": quota_result.reset,
                    }
                    if not quota_result.included:
                        quota_headers["X-Quota-Overage"] = "true"
                        metrics.increment(
                            "overage_request",
                            labels={
                                "plan": plan_tier.value,
                                "service": quota_result.overage_service or "unknown",
                            },
                        )
                    request.state.quota_result = quota_result
                    # Fire threshold notifications (best-effort)
                    notifier = getattr(registry, "quota_notifier", None)
                    if notifier is not None:
                        try:
                            await notifier.check_and_notify(
                                context.tenant_id, plan_tier, quota_result,
                            )
                        except Exception as e:  # pragma: no cover — defensive
                            logger.debug(f"Notifier dispatch error: {e}")
                except (ConnectionError, TimeoutError) as e:
                    logger.warning(f"Quota engine Redis unreachable: {e}")
                    metrics.increment(
                        "redis_fallback", labels={"layer": "quota"},
                    )
                except Exception as e:  # pragma: no cover — defensive
                    logger.warning(f"Quota check error: {e}")

            # --- Extraction defense for protected ML prediction routes ---
            # Mesh preferred; legacy fallback when the mesh is unavailable;
            # fail closed (when required) if neither defense is available.
            if request.url.path.startswith(_PROTECTED_ML_PREFIX) and not platform_operator:
                mode = resolve_extraction_defense_mode()
                request.state.extraction_defense_mode = mode

                if mode in (
                    EXTRACTION_MODE_MESH,
                    EXTRACTION_MODE_MESH_WITH_LEGACY_FALLBACK,
                ):
                    mesh_response = await _run_extraction_mesh(
                        request, api_key, context, request_id
                    )
                    if mesh_response is not None:
                        return await _finalize_access_response(request, mesh_response)
                elif mode == EXTRACTION_MODE_LEGACY:
                    legacy_response = await _apply_legacy_extraction_defense(
                        request, api_key, request_id
                    )
                    if legacy_response is not None:
                        return await _finalize_access_response(request, legacy_response)
                elif mode == EXTRACTION_MODE_FAIL_CLOSED:
                    metrics.increment(
                        "extraction_defense_fail_closed",
                        labels={"path": _PROTECTED_ML_PREFIX},
                    )
                    logger.error(
                        "Extraction defense unavailable for protected ML route "
                        f"{request.url.path} — failing closed (503)"
                    )
                    return await _finalize_access_response(request, problem_response(
                        503,
                        "Extraction Defense Unavailable",
                        "Model protection is required for this route but no "
                        "extraction defense is currently available.",
                        code="EXTRACTION_DEFENSE_UNAVAILABLE",
                        retryable=True,
                        request_id=request_id,
                    ))
                else:  # EXTRACTION_MODE_DISABLED
                    metrics.increment(
                        "extraction_defense_unprotected",
                        labels={"path": _PROTECTED_ML_PREFIX},
                    )
                    logger.warning(
                        "Extraction defense inactive for protected ML route "
                        f"{request.url.path} (mode={mode}); set "
                        "REQUIRE_EXTRACTION_DEFENSE=true to fail closed"
                    )

        # --- Execute request ---
        try:
            await kyber_gate.begin(request)
        except AetherError as e:
            return JSONResponse(status_code=e.code.value, content=e.to_dict())
        try:
            response: Response = await call_next(request)
        except Exception:
            await kyber_gate.finish(request, None)
            raise
        await kyber_gate.finish(request, response.status_code)
        response = await _finalize_access_response(request, response)

        # --- Response headers ---
        elapsed_ms = (time.perf_counter() - start) * 1000
        response.headers[LEGACY_REQUEST_ID_HEADER] = request_id
        response.headers[CORRELATION_HEADER] = request_id
        response.headers["X-Response-Time"] = f"{elapsed_ms:.1f}ms"
        for name, value in rate_headers.items():
            response.headers[name] = value
        for name, value in quota_headers.items():
            response.headers[name] = value
        if access_tier_header:
            response.headers["X-Access-Tier"] = access_tier_header
        _apply_security_headers(response, is_production=settings.is_production)

        metrics.observe("http_request_duration_ms", elapsed_ms, labels={
            "method": request.method, "status": str(response.status_code),
        })

        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code} "
            f"({elapsed_ms:.1f}ms)"
        )

        return response


def _record_extraction_alert(identity: Any, assessment: Any) -> None:
    """Record a model-extraction alert. A lost alert is logged; the request goes on."""
    try:
        from intelligence.intelligence.extraction_intel import record_extraction_alert
        record_extraction_alert(
            actor_id=identity.primary_key,
            risk_score=assessment.score,
            band=assessment.band.value,
            reasons=assessment.reasons,
        )
    except Exception:
        metrics.increment("extraction_alert_lost")
        logger.exception("extraction alert not recorded: band=%s", assessment.band.value)


async def _run_extraction_mesh(
    request: Request,
    api_key: str,
    context: TenantContext,
    request_id: str,
) -> Optional[JSONResponse]:
    """
    Run the Extraction Defense Mesh pipeline.

    Returns a JSONResponse if the request should be blocked, None otherwise.
    Stores extraction context on request.state for downstream use.
    """
    budget_engine, expectation_engine, scorer, policy_engine, attribution = (
        _get_mesh_components()
    )

    if budget_engine is None:
        return None  # Mesh not enabled

    # ── 1. Build identity fabric ─────────────────────────────────────
    from shared.scoring.extraction_models import ExtractionIdentity

    ip_address = request.client.host if request.client else "0.0.0.0"
    ip_prefix = ".".join(ip_address.split(".")[:3]) if "." in ip_address else ip_address
    ua_hash = hashlib.md5(
        request.headers.get("User-Agent", "").encode()
    ).hexdigest()[:12]

    identity = ExtractionIdentity(
        api_key_id=api_key or None,
        tenant_id=context.tenant_id or None,
        user_id=context.user_id or None,
        session_id=request.headers.get("X-Session-ID") or None,
        request_id=request_id,
        source_ip=ip_address,
        ip_prefix=ip_prefix,
        user_agent_hash=ua_hash,
        device_fingerprint=request.headers.get("X-Device-Fingerprint") or None,
        tls_fingerprint=request.headers.get("X-TLS-Fingerprint") or None,
        wallet_id=request.headers.get("X-Wallet-ID") or None,
    )

    # ── 2. Parse request body ────────────────────────────────────────
    features: dict = {}
    body: dict = {}
    batch_size = 1
    model_name = ""
    try:
        body_bytes = await request.body()
        body = json.loads(body_bytes) if body_bytes else {}
        features = body.get("features", {})
        model_name = body.get("model_name", "")
        entities = body.get("entities", [])
        if entities:
            batch_size = len(entities)
            features = entities[0] if entities else {}
    except (json.JSONDecodeError, IndexError, TypeError):
        pass

    endpoint = request.url.path
    is_batch = "batch" in endpoint
    caller_is_service = context.role == Role.SERVICE

    # ── 3. Distributed budget check ──────────────────────────────────
    if budget_engine is not None:
        try:
            await budget_engine.connect()
        except Exception:
            # The engine counts in this process until Redis is back.
            logger.warning("extraction budget store unreachable", exc_info=True)

        budget_result = await budget_engine.check_and_increment(
            identity, model_name, batch_size
        )
        if not budget_result.allowed:
            metrics.increment("extraction_mesh_budget_blocked")
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": 429,
                        "message": f"Extraction budget exceeded: {budget_result.reason}",
                        "request_id": request_id,
                    }
                },
                headers={"Retry-After": str(budget_result.retry_after_seconds)},
            )

    # ── 4. Compute expectation signals ───────────────────────────────
    expectation_result = None
    if expectation_engine is not None:
        expectation_result = await expectation_engine.compute_signals(
            identity=identity,
            model_name=model_name,
            features=features,
            batch_size=batch_size,
            endpoint=endpoint,
        )

    # ── 5. Score extraction risk ─────────────────────────────────────
    assessment = None
    if scorer is not None and expectation_result is not None:
        assessment = scorer.score(
            identity=identity,
            expectation_signals=expectation_result.signals,
            model_name=model_name,
            budget_utilization=0.0,  # Could compute from budget state
        )

    # ── 6. Apply policy ──────────────────────────────────────────────
    policy_decision = None
    if policy_engine is not None and assessment is not None:
        policy_decision = policy_engine.evaluate(
            assessment=assessment,
            model_name=model_name,
            is_batch=is_batch,
            caller_is_service=caller_is_service,
        )

        # Handle deny actions
        if policy_decision.action == "deny":
            metrics.increment("extraction_mesh_policy_denied")

            _record_extraction_alert(identity, assessment)

            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": 403,
                        "message": "Request denied by security policy",
                        "request_id": request_id,
                    }
                },
            )

        # Record alerts for orange/red bands
        if policy_decision.should_alert:
            _record_extraction_alert(identity, assessment)

    # ── 7. Record lineage ────────────────────────────────────────────
    if attribution is not None and assessment is not None:
        from intelligence.expectations.extraction_expectations import _feature_hash
        attribution.record_lineage(
            identity=identity,
            model_name=model_name,
            feature_hash=_feature_hash(features),
            response_value="pending",
            risk_score=assessment.score,
            policy_action=policy_decision.action if policy_decision else "allow",
        )

    # ── 8. Store context for downstream use ──────────────────────────
    request.state.extraction_identity = identity
    request.state.extraction_risk = assessment.score if assessment else 0.0
    request.state.extraction_band = assessment.band.value if assessment else "green"
    request.state.extraction_policy = policy_decision
    request.state.extraction_disclosure = (
        policy_decision.disclosure if policy_decision else None
    )

    metrics.increment("extraction_mesh_processed")
    return None  # Request allowed to proceed


def _declared_target_tenant(path: str, request: Request, pol) -> Optional[str]:
    """The tenant a declared Kyber route targets, read from its path template."""
    try:
        from governance.security.route_registry import (
            declaration_path_params,
            match_declaration,
        )
    except Exception:
        return None
    method = getattr(request, "method", "GET")
    decl = match_declaration(path, method)
    if decl is None:
        return None
    concrete = getattr(getattr(request, "url", None), "path", None) or path
    params = declaration_path_params(decl.template, concrete)
    for key in ("tenant_id", "tenant_id_param", "tenantId"):
        if params.get(key):
            return params[key]
    return None


def _evaluate_kyber_capability(request: Request, path: str, pol) -> Optional[AetherError]:
    """Enforce a route's DECLARED Kyber capability at the authorization boundary.

    Runs only for routes carrying a schema-v3 declaration and only while
    ``KYBER_BACKEND_AUTHZ_ENFORCED`` is on — that flag is the rollback lever for
    the whole capability plane. Within it, denial vs. observe follows the same
    ``route_registry_enforced`` switch every other route-policy check uses.

    Denies when the workforce context is unresolvable, when the principal lacks
    the declared capability, when the declared action class exceeds the
    principal's ceiling, or when a tenant-scoped capability has no matching
    active scope.
    """
    capability = getattr(pol, "required_capability", None)
    if not capability:
        return None
    kw = getattr(settings, "kyber_workforce", None)
    if kw is None or not kw.backend_authz_enforced:
        return None

    rr = settings.route_registry
    from shared.common.common import ForbiddenError

    def _fail(reason: str) -> Optional[AetherError]:
        if rr.route_registry_enforced:
            return ForbiddenError("ROUTE_POLICY_KYBER_CAPABILITY_REQUIRED")
        logger.warning(
            f"route policy: kyber capability {capability} not satisfied on {path} ({reason})"
        )
        try:
            metrics.increment(
                "route_policy_kyber_capability_observed",
                labels={"capability": capability, "reason": reason},
            )
        except Exception:
            pass
        return None

    from governance.security.request_context import (
        context_has_capability,
        context_has_tenant_scope,
        context_is_stepped_up,
        context_max_action_class,
        context_max_disclosure,
        kyber_access_context,
    )

    ctx = kyber_access_context(request)
    if ctx is None:
        return _fail("no_workforce_context")
    if not context_has_capability(ctx, capability):
        return _fail("capability_missing")
    if int(getattr(pol, "action_class", 0) or 0) > context_max_action_class(ctx):
        return _fail("action_class_exceeded")

    try:
        from governance.kyber.access.capabilities import get_capability
        declared = get_capability(capability)
    except Exception:
        declared = None
    opening_scope = (request.method, path) == ("POST", "/v1/kyber/scopes")
    if declared is not None and declared.tenant_scoped and not opening_scope:
        # Opening a scope cannot require one; its own dependency still checks
        # the capability. When the route names a tenant the scope must match it; otherwise the
        # boundary can only require that SOME scope is active and leaves the
        # precise target to the route's own Kyber dependency, which knows the
        # resource the identifier belongs to.
        target = _declared_target_tenant(path, request, pol)
        if not context_has_tenant_scope(ctx, target):
            return _fail("tenant_scope_missing")

    # ── Declared minimum disclosure ──────────────────────────────────────────
    #
    # Until this existed, `minimum_disclosure` was set on every schema-v3
    # RoutePolicy and read by nothing: a `disclosure: D4` declaration was a
    # policy record with no enforcement behind it, which is the same
    # declared-but-inert shape as a retention class the sweeper ignores.
    #
    # Two things follow from a declaration. The principal's ceiling must reach
    # the level the route discloses, and a route disclosing record-level
    # evidence (D4+) requires a live step-up elevation — which is what makes
    # `STEP_UP_REQUIRED_FROM` mean anything at the boundary rather than only
    # for routes that happen to pass `disclosure=` to their own dependency.
    declared_disclosure = getattr(pol, "minimum_disclosure", None)
    if declared_disclosure:
        try:
            from governance.kyber.access.disclosure import DisclosureLevel, requires_step_up

            required = DisclosureLevel.parse(declared_disclosure)
        except Exception:
            # An unparseable declaration is a registry defect, not a licence to
            # skip the check.
            return _fail("disclosure_unparseable")
        if int(required) > context_max_disclosure(ctx):
            return _fail("disclosure_exceeded")
        if requires_step_up(required) and not context_is_stepped_up(ctx):
            denial = _fail("step_up_required")
            # Everything else is in order, so say what the operator can do about it.
            return denial and ForbiddenError("A fresh step-up is required for this change",
                                             details={"denial_reason": "step_up_required"})
    return None


# Journey handoff is the one SDK surface beyond ingestion that an ingest-only
# credential may call: the source and destination SDKs issue and redeem a token
# with the same site-bound key they ingest with. Exact paths only. The tenant
# read under /sdk/journey-handoff/journeys/{id} is deliberately NOT here, so a
# publishable key (which ships in page HTML) can never read handoff records.
_SDK_HANDOFF_PATHS = frozenset({"/sdk/journey-handoff", "/sdk/journey-handoff/redeem"})
# Mobile app attestation is called by the native SDKs with the same ingest
# credential they send events with: issue a challenge, then verify it. Exact
# paths only; neither route reads tenant records.
_SDK_DEVICE_INTEGRITY_PATHS = frozenset(
    {"/sdk/device-integrity/challenge", "/sdk/device-integrity/verify"}
)

# SDK-facing POSTs a native app makes beside its batches, admitted for a
# site-bound publishable key so iOS, Android and React Native can ship one
# instead of a secret key. Each is safe for a publicly readable credential:
#   * the SDK health heartbeat writes the SDK's own diagnostics and returns
#     nothing tenant-wide;
#   * deferred attribution resolve consumes a handoff only for the exact secret
#     identifier the app presents, and answers unmatched, expired and consumed
#     handoffs identically, so it is no oracle;
#   * Apple Ads resolve exchanges a token only the device's AdServices issues.
#   * the consent receipt POST records the visitor's own receipt (the SDK's
#     recordReceipt); the consent route refuses any receipt from a publishable
#     key that names an identified subject, so a lifted key can only speak for
#     a device's anonymous id, never grant consent for a person.
# Consent reads and identity lookups stay off this list: they read compliance
# and identity state, which a key anyone can lift out of an app binary must not.
# The SDK manifest is public-safe configuration (see the site check below), and
# every SDK reads it on start. A publishable key may GET it and nothing else
# under /v1/config.
_PUBLISHABLE_MANIFEST_PATH = "/v1/config/sdk/manifest"

_PUBLISHABLE_SDK_POST_PATHS = frozenset({
    "/v1/diagnostics/sdk/heartbeat",
    # Device-scoped receipts only (enforced by the consent route); the site
    # binding above still applies.
    "/v1/consent/records",
    "/v1/attribution/deferred/resolve",
    "/v1/attribution/apple-ads/resolve",
})


def _is_publishable_manifest_read(request, path: str, credential_class: str) -> bool:
    return (
        credential_class == CREDENTIAL_CLASS_PUBLISHABLE
        and path == _PUBLISHABLE_MANIFEST_PATH
        and getattr(request, "method", "GET").upper() == "GET"
    )


def _is_worker_only_key(context: Any) -> bool:
    """Whether this credential was issued to an agent worker and nothing more."""
    return (
        set(getattr(context, "permissions", None) or ()) == {_AGENT_WORKER_PERMISSION}
        and getattr(context, "role", None) != Role.ADMIN
    )


def _evaluate_route_policy(
    request: Request, path: str, context, *, platform_operator: bool = False
) -> Optional[AetherError]:
    """Apply the canonical route policy and return a stable denial.

    ``platform_operator`` is the caller's ``is_platform_operator`` result,
    resolved by the async middleware before this synchronous check. Only an
    admin of that tenant passes a platform-operator route.

    In enforced mode any evaluator error is itself denied.  This deliberately
    avoids the old fail-open exception handler.  Local observe mode retains
    diagnostics without blocking development.
    """
    rr = getattr(settings, "route_registry", None)
    try:
        if rr is None or not rr.policy_enforcement_enabled:
            return None
        from governance.security.route_registry import classify
        from shared.common.common import ForbiddenError

        worker_route = (getattr(request, "method", "GET").upper(), path) in _AGENT_WORKER_ROUTES
        if not worker_route and _is_worker_only_key(context):
            return ForbiddenError("ROUTE_POLICY_AGENT_WORKER_SCOPE")

        pol = classify(path, getattr(request, "method", None))
        if pol is None:
            if rr.route_registry_enforced:
                return ForbiddenError("ROUTE_POLICY_UNCLASSIFIED")
            logger.warning(f"route policy: unclassified route {path}")
            try:
                metrics.increment("route_policy_unclassified")
            except Exception:
                pass
            return None

        # Founding-tenant release surface: domains the release manifest
        # excludes are not part of the release. The exclusion set is lazily
        # loaded and empty for every profile other than the manifest's own,
        # so this is a cached frozenset lookup outside that profile.
        from governance.security.route_registry import founding_domain_excluded
        if founding_domain_excluded(
            pol.domain, settings.runtime.deployment_profile
        ):
            return ForbiddenError("ROUTE_POLICY_DOMAIN_EXCLUDED")

        if pol.kyber_operator_required:
            from governance.security.request_context import is_kyber_operator
            if not is_kyber_operator(context, request=request):
                if rr.route_registry_enforced:
                    return ForbiddenError(
                        "ROUTE_POLICY_KYBER_OPERATOR_REQUIRED"
                    )
                logger.warning(f"route policy: non-operator on kyber route {path}")
                try:
                    metrics.increment("route_policy_kyber_observed")
                except Exception:
                    pass

            # Declared capability enforcement (route registry schema v3). This
            # is what carries capability-level authority to the ~158 existing
            # `require_kyber_operator` call sites without editing them.
            denial = _evaluate_kyber_capability(request, path, pol)
            if denial is not None:
                return denial
        if pol.platform_operator_required:
            from governance.security.request_context import (
                is_kyber_operator,
                is_platform_operator_admin,
            )
            if not (
                is_platform_operator_admin(context, platform_operator)
                or is_kyber_operator(context, request=request)
            ):
                if rr.route_registry_enforced:
                    return ForbiddenError("ROUTE_POLICY_PLATFORM_OPERATOR_REQUIRED")
                logger.warning(f"route policy: non-operator on platform route {path}")
                try:
                    metrics.increment("route_policy_platform_operator_observed")
                except Exception:
                    pass
        if context is None:
            if pol.requires_auth:
                return ForbiddenError("ROUTE_POLICY_AUTH_REQUIRED")
            return None

        # State is rehydrated by the trust-plane validators on each request.
        state_checks = (
            ("tenant_status", "ROUTE_POLICY_TENANT_INACTIVE"),
            ("organization_status", "ROUTE_POLICY_ORGANIZATION_INACTIVE"),
            ("membership_status", "ROUTE_POLICY_MEMBERSHIP_INACTIVE"),
            ("credential_status", "ROUTE_POLICY_CREDENTIAL_INACTIVE"),
        )
        for attr, reason in state_checks:
            if getattr(context, attr, "active") != "active":
                return ForbiddenError(reason)

        credential_class = getattr(context, "credential_class", "legacy")
        if credential_class in ("public_ingest_identifier", CREDENTIAL_CLASS_PUBLISHABLE):
            publishable_sdk_post = (
                credential_class == CREDENTIAL_CLASS_PUBLISHABLE
                and path in _PUBLISHABLE_SDK_POST_PATHS
                and getattr(request, "method", "GET").upper() == "POST"
            )
            if (
                path not in ("/v1/batch", "/v1/track")
                and not path.startswith("/v1/ingest")
                and path not in _SDK_HANDOFF_PATHS
                and not publishable_sdk_post
                and not _is_publishable_manifest_read(request, path, credential_class)
                and path not in _SDK_DEVICE_INTEGRITY_PATHS
            ):
                return ForbiddenError("ROUTE_POLICY_INGEST_IDENTIFIER_SCOPE")
        if credential_class == CREDENTIAL_CLASS_PUBLISHABLE:
            # A publishable key ships in public HTML, so it is confined above to
            # ingestion and additionally bound to the sites it was issued for.
            # Without this, a key copied off one customer's page could be
            # replayed to write events attributed to another of the tenant's
            # sites.
            #
            # The site must be DECLARED, and a request that declares none is
            # refused rather than admitted. An optional check is not a check:
            # the caller chooses whether to send the header, so treating its
            # absence as "not applicable" would let anyone holding a copied key
            # write for every site the tenant owns by simply omitting it. The
            # SDK sends the site on every batch (core/event-queue.ts) and the
            # loader sends it on install signals (loader/heartbeat.ts), so the
            # header is present on all legitimate traffic from this class.
            #
            # Except: the SDK manifest endpoint is safe for publishable keys —
            # it returns only public-safe configuration (schema version, feature
            # flags, endpoints, rollout). It carries no tenant secret, no private
            # key, no internal route, no admin feature, no billing or provider
            # credential, no graph or user data. Grant it to publishable keys so
            # the SDK can fetch its manifest without falling back to local defaults.
            if not path.startswith("/v1/config/sdk/manifest"):
                bound_sites = getattr(context, "site_ids", None)
                if not bound_sites:
                    # The mint path refuses to issue an unbound publishable key, so
                    # reaching here means the binding was lost in transit — a cache
                    # entry written without it, or a record edited out of band.
                    # That is a reason to fail closed, not to grant tenant-wide
                    # reach to a credential the public can read.
                    return ForbiddenError("ROUTE_POLICY_SITE_UNBOUND")
                declared_site = getattr(request, "headers", {}).get("X-Aether-Site")
                if not declared_site:
                    return ForbiddenError("ROUTE_POLICY_SITE_UNDECLARED")
                if declared_site not in bound_sites:
                    return ForbiddenError("ROUTE_POLICY_SITE_MISMATCH")
        if credential_class == "service_credential" and not context.permissions:
            return ForbiddenError("ROUTE_POLICY_SERVICE_SCOPE_REQUIRED")

        requested_tenant = getattr(request, "headers", {}).get("X-Tenant-ID")
        if requested_tenant and requested_tenant != context.tenant_id:
            return ForbiddenError("ROUTE_POLICY_TENANT_MISMATCH")

        method = getattr(request, "method", "GET").upper()
        if worker_route and context.has_permission(_AGENT_WORKER_PERMISSION):
            pass
        elif method in {"POST", "PUT", "PATCH", "DELETE"}:
            if (method, path) in _READ_SEMANTIC_POST_ROUTES:
                permission = "read"
            elif (
                (method, path) in _SELF_SECURITY_ROUTES
                and credential_class == "human_session"
                and getattr(context, "user_id", None)
            ):
                permission = "read"
            elif path in ("/v1/batch", "/v1/track") or path.startswith("/v1/ingest"):
                permission = "ingest"
            else:
                permission = "write"
            if not context.has_permission(permission):
                return ForbiddenError("ROUTE_POLICY_PERMISSION_REQUIRED")
        elif (
            pol.tenant_scoped
            and credential_class != "legacy"
            and not context.has_permission("read")
            # A publishable key carries ingest authority only, yet must read
            # the public-safe SDK manifest; that one GET is admitted above.
            and not _is_publishable_manifest_read(request, path, credential_class)
        ):
            return ForbiddenError("ROUTE_POLICY_PERMISSION_REQUIRED")

        if pol.audit_required:
            logger.info(
                "route_policy_decision",
                extra={
                    "route_template": path,
                    "method": method,
                    "tenant_id": context.tenant_id,
                    "actor_id": context.user_id or "machine",
                    "credential_class": credential_class,
                    "decision": "allow",
                    "request_id": getattr(request.state, "request_id", ""),
                },
            )
        return None
    except Exception as e:
        logger.error(f"route policy evaluation error on {path}: {type(e).__name__}")
        if rr is not None and rr.route_registry_enforced:
            from shared.common.common import ForbiddenError
            return ForbiddenError("ROUTE_POLICY_EVALUATION_FAILED")
        return None


def prepare_routes(app: FastAPI) -> None:
    """Build every route now, before the server takes traffic.

    FastAPI builds an included router's routes the first time a request is
    matched against them. With about 1,500 routes that blocked every caller for
    over half a second after each start. A path nothing matches visits them all.
    """
    _matched_route_template(app, {
        "type": "http", "method": "GET", "path": "/-/prepare", "root_path": "", "headers": [], "path_params": {},
    })


def _matched_route_template(app: FastAPI, scope: dict) -> Optional[str]:
    """Match a request scope to its mounted template before dispatch.

    Middleware runs outside Starlette's router, so ``scope['route']`` is not
    reliably populated yet.  Matching here ensures literal tenant/entity IDs
    never become authorization inputs.  Recent FastAPI versions defer
    ``include_router`` registrations behind ``_IncludedRouter`` wrappers;
    those wrappers report ``Match.FULL`` themselves but have no path.  Never
    treat that wrapper match as the route: resolve its effective leaf
    contexts first, otherwise enforced deployments fail-closed with
    ``ROUTE_POLICY_UNKNOWN_ROUTE`` for every request, including public health
    probes.
    """
    from starlette.routing import Match

    existing = scope.get("route")

    existing_path = getattr(existing, "path", None)
    if isinstance(existing_path, str):
        return existing_path

    def match_routes(routes, prefix: str = "") -> Optional[str]:
        for route in routes:
            # FastAPI 0.141+ keeps included routers as lazy wrappers.  Their
            # effective contexts carry the fully prefixed leaf path and the
            # correct method/path matcher.
            effective_contexts = getattr(route, "effective_route_contexts", None)
            if callable(effective_contexts):
                try:
                    contexts = effective_contexts()
                except (AttributeError, KeyError, TypeError, ValueError):
                    contexts = ()
                for context in contexts:
                    try:
                        match, _ = context.matches(scope)
                    except (AttributeError, KeyError, TypeError, ValueError):
                        continue
                    if match is Match.FULL:
                        path = getattr(context, "path", None)
                        if isinstance(path, str) and path:
                            return path
                continue

            try:
                match, _ = route.matches(scope)
            except (AttributeError, KeyError, TypeError, ValueError):
                match = Match.NONE
            if match is Match.FULL:
                path = getattr(route, "path", None)
                if isinstance(path, str):
                    return prefix + path

            # Compatibility for framework versions that expose nested routers
            # without effective_route_contexts().
            original_router = getattr(route, "original_router", None)
            if original_router is not None:
                context = getattr(route, "include_context", None)
                nested_prefix = prefix + (getattr(context, "prefix", "") or "")
                found = match_routes(
                    getattr(original_router, "routes", ()) or (), nested_prefix
                )
                if found is not None:
                    return found

            nested_routes = getattr(route, "routes", None)
            if nested_routes:
                found = match_routes(nested_routes, prefix + (getattr(route, "path", "") or ""))
                if found is not None:
                    return found

        return None

    matched = match_routes(getattr(app, "routes", ()) or ())
    if matched is not None:
        return matched
    return None


def _remember_credential(request: Any, credential: str) -> None:
    """Note which credential the authenticator validated, for per-credential caps."""
    state = getattr(request, "state", None)
    if state is not None:
        state.validated_credential = credential


async def _authenticate_async(
    request: Request,
    jwt_handler: JWTHandler,
    api_key_validator: APIKeyValidator,
) -> TenantContext:
    """Resolve a request principal.

    Order: X-API-Key → trust-plane credentials (session cookie / X-Session-Token,
    public ingest identifier, service credential) → Bearer (API key, then session
    token, then JWT). The trust-plane resolution is purely additive and gated on
    the trust-plane flags, so API-key and JWT callers are unaffected.
    """
    api_key = request.headers.get("X-API-Key")
    if api_key:
        ctx = await api_key_validator.validate_async(api_key)
        _remember_credential(request, api_key)
        return ctx

    # Additive: trust-plane credential classes (sessions / ingest / service).
    # ``_resolve_trust_plane_context`` records the credential it validated.
    trust_ctx = await _resolve_trust_plane_context(request)
    if trust_ctx is not None:
        return trust_ctx

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
        if token.startswith(agent_run_pass.PREFIX):
            ctx = _resolve_agent_run_pass(request, token)
            _remember_credential(request, token)
            return ctx
        if request.headers.get("x-aether-access-surface") == "mcp_http" and token.count(".") == 2:
            from shared.auth.mcp_service_assertion import verify_mcp_service_assertion

            if not verify_mcp_service_assertion(request, token):
                raise UnauthorizedError("MCP service assertion is invalid")
            route = getattr(request.state, "access_route_template", request.url.path)
            method = request.method.upper()
            if (
                method not in {"GET", "POST"}
                or route not in _MCP_OAUTH_READ_ROUTES
                or (method == "POST" and (method, route) not in _READ_SEMANTIC_POST_ROUTES)
            ):
                raise UnauthorizedError("MCP OAuth token is not valid for this route")
            ctx = await _resolve_mcp_oauth_token(token)
            _remember_credential(request, token)
            return ctx
        if _token_declares_mcp_audience(token):
            raise UnauthorizedError("MCP OAuth token requires the hosted MCP service")
        # Try API key first (SDK pattern); fall back to JWT (SSO/user pattern)
        outage: Optional[Exception] = None
        try:
            ctx = await api_key_validator.validate_async(token)
            _remember_credential(request, token)
            return ctx
        except (UnauthorizedError, ForbiddenError):
            pass
        except Exception as exc:
            outage = exc
        # A session token may also arrive via Bearer.
        try:
            sess_ctx = await _resolve_session_token(token)
        except ServiceUnavailableError as exc:
            sess_ctx, outage = None, exc
        if sess_ctx is not None:
            _remember_credential(request, token)
            return sess_ctx
        try:
            payload = jwt_handler.decode(token)
        except UnauthorizedError:
            # Not a JWT, and the stores that could know it did not answer.
            if outage is not None:
                raise _credential_store_down(outage) from outage
            raise
        ctx = jwt_handler.extract_context(payload)
        _remember_credential(request, token)
        return ctx

    raise UnauthorizedError("Missing API key or Bearer token")


def _resolve_agent_run_pass(request: Request, token: str) -> TenantContext:
    """Admit an agent worker's per-run pass to that run's own worker routes."""
    tenant_id, run_id = agent_run_pass.verify(token)
    route = getattr(request.state, "access_route_template", "")
    if (
        (request.method.upper(), route) not in _AGENT_WORKER_ROUTES
        or request.scope["path"] != route.replace("{run_id}", run_id)
    ):
        raise ForbiddenError("Agent run pass is not valid for this route")
    return TenantContext(
        tenant_id=tenant_id,
        permissions=[_AGENT_WORKER_PERMISSION],
        credential_class=agent_run_pass.CREDENTIAL_CLASS,
    )


async def _resolve_mcp_oauth_token(token: str) -> TenantContext:
    """Bind Auth0's delegated MCP token to durable Aether membership.

    No tenant is created or selected from token claims. Revocation, role and
    permission changes in Aether take effect on the next API request.
    """
    from shared.auth.auth0_validator import McpOAuthScopeError, validate_mcp_oauth_token
    from repositories.repos import AdminRepository, UserRepository

    try:
        claims = await validate_mcp_oauth_token(token)
        user = await UserRepository().find_by_auth0_sub(claims["sub"])
        if not user or user.get("status") != "active" or user.get("membership_status") != "active":
            raise UnauthorizedError("MCP OAuth principal is not an active member")
        tenant_id = user.get("tenant_id")
        tenant = await AdminRepository().find_by_id(tenant_id) if tenant_id else None
        if not tenant or tenant.get("status") not in {"active", "active_limited"}:
            raise UnauthorizedError("MCP OAuth tenant is not active")
        permissions = user.get("permissions")
        if not isinstance(permissions, list):
            permissions = []
        if "read" not in permissions and user.get("role") != "admin":
            raise UnauthorizedError("MCP OAuth member has no read permission")
        plan_tier = PlanTier(tenant.get("plan_tier") or tenant.get("plan"))
    except McpOAuthScopeError as exc:
        raise McpReadScopeDeniedError("MCP OAuth read scope is missing") from exc
    except (UnauthorizedError, ForbiddenError):
        raise
    except Exception as exc:
        logger.warning("MCP OAuth authority resolution failed (%s)", type(exc).__name__)
        raise UnauthorizedError("MCP OAuth credential is invalid") from exc
    return TenantContext(
        tenant_id=tenant_id,
        user_id=user.get("user_id") or user.get("id"),
        role=Role.VIEWER,
        plan_tier=plan_tier,
        permissions=["read"],
        credential_class="mcp_oauth",
        credential_status="active",
        tenant_status=str(tenant["status"]),
        organization_id=user.get("organization_id") or tenant.get("organization_id"),
        organization_status=str(user.get("organization_status", "active")),
        membership_status="active",
    )


async def _resolve_trust_plane_context(request: Request) -> Optional[TenantContext]:
    """Resolve a session cookie / header, public ingest identifier, or service
    credential into a TenantContext. Returns None when nothing matches or the
    relevant trust-plane flag is off. Never raises — falls through to legacy."""
    try:
        from config.settings import settings as _settings
        tp = _settings.trust_plane
    except Exception:
        return None

    headers = request.headers
    cookies = getattr(request, "cookies", {}) or {}

    if getattr(tp, "human_sessions_enabled", False):
        token = cookies.get("aether_session") or headers.get("X-Session-Token")
        if token:
            ctx = await _resolve_session_token(token)
            if ctx is not None:
                _remember_credential(request, token)
                return ctx

    if getattr(tp, "public_ingest_identifier_enabled", False):
        ident = headers.get("X-Ingest-Key")
        if ident:
            ctx = await _resolve_public_ingest(ident)
            if ctx is not None:
                _remember_credential(request, ident)
                return ctx

    if getattr(tp, "service_credentials_enabled", False):
        cred = headers.get("X-Service-Credential")
        if cred:
            ctx = await _resolve_service_credential(cred)
            if ctx is not None:
                _remember_credential(request, cred)
                return ctx

    return None


async def _current_tenant_status(rec: dict) -> str:
    """Authoritative tenant status for a trust-plane credential record.

    A credential-carried ``tenant_status`` is used only as the fresh fast-path
    (the issuing service stamped it at validation time). When the record does
    not carry one — session/service-credential/public-ingest records do not —
    the durable tenant record (the same row ``deactivate_tenant`` flips to
    ``inactive``) is authoritative. Anything unresolvable fails closed as
    ``inactive`` so a deactivated or deleted tenant's surviving credentials
    never keep working.
    """
    carried = rec.get("tenant_status")
    if carried is not None:
        return str(carried)
    tenant_id = rec.get("tenant_id") or ""
    if not tenant_id:
        return "inactive"
    try:
        from repositories.repos import AdminRepository
        tenant = await AdminRepository().find_by_id(tenant_id)
    except Exception as e:
        logger.warning(
            "tenant status lookup failed for %s (%s) — failing closed",
            tenant_id, type(e).__name__,
        )
        return "inactive"
    if not tenant:
        return "inactive"
    return str(tenant.get("status", "inactive"))


def _credential_store_down(exc: Exception) -> ServiceUnavailableError:
    """Still no access, but told apart from a bad credential: a 401 signs people out."""
    logger.warning("credential store unreadable (%s)", type(exc).__name__)
    return ServiceUnavailableError("Sign-in check")


async def _resolve_session_token(token: str) -> Optional[TenantContext]:
    from tenancy.auth.sessions import session_service
    from tenancy.auth.sessions.service import SessionValidationError
    try:
        rec = await session_service.validate_session(token)
    except SessionValidationError:
        return None
    except Exception as exc:
        raise _credential_store_down(exc) from exc
    # The opaque session identifies the principal, but mutable authorization
    # comes from durable tenant/user records on every request.  A role or plan
    # captured when the session was issued would remain valid after downgrade,
    # suspension, or permission removal.
    tenant_record: dict = {}
    user_record: dict = {}
    try:
        from repositories.repos import AdminRepository, UserRepository
        tenant_record = await AdminRepository().find_by_id(rec.get("tenant_id", "")) or {}
        principal_id = rec.get("principal_id")
        if principal_id:
            user_record = await UserRepository().find_by_id(principal_id) or {}
    except Exception as e:
        raise _credential_store_down(e) from e

    try:
        plan_tier = PlanTier(tenant_record.get("plan_tier") or tenant_record.get("plan"))
    except (TypeError, ValueError):
        # Unknown/missing plan evidence is not silently promoted or defaulted,
        # except for a platform operator tenant, which is never plan-limited.
        if not await is_platform_operator(rec.get("tenant_id")):
            return None
        plan_tier = PlanTier.OMEGA
    try:
        role = Role(user_record.get("role", Role.VIEWER.value))
    except ValueError:
        role = Role.VIEWER
    permissions = user_record.get("permissions")
    if not isinstance(permissions, list):
        permissions = []

    return TenantContext(
        tenant_id=rec.get("tenant_id", ""),
        user_id=rec.get("principal_id"),
        role=role,
        plan_tier=plan_tier,
        permissions=[str(permission) for permission in permissions],
        credential_class=rec.get("credential_class", "human_session"),
        credential_status=rec.get("status", "inactive"),
        tenant_status=str(tenant_record.get("status", "inactive")),
        organization_id=user_record.get("organization_id") or tenant_record.get("organization_id"),
        organization_status=str(user_record.get("organization_status", "active")),
        membership_status=str(user_record.get("membership_status", user_record.get("status", "inactive"))),
    )


async def _resolve_public_ingest(identifier: str) -> Optional[TenantContext]:
    from tenancy.auth.sessions import public_ingest_service
    from tenancy.auth.sessions.service import SessionValidationError
    try:
        rec = await public_ingest_service.validate_identifier(identifier)
    except SessionValidationError:
        return None
    except Exception as exc:
        raise _credential_store_down(exc) from exc
    # Ingest-only: viewer role, ingest permission only — cannot read analytics
    # or call admin routes.
    return TenantContext(
        tenant_id=rec.get("tenant_id", ""),
        role=Role.VIEWER,
        permissions=["ingest"],
        credential_class=rec.get("credential_class", "public_ingest_identifier"),
        credential_status=rec.get("status", "inactive"),
        tenant_status=await _current_tenant_status(rec),
    )


async def _resolve_service_credential(cred: str) -> Optional[TenantContext]:
    from tenancy.auth.sessions import service_credential_service
    from tenancy.auth.sessions.service import SessionValidationError
    try:
        rec = await service_credential_service.validate_credential(cred)
    except SessionValidationError:
        return None
    except Exception as exc:
        raise _credential_store_down(exc) from exc
    return TenantContext(
        tenant_id=rec.get("tenant_id", ""),
        role=Role.EDITOR,
        permissions=list(rec.get("permissions", [])),
        credential_class=rec.get("credential_class", "service_credential"),
        credential_status=rec.get("status", "inactive"),
        tenant_status=await _current_tenant_status(rec),
        organization_id=rec.get("organization_id"),
        organization_status=rec.get("organization_status", "active"),
    )
