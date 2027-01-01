"""Request-time authorization for the governed Experience 360 frame API.

The evaluator adapts the existing central AccessControlService to the frame
runtime. Every slot is checked against every governed authority domain named by
its catalog contract; an unclassified authority fails closed. This is access
authorization, not a substitute for consent, source authority, or field-level
redaction decisions made by canonical domain services.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import Request

from governance.security.access_control import access_control
from governance.security.request_context import tenant_actor
from shared.intelligence_projections.contracts import (
    Experience360FrameRequest,
    Experience360PolicyDisposition,
    Experience360PolicyEvaluation,
)
from shared.intelligence_projections.generated_registry import (
    PRODUCT_360_SURFACE_DEFINITIONS,
)

#: (surface, subject kind) pairs whose frames may attach agent-to-agent communication.
AGENT_COMMUNICATION_READ_SCOPES = frozenset({
    ("agent360", "agent"), ("execution360", "execution"), ("execution360", "workflow_run"),
    ("communications360", "agent"), ("communications360", "message"),
})

#: (surface, subject kind) pairs whose frames may attach work evidence (WO-17).
WORK_EVIDENCE_READ_SCOPES = frozenset({
    ("agent360", "agent"), ("execution360", "execution"), ("execution360", "workflow_run"),
})


# Authority references are intentionally mapped in code rather than guessed
# from caller-controlled purpose strings. A new catalog reference must receive
# an explicit authorization domain before its content can be read.
AUTHORITY_DOMAIN_BY_REF: dict[str, str] = {
    "account_subscription_contracts": "billing",
    "actions": "actions",
    "agent_access": "governance",
    "agent_entities": "profile",
    "agent_entity": "profile",
    "agent_executions": "actions",
    "ai_execution_facts": "actions",
    "analytics_events": "profile",
    "attribution_runs": "outcomes",
    "attribution_credits": "outcomes",
    "authenticated_tenant_permission": "governance",
    "behavioral_signals": "data_quality",
    "bronze_sdk_events": "data_exchange",
    "campaign_facts": "outcomes",
    "campaign_population_link_events": "outcomes",
    "campaign_touchpoints": "outcomes",
    "canonical_activity": "graph",
    "canonical_conversions": "outcomes",
    "cohort_membership": "profile",
    "cluster_definitions": "profile",
    "cluster_membership": "profile",
    "commerce": "billing",
    "commerce_intent_authority": "billing",
    "commerce_order_payment_ledger": "billing",
    "commerce_product_offer_graph": "billing",
    "communication": "integrations",
    "communication_facts": "integrations",
    "context_capsules": "graph",
    "computation": "graph",
    "consent_policy_decisions": "governance",
    "currency_value_normalization": "billing",
    "delegations": "governance",
    "economic_facts": "billing",
    "entity_graph": "graph",
    "entity_identity": "profile",
    "entity_registry": "profile",
    "entity_wallets": "profile",
    "entities": "profile",
    "episode_facts": "graph",
    "episode_journey_authority_records": "graph",
    "events": "graph",
    "evidence": "data_exchange",
    "execution_facts": "actions",
    "flow_trace_paths": "actions",
    "flow_traces": "actions",
    "fraud_synthesis": "security",
    "geo_observations": "profile",
    "geo_temporal_timezone_assertions": "profile",
    "gold_temporal_heatmap": "graph",
    "graph": "graph",
    "graph_edges": "graph",
    "graph_motifs": "graph",
    "identity": "profile",
    "identity_clusters_v2": "profile",
    "identity_source_identities": "profile",
    "influence_propagation": "graph",
    "ingestion_health": "data_quality",
    "journeys": "graph",
    "journey_steps": "graph",
    "locations": "profile",
    "measurement_contract": "outcomes",
    "model_governance": "governance",
    "model_artifact_registry": "governance",
    "observations": "graph",
    "outcome_facts": "outcomes",
    "payments": "billing",
    "population_definitions": "profile",
    "profile_prediction_outputs": "profile",
    "provider_connections": "integrations",
    "provider_registry": "integrations",
    "relationship_facts": "graph",
    "relationship_fidelity": "graph",
    "relationship_predicate_registry": "graph",
    "resources": "actions",
    "revenue_adjustments": "billing",
    "risk_assessments": "security",
    "risk_intervention_records": "security",
    "risk_outputs": "security",
    "risk_signals": "security",
    "semantic_memory_graph": "graph",
    "semantic_memory_records": "graph",
    "semantic_context_cards": "graph",
    "semantic_embedding_metadata": "graph",
    "silver_commerce_flow_facts": "billing",
    "silver_exposure_facts": "billing",
    "silver_semantic_observations": "graph",
    "social_relationship_evidence_events": "graph",
    "social_observations": "graph",
    "source_coverage": "data_exchange",
    "source_facts": "data_exchange",
    "source_provenance": "data_exchange",
    "source_schema": "data_exchange",
    "spend_records": "billing",
    "support_callback_events": "customer_success",
    "support_callbacks": "customer_success",
    "support_case_agent_assignment_events": "customer_success",
    "support_case_context_events": "customer_success",
    "support_case_events": "customer_success",
    "support_case_subjects": "customer_success",
    "support_cases": "customer_success",
    "temporal": "graph",
    "temporal_kernel": "graph",
    "targeting_leakage_findings": "security",
    "tenant_contract_profiles": "billing",
    "tools": "actions",
    "transfers": "billing",
    "touchpoints": "outcomes",
    "workflow_definition_revisions": "actions",
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Projection sections a delegated MCP OAuth session may not read through a
# frame. Parity with the direct routes kept off delegated sessions
# (``_NOT_DELEGATED_CAPABILITIES`` in the middleware): reported trading is
# consent-gated financial activity, and campaigns need more than ``read``, so a
# frame must not become a side door to either.
NOT_DELEGATED_SECTIONS = frozenset({"reported_trading"})
NOT_DELEGATED_PROJECTIONS = frozenset({"campaign360"})
DELEGATED_CREDENTIAL_CLASSES = frozenset({"mcp_oauth"})


def _slot_binds_not_delegated_section(slot: dict[str, Any]) -> bool:
    for binding in slot.get("projectionBindings") or ():
        if isinstance(binding, dict) and (
            binding.get("projectionId") in NOT_DELEGATED_PROJECTIONS
            or NOT_DELEGATED_SECTIONS.intersection(binding.get("sectionIds") or ())
        ):
            return True
    return False


class RequestAccessPolicyEvaluator:
    """Evaluate frame and slot reads using the authenticated request actor."""

    def __init__(self, request: Request) -> None:
        self._request = request

    async def evaluate_risk_dispatch_read(self, frame_request: Experience360FrameRequest) -> Experience360PolicyDisposition:
        actor = tenant_actor(self._request)
        if actor.tenant_id != frame_request.tenantId or frame_request.surfaceId != "risk360":
            raise ValueError("risk dispatch policy scope mismatch")
        decision = await access_control.evaluate(
            actor_id=actor.actor_id, actor_type=actor.actor_type, roles=actor.roles,
            domain="actions", action="read", actor_tenant=actor.tenant_id,
            target_tenant=frame_request.tenantId, resource_type="risk_intervention_dispatch",
            resource_id=frame_request.subject.id, ip_address=actor.ip_address, user_agent=actor.user_agent,
        )
        return Experience360PolicyDisposition(
            state="allowed" if decision.allowed else "denied", policyIds=[decision.policy_key],
            reasonCodes=["access_granted" if decision.allowed else "access_denied"], evaluatedAt=_utc_now_iso(),
        )

    async def evaluate_journey_dispatch_read(
        self, frame_request: Experience360FrameRequest
    ) -> Experience360PolicyDisposition:
        actor = tenant_actor(self._request)
        if (actor.tenant_id != frame_request.tenantId or frame_request.surfaceId != "journey360"
                or frame_request.subject.kind != "journey"):
            raise ValueError("journey dispatch policy scope mismatch")
        decision = await access_control.evaluate(
            actor_id=actor.actor_id, actor_type=actor.actor_type, roles=actor.roles,
            domain="actions", action="read", actor_tenant=actor.tenant_id,
            target_tenant=frame_request.tenantId, resource_type="journey_action_dispatch",
            resource_id=frame_request.subject.id, ip_address=actor.ip_address,
            user_agent=actor.user_agent,
        )
        return Experience360PolicyDisposition(
            state="allowed" if decision.allowed else "denied", policyIds=[decision.policy_key],
            reasonCodes=["access_granted" if decision.allowed else "access_denied"],
            evaluatedAt=_utc_now_iso(),
        )

    async def evaluate_agent_communication_read(
        self, frame_request: Experience360FrameRequest
    ) -> Experience360PolicyDisposition:
        """Server-derived ``agent_communication`` read decision (WO-15).

        Parity with the ``/v1/agent-communications`` metadata reads: the caller
        must hold the communication metadata permission on the frame's own
        tenant. Agent, Execution and Communications 360 attach agent-to-agent
        communication only under this decision; the frame body cannot supply it.
        """
        from shared.agent_communication.contracts import METADATA_PERMISSION

        actor = tenant_actor(self._request)
        if actor.tenant_id != frame_request.tenantId or (
                frame_request.surfaceId, frame_request.subject.kind) not in AGENT_COMMUNICATION_READ_SCOPES:
            raise ValueError("agent communication policy scope mismatch")
        tenant = getattr(getattr(self._request, "state", None), "tenant", None)
        has_permission = getattr(tenant, "has_permission", None)
        allowed = bool(
            tenant is not None
            and str(getattr(tenant, "tenant_id", "")) == frame_request.tenantId
            and callable(has_permission)
            and has_permission(METADATA_PERMISSION)
        )
        return Experience360PolicyDisposition(
            state="allowed" if allowed else "denied",
            policyIds=[f"tenant_permission:{METADATA_PERMISSION}"],
            reasonCodes=["access_granted" if allowed else "access_denied"],
            evaluatedAt=_utc_now_iso(),
        )

    async def evaluate_work_evidence_read(
        self, frame_request: Experience360FrameRequest
    ) -> Experience360PolicyDisposition:
        """Server-derived ``work_evidence`` read decision (WO-17).

        Parity with the ``/v1/work-evidence`` reads: the caller must hold
        ``analytics`` on the frame's own tenant. Agent and Execution 360 attach
        work evidence only under this decision; the frame body cannot supply it.
        """
        actor = tenant_actor(self._request)
        if actor.tenant_id != frame_request.tenantId or (
                frame_request.surfaceId, frame_request.subject.kind) not in WORK_EVIDENCE_READ_SCOPES:
            raise ValueError("work evidence policy scope mismatch")
        tenant = getattr(getattr(self._request, "state", None), "tenant", None)
        has_permission = getattr(tenant, "has_permission", None)
        allowed = bool(
            tenant is not None
            and str(getattr(tenant, "tenant_id", "")) == frame_request.tenantId
            and callable(has_permission)
            and has_permission("analytics")
        )
        return Experience360PolicyDisposition(
            state="allowed" if allowed else "denied",
            policyIds=["tenant_permission:analytics"],
            reasonCodes=["access_granted" if allowed else "access_denied"],
            evaluatedAt=_utc_now_iso(),
        )

    async def evaluate_agent_behavior_read(
        self, frame_request: Experience360FrameRequest
    ) -> Experience360PolicyDisposition:
        """Server-derived ``agent_behavior`` read decision.

        Used by Agent 360 behavior sections and by Profile 360's
        ``agent_delegations`` (the agents acting for a person), and by every slot
        of Choice 360. Parity with ``GET /v1/agent/agents/{agent_ref}/behavior``: the caller
        must hold ``agent:manage`` on the frame's own tenant. The frame body
        cannot supply this decision; only the authenticated request can.
        """
        actor = tenant_actor(self._request)
        scope = (frame_request.surfaceId, frame_request.subject.kind)
        if actor.tenant_id != frame_request.tenantId or scope not in {
            ("agent360", "agent"), ("profile360", "entity"), ("choice360", "decision"),
        }:
            raise ValueError("agent behavior policy scope mismatch")
        tenant = getattr(getattr(self._request, "state", None), "tenant", None)
        has_permission = getattr(tenant, "has_permission", None)
        allowed = bool(
            tenant is not None
            and str(getattr(tenant, "tenant_id", "")) == frame_request.tenantId
            and callable(has_permission)
            and has_permission("agent:manage")
        )
        return Experience360PolicyDisposition(
            state="allowed" if allowed else "denied",
            policyIds=["tenant_permission:agent:manage"],
            reasonCodes=["access_granted" if allowed else "access_denied"],
            evaluatedAt=_utc_now_iso(),
        )

    async def evaluate_profile_prediction_outcome_read(
        self, frame_request: Experience360FrameRequest
    ) -> Experience360PolicyDisposition:
        actor = tenant_actor(self._request)
        if (
            actor.tenant_id != frame_request.tenantId
            or frame_request.surfaceId != "profile360"
            or frame_request.subject.kind != "entity"
            or (
                frame_request.requestedSlotIds is not None
                and "likely_next_states" not in frame_request.requestedSlotIds
            )
        ):
            raise ValueError("profile prediction outcome policy scope mismatch")
        decision = await access_control.evaluate(
            actor_id=actor.actor_id,
            actor_type=actor.actor_type,
            roles=actor.roles,
            domain="outcomes",
            action="read",
            actor_tenant=actor.tenant_id,
            target_tenant=frame_request.tenantId,
            resource_type="profile_prediction_outcomes",
            resource_id=frame_request.subject.id,
            ip_address=actor.ip_address,
            user_agent=actor.user_agent,
        )
        return Experience360PolicyDisposition(
            state="allowed" if decision.allowed else "denied",
            policyIds=[decision.policy_key],
            reasonCodes=["access_granted" if decision.allowed else "access_denied"],
            evaluatedAt=_utc_now_iso(),
        )

    async def evaluate(
        self, frame_request: Experience360FrameRequest
    ) -> Experience360PolicyEvaluation:
        actor = tenant_actor(self._request)
        if actor.tenant_id != frame_request.tenantId:
            raise ValueError("authenticated actor tenant does not match frame tenant")

        surface = PRODUCT_360_SURFACE_DEFINITIONS.get(frame_request.surfaceId)
        if not isinstance(surface, dict):
            raise ValueError("unknown product 360 surface")

        evaluated_at = _utc_now_iso()
        slot_definitions = surface.get("domainSlots", [])
        if not isinstance(slot_definitions, list):
            raise ValueError("invalid product 360 surface contract")

        requested = (
            {slot.get("id") for slot in slot_definitions if isinstance(slot, dict)}
            if frame_request.requestedSlotIds is None
            else set(frame_request.requestedSlotIds)
        )
        tenant = getattr(getattr(self._request, "state", None), "tenant", None)
        delegated = str(getattr(tenant, "credential_class", "") or "") in DELEGATED_CREDENTIAL_CLASSES
        not_delegated_slots = {
            slot["id"] for slot in slot_definitions
            if isinstance(slot, dict) and isinstance(slot.get("id"), str)
            and _slot_binds_not_delegated_section(slot)
        }
        domains_by_slot: dict[str, set[str]] = {}
        unresolved_by_slot: set[str] = set()
        for slot in slot_definitions:
            if not isinstance(slot, dict) or not isinstance(slot.get("id"), str):
                raise ValueError("invalid product 360 slot contract")
            slot_id = slot["id"]
            if slot_id not in requested:
                continue
            refs = slot.get("canonicalAuthorityRefs")
            if not isinstance(refs, (list, tuple)) or not refs:
                unresolved_by_slot.add(slot_id)
                continue
            domains: set[str] = set()
            for ref in refs:
                if not isinstance(ref, str) or ref not in AUTHORITY_DOMAIN_BY_REF:
                    unresolved_by_slot.add(slot_id)
                    continue
                domains.add(AUTHORITY_DOMAIN_BY_REF[ref])
            if domains:
                domains_by_slot[slot_id] = domains

        unique_domains = sorted(
            {domain for domains in domains_by_slot.values() for domain in domains}
        )
        decisions: dict[str, Any] = {}
        for domain in unique_domains:
            decisions[domain] = await access_control.evaluate(
                actor_id=actor.actor_id,
                actor_type=actor.actor_type,
                roles=actor.roles,
                domain=domain,
                action="read",
                actor_tenant=actor.tenant_id,
                target_tenant=frame_request.tenantId,
                resource_type="experience360",
                resource_id=f"{frame_request.surfaceId}:{domain}",
                ip_address=actor.ip_address,
                user_agent=actor.user_agent,
            )

        slot_dispositions: dict[str, Experience360PolicyDisposition] = {}
        for slot_id in sorted(requested):
            if delegated and slot_id in not_delegated_slots:
                slot_dispositions[slot_id] = Experience360PolicyDisposition(
                    state="denied",
                    policyIds=["delegated_credential_restriction"],
                    reasonCodes=["not_available_to_delegated_sessions"],
                    evaluatedAt=evaluated_at,
                )
                continue
            if slot_id in unresolved_by_slot or slot_id not in domains_by_slot:
                slot_dispositions[slot_id] = Experience360PolicyDisposition(
                    state="unknown",
                    policyIds=["access_control.evaluate"],
                    reasonCodes=["authority_domain_unclassified"],
                    evaluatedAt=evaluated_at,
                )
                continue
            slot_decisions = [decisions[domain] for domain in sorted(domains_by_slot[slot_id])]
            allowed = all(decision.allowed for decision in slot_decisions)
            slot_dispositions[slot_id] = Experience360PolicyDisposition(
                state="allowed" if allowed else "denied",
                policyIds=sorted({decision.policy_key for decision in slot_decisions}),
                reasonCodes=["access_granted" if allowed else "access_denied"],
                evaluatedAt=evaluated_at,
            )

        # The route has already required tenant read permission. Slot decisions
        # further restrict sensitive domains; they never elevate the frame.
        return Experience360PolicyEvaluation(
            surfaceId=frame_request.surfaceId,
            tenantId=frame_request.tenantId,
            evaluatedAt=evaluated_at,
            frameDisposition=Experience360PolicyDisposition(
                state="allowed",
                policyIds=["authenticated_tenant_read"],
                reasonCodes=["tenant_read_permission_required"],
                evaluatedAt=evaluated_at,
            ),
            slotDispositions=slot_dispositions,
        )


__all__ = ["AUTHORITY_DOMAIN_BY_REF", "RequestAccessPolicyEvaluator"]
