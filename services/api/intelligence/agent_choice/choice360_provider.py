"""Choice 360: one decision of a tracked agent as a product surface.

It reads the behavior engine's decision envelope through ``tracked_decision``
and owns nothing. Each of the seven facts has its own slot, and a fact nobody
recorded is ``unknown``, never filled in from another.

Two things a frame never does:

* It never reads an imported agent session. Those belong to one signed-in
  person, and a frame does not say which person is asking. That person reads
  them at ``/v1/choice360/decisions``.
* It never answers for an earlier moment. An agent's facts do not say when
  Aether learned them.

Needs the ``agent_behavior`` read decision (``agent:manage``), like Agent 360's
behavior sections. Who the work was for appears only in the ``request`` slot,
which also needs permission to read identities.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import quote, unquote

from config.settings import settings
from graph.operational_intelligence.models import EvidenceRef
from intelligence.agent_choice.decisions import FACTS, tracked_decision
from intelligence.agent_choice.people import people_rules, settle
from shared.contracts_models.epistemic import EpistemicStatus
from shared.intelligence_projections.contracts import (
    ClaimEnvelope, ProjectionContext, ProjectionRequest, ProjectionResult, ProjectionSection,
)
from shared.intelligence_projections.generated_registry import INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION
from shared.intelligence_projections.registry import ProviderRegistry

logger = logging.getLogger(__name__)

PROJECTION_ID = "choice360"
SUBJECT_KIND = "decision"
SOURCE = "services/api/intelligence/agent_choice/choice360_provider"
SLOTS = ("request", *FACTS, "evidence_trace")
#: Slot -> section. A section carries its slot's content and nothing else.
SECTIONS = {slot: f"decision_{slot}" for slot in SLOTS}
BEHAVIOR_CAPABILITY = "agent_behavior"
_EVIDENCE_SOURCE = "silver_agent_execution_facts"
_MAX_EVIDENCE = 200


def decision_subject_id(agent_ref: str, decision_id: str, run_id: Optional[str] = None) -> str:
    """``agent/decision`` or ``agent/decision/run``, each part percent-encoded."""
    return "/".join(quote(part, safe="") for part in (agent_ref, decision_id, run_id) if part)


def parse_subject_id(subject_id: str) -> Optional[tuple[str, str, Optional[str]]]:
    parts = [unquote(part) for part in subject_id.split("/")]
    if len(parts) not in (2, 3) or not all(parts):
        return None
    return parts[0], parts[1], parts[2] if len(parts) == 3 else None


def _refs(event_ids: list[Any]) -> list[EvidenceRef]:
    return [EvidenceRef(id=ref, type="event", source=_EVIDENCE_SOURCE) for ref in event_ids[:_MAX_EVIDENCE]]


class Choice360Provider:
    """Read-only provider for the ``choice360`` projection."""

    projection_id = PROJECTION_ID
    contract_version = INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION

    async def project(self, request: ProjectionRequest, context: ProjectionContext) -> ProjectionResult:
        wanted = [slot for slot in SLOTS
                  if request.includeSections is None or SECTIONS[slot] in request.includeSections]
        # A frame asks only for sections its caller may read, so asking for ``request`` is permission to see it.
        # The tenant's people rule can still withhold the person. A frame never carries what a person did.
        state, reason, decision, event_ids = await self._read(request, context, may_read_people="request" in wanted)
        claims: list[ClaimEnvelope] = []
        sections = []
        for slot in wanted:
            if decision is None:
                sections.append(self._section(slot, state, reason))
                continue
            content, evidence = self._content(slot, decision, event_ids)
            if content is None:
                sections.append(self._section(slot, "unknown", "choice360_not_recorded"))
                continue
            sections.append(self._section(slot, "available", None, {
                **content, "evidence": [ref.model_dump(mode="json", exclude_none=True) for ref in evidence]}))
            claims.append(ClaimEnvelope(
                id=f"choice360:{request.subject.id}:{slot}", kind="choice_decision_fact", subject=request.subject,
                evidenceRefs=evidence, claimState=EpistemicStatus.DERIVED, domainSlotIds=[slot],
                claims=["Reconstructed from source-reported agent facts. It says what was recorded, "
                        "not what the agent was thinking, and authorizes nothing."]))
        return ProjectionResult(
            projectionId=PROJECTION_ID, tenantId=request.tenantId, contractVersion=self.contract_version,
            sections=sections, claims=claims, dependencyState=list(context.dependencyState),
            generatedAt=datetime.now(timezone.utc).isoformat(),
            degradedReasons=[reason] if state == "degraded" and reason else [])

    async def _read(
        self, request: ProjectionRequest, context: ProjectionContext, *, may_read_people: bool,
    ) -> tuple[str, Optional[str], Optional[dict[str, Any]], list[str]]:
        """``(section state, reason, decision, evidence ids)``; the decision is None when it cannot be shown."""
        if not settings.choice360.enabled:
            return "not_applicable", "choice360_disabled", None, []
        if context.tenantId != request.tenantId:
            return "unknown", "tenant_scope_mismatch", None, []
        if not self._authorized(request, context):
            return "suppressed", "choice360_not_authorized", None, []
        if request.asOf is not None or context.asOf is not None or request.timeRange is not None:
            return "unknown", "choice360_as_of_not_supported", None, []
        named = parse_subject_id(request.subject.id) if request.subject.kind == SUBJECT_KIND else None
        if named is None:
            return "unknown", "choice360_subject_invalid", None, []
        from actions.agent.agent360_provider import REASON_BEHAVIOR_TRUNCATED
        from actions.agent.behavior_read_model import load_decision_detail

        agent_ref, decision_id, run_id = named
        try:
            people = settle(None, await people_rules(request.tenantId))
            detail, truncated = await load_decision_detail(request.tenantId, agent_ref, decision_id, run_id=run_id)
        except Exception as error:  # noqa: BLE001 - an unread source is degraded, not absent
            logger.warning("choice360 source unavailable (%s)", type(error).__name__)
            return "degraded", "choice360_source_unavailable", None, []
        if detail is None:
            return "unknown", "choice360_decision_not_found", None, []
        decision = tracked_decision(detail, show_people=may_read_people and people != "groups")
        if decision["state"] != "available":
            return "unknown", f"choice360_{decision['state']}", None, []
        if truncated:
            return "degraded", REASON_BEHAVIOR_TRUNCATED, None, []
        return "available", None, decision, list(detail["envelope"]["evidence"])

    @staticmethod
    def _authorized(request: ProjectionRequest, context: ProjectionContext) -> bool:
        return any(
            auth.capabilityKey == BEHAVIOR_CAPABILITY and auth.policyState == "allowed"
            and auth.tenantId == request.tenantId and auth.targetProjectionId == PROJECTION_ID
            and auth.sourceSubject == request.subject
            for auth in context.experience360ReadAuthorizations)

    @staticmethod
    def _content(slot: str, decision: dict[str, Any], event_ids: list[str]) -> tuple[Optional[dict[str, Any]], list[EvidenceRef]]:
        everything = _refs(event_ids)
        if slot == "request":
            return {"askedBy": decision["asked_by"], "decidedAt": decision["decided_at"]}, everything
        if slot == "evidence_trace":
            return {"options": decision["options"], "path": decision["path"], "result": decision["result"],
                    "gaps": decision["gaps"], "evidenceCount": decision["evidence_count"],
                    "freeChoice": decision["free_choice"], "fingerprint": decision["fingerprint"]}, everything
        fact = decision["facts"][slot]
        if fact["state"] in ("unknown", "not_recorded") or not fact["evidence"]:
            return None, []
        return {"fact": fact}, _refs(fact["evidence"])

    @staticmethod
    def _section(slot: str, state: str, reason: Optional[str], content: Optional[dict] = None) -> ProjectionSection:
        return ProjectionSection(
            id=SECTIONS[slot], state=state, content=content, warnings=[reason] if reason else None,  # type: ignore[arg-type]
            canonicalAuthorityRefs=["identity", "observations"] if slot == "request" else ["observations"])


def register_provider(registry: ProviderRegistry) -> str:
    return registry.register(Choice360Provider(), source=SOURCE)


__all__ = ["Choice360Provider", "decision_subject_id", "parse_subject_id", "register_provider"]
