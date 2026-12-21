"""Read-only Agent360 projection over canonical agent and observation stores.

Agent360 is a governed projection, not an identity resolver, policy evaluator,
or execution authority. This provider reads tenant-scoped agent configuration,
execution/delegation repositories, and agentic observation rows. It never
executes work, writes graph state, upgrades source assertions to resolved
actors, or treats a stored grant as an effective authorization decision.

Agent identity is resolved only through a tenant-owned canonical Agent entity
or an explicit tenant-admin deployment identity binding. Authenticated human
principals are resolved separately through active tenant USER_ID aliases; this
does not resolve service principals or provide an effective authorization
decision. Bitemporal execution replay, full communication
history, independently measured outcomes, and cross-agent risk/contagion remain
delegated to their dedicated projections. Agent messages are included only
when they link through a tenant-scoped inbox record; this provider does not
infer message ownership or claim complete communication history.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Optional, Protocol

from shared.intelligence_projections.contracts import (
    ClaimEnvelope,
    Experience360ActorParty,
    ProjectionContext,
    ProjectionRequest,
    ProjectionResult,
    ProjectionSection,
    ProjectionSubject,
)
from shared.intelligence_projections.generated_registry import (
    INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
)
from shared.intelligence_projections.provider import IntelligenceProjectionProvider
from shared.intelligence_projections.registry import ProviderRegistry
from graph.operational_intelligence.models import EvidenceRef
from shared.contracts_models.epistemic import EpistemicStatus
from shared.temporal.instant import try_parse_instant
from actions.agentic_observability.provenance import (
    AgentEvidenceReference,
    AgenticProvenanceQuery,
    read_agentic_provenance_records,
)


CORE_SECTIONS: tuple[str, ...] = (
    "summary",
    "state",
    "timeline",
    "evidence",
    "interactions",
    "outcomes",
    "policy_boundary",
)

# Agent behavioral intelligence sections (WO-110). Each maps a projection
# section to one section of the shared behavior read model
# (``actions.agent.behavior_read_model``), which the
# ``/v1/agent/agents/{agent_ref}/behavior`` route also serves.
BEHAVIOR_SECTIONS: dict[str, str] = {
    "behavior": "behavior",
    "behavior_decisions": "decisions",
    "behavior_journey": "journey",
    "behavior_influence": "influence",
    "behavior_authority": "authority",
    "behavior_value": "value",
    "behavior_risk": "risk",
    "behavior_trust": "trust",
    "behavior_market": "market",
    "behavior_observability": "observability",
}
_BEHAVIOR_TITLES: dict[str, str] = {
    "behavior": "Observed agent behavior",
    "behavior_decisions": "Reconstructed agent decisions",
    "behavior_journey": "Agent journey",
    "behavior_influence": "Observed and declared influence",
    "behavior_authority": "Observed actions against recorded grants",
    "behavior_value": "Agent-mediated value (reported)",
    "behavior_risk": "Behavior risk signals",
    "behavior_trust": "Behavior trust profile",
    "behavior_market": "Market compatibility",
    "behavior_observability": "What Aether can and cannot see",
}
# Silver agent facts are observations; grants come from the delegation store.
_BEHAVIOR_AUTHORITIES: dict[str, list[str]] = {
    "behavior_authority": ["observations", "delegations"],
}



def _behavior_evidence_refs(data: Any) -> list[dict[str, Any]]:
    """Evidence references for one behavior section: the Silver agent fact IDs
    its read-model data already cites (``evidence`` lists and ``event_id``
    values), so an Experience360 frame can show the section. Capped and
    deduplicated in first-seen order."""
    seen: dict[str, None] = {}

    def visit(node: Any, depth: int) -> None:
        if depth > 8 or len(seen) >= MAX_READ_LIMIT:
            return
        if isinstance(node, dict):
            event_id = node.get("event_id")
            if isinstance(event_id, str) and event_id:
                seen.setdefault(event_id, None)
            evidence = node.get("evidence")
            if isinstance(evidence, list):
                for item in evidence:
                    if isinstance(item, str) and item:
                        seen.setdefault(item, None)
            for value in node.values():
                visit(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                visit(value, depth + 1)

    visit(data, 0)
    return [
        {"id": event_id, "type": "event", "source": "silver_agent_execution_facts"}
        for event_id in list(seen)[:MAX_READ_LIMIT]
    ]


# Delegation lineage from the derived principal <-> agent read model.
LINEAGE_SECTION = "lineage"
# WO-13: the shared agent timeline, filtered to this canonical agent.
AGENT_TIMELINE_SECTION = "agent_timeline"
AGENT_TIMELINE_SLOT = "actor_attribution"
OUTPUT_SECTIONS: tuple[str, ...] = (
    CORE_SECTIONS + tuple(BEHAVIOR_SECTIONS) + (LINEAGE_SECTION, AGENT_TIMELINE_SECTION)
)

MAX_READ_LIMIT = 200
DEFAULT_READ_LIMIT = 100
# DelegationRepository.active_for() currently applies this fixed source cap and
# does not return its own truncation metadata.
ACTIVE_DELEGATION_REPOSITORY_LIMIT = 200
CAPABILITY_AUTHORIZATION_SCAN_LIMIT = 2000
CAPABILITY_AUTHORIZATION_READ_LIMIT = CAPABILITY_AUTHORIZATION_SCAN_LIMIT + 1
MAX_AGENT_OWNER_EDGE_SCAN = 2000

REASON_CONFIG_UNAVAILABLE = "agent_config_source_unavailable"
REASON_EXECUTION_UNAVAILABLE = "agent_execution_source_unavailable"
REASON_DELEGATION_UNAVAILABLE = "agent_delegation_source_unavailable"
REASON_ACTIVITY_UNAVAILABLE = "agent_activity_source_unavailable"
REASON_TOOL_UNAVAILABLE = "agent_tool_source_unavailable"
REASON_RISK_UNAVAILABLE = "agent_risk_source_unavailable"
REASON_COMMUNICATION_UNAVAILABLE = "agent_communication_source_unavailable"
REASON_TEMPORAL_REPLAY_UNAVAILABLE = "agent_temporal_replay_unavailable"
REASON_EVIDENCE_PROVENANCE_UNAVAILABLE = "agent_evidence_provenance_source_unavailable"
REASON_BEHAVIOR_DISABLED = "agent_behavior_disabled"
REASON_BEHAVIOR_NOT_AUTHORIZED = "agent_behavior_not_authorized"
#: Capability key a caller's server-derived read authorization must carry.
BEHAVIOR_CAPABILITY = "agent_behavior"
REASON_BEHAVIOR_UNAVAILABLE = "agent_behavior_source_unavailable"
REASON_BEHAVIOR_TRUNCATED = "agent_behavior_source_truncated"
REASON_BEHAVIOR_BINDING_UNREADABLE = "agent_behavior_runtime_binding_unreadable"
REASON_BEHAVIOR_BINDING_AMBIGUOUS = "agent_behavior_runtime_binding_ambiguous"


@dataclass(frozen=True)
class Agent360ReadBatch:
    """Bounded source read with explicit completeness and scope disposition."""

    rows: list[dict[str, Any]]
    truncated: bool = False
    scope_mismatch: bool = False
    scope_known: bool = True


class Agent360Source(Protocol):
    """Tenant-bounded canonical read seam used by :class:`Agent360Provider`.

    ``agent_id`` addresses agent configuration, execution, and observation
    records. Delegation methods receive a tenant-owned canonical Agent entity
    ID because their grantor/grantee columns are entity references.
    """

    async def agent_configs(self, tenant_id: str, agent_id: str) -> list[dict[str, Any]]: ...

    async def actor_identity(self, tenant_id: str, agent_id: str) -> Agent360ReadBatch: ...

    async def principal_identities(
        self, tenant_id: str, principal_user_ids: set[str], limit: int
    ) -> Agent360ReadBatch: ...

    async def executions(
        self, tenant_id: str, agent_id: str, limit: int
    ) -> list[dict[str, Any]]: ...

    async def incoming_delegations(
        self, tenant_id: str, canonical_agent_entity_id: str, limit: int
    ) -> list[dict[str, Any]]: ...

    async def outgoing_delegations(
        self, tenant_id: str, canonical_agent_entity_id: str, limit: int
    ) -> list[dict[str, Any]]: ...

    async def active_incoming_delegations(
        self, tenant_id: str, canonical_agent_entity_id: str
    ) -> Agent360ReadBatch: ...

    async def delegation_party_identities(
        self, tenant_id: str, party_entity_ids: set[str]
    ) -> Agent360ReadBatch: ...

    async def owner_relationships(
        self, tenant_id: str, owner_entity_id: str, canonical_agent_entity_id: str
    ) -> Agent360ReadBatch: ...

    async def activities(
        self, tenant_id: str, agent_id: str, limit: int
    ) -> list[dict[str, Any]]: ...

    async def tools(self, tenant_id: str, agent_id: str, limit: int) -> list[dict[str, Any]]: ...

    async def capability_access_profile(
        self, tenant_id: str, agent_id: str, canonical_agent_entity_id: str
    ) -> Agent360ReadBatch: ...

    async def risk_signals(
        self, tenant_id: str, agent_id: str, limit: int
    ) -> list[dict[str, Any]]: ...

    async def canonical_risk_summary(
        self,
        tenant_id: str,
        agent_id: str,
        canonical_agent_entity_id: str,
        limit: int,
    ) -> Agent360ReadBatch: ...

    async def agentic_provenance(
        self,
        tenant_id: str,
        agent_id: str,
        queries: list[AgenticProvenanceQuery],
        limit: int,
    ) -> Agent360ReadBatch: ...

    async def communications(
        self, tenant_id: str, agent_id: str, limit: int
    ) -> Agent360ReadBatch: ...

    async def behavior_read_model(
        self, tenant_id: str, agent_id: str, *, canonical_agent_id: Optional[str] = None
    ) -> Agent360ReadBatch:
        """One-row batch holding the shared behavior read model (optional seam).

        With ``canonical_agent_id``, only facts from the deployments its bindings name."""
        ...

    async def bound_runtime_refs(
        self, tenant_id: str, canonical_agent_entity_id: str
    ) -> Optional[set[str]]:
        """Runtime refs actively bound to a canonical Agent by a tenant admin;
        ``None`` when the binding store is unreadable (optional seam)."""
        ...


# Binding scans (reverse: a canonical Agent's runtime refs; forward: its one
# ref's canonical Agents). A scan past the cap reads as ambiguous.
_BINDING_SCAN = 5
_BINDING_SCAN_CAPPED = "binding_scan_capped"


class RepositoryAgent360Source:
    """Default adapter over the existing agent and observation repositories.

    All reads include ``tenant_id`` in the repository filter. The source does
    not invoke graph mutation, policy evaluation, or agent runtime operations.
    """

    def __init__(self, *, risk_provider: Any = None, consent_reader: Any = None) -> None:
        # Imported here so importing the provider module itself stays light and
        # does not initialize repository clients or application services.
        from actions.agent.deployments import get_deployment_repository
        from actions.agent_marketplace.identity_binding import (
            AgentDeploymentIdentityBindingRepository,
        )
        from repositories.repos import (
            AgentConfigRepository,
            AgentExecutionRepository,
            DelegationRepository,
            EntityRepository,
        )
        from repositories.agentic_observability_repos import (
            AgentInboxRepository,
            AgentMessageRepository,
            AgentActivityRepository,
            AgentRiskSignalRepository,
            AgentToolRepository,
        )

        self._configs = AgentConfigRepository()
        self._executions = AgentExecutionRepository()
        self._delegations = DelegationRepository()
        self._deployments = get_deployment_repository()
        self._identity_bindings = AgentDeploymentIdentityBindingRepository()
        self._entities = EntityRepository()
        self._activities = AgentActivityRepository()
        self._tools = AgentToolRepository()
        self._risks = AgentRiskSignalRepository()
        self._inboxes = AgentInboxRepository()
        self._messages = AgentMessageRepository()
        self._principal_identity_repository: Any = None
        self._risk360_provider = risk_provider
        self._risk_consent_reader = consent_reader

    async def agent_configs(self, tenant_id: str, agent_id: str) -> list[dict[str, Any]]:
        return await self._configs.find_many(
            filters={"tenant_id": tenant_id, "agent_id": agent_id}, limit=2
        )

    async def actor_identity(self, tenant_id: str, agent_id: str) -> Agent360ReadBatch:
        """Resolve an agent only from its tenant-owned canonical identity evidence.

        The subject ID may already be the canonical Agent entity ID. Otherwise,
        source IDs are resolved through the tenant deployment registry and an
        explicit tenant-admin binding. If the bounded deployment scan is
        incomplete, the provider returns unknown instead of choosing a match.
        """
        from actions.agent.identity_resolution import resolve_agent_identities

        result = await resolve_agent_identities(
            tenant_id,
            {agent_id},
            deployments=self._deployments,
            identity_bindings=self._identity_bindings,
            entities=self._entities,
            limit=MAX_READ_LIMIT,
        )
        return Agent360ReadBatch(
            rows=result.rows,
            truncated=result.truncated,
            scope_mismatch=result.scope_mismatch,
        )

    async def delegation_party_identities(
        self, tenant_id: str, party_entity_ids: set[str]
    ) -> Agent360ReadBatch:
        """Resolve owner/delegation party IDs through tenant-owned entity rows."""
        if not tenant_id:
            return Agent360ReadBatch(rows=[], scope_known=False)
        requested = {
            value.strip()
            for value in party_entity_ids
            if isinstance(value, str) and value.strip()
        }
        if not requested:
            return Agent360ReadBatch(rows=[])
        raw_rows, truncated = await self._entities.find_many_for_tenant_entity_ids(
            tenant_id, requested
        )
        if not isinstance(raw_rows, list):
            raise TypeError("delegation party entity source returned an invalid contract")
        rows: list[dict[str, Any]] = []
        scope_mismatch = False
        for row in raw_rows:
            if not isinstance(row, dict):
                scope_mismatch = True
                continue
            entity_id = _first(row, "entity_id")
            if row.get("tenant_id") != tenant_id or entity_id not in requested:
                scope_mismatch = True
                continue
            rows.append(
                {
                    "tenant_id": tenant_id,
                    "party_entity_id": entity_id,
                    "party_entity_type": row.get("entity_type"),
                    "identity_evidence_id": entity_id,
                    "identity_evidence_source": "entities",
                    "identity_observed_at": _first(row, "updated_at", "created_at"),
                }
            )
        return Agent360ReadBatch(
            rows=rows,
            truncated=truncated,
            scope_mismatch=scope_mismatch,
        )

    async def owner_relationships(
        self, tenant_id: str, owner_entity_id: str, canonical_agent_entity_id: str
    ) -> Agent360ReadBatch:
        """Read exact tenant ``OWNS`` edges for one resolved owner/Agent pair.

        A graph edge is relationship evidence, not legal title, current
        effective ownership, or action authorization. The tenant-wide scan is
        bounded and reports truncation so absence cannot be mistaken for a
        complete ownership inventory.
        """
        if not tenant_id or not owner_entity_id or not canonical_agent_entity_id:
            return Agent360ReadBatch(rows=[], scope_known=False)

        from dependencies.providers import get_graph
        from shared.graph.graph import EdgeType, tenant_of

        edge_types = [EdgeType.OWNS, EdgeType.OWNS_AGENT]
        edges, truncated = await get_graph().get_edges_for_tenant(
            tenant_id,
            limit=MAX_AGENT_OWNER_EDGE_SCAN,
            edge_types=edge_types,
        )
        if not isinstance(edges, list) or not isinstance(truncated, bool):
            raise TypeError("tenant graph owner edge source returned an invalid contract")

        rows: list[dict[str, Any]] = []
        scope_mismatch = False
        for edge in edges:
            properties = getattr(edge, "properties", None)
            edge_type = getattr(edge, "edge_type", None)
            source_id = getattr(edge, "from_vertex_id", None)
            target_id = getattr(edge, "to_vertex_id", None)
            if (
                not isinstance(properties, dict)
                or edge_type not in edge_types
                or not isinstance(source_id, str)
                or not isinstance(target_id, str)
            ):
                scope_mismatch = True
                continue
            try:
                edge_tenant_id = tenant_of(properties)
            except Exception:  # noqa: BLE001 - malformed tenant tags fail closed
                edge_tenant_id = None
            if edge_tenant_id != tenant_id:
                scope_mismatch = True
                continue
            if (source_id, target_id) != (owner_entity_id, canonical_agent_entity_id):
                continue

            edge_id = properties.get("idempotency_key")
            if not isinstance(edge_id, str) or not edge_id.strip():
                scope_mismatch = True
                continue
            observed_at = (
                properties.get("recorded_at")
                or properties.get("valid_from")
                or getattr(edge, "created_at", None)
            )
            evidence = EvidenceRef(
                id=edge_id,
                type="relationship",
                source="graph",
                observedAt=(observed_at if isinstance(observed_at, str) and observed_at else None),
                uri=f"graph://edges/{edge_id}",
            )
            rows.append(
                {
                    "tenant_id": tenant_id,
                    "owner_entity_id": owner_entity_id,
                    "canonical_agent_entity_id": canonical_agent_entity_id,
                    "relationship_type": edge_type,
                    "valid_from": properties.get("valid_from"),
                    "valid_to": properties.get("valid_to"),
                    "evidence_ref": evidence.model_dump(mode="json"),
                }
            )
        return Agent360ReadBatch(
            rows=rows,
            truncated=truncated,
            scope_mismatch=scope_mismatch,
        )

    async def principal_identities(
        self, tenant_id: str, principal_user_ids: set[str], limit: int
    ) -> Agent360ReadBatch:
        """Resolve authenticated principal IDs through tenant USER_ID aliases.

        The raw authentication ID is only a source reference. It becomes a
        canonical Human entity only when the active tenant alias, survivor
        subject, and subject type all agree.
        """
        if not tenant_id:
            return Agent360ReadBatch(rows=[], scope_known=False)
        requested = sorted(
            {value.strip() for value in principal_user_ids if isinstance(value, str) and value.strip()}
        )
        if not requested:
            return Agent360ReadBatch(rows=[])
        bounded_limit = min(max(limit, 1), MAX_READ_LIMIT)
        truncated = len(requested) > bounded_limit
        requested = requested[:bounded_limit]
        if self._principal_identity_repository is None:
            from identity.identity.repository import IdentityResolutionRepository

            self._principal_identity_repository = IdentityResolutionRepository()
        from identity.identity.hashing import hash_value
        from identity.identity.models import IdentitySignalType

        repository = self._principal_identity_repository
        rows: list[dict[str, Any]] = []
        scope_mismatch = False
        for principal_user_id in requested:
            alias_hash = hash_value(principal_user_id, scope=f"user:{tenant_id}")
            aliases = await repository.find_aliases_by_signal(
                tenant_id,
                IdentitySignalType.USER_ID,
                alias_hash,
                limit=bounded_limit + 1,
            )
            if not isinstance(aliases, list):
                raise TypeError("principal identity source returned an invalid contract")
            if len(aliases) > bounded_limit:
                truncated = True
            surviving_ids: set[str] = set()
            for alias in aliases[:bounded_limit]:
                if (
                    not isinstance(alias, dict)
                    or alias.get("tenant_id") != tenant_id
                    or alias.get("alias_type") != IdentitySignalType.USER_ID.value
                    or alias.get("alias_value_hash") != alias_hash
                    or alias.get("revoked_at")
                    or alias.get("confidence_tier") != "deterministic"
                    or not isinstance(alias.get("canonical_entity_id"), str)
                ):
                    scope_mismatch = True
                    continue
                original_entity_id = alias["canonical_entity_id"]
                canonical_entity_id = await repository.resolve_surviving_canonical_entity_id(
                    tenant_id, original_entity_id
                )
                subject = await repository.get_subject_by_canonical_entity_id(
                    tenant_id, canonical_entity_id
                )
                if (
                    not isinstance(subject, dict)
                    or subject.get("tenant_id") != tenant_id
                    or subject.get("canonical_entity_id") != canonical_entity_id
                    or subject.get("entity_type") != "human"
                    or subject.get("status") != "active"
                ):
                    scope_mismatch = True
                    continue
                alias_id = _first(alias, "id")
                subject_id = _first(subject, "id")
                if alias_id is None or subject_id is None:
                    scope_mismatch = True
                    continue
                surviving_ids.add(canonical_entity_id)
                refs = [
                    EvidenceRef(
                        id=alias_id,
                        type="entity",
                        source="identity_aliases",
                        observedAt=_first(alias, "last_seen_at", "updated_at"),
                    ).model_dump(mode="json"),
                    EvidenceRef(
                        id=subject_id,
                        type="entity",
                        source="identity_subjects",
                        observedAt=_first(subject, "last_seen_at", "updated_at"),
                    ).model_dump(mode="json"),
                ]
                rows.append(
                    {
                        "tenant_id": tenant_id,
                        "principal_user_id": principal_user_id,
                        "canonical_human_entity_id": canonical_entity_id,
                        "identity_evidence_refs": refs,
                    }
                )
            if len(surviving_ids) > 1:
                scope_mismatch = True
        return Agent360ReadBatch(
            rows=rows,
            truncated=truncated,
            scope_mismatch=scope_mismatch,
        )

    async def executions(self, tenant_id: str, agent_id: str, limit: int) -> list[dict[str, Any]]:
        return await self._executions.list_for_agent(agent_id, tenant_id, limit=limit + 1)

    async def incoming_delegations(
        self, tenant_id: str, canonical_agent_entity_id: str, limit: int
    ) -> list[dict[str, Any]]:
        return await self._delegations.find_many(
            filters={
                "tenant_id": tenant_id,
                "grantee_entity_id": canonical_agent_entity_id,
            },
            limit=limit + 1,
        )

    async def outgoing_delegations(
        self, tenant_id: str, canonical_agent_entity_id: str, limit: int
    ) -> list[dict[str, Any]]:
        return await self._delegations.find_many(
            filters={
                "tenant_id": tenant_id,
                "grantor_entity_id": canonical_agent_entity_id,
            },
            limit=limit + 1,
        )

    async def active_incoming_delegations(
        self, tenant_id: str, canonical_agent_entity_id: str
    ) -> Agent360ReadBatch:
        # This is the repository's own time/revocation-filtered active set. The
        # provider describes it as repository state, never as a policy verdict.
        # active_for() caps its backing query at 200 without exposing whether
        # that cap omitted additional grants, so a full result must be treated
        # as potentially incomplete.
        rows = await self._delegations.active_for(canonical_agent_entity_id, tenant_id)
        return Agent360ReadBatch(
            rows=rows,
            truncated=len(rows) >= ACTIVE_DELEGATION_REPOSITORY_LIMIT,
        )

    async def activities(self, tenant_id: str, agent_id: str, limit: int) -> list[dict[str, Any]]:
        return await self._activities.find_many(
            filters={"tenant_id": tenant_id, "agent_id": agent_id}, limit=limit + 1
        )

    async def tools(self, tenant_id: str, agent_id: str, limit: int) -> list[dict[str, Any]]:
        return await self._tools.find_many(
            filters={"tenant_id": tenant_id, "agent_id": agent_id}, limit=limit + 1
        )

    async def capability_access_profile(
        self, tenant_id: str, agent_id: str, canonical_agent_entity_id: str
    ) -> Agent360ReadBatch:
        """Read observed reach and exact canonical-agent grants through their authorities.

        Installations are keyed by the runtime agent reference, while capability
        authorizations are read by tenant plus the resolved canonical Agent entity.
        This is not an authorization decision for a new action/resource request.
        """
        from actions.agent_access_intelligence.authority import capability_authority_service
        from actions.agent_access_intelligence.profiles import capability_profile_service
        from governance.security.repositories import PolicyDecisionRepository

        # Installations are observed under the runtime agent reference a deployment
        # reports. A canonical Agent subject reads the profile of the one runtime
        # ref its tenant-admin binding maps to it; several bindings are ambiguous
        # (unknown), never a pick.
        runtime_ref = agent_id
        if canonical_agent_entity_id and agent_id == canonical_agent_entity_id:
            bound = await self._bound_runtime_refs(tenant_id, canonical_agent_entity_id)
            if bound is None or len(bound) > 1:
                return Agent360ReadBatch(rows=[], scope_known=False)
            if bound:
                runtime_ref = next(iter(bound))
        profile = await capability_profile_service.profile(tenant_id, runtime_ref)
        if runtime_ref != agent_id and isinstance(profile, dict):
            profile = {**profile, "subject": {"kind": "agent", "id": agent_id},
                       "runtime_agent_ref": runtime_ref}
        grants = await capability_authority_service.list(
            tenant_id=tenant_id,
            agent_id=canonical_agent_entity_id,
            limit=CAPABILITY_AUTHORIZATION_READ_LIMIT,
            offset=0,
        )
        truncated = len(grants) > CAPABILITY_AUTHORIZATION_SCAN_LIMIT
        try:
            policy_decisions = await PolicyDecisionRepository().list_for_tenant(
                tenant_id, limit=MAX_READ_LIMIT + 1, extra={"policy_key": "capability.invoke"}
            )
            policy_decisions_complete = len(policy_decisions) <= MAX_READ_LIMIT
        except Exception:  # noqa: BLE001 - policy history degrades independently from grant reads
            policy_decisions = []
            policy_decisions_complete = False
        return Agent360ReadBatch(
            rows=[
                {
                    "tenant_id": tenant_id,
                    "agent_id": agent_id,
                    "canonical_agent_entity_id": canonical_agent_entity_id,
                    "profile": profile,
                    "canonical_grant_records": grants[:CAPABILITY_AUTHORIZATION_SCAN_LIMIT],
                    "canonical_grant_read_complete": not truncated,
                    "capability_policy_decisions": policy_decisions[:MAX_READ_LIMIT],
                    "capability_policy_decision_read_complete": policy_decisions_complete,
                }
            ],
            truncated=truncated,
        )

    async def bound_runtime_refs(self, tenant_id: str, canonical_agent_entity_id: str) -> Optional[set[str]]:
        """Public seam over :meth:`_bound_runtime_refs` for the behavior crosswalk."""
        return await self._bound_runtime_refs(tenant_id, canonical_agent_entity_id)

    async def bound_deployments(
        self, tenant_id: str, canonical_agent_entity_id: str, runtime_ref: str
    ) -> Optional[set[str]]:
        """Deployments whose active binding ties ``runtime_ref`` to a canonical Agent; None when unreadable."""
        try:
            rows = await self._identity_bindings.find_many(
                filters={"tenant_id": tenant_id, "canonical_agent_entity_id": canonical_agent_entity_id,
                         "status": "active"},
                limit=_BINDING_SCAN + 1,
            )
        except Exception:  # noqa: BLE001 - an unreadable binding store is unknown, not unbound
            return None
        return {
            str(row["source_deployment_id"]) for row in rows or []
            if isinstance(row, dict) and row.get("tenant_id") == tenant_id
            and row.get("canonical_agent_entity_id") == canonical_agent_entity_id
            and row.get("binding_authority") == "tenant_admin_explicit"
            and row.get("source_agent_ref") == runtime_ref and row.get("source_deployment_id")
        }

    async def _bound_runtime_refs(self, tenant_id: str, canonical_agent_entity_id: str) -> Optional[set[str]]:
        """Runtime source refs actively bound to a canonical Agent; None when unreadable."""
        try:
            rows = await self._identity_bindings.find_many(
                filters={"tenant_id": tenant_id, "canonical_agent_entity_id": canonical_agent_entity_id,
                         "status": "active"},
                limit=_BINDING_SCAN + 1,
            )
        except Exception:  # noqa: BLE001 - an unreadable binding store is unknown, not empty
            return None
        if len(rows or []) > _BINDING_SCAN:
            # A capped reverse scan could hide a second runtime ref behind
            # duplicate namespaced bindings to the first: ambiguous, never a pick.
            return {_BINDING_SCAN_CAPPED, "reverse"}
        refs = {
            str(row["source_agent_ref"]) for row in rows or []
            if isinstance(row, dict) and row.get("tenant_id") == tenant_id
            and row.get("canonical_agent_entity_id") == canonical_agent_entity_id
            and row.get("binding_authority") == "tenant_admin_explicit"
            and isinstance(row.get("source_agent_ref"), str) and row["source_agent_ref"].strip()
        }
        if len(refs) != 1:
            return refs
        # Forward ownership: the one runtime ref must not also be bound to another
        # canonical Agent (for example through a different namespace binding). A
        # conflict, or a forward scan that reached its cap, reads as ambiguous to
        # every caller: the conflicting canonical ids (or a cap marker) join the set.
        ref = next(iter(refs))
        try:
            forward = await self._identity_bindings.find_many(
                filters={"tenant_id": tenant_id, "source_agent_ref": ref, "status": "active"},
                limit=_BINDING_SCAN + 1,
            )
        except Exception:  # noqa: BLE001 - an unreadable forward check is unknown, not owned
            return None
        if len(forward or []) > _BINDING_SCAN:
            return {ref, _BINDING_SCAN_CAPPED}
        others = {
            str(row["canonical_agent_entity_id"]) for row in forward or []
            if isinstance(row, dict) and row.get("tenant_id") == tenant_id
            and row.get("source_agent_ref") == ref
            and row.get("binding_authority") == "tenant_admin_explicit"
            and isinstance(row.get("canonical_agent_entity_id"), str)
            and row["canonical_agent_entity_id"].strip()
            and row["canonical_agent_entity_id"] != canonical_agent_entity_id
        }
        return refs | others

    async def risk_signals(self, tenant_id: str, agent_id: str, limit: int) -> list[dict[str, Any]]:
        return await self._risks.find_many(
            filters={"tenant_id": tenant_id, "agent_id": agent_id}, limit=limit + 1
        )

    async def canonical_risk_summary(
        self,
        tenant_id: str,
        agent_id: str,
        canonical_agent_entity_id: str,
        limit: int,
    ) -> Agent360ReadBatch:
        """Read current Risk360 for one resolved Agent after affirmative consent.

        Raw ``obs_agent_risk_signals`` are deliberately not used here. Risk
        facts enter Agent360 only from the canonical tenant + typed-subject
        Risk360 reader, and only after current analytics consent returns its
        authoritative receipt for the same canonical Agent subject.
        """
        if not all(
            isinstance(value, str) and value.strip()
            for value in (tenant_id, agent_id, canonical_agent_entity_id)
        ):
            return Agent360ReadBatch(rows=[], scope_known=False)

        consent_reader = self._risk_consent_reader
        if consent_reader is None:
            from governance.consent.authority import evaluate_consent_with_receipt

            consent_reader = evaluate_consent_with_receipt
            self._risk_consent_reader = consent_reader
        consent = await consent_reader(
            tenant_id=tenant_id,
            subject_id=canonical_agent_entity_id,
            anonymous_id=None,
            purpose="analytics",
        )
        receipt_id = getattr(consent, "receipt_id", None)
        if getattr(consent, "allowed", False) is not True or not (
            isinstance(receipt_id, str)
            and receipt_id.strip()
            and receipt_id == receipt_id.strip()
        ):
            return Agent360ReadBatch(
                rows=[
                    {
                        "tenant_id": tenant_id,
                        "agent_id": agent_id,
                        "canonical_agent_entity_id": canonical_agent_entity_id,
                        "subject_kind": "agent",
                        "subject_id": canonical_agent_entity_id,
                        "state": "suppressed",
                        "reason": "agent_analytics_consent_not_established",
                    }
                ]
            )

        from urllib.parse import quote

        consent_ref = EvidenceRef(
            id=receipt_id,
            type="event",
            source="governance.consent.authority",
            observedAt=_utc_now_iso(),
            uri=f"store://consent_receipts/{quote(receipt_id, safe='')}",
        )
        risk_provider = self._risk360_provider
        if risk_provider is None:
            from intelligence.risk360.provider import Risk360Provider

            risk_provider = Risk360Provider()
            self._risk360_provider = risk_provider
        risk_request = ProjectionRequest(
            projectionId="risk360",
            tenantId=tenant_id,
            subject=ProjectionSubject(kind="agent", id=canonical_agent_entity_id),
            page={"limit": min(max(limit, 1), MAX_READ_LIMIT)},
            includeSections=["summary", "state", "evidence", "findings"],
            includeClaims=True,
        )
        risk_context = ProjectionContext(
            projectionId="risk360",
            tenantId=tenant_id,
            registryState="in_flight",
            dependencyState=[],
            warnings=[],
        )
        result = await risk_provider.project(risk_request, risk_context)
        if result.projectionId != "risk360" or result.tenantId != tenant_id:
            return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)

        sections = {section.id: section for section in result.sections}
        if len(sections) != len(result.sections):
            return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)
        summary = sections.get("summary")
        risk_state = sections.get("state")
        evidence = sections.get("evidence")
        findings = sections.get("findings")
        expected_subject = {"kind": "agent", "id": canonical_agent_entity_id}
        for section in (summary, risk_state, evidence, findings):
            if section is None or not isinstance(section.content, dict):
                return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)
            if section.content.get("tenantId") != tenant_id:
                return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)
            if section.id != "evidence" and section.content.get("subject") != expected_subject:
                return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)

        risk_claims: list[ClaimEnvelope] = []
        for claim in result.claims:
            if "risk_summary" not in (claim.domainSlotIds or []):
                continue
            if claim.subject.kind != "agent" or claim.subject.id != canonical_agent_entity_id:
                return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)
            if not claim.evidenceRefs:
                continue
            if any(not ref.id.strip() or not ref.source.strip() for ref in claim.evidenceRefs):
                return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)
            risk_claims.append(claim)

        raw_evidence = evidence.content.get("evidence")
        if not isinstance(raw_evidence, list):
            return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)
        try:
            evidence_refs = [EvidenceRef.model_validate(ref) for ref in raw_evidence]
        except Exception:  # noqa: BLE001 - malformed canonical evidence fails closed
            return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)
        if any(not ref.id.strip() or not ref.source.strip() for ref in evidence_refs):
            return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)

        coverage = findings.content.get("requiredSlotCoverage")
        coverage = coverage.get("risk_summary") if isinstance(coverage, dict) else None
        coverage = coverage if isinstance(coverage, dict) else {"state": "unknown"}
        if coverage.get("state") == "degraded":
            state = "degraded"
            reason = str(coverage.get("reason") or "canonical_risk_summary_read_incomplete")
        elif risk_claims:
            # Risk360 does not attest an Agent-specific freshness SLA, so its
            # exact evidence is useful but never presented as full coverage.
            state = "partial"
            reason = "canonical_risk360_evidence_available_agent_freshness_unassessed"
        else:
            state = "unknown"
            reason = str(
                coverage.get("reason") or "canonical_risk_summary_evidence_unavailable"
            )

        summary_content = summary.content
        state_content = risk_state.content
        if not isinstance(state_content.get("dimensionStates", []), list):
            return Agent360ReadBatch(rows=[], scope_mismatch=True, scope_known=False)
        evidence_refs = _dedupe_refs(evidence_refs)
        row = {
            "tenant_id": tenant_id,
            "agent_id": agent_id,
            "canonical_agent_entity_id": canonical_agent_entity_id,
            "subject_kind": "agent",
            "subject_id": canonical_agent_entity_id,
            "state": state,
            "reason": reason,
            "summary": summary_content,
            "dimension_states": state_content.get("dimensionStates", []),
            "assessment_coverage": coverage,
            "assessment_section_state": summary.state,
            "risk_state_section_state": risk_state.state,
            "freshness": {
                "state": "not_assessed",
                "slaSeconds": None,
                "reason": "agent_risk_freshness_sla_not_configured",
            },
            "evidence_refs": [ref.model_dump(mode="json") for ref in evidence_refs],
            "consent_evidence_ref": consent_ref.model_dump(mode="json"),
            "claims": risk_claims[: min(max(limit, 1), MAX_READ_LIMIT)],
            "contagion_state": "unknown",
            "contagion_reason": (
                "Risk360 does not establish causal social or financial contagion"
            ),
            "canonical_authorities": ["risk_assessments", "risk_signals"],
        }
        return Agent360ReadBatch(
            rows=[row],
            truncated=len(risk_claims) > min(max(limit, 1), MAX_READ_LIMIT),
        )

    async def agentic_provenance(
        self,
        tenant_id: str,
        agent_id: str,
        queries: list[AgenticProvenanceQuery],
        limit: int,
    ) -> Agent360ReadBatch:
        if not tenant_id or not agent_id:
            return Agent360ReadBatch(rows=[], scope_known=False)
        foreign = [
            query
            for query in queries
            if query.evidence_ref.tenant_id != tenant_id
            or query.evidence_ref.agent_id != agent_id
        ]
        scoped_queries = [query for query in queries if query not in foreign]
        batch = await read_agentic_provenance_records(
            tenant_id=tenant_id,
            queries=scoped_queries[:limit],
        )
        return Agent360ReadBatch(
            rows=batch.rows,
            truncated=batch.truncated or len(scoped_queries) > limit,
            scope_mismatch=batch.scope_mismatch or bool(foreign),
            scope_known=batch.scope_known,
        )

    async def behavior_read_model(
        self, tenant_id: str, agent_id: str, *, canonical_agent_id: Optional[str] = None
    ) -> Agent360ReadBatch:
        """Rebuild the behavior read model with the route's shared builder.

        Identity is already composed by Agent360 itself, so continuity review
        items are not re-read here."""
        from actions.agent.behavior_read_model import build_agent_behavior_read_model

        deployments = None
        if canonical_agent_id is not None:
            deployments = await self.bound_deployments(tenant_id, canonical_agent_id, agent_id)
            if not deployments:
                raise RuntimeError("the bound deployments for this canonical agent could not be read")
        model = await build_agent_behavior_read_model(
            tenant_id, agent_id, include_reviews=False, deployments=deployments,
            canonical_agent_id=canonical_agent_id)
        return Agent360ReadBatch(rows=[model], truncated=bool(model.get("source_truncated")))

    async def communications(self, tenant_id: str, agent_id: str, limit: int) -> Agent360ReadBatch:
        """Join observed messages to an agent only through its tenant inbox rows.

        Message rows have no ``agent_id`` of their own. The inbox record's
        tenant-scoped ``agent_id`` is an observed source reference, not a
        canonical identity binding; free-form message fields such as addresses
        and subjects are never used to resolve the agent.
        """
        inbox_limit = min(max(limit, 1), MAX_READ_LIMIT)
        raw_inboxes = await self._inboxes.find_many(
            filters={"tenant_id": tenant_id, "agent_id": agent_id},
            limit=inbox_limit + 1,
        )
        if not isinstance(raw_inboxes, list):
            raise TypeError("agent inbox source returned an invalid contract")

        truncated = len(raw_inboxes) > inbox_limit
        inboxes: list[dict[str, Any]] = []
        scope_mismatch = False
        for row in raw_inboxes[:inbox_limit]:
            if not isinstance(row, dict):
                scope_mismatch = True
                continue
            if row.get("tenant_id") != tenant_id or row.get("agent_id") != agent_id:
                scope_mismatch = True
                continue
            inbox_id = _first(row, "inbox_obs_id", "id")
            if inbox_id is None:
                scope_mismatch = True
                continue
            inbox_ref = _evidence_ref(
                row,
                source="obs_agent_inboxes",
                id_keys=("inbox_obs_id", "id"),
                time_keys=("observed_at", "received_at"),
            )
            if inbox_ref is None:
                scope_mismatch = True
                continue
            inboxes.append(
                {
                    **row,
                    "_resolved_inbox_id": inbox_id,
                    "_resolved_inbox_evidence_ref": inbox_ref.model_dump(mode="json"),
                }
            )

        messages: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for inbox in inboxes:
            remaining = limit - len(messages)
            if remaining <= 0:
                truncated = True
                break
            inbox_id = inbox["_resolved_inbox_id"]
            raw_messages = await self._messages.find_many(
                filters={"tenant_id": tenant_id, "inbox_obs_id": inbox_id},
                limit=remaining + 1,
            )
            if not isinstance(raw_messages, list):
                raise TypeError("agent message source returned an invalid contract")
            if len(raw_messages) > remaining:
                truncated = True
                raw_messages = raw_messages[:remaining]
            for row in raw_messages:
                if not isinstance(row, dict):
                    scope_mismatch = True
                    continue
                if row.get("tenant_id") != tenant_id or row.get("inbox_obs_id") != inbox_id:
                    scope_mismatch = True
                    continue
                message_id = _first(row, "message_obs_id", "id")
                if message_id is None:
                    scope_mismatch = True
                    continue
                if message_id in seen_ids:
                    continue
                seen_ids.add(message_id)
                messages.append(
                    {
                        **row,
                        "agent_id": agent_id,
                        "subject_binding_basis": "exact_tenant_inbox_agent_id",
                        "inbox_evidence_ref": inbox["_resolved_inbox_evidence_ref"],
                    }
                )
        return Agent360ReadBatch(
            rows=messages[:limit],
            truncated=truncated or len(messages) > limit,
            scope_mismatch=scope_mismatch,
        )


@dataclass(frozen=True)
class _Read:
    rows: Optional[list[dict[str, Any]]]
    available: bool
    truncated: bool = False
    scope_mismatch: bool = False
    scope_known: bool = True


@dataclass(frozen=True)
class _TemporalSlice:
    rows: list[dict[str, Any]]
    omitted_undated: int = 0
    invalid_window: bool = False
    historical_replay_unavailable: bool = False


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _first(row: dict[str, Any], *keys: str) -> Optional[str]:
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value)
    return None


def _safe_strings(value: Any, *, cap: int = 100) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value[:cap] if isinstance(item, (str, int))]


def _evidence_ref(
    row: dict[str, Any], *, source: str, id_keys: tuple[str, ...], time_keys: tuple[str, ...]
) -> Optional[EvidenceRef]:
    evidence_id = _first(row, *id_keys)
    if evidence_id is None:
        return None
    observed_at = _first(row, *time_keys)
    return EvidenceRef(
        id=evidence_id,
        type="entity"
        if source in {"agent_configs", "entities", "agent_deployment_identity_bindings"}
        else "relationship"
        if source == "delegations"
        else "event",
        source=source,
        observedAt=observed_at,
    )


def _dedupe_refs(refs: list[EvidenceRef]) -> list[EvidenceRef]:
    seen: set[tuple[str, str]] = set()
    result: list[EvidenceRef] = []
    for ref in refs:
        key = (ref.source, ref.id)
        if key not in seen:
            seen.add(key)
            result.append(ref)
    return result


def _dedupe_json_refs(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    result: list[dict[str, Any]] = []
    for ref in refs:
        source = ref.get("source")
        evidence_id = ref.get("id")
        if not isinstance(source, str) or not isinstance(evidence_id, str):
            continue
        key = (source, evidence_id)
        if key not in seen:
            seen.add(key)
            result.append(ref)
    return result


def _safe_delegation(
    row: dict[str, Any], *, relation: str, active: bool, conflicted: bool = False
) -> dict[str, Any]:
    evidence_ref = _evidence_ref(
        row,
        source="delegations",
        id_keys=("delegation_id", "id"),
        time_keys=("starts_at",),
    )
    scope = row.get("scope")
    scope_view: Optional[dict[str, Any]] = None
    if isinstance(scope, dict):
        scope_view = {
            "actions": _safe_strings(scope.get("actions")),
            "resources": _safe_strings(scope.get("resources")),
        }
        if (max_amount := _first(scope, "max_amount")) is not None:
            scope_view["maxAmount"] = max_amount
    return {
        "delegationId": _first(row, "delegation_id", "id"),
        "evidenceRef": evidence_ref.model_dump(mode="json") if evidence_ref else None,
        "relationToSubject": relation,
        "grantorEntityId": _first(row, "grantor_entity_id"),
        "granteeEntityId": _first(row, "grantee_entity_id"),
        "authorizationKind": _first(row, "authorization_kind"),
        "capabilityId": _first(row, "capability_id"),
        "serverRef": _first(row, "server_ref"),
        "capabilityObserved": (
            row.get("capability_observed")
            if isinstance(row.get("capability_observed"), bool)
            else None
        ),
        "scope": scope_view,
        "startsAt": _first(row, "starts_at"),
        "endsAt": _first(row, "ends_at"),
        "revokedAt": _first(row, "revoked_at"),
        "recordState": (
            "conflicted"
            if conflicted
            else "active_as_reported_by_repository"
            if active
            else "not_evaluated"
        ),
        "authorizationDecision": "unknown",
        "authorizationDecisionReason": (
            "stored delegation scope is evidence; effective action/resource policy was not evaluated"
        ),
    }


def _delegation_snapshot_differences(left: dict[str, Any], right: dict[str, Any]) -> list[str]:
    """Return authority-relevant fields that disagree across repository reads.

    ``active_for`` is cached, while ``find_many`` reads the canonical delegation row.
    Matching only by ID can therefore attach a stale active status to a newer revoked,
    expired, or scope-changed record. Keep the comparison limited to the fields that
    describe the delegation and its validity; repository metadata is not authority.
    """

    values = {
        "delegation_id": (
            _first(left, "delegation_id", "id"),
            _first(right, "delegation_id", "id"),
        ),
        "tenant_id": (left.get("tenant_id"), right.get("tenant_id")),
        "grantor_entity_id": (left.get("grantor_entity_id"), right.get("grantor_entity_id")),
        "grantee_entity_id": (left.get("grantee_entity_id"), right.get("grantee_entity_id")),
        "scope": (left.get("scope"), right.get("scope")),
        "authorization_kind": (left.get("authorization_kind"), right.get("authorization_kind")),
        "capability_id": (left.get("capability_id"), right.get("capability_id")),
        "server_ref": (left.get("server_ref"), right.get("server_ref")),
        "capability_observed": (
            left.get("capability_observed"),
            right.get("capability_observed"),
        ),
        "starts_at": (left.get("starts_at"), right.get("starts_at")),
        "ends_at": (left.get("ends_at"), right.get("ends_at")),
        "revoked_at": (left.get("revoked_at"), right.get("revoked_at")),
        "revoked_by_entity_id": (
            left.get("revoked_by_entity_id"),
            right.get("revoked_by_entity_id"),
        ),
    }
    return sorted(field for field, pair in values.items() if pair[0] != pair[1])


def _timestamp(row: dict[str, Any], keys: tuple[str, ...]) -> Optional[str]:
    return _first(row, *keys)


def _temporal_slice(
    rows: list[dict[str, Any]],
    *,
    request: ProjectionRequest,
    time_keys: tuple[str, ...],
) -> _TemporalSlice:
    """Apply event-time filters without claiming bitemporal reconstruction."""
    mode = request.temporalMode or "window"
    time_range = request.timeRange

    if mode in {"as_of", "compare"}:
        # These repositories do not provide a temporal replay/read-as-of API.
        # Do not present current rows as a reconstructed historical answer.
        return _TemporalSlice(rows=[], historical_replay_unavailable=True)

    lower = upper = None
    if time_range is not None:
        if time_range.from_:
            lower, error = try_parse_instant(time_range.from_)
            if error:
                return _TemporalSlice(rows=[], invalid_window=True)
        if time_range.to:
            upper, error = try_parse_instant(time_range.to)
            if error:
                return _TemporalSlice(rows=[], invalid_window=True)
    if lower is not None and upper is not None and upper < lower:
        return _TemporalSlice(rows=[], invalid_window=True)
    if lower is None and upper is None:
        return _TemporalSlice(rows=list(rows))

    selected: list[dict[str, Any]] = []
    omitted_undated = 0
    for row in rows:
        raw = _timestamp(row, time_keys)
        instant, error = try_parse_instant(raw) if raw is not None else (None, "timestamp_invalid")
        if error is not None or instant is None:
            omitted_undated += 1
            continue
        if lower is not None and instant < lower:
            continue
        if upper is not None and instant > upper:
            continue
        selected.append(row)
    return _TemporalSlice(rows=selected, omitted_undated=omitted_undated)


def _agentic_provenance_queries(
    *,
    tenant_id: str,
    agent_id: str,
    activities: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    risks: list[dict[str, Any]],
) -> tuple[list[AgenticProvenanceQuery], int, int]:
    """Build exact Bronze lookups from admitted compatibility rows only."""
    groups = (
        (
            activities,
            "obs_agent_activities",
            ("observation_id", "activity_id", "id"),
            ("observed_at", "occurred_at"),
            None,
        ),
        (
            tools,
            "obs_agent_tools",
            ("invocation_id", "tool_id", "id"),
            ("observed_at", "occurred_at"),
            "agent_tool_invocation_observed",
        ),
        (
            risks,
            "obs_agent_risk_signals",
            ("signal_id", "id"),
            ("detected_at", "observed_at"),
            "agent_risk_signal_observed",
        ),
    )
    queries: list[AgenticProvenanceQuery] = []
    unlinked = 0
    mismatched = 0
    for rows, source, id_keys, time_keys, fixed_event_type in groups:
        for row in rows:
            evidence_id = _first(row, *id_keys)
            event_id = row.get("canonical_event_id")
            schema_version = row.get("canonical_event_schema_version")
            event_type = fixed_event_type or _first(row, "event_name")
            if not event_id or not schema_version:
                unlinked += 1
                continue
            if (
                row.get("tenant_id") != tenant_id
                or row.get("agent_id") != agent_id
                or not isinstance(evidence_id, str)
                or not isinstance(event_id, str)
                or not isinstance(schema_version, str)
                or not isinstance(event_type, str)
            ):
                mismatched += 1
                continue
            try:
                reference = AgentEvidenceReference(
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    source=source,
                    id=evidence_id,
                    observed_at=_timestamp(row, time_keys),
                    event_type=event_type,
                )
            except Exception:  # noqa: BLE001 - invalid refs cannot back an evidence claim
                mismatched += 1
                continue
            queries.append(
                AgenticProvenanceQuery(
                    bronze_event_id=event_id,
                    bronze_schema_version=schema_version,
                    evidence_ref=reference,
                )
            )
    return queries, unlinked, mismatched


class Agent360Provider:
    """Read-only, tenant-scoped IntelligenceProjectionProvider for ``agent360``."""

    projection_id = "agent360"
    contract_version = INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION
    graph_mutation_policy = "read_only"

    def __init__(
        self,
        source: Optional[Agent360Source] = None,
        *,
        risk_slot_authorizer: Optional[Any] = None,
        attribution_timeline_reads: Optional[Any] = None,
    ) -> None:
        self._source = source if source is not None else RepositoryAgent360Source()
        # WO-13 timeline reads (TimelineReads); None uses the governed reads.
        self._attribution_timeline_reads = attribution_timeline_reads
        # ProjectionContext contains no outer slot-policy or capability
        # decision. A nested Risk360 read therefore requires an explicit
        # caller-supplied authorization seam and fails closed by default.
        self._risk_slot_authorizer = risk_slot_authorizer

    async def project(
        self,
        request: ProjectionRequest,
        context: ProjectionContext,
    ) -> ProjectionResult:
        """Compose evidence-backed agent sections; no writes or policy decisions."""
        if request.subject.kind not in {"agent", "entity"}:
            return self._unsupported_subject(request, context)

        if request.temporalMode in {"as_of", "compare"}:
            return self._unsupported_temporal_mode(request, context)

        tenant_id = request.tenantId
        agent_id = request.subject.id
        limit = min(
            max(request.page.limit if request.page else DEFAULT_READ_LIMIT, 1), MAX_READ_LIMIT
        )
        names = (
            "config",
            "actor_identity",
            "executions",
            "incoming_delegations",
            "outgoing_delegations",
            "active_delegations",
            "activities",
            "tools",
            "capability_access_profile",
            "communications",
        )
        loaders = {
            "config": lambda: self._source.agent_configs(tenant_id, agent_id),
            "actor_identity": lambda: self._source.actor_identity(tenant_id, agent_id),
            "executions": lambda: self._source.executions(tenant_id, agent_id, limit),
            "incoming_delegations": lambda: self._source.incoming_delegations(
                tenant_id, agent_id, limit
            ),
            "outgoing_delegations": lambda: self._source.outgoing_delegations(
                tenant_id, agent_id, limit
            ),
            "active_delegations": lambda: self._source.active_incoming_delegations(
                tenant_id, agent_id
            ),
            "activities": lambda: self._source.activities(tenant_id, agent_id, limit),
            "tools": lambda: self._source.tools(tenant_id, agent_id, limit),
            "capability_access_profile": lambda: self._source.capability_access_profile(
                tenant_id, agent_id, delegation_agent_id or ""
            ),
            "communications": lambda: self._source.communications(tenant_id, agent_id, limit),
        }
        # Resolve identity before delegation reads. Agent executions/configs
        # use their runtime/source ID, while grantor/grantee references use a
        # canonical entity ID. Reading delegations with the source ID can make
        # real authority records look like an empty grant set.
        identity_prefetched = await self._safe_read(
            "actor_identity", loaders["actor_identity"], limit
        )
        identity_rows, identity_mismatch = self._tenant_agent_identity(
            identity_prefetched, tenant_id, agent_id
        )
        canonical_actor_ids = {
            row["canonical_agent_entity_id"]
            for row in identity_rows
            if isinstance(row.get("canonical_agent_entity_id"), str)
        }
        delegation_agent_id = (
            next(iter(canonical_actor_ids))
            if identity_prefetched.available
            and not identity_prefetched.truncated
            and not identity_mismatch
            and identity_prefetched.scope_known
            and len(canonical_actor_ids) == 1
            else None
        )

        if request.subject.kind == "entity":
            is_canonical_agent = (
                delegation_agent_id == agent_id
                and len(identity_rows) == 1
                and identity_rows[0].get("identity_binding_authority") == "canonical_agent_entity"
            )
            if not is_canonical_agent:
                return self._unsupported_subject(
                    request,
                    context,
                    reason=(
                        "entity subject is not verified as the tenant-owned canonical Agent entity"
                    ),
                    degraded_reason="agent_entity_subject_unresolved",
                )

        async def unresolved_delegation_read() -> Agent360ReadBatch:
            # No canonical party means delegation absence cannot be asserted.
            return Agent360ReadBatch(rows=[], scope_known=False)

        delegation_id = delegation_agent_id or ""
        loaders["incoming_delegations"] = lambda: (
            self._source.incoming_delegations(tenant_id, delegation_id, limit)
            if delegation_agent_id is not None
            else unresolved_delegation_read()
        )
        loaders["outgoing_delegations"] = lambda: (
            self._source.outgoing_delegations(tenant_id, delegation_id, limit)
            if delegation_agent_id is not None
            else unresolved_delegation_read()
        )
        loaders["active_delegations"] = lambda: (
            self._source.active_incoming_delegations(tenant_id, delegation_id)
            if delegation_agent_id is not None
            else unresolved_delegation_read()
        )
        async def unresolved_communication_read() -> Agent360ReadBatch:
            # An observed inbox's agent_id is a source claim. Do not read or
            # project its messages into an Agent frame until the requested
            # source reference resolves to exactly one tenant-owned Agent.
            return Agent360ReadBatch(rows=[], scope_known=False)

        loaders["communications"] = lambda: (
            self._source.communications(tenant_id, agent_id, limit)
            if delegation_agent_id is not None
            else unresolved_communication_read()
        )
        async def not_applicable_capability_profile() -> Agent360ReadBatch:
            # Capability installations are keyed by the runtime agent reference.
            # An entity subject has no exact runtime-id join in this provider.
            return Agent360ReadBatch(
                rows=[
                    {
                        "tenant_id": tenant_id,
                        "agent_id": agent_id,
                        "not_applicable": True,
                        "profile": None,
                    }
                ]
            )

        if request.subject.kind != "agent":
            loaders["capability_access_profile"] = not_applicable_capability_profile
        elif delegation_agent_id is None:
            async def unresolved_capability_profile() -> Agent360ReadBatch:
                return Agent360ReadBatch(rows=[], scope_known=False)

            loaders["capability_access_profile"] = unresolved_capability_profile

        risk_summary_loader = getattr(self._source, "canonical_risk_summary", None)
        risk_policy_allowed = (
            await self._risk_slot_authorized(
                tenant_id=tenant_id,
                request_subject=request.subject,
                canonical_agent_entity_id=delegation_agent_id,
                context=context,
            )
            if delegation_agent_id is not None
            and request.asOf is None
            and context.asOf is None
            and request.timeRange is None
            else False
        )
        if (
            delegation_agent_id is not None
            and request.asOf is None
            and context.asOf is None
            and request.timeRange is None
            and risk_policy_allowed
            and callable(risk_summary_loader)
        ):
            risk_summary_read = await self._safe_read(
                "risk_summary",
                lambda: risk_summary_loader(
                    tenant_id,
                    agent_id,
                    delegation_agent_id,
                    limit,
                ),
                1,
            )
        elif (
            delegation_agent_id is None
            or request.timeRange is not None
            or request.asOf is not None
            or context.asOf is not None
        ):
            # Do not join current risk to an unresolved identity or historical
            # request. Risk360 does not expose bitemporal Agent replay.
            risk_summary_read = _Read(rows=[], available=True, scope_known=False)
        elif not risk_policy_allowed:
            # No current slot-policy/capability decision is available in the
            # projection request/context, so do not perform a nested read.
            risk_summary_read = _Read(
                rows=[
                    {
                        "tenant_id": tenant_id,
                        "agent_id": agent_id,
                        "canonical_agent_entity_id": delegation_agent_id,
                        "subject_kind": "agent",
                        "subject_id": delegation_agent_id,
                        "state": "suppressed",
                        "reason": "agent_risk_slot_policy_or_capability_not_established",
                    }
                ],
                available=True,
            )
        else:
            risk_summary_read = _Read(rows=None, available=False)

        names_to_read = tuple(name for name in names if name != "actor_identity")
        reads = await asyncio.gather(
            *(self._safe_read(name, loaders[name], limit) for name in names_to_read)
        )
        data = dict(zip(names_to_read, reads))
        if identity_prefetched is not None:
            data["actor_identity"] = identity_prefetched
        # Legacy raw observations are intentionally not read: they have no
        # demonstrated canonical identity/evidence/policy join here. The
        # canonical Risk360 read is the only risk content source.
        data["risk_signals"] = _Read(rows=[], available=True)
        data["risk_summary"] = risk_summary_read
        execution_rows_for_identity, _ = self._tenant_agent_rows(
            data["executions"], tenant_id, agent_id
        )
        principal_user_ids = {
            principal_id
            for row in execution_rows_for_identity
            if (principal_id := _first(row, "initiating_principal_user_id")) is not None
        }
        if principal_user_ids:
            principal_identity_read = await self._safe_read(
                "principal_identities",
                lambda: self._source.principal_identities(
                    tenant_id, principal_user_ids, limit
                ),
                limit,
            )
        else:
            principal_identity_read = _Read(rows=[], available=True)
        data["principal_identities"] = principal_identity_read
        degraded_reasons = [
            self._reason_for(name) for name, read in data.items() if not read.available
        ]
        degraded_reasons.extend(
            f"{name}_read_truncated" for name, read in data.items() if read.truncated
        )

        config_rows, config_mismatch = self._tenant_agent_rows(data["config"], tenant_id, agent_id)
        actor_identity_rows, actor_identity_mismatch = self._tenant_agent_identity(
            data["actor_identity"], tenant_id, agent_id
        )
        canonical_actor_ids = {row["canonical_agent_entity_id"] for row in actor_identity_rows}
        actor_identity_conflict = len(canonical_actor_ids) > 1
        actor_identity_read_complete = (
            data["actor_identity"].available
            and not data["actor_identity"].truncated
            and not actor_identity_mismatch
            and data["actor_identity"].scope_known
        )
        resolved_canonical_actor = (
            next(iter(canonical_actor_ids))
            if actor_identity_read_complete and len(canonical_actor_ids) == 1
            else None
        )
        actor_identity_state = (
            "conflicted"
            if actor_identity_conflict or actor_identity_mismatch
            else "matched"
            if resolved_canonical_actor is not None
            else "unknown"
        )
        actor_identity_refs = [
            ref.model_dump(mode="json")
            for row in actor_identity_rows
            if (
                ref := self._ref_one(
                    row,
                    row["identity_evidence_source"],
                    ("identity_evidence_id",),
                    ("identity_bound_at",),
                )
            )
        ]
        risk_summary_rows, risk_summary_mismatch = self._tenant_agent_risk_summary(
            data["risk_summary"],
            tenant_id=tenant_id,
            agent_id=agent_id,
            canonical_agent_entity_id=resolved_canonical_actor,
        )
        if risk_summary_mismatch:
            data["risk_summary"] = replace(data["risk_summary"], scope_mismatch=True)
            risk_summary_rows = []
        risk_summary_row = risk_summary_rows[0] if risk_summary_rows else None
        if not data["risk_summary"].available:
            risk_summary_state = "degraded"
            risk_summary_reason = REASON_RISK_UNAVAILABLE
        elif data["risk_summary"].scope_mismatch or risk_summary_mismatch:
            risk_summary_state = "degraded"
            risk_summary_reason = "agent_risk_summary_scope_mismatch"
        elif data["risk_summary"].truncated:
            risk_summary_state = "degraded"
            risk_summary_reason = "agent_risk_summary_read_truncated"
        elif risk_summary_row is not None:
            risk_summary_state = risk_summary_row["state"]
            risk_summary_reason = risk_summary_row["reason"]
        elif not data["risk_summary"].scope_known:
            risk_summary_state = "unknown"
            risk_summary_reason = (
                "agent_identity_or_current_risk_scope_unavailable"
                if resolved_canonical_actor is None
                else "agent_risk_historical_replay_unavailable"
            )
        else:
            risk_summary_state = "unknown"
            risk_summary_reason = "canonical_risk_summary_not_available"

        canonical_risk_evidence: list[EvidenceRef] = []
        canonical_risk_claims: list[ClaimEnvelope] = []
        consent_evidence: Optional[EvidenceRef] = None
        if risk_summary_row is not None and risk_summary_state == "partial":
            canonical_risk_evidence = [
                EvidenceRef.model_validate(ref)
                for ref in risk_summary_row["evidence_refs"]
            ]
            consent_evidence = EvidenceRef.model_validate(
                risk_summary_row["consent_evidence_ref"]
            )
            identity_refs = [EvidenceRef.model_validate(ref) for ref in actor_identity_refs]
            canonical_risk_claims = [
                claim.model_copy(update={
                    "subject": request.subject,
                    "evidenceRefs": _dedupe_refs([*identity_refs, consent_evidence, *claim.evidenceRefs]),
                })
                for claim in risk_summary_row["claims"]
            ]
        risk_evidence_refs = _dedupe_refs(
            [
                *(EvidenceRef.model_validate(ref) for ref in actor_identity_refs),
                *canonical_risk_evidence,
                *([consent_evidence] if consent_evidence is not None else []),
            ]
        )
        social_risk_claims: list[ClaimEnvelope] = []
        social_authorized = (risk_policy_allowed and context.tenantId == tenant_id
                             and context.projectionId == "agent360" and any(
            authorization.tenantId == tenant_id
            and authorization.sourceSurfaceId == "agent360"
            and authorization.sourceSubject == request.subject
            and authorization.sourceSlotId == "risk_summary"
            and authorization.consumerProjectionId == "agent360"
            and authorization.targetProjectionId == "social360"
            and authorization.capabilityKey == "social360.read"
            and authorization.policyState == "allowed"
            and bool(authorization.policyIds) and bool(authorization.policyEvaluatedAt)
            for authorization in context.experience360ReadAuthorizations
        ))
        if (social_authorized and resolved_canonical_actor
                and request.temporalMode not in {"as_of", "compare", "relative"}):
            from actions.agent.social_risk_context import read_agent_social_risk_context

            try:
                social_rows = await read_agent_social_risk_context(
                    tenant_id=tenant_id, canonical_agent_id=resolved_canonical_actor
                )
            except Exception:  # noqa: BLE001 - social risk is independently fail-closed
                social_rows = []
            seen_social_ids: set[str] = set()
            for social_row in social_rows[:MAX_READ_LIMIT] if isinstance(social_rows, list) else []:
                if (not isinstance(social_row, dict) or social_row.get("tenant_id") != tenant_id
                        or social_row.get("canonical_agent_entity_id") != resolved_canonical_actor
                        or not isinstance(social_row.get("social_claim_id"), str)
                        or not social_row["social_claim_id"].strip()
                        or len(social_row["social_claim_id"]) > 256
                        or social_row["social_claim_id"] in seen_social_ids
                        or not isinstance(social_row.get("evidence_refs"), list)):
                    continue
                try:
                    refs = [EvidenceRef.model_validate(ref) for ref in social_row["evidence_refs"]]
                except Exception:  # noqa: BLE001 - invalid evidence must not be projected
                    continue
                sources = {ref.source for ref in refs}
                if ("entity_graph" not in sources or "relationship_facts" not in sources
                        or not any(source.startswith("risk_signals:") for source in sources)
                        or any(not ref.id or not ref.source for ref in refs)):
                    continue
                seen_social_ids.add(social_row["social_claim_id"])
                refs = _dedupe_refs([*(EvidenceRef.model_validate(ref) for ref in actor_identity_refs), *refs])
                risk_evidence_refs = _dedupe_refs([*risk_evidence_refs, *refs])
                social_risk_claims.append(ClaimEnvelope(
                    id=f"agent360:{social_row['social_claim_id']}", kind="agent_social_risk_context",
                    subject=request.subject, evidenceRefs=refs,
                    claims=["A registered social risk-context edge and a tenant risk signal share evidence involving this resolved Agent. This correlation does not establish risk causation, propagation, contagion, or loss."],
                    claimState=EpistemicStatus.CORRELATED, domainSlotIds=["risk_summary"],
                ))
        risk_summary_content: dict[str, Any] = {
            "state": risk_summary_state,
            "tenantId": tenant_id,
            "subject": (
                {"kind": "agent", "id": resolved_canonical_actor}
                if resolved_canonical_actor is not None
                else None
            ),
            "reason": risk_summary_reason,
            "freshness": (
                risk_summary_row.get("freshness")
                if risk_summary_row is not None
                else {
                    "state": "unknown",
                    "slaSeconds": None,
                    "reason": "agent_risk_freshness_sla_not_configured",
                }
            ),
            "evidenceRefs": [
                ref.model_dump(mode="json") for ref in risk_evidence_refs
            ],
            "contagion": {
                "state": "unknown",
                "reason": (
                    risk_summary_row.get("contagion_reason")
                    if risk_summary_row is not None
                    else "risk_slot_authority_not_available"
                ),
            },
            "socialRiskContext": {
                "state": "partial" if social_risk_claims else "unknown",
                "observedCorrelationCount": len(social_risk_claims) if social_risk_claims else None,
                "causalContagion": "unknown",
            },
        }
        if risk_summary_row is not None and risk_summary_state == "partial":
            risk_summary_content.update(
                {
                    "canonicalAgentIdentityJoin": {
                        "state": "resolved",
                        "canonicalAgentEntityId": resolved_canonical_actor,
                        "evidenceRefs": actor_identity_refs,
                        "joinBasis": "exact_tenant_agent_identity_authority",
                    },
                    "summary": risk_summary_row["summary"],
                    "dimensionStates": risk_summary_row["dimension_states"],
                    "assessmentCoverage": risk_summary_row["assessment_coverage"],
                    "assessmentSectionState": risk_summary_row[
                        "assessment_section_state"
                    ],
                    "riskStateSectionState": risk_summary_row["risk_state_section_state"],
                    "canonicalAuthorities": risk_summary_row["canonical_authorities"],
                }
            )
        if risk_summary_row is not None and risk_summary_state == "suppressed":
            # Denial metadata is generic and contains no risk result or receipt.
            risk_summary_content["reason"] = "agent_risk_summary_access_not_authorized"

        execution_rows, execution_mismatch = self._tenant_agent_rows(
            data["executions"], tenant_id, agent_id
        )
        activity_rows, activity_mismatch = self._tenant_agent_rows(
            data["activities"], tenant_id, agent_id
        )
        tool_rows, tool_mismatch = self._tenant_agent_rows(data["tools"], tenant_id, agent_id)
        risk_rows, risk_mismatch = self._tenant_agent_rows(
            data["risk_signals"], tenant_id, agent_id
        )
        communication_rows, communication_mismatch = self._tenant_agent_communications(
            data["communications"], tenant_id, agent_id
        )
        incoming_rows, incoming_mismatch = self._tenant_delegation_rows(
            data["incoming_delegations"],
            tenant_id,
            delegation_agent_id or "",
            "grantee_entity_id",
        )
        outgoing_rows, outgoing_mismatch = self._tenant_delegation_rows(
            data["outgoing_delegations"],
            tenant_id,
            delegation_agent_id or "",
            "grantor_entity_id",
        )
        active_rows, active_mismatch = self._tenant_delegation_rows(
            data["active_delegations"],
            tenant_id,
            delegation_agent_id or "",
            "grantee_entity_id",
        )
        principal_identity_rows, principal_identity_mismatch = (
            self._tenant_principal_identity_rows(
                data["principal_identities"], tenant_id, principal_user_ids
            )
        )
        capability_profile_rows, capability_profile_mismatch = (
            self._tenant_capability_access_profile_rows(
                data["capability_access_profile"],
                tenant_id,
                agent_id,
                delegation_agent_id,
            )
        )
        capability_profile_complete = self._capability_profile_complete(
            capability_profile_rows,
            data["capability_access_profile"],
            scope_mismatch=capability_profile_mismatch,
        )
        if capability_profile_rows and capability_profile_rows[0].get("not_applicable") is True:
            capability_profile_complete = True
        source_scope_mismatches = {
            "config": config_mismatch,
            "actor_identity": actor_identity_mismatch,
            "executions": execution_mismatch,
            "activities": activity_mismatch,
            "tools": tool_mismatch,
            "risk_signals": risk_mismatch,
            "risk_summary": risk_summary_mismatch,
            "communications": communication_mismatch,
            "incoming_delegations": incoming_mismatch,
            "outgoing_delegations": outgoing_mismatch,
            "active_delegations": active_mismatch,
            "principal_identities": principal_identity_mismatch,
            "capability_access_profile": capability_profile_mismatch,
        }
        data = {
            name: replace(read, scope_mismatch=read.scope_mismatch or source_scope_mismatches[name])
            for name, read in data.items()
        }
        data["capability_access_profile"] = replace(
            data["capability_access_profile"],
            scope_known=(
                data["capability_access_profile"].scope_known
                and capability_profile_complete
                and not capability_profile_mismatch
            ),
        )
        scope_mismatch = actor_identity_conflict or any(
            read.scope_mismatch for read in data.values()
        )
        execution_principals = self._execution_principals(execution_rows, read=data["executions"])
        execution_principal_identity = self._resolve_execution_principal_identity(
            execution_principals,
            read=data["principal_identities"],
            identity_rows=principal_identity_rows,
        )

        config = config_rows[0] if len(config_rows) == 1 else None
        config_conflict = len(config_rows) > 1
        config_ref = (
            self._ref_one(config, "agent_configs", ("agent_id",), ("created_at",))
            if config
            else None
        )
        if config_conflict:
            degraded_reasons.append("agent_config_identity_conflict")
        if actor_identity_conflict:
            degraded_reasons.append("agent_identity_binding_conflict")
        elif resolved_canonical_actor is None and any(
            (
                config_rows,
                execution_rows,
                activity_rows,
                tool_rows,
                risk_rows,
                communication_rows,
            )
        ):
            degraded_reasons.append("agent_identity_binding_unresolved")
        if scope_mismatch:
            degraded_reasons.append("agent_source_scope_mismatch")

        active_ids = {
            _first(row, "delegation_id", "id")
            for row in active_rows
            if _first(row, "delegation_id", "id") is not None
        }
        active_rows_by_id: dict[str, list[dict[str, Any]]] = {}
        for row in active_rows:
            row_id = _first(row, "delegation_id", "id")
            if row_id is not None:
                active_rows_by_id.setdefault(row_id, []).append(row)

        active_delegation_conflicts: dict[str, dict[str, Any]] = {}
        for row in incoming_rows:
            row_id = _first(row, "delegation_id", "id")
            if row_id is None:
                continue
            active_variants = active_rows_by_id.get(row_id, [])
            differing_fields = sorted(
                {
                    field
                    for active_row in active_variants
                    for field in _delegation_snapshot_differences(row, active_row)
                }
            )
            if not differing_fields:
                continue
            refs = [
                ref.model_dump(mode="json")
                for candidate in [row, *active_variants]
                if (
                    ref := self._ref_one(
                        candidate,
                        "delegations",
                        ("delegation_id", "id"),
                        ("starts_at",),
                    )
                )
            ]
            active_delegation_conflicts[row_id] = {
                "delegationId": row_id,
                "state": "conflicted",
                "differingFields": differing_fields,
                "reason": (
                    "tenant-scoped delegation and active-set repository reads disagreed; "
                    "active status is unknown"
                ),
                "evidenceRefs": _dedupe_json_refs(refs),
            }
        delegation_records: list[tuple[dict[str, Any], str, bool]] = []
        seen_delegation_ids: set[str] = set()
        for row in incoming_rows:
            row_id = _first(row, "delegation_id", "id")
            if row_id is not None and row_id not in seen_delegation_ids:
                seen_delegation_ids.add(row_id)
                delegation_records.append(
                    (
                        row,
                        "incoming",
                        row_id in active_ids and row_id not in active_delegation_conflicts,
                    )
                )
        for row in outgoing_rows:
            row_id = _first(row, "delegation_id", "id")
            if row_id is not None and row_id not in seen_delegation_ids:
                seen_delegation_ids.add(row_id)
                delegation_records.append((row, "outgoing", False))

        canonical_delegations: dict[str, dict[str, Any]] = {}
        ambiguous_delegation_ids: set[str] = set()
        for row in [*incoming_rows, *outgoing_rows]:
            row_id = _first(row, "delegation_id", "id")
            if row_id is None or row_id in ambiguous_delegation_ids:
                continue
            existing = canonical_delegations.get(row_id)
            if existing is not None and existing != row:
                canonical_delegations.pop(row_id, None)
                ambiguous_delegation_ids.add(row_id)
            else:
                canonical_delegations[row_id] = row

        delegation_party_entity_ids = {
            entity_id
            for row, _, _ in delegation_records
            for field in ("grantor_entity_id", "grantee_entity_id")
            if (entity_id := _first(row, field)) is not None
        }
        # A configured owner is a stored config reference, not proof of an
        # owner relationship. Resolve it only through the same exact,
        # tenant-scoped canonical entity authority used for delegation parties.
        configured_owner_entity_id = _first(config, "owner_entity_id") if config else None
        if configured_owner_entity_id is not None:
            delegation_party_entity_ids.add(configured_owner_entity_id)
        if delegation_party_entity_ids:
            party_identity_read = await self._safe_read(
                "delegation_parties",
                lambda: self._source.delegation_party_identities(
                    tenant_id, delegation_party_entity_ids
                ),
                len(delegation_party_entity_ids) + 1,
            )
        else:
            party_identity_read = _Read(rows=[], available=True)
        party_identity_rows, party_identity_mismatch = (
            self._tenant_delegation_party_identity_rows(
                party_identity_read, tenant_id, delegation_party_entity_ids
            )
        )
        party_identity_read = replace(
            party_identity_read,
            scope_mismatch=party_identity_read.scope_mismatch or party_identity_mismatch,
        )
        data["delegation_parties"] = party_identity_read
        scope_mismatch = scope_mismatch or party_identity_read.scope_mismatch
        if not party_identity_read.available:
            degraded_reasons.append("agent_delegation_party_identity_source_unavailable")
        if party_identity_read.truncated:
            degraded_reasons.append("agent_delegation_party_identity_read_truncated")
        if not party_identity_read.scope_known:
            degraded_reasons.append("agent_delegation_party_identity_scope_unknown")
        if party_identity_read.scope_mismatch:
            degraded_reasons.append("agent_delegation_party_identity_scope_mismatch")
        party_identity_rows_by_id: dict[str, list[dict[str, Any]]] = {}
        for row in party_identity_rows:
            entity_id = _first(row, "party_entity_id")
            if entity_id is not None:
                party_identity_rows_by_id.setdefault(entity_id, []).append(row)

        configured_owner_identity_view = self._delegation_party_identity_view(
            configured_owner_entity_id,
            read=party_identity_read,
            identity_rows_by_id=party_identity_rows_by_id,
            delegation_evidence_ref=config_ref,
        )
        configured_owner_identity_state = configured_owner_identity_view["state"]
        if configured_owner_entity_id is None:
            configured_owner_identity_view = {
                **configured_owner_identity_view,
                "reason": (
                    "no unique tenant-scoped agent configuration supplied owner_entity_id"
                    if config is None and (config_conflict or not data["config"].available)
                    else "agent configuration has no owner_entity_id reference"
                ),
            }
        if configured_owner_identity_state != "resolved":
            authority_unresolved_reason = (
                "agent_owner_identity_conflicted"
                if configured_owner_identity_state == "conflicted"
                else "agent_owner_identity_unresolved"
            )
            degraded_reasons.append(authority_unresolved_reason)

        owner_relationship_loader = getattr(self._source, "owner_relationships", None)
        if (
            callable(owner_relationship_loader)
            and configured_owner_identity_state == "resolved"
            and configured_owner_entity_id is not None
            and resolved_canonical_actor is not None
        ):
            owner_relationship_read = await self._safe_read(
                "owner_relationships",
                lambda: owner_relationship_loader(
                    tenant_id,
                    configured_owner_entity_id,
                    resolved_canonical_actor,
                ),
                MAX_AGENT_OWNER_EDGE_SCAN,
            )
        else:
            # A source reference or unresolved identity cannot authorize a
            # relationship lookup against a guessed graph subject.
            owner_relationship_read = _Read(rows=[], available=True, scope_known=False)
        owner_relationship_rows, owner_relationship_mismatch = (
            self._tenant_owner_relationship_rows(
                owner_relationship_read,
                tenant_id,
                configured_owner_entity_id,
                resolved_canonical_actor,
            )
        )
        owner_relationship_read = replace(
            owner_relationship_read,
            scope_mismatch=(
                owner_relationship_read.scope_mismatch or owner_relationship_mismatch
            ),
        )
        data["owner_relationships"] = owner_relationship_read
        scope_mismatch = scope_mismatch or owner_relationship_read.scope_mismatch
        if not owner_relationship_read.available:
            degraded_reasons.append("agent_owner_relationship_source_unavailable")
        if owner_relationship_read.truncated:
            degraded_reasons.append("agent_owner_relationship_read_truncated")
        if not owner_relationship_read.scope_known:
            degraded_reasons.append("agent_owner_relationship_scope_unknown")
        if owner_relationship_read.scope_mismatch:
            degraded_reasons.append("agent_owner_relationship_scope_mismatch")
        owner_relationship_refs = [
            EvidenceRef.model_validate(row["evidence_ref"])
            for row in owner_relationship_rows
        ]

        timeline_exec = _temporal_slice(
            execution_rows, request=request, time_keys=("started_at", "created_at")
        )
        timeline_activity = _temporal_slice(
            activity_rows, request=request, time_keys=("observed_at", "occurred_at")
        )
        timeline_tools = _temporal_slice(
            tool_rows, request=request, time_keys=("observed_at", "occurred_at")
        )
        timeline_risks = _temporal_slice(
            risk_rows, request=request, time_keys=("detected_at", "observed_at")
        )
        timeline_communications = _temporal_slice(
            communication_rows, request=request, time_keys=("observed_at", "received_at")
        )
        historical_unavailable = any(
            item.historical_replay_unavailable
            for item in (
                timeline_exec,
                timeline_activity,
                timeline_tools,
                timeline_risks,
                timeline_communications,
            )
        )
        invalid_window = any(
            item.invalid_window
            for item in (
                timeline_exec,
                timeline_activity,
                timeline_tools,
                timeline_risks,
                timeline_communications,
            )
        )
        temporal_omitted = sum(
            item.omitted_undated
            for item in (
                timeline_exec,
                timeline_activity,
                timeline_tools,
                timeline_risks,
                timeline_communications,
            )
        )
        if historical_unavailable:
            degraded_reasons.append(REASON_TEMPORAL_REPLAY_UNAVAILABLE)
        if invalid_window:
            degraded_reasons.append("agent_temporal_window_invalid")

        provenance_queries, unlinked_provenance_rows, invalid_provenance_rows = (
            _agentic_provenance_queries(
                tenant_id=tenant_id,
                agent_id=agent_id,
                activities=timeline_activity.rows,
                tools=timeline_tools.rows,
                risks=timeline_risks.rows,
            )
        )
        provenance_loader = getattr(self._source, "agentic_provenance", None)
        if not provenance_queries:
            provenance_read = _Read(rows=[], available=True)
        elif callable(provenance_loader):
            provenance_read = await self._safe_read(
                "agentic_provenance",
                lambda: provenance_loader(
                    tenant_id,
                    agent_id,
                    provenance_queries,
                    min(len(provenance_queries), 3 * MAX_READ_LIMIT),
                ),
                min(len(provenance_queries), 3 * MAX_READ_LIMIT),
            )
        else:
            provenance_read = _Read(rows=None, available=False)
        data["agentic_provenance"] = provenance_read
        provenance_rows = provenance_read.rows or []
        provenance_by_event = {
            row.get("bronze_event_id"): row
            for row in provenance_rows
            if isinstance(row.get("bronze_event_id"), str)
        }
        exact_provenance_count = sum(
            1
            for query in provenance_queries
            if query.bronze_event_id in provenance_by_event
        )
        unresolved_provenance_links = max(0, len(provenance_queries) - exact_provenance_count)
        provenance_scope_mismatch = (
            invalid_provenance_rows > 0 or provenance_read.scope_mismatch
        )
        scope_mismatch = scope_mismatch or provenance_scope_mismatch
        if not provenance_read.available:
            degraded_reasons.append(REASON_EVIDENCE_PROVENANCE_UNAVAILABLE)
        if provenance_read.truncated:
            degraded_reasons.append("agent_evidence_provenance_read_truncated")
        if provenance_scope_mismatch:
            degraded_reasons.append("agent_evidence_provenance_scope_mismatch")
        if unlinked_provenance_rows or unresolved_provenance_links:
            degraded_reasons.append("agent_evidence_provenance_links_incomplete")

        evidence_refs, evidence_rows_missing = self._collect_evidence(
            config_rows=config_rows,
            agent_identities=actor_identity_rows,
            executions=execution_rows,
            delegations=delegation_records,
            delegation_party_identities=party_identity_rows,
            activities=activity_rows,
            tools=tool_rows,
            risks=risk_rows,
            communications=timeline_communications.rows,
            principal_identities=principal_identity_rows,
        )
        evidence_refs = _dedupe_refs([*evidence_refs, *owner_relationship_refs])
        evidence_refs = _dedupe_refs([*evidence_refs, *risk_evidence_refs])
        if historical_unavailable or invalid_window:
            claim_evidence_refs: list[EvidenceRef] = []
        elif request.timeRange is not None:
            # Current config, grants, and identity rows cannot be replayed into
            # an event-time window. Claim only refs from rows admitted by the
            # temporal slices, without broadening the existing evidence view.
            claim_evidence_refs, _ = self._collect_evidence(
                config_rows=[],
                agent_identities=[],
                principal_identities=[],
                executions=timeline_exec.rows,
                delegations=[],
                delegation_party_identities=[],
                activities=timeline_activity.rows,
                tools=timeline_tools.rows,
                risks=timeline_risks.rows,
                communications=timeline_communications.rows,
            )
        else:
            claim_evidence_refs = evidence_refs

        bronze_evidence_refs: list[EvidenceRef] = []
        for row in provenance_rows:
            try:
                bronze_evidence_refs.append(
                    EvidenceRef.model_validate(row.get("bronze_evidence_ref"))
                )
            except Exception:  # noqa: BLE001 - malformed refs cannot back an evidence claim
                provenance_scope_mismatch = True
                degraded_reasons.append("agent_evidence_provenance_scope_mismatch")
        if provenance_scope_mismatch:
            scope_mismatch = True
            data["agentic_provenance"] = replace(
                data["agentic_provenance"], scope_mismatch=True
            )
            provenance_read = data["agentic_provenance"]
        evidence_refs = _dedupe_refs(evidence_refs + bronze_evidence_refs)
        if claim_evidence_refs:
            claim_evidence_refs = _dedupe_refs(claim_evidence_refs + bronze_evidence_refs)

        agentic_provenance_state = (
            "empty"
            if not (timeline_activity.rows or timeline_tools.rows or timeline_risks.rows)
            and provenance_read.available
            else "partial"
        )
        record_freshness_states = {
            row.get("freshness_state")
            for row in provenance_rows
            if row.get("freshness_state") in {"not_assessed", "undated"}
        }
        freshness_state = (
            "not_assessed"
            if "not_assessed" in record_freshness_states
            else "undated"
            if record_freshness_states
            else "not_assessed"
        )
        agentic_provenance_content = {
            "state": agentic_provenance_state,
            "lineageState": (
                "verified"
                if provenance_queries
                and exact_provenance_count == len(provenance_queries)
                and not provenance_scope_mismatch
                and not provenance_read.truncated
                else "partial"
                if timeline_activity.rows or timeline_tools.rows or timeline_risks.rows
                else "unknown"
            ),
            "records": provenance_rows,
            "exactBronzeLinks": exact_provenance_count,
            "unlinkedCompatibilityRows": unlinked_provenance_rows,
            "unresolvedLinks": unresolved_provenance_links + invalid_provenance_rows,
            "sourceIdentityState": "unresolved",
            "sourceTrust": "unknown",
            "freshness": {
                "state": freshness_state,
                "slaSeconds": None,
                "reason": "agentic_source_freshness_sla_not_configured",
            },
            "reason": (
                "Bronze links are exact tenant, event, schema, agent, source-row, and event-time references. The provider claim is not joined to a registered Rights source, and no source freshness SLA is configured."
            ),
        }

        source_states = {
            name: self._read_state(read)
            for name, read in data.items()
            if name != "risk_signals"
        }
        # Raw agent risk observations are omitted. Their lack of a verified
        # canonical identity/evidence/policy join is not a zero-risk result.
        source_states["risk_signals"] = "unknown"
        source_states["risk_summary"] = risk_summary_state
        identity_state = (
            "conflicted"
            if config_conflict or actor_identity_conflict
            else "available"
            if config is not None or resolved_canonical_actor is not None
            else "unknown"
        )
        identity_content: dict[str, Any] = {
            "state": identity_state,
            "agentId": agent_id if config is not None else None,
            "canonicalAgentEntityId": resolved_canonical_actor,
            "model": config.get("model") if config is not None else None,
            "status": config.get("status") if config is not None else None,
            "registeredAt": config.get("created_at") if config is not None else None,
            "configuredTools": _safe_strings(config.get("tools")) if config is not None else None,
            "configuredOwnerEntityId": config.get("owner_entity_id")
            if config is not None
            else None,
            "evidenceRefs": actor_identity_refs
            + ([config_ref.model_dump(mode="json")] if config_ref else []),
            "reason": (
                "multiple tenant-scoped configuration records matched; identity is not selected"
                if config_conflict
                else "canonical agent identity resolution is unavailable"
                if not data["actor_identity"].available
                else "no tenant-scoped agent configuration record was found"
                if config is None
                else None
            ),
        }

        owner_relationship_complete = (
            owner_relationship_read.available
            and owner_relationship_read.scope_known
            and not owner_relationship_read.truncated
            and not owner_relationship_read.scope_mismatch
        )
        owner_relationship_state = (
            "unavailable"
            if not owner_relationship_read.available
            else "degraded"
            if not owner_relationship_complete and owner_relationship_rows
            else "unknown"
            if not owner_relationship_complete or not owner_relationship_rows
            else "observed"
        )
        owner_relationship_view = {
            "state": owner_relationship_state,
            "relationshipState": (
                "stored_edge_observed" if owner_relationship_rows else "unknown"
            ),
            "ownerEntityId": configured_owner_entity_id,
            "canonicalAgentEntityId": resolved_canonical_actor,
            "relationships": [
                {
                    "relationshipType": row["relationship_type"],
                    "validFrom": row.get("valid_from"),
                    "validTo": row.get("valid_to"),
                    "evidenceRef": row["evidence_ref"],
                    "temporalValidity": (
                        "valid_to_recorded_not_replayed"
                        if row.get("valid_to") not in (None, "")
                        else "not_assessed"
                    ),
                }
                for row in owner_relationship_rows
            ],
            "count": (
                len(owner_relationship_rows) if owner_relationship_complete else None
            ),
            "effectiveOwnership": "unknown",
            "effectiveAuthorization": "unknown",
            "temporalSemantics": (
                "current_graph_edge_read; historical validity is not reconstructed"
            ),
            "freshness": {
                "state": (
                    "not_assessed"
                    if any(ref.observedAt for ref in owner_relationship_refs)
                    else "undated"
                    if owner_relationship_rows
                    else "not_assessed"
                ),
                "slaSeconds": None,
                "reason": "owner_relationship_freshness_sla_not_configured",
            },
            "reason": (
                None
                if owner_relationship_rows and owner_relationship_complete
                else "tenant graph owner-edge scan is incomplete"
                if owner_relationship_read.truncated
                or owner_relationship_read.scope_mismatch
                or not owner_relationship_read.scope_known
                else "no exact OWNS or OWNS_AGENT edge was observed for the resolved owner and Agent"
                if owner_relationship_read.available
                else "tenant graph owner-edge source is unavailable"
            ),
        }

        actor_attribution = {
            "state": actor_identity_state,
            "assertedSourceActor": agent_id,
            "configuredOwnerEntityId": configured_owner_entity_id,
            "configuredOwnerIdentity": {
                "state": configured_owner_identity_state,
                "canonicalParty": configured_owner_identity_view.get("party"),
                "relationshipState": (
                    "configured_reference_only"
                    if configured_owner_entity_id is not None
                    else "unknown"
                ),
                "effectiveOwnership": "unknown",
                "effectiveAuthorization": "unknown",
                "temporalSemantics": (
                    "current_agent_configuration_and_tenant_entity_state; "
                    "not_reconstructed_for_requested_event_time"
                ),
                "freshness": {
                    "state": (
                        "undated"
                        if configured_owner_identity_state == "resolved"
                        and not any(
                            ref.get("source") == "entities" and ref.get("observedAt")
                            for ref in configured_owner_identity_view["evidenceRefs"]
                        )
                        else "not_assessed"
                    ),
                    "slaSeconds": None,
                    "reason": "owner_entity_freshness_sla_not_configured",
                },
                "evidenceRefs": configured_owner_identity_view["evidenceRefs"],
                "reason": configured_owner_identity_view["reason"],
            },
            "configuredOwnerRelationship": owner_relationship_view,
            "resolvedCanonicalActor": resolved_canonical_actor,
            "executionPrincipal": execution_principals["executionPrincipal"],
            "executionPrincipalState": execution_principals["state"],
            "executionPrincipalCandidates": execution_principal_identity["candidates"],
            "executionPrincipalEvidenceRefs": execution_principals["evidenceRefs"],
            "executionPrincipalCanonicalIdentity": execution_principal_identity[
                "canonicalIdentity"
            ],
            "delegator": None,
            "delegatee": None,
            "authorityDecision": "unknown",
            "evidenceRefs": _dedupe_json_refs(
                actor_identity_refs
                + ([config_ref.model_dump(mode="json")] if config_ref else [])
                + configured_owner_identity_view["evidenceRefs"]
                + [ref.model_dump(mode="json") for ref in owner_relationship_refs]
                + execution_principals["evidenceRefs"]
                + execution_principal_identity["evidenceRefs"]
            ),
            "reason": (
                "multiple tenant-owned identity bindings resolve this source reference to different canonical Agents"
                if actor_identity_conflict
                else "canonical agent identity resolution is unavailable"
                if not data["actor_identity"].available
                else "the bounded tenant deployment identity scan is incomplete"
                if data["actor_identity"].truncated
                else "identity binding scope validation failed"
                if actor_identity_mismatch
                else (
                    "the source reference resolves to a tenant-owned canonical Agent; "
                    f"authenticated principal identity state is "
                    f"{execution_principal_identity['canonicalIdentity']['state']}; "
                    "action authorization remains unknown"
                )
                if resolved_canonical_actor is not None
                else "owner_entity_id is a configuration assertion and no tenant-owned canonical Agent binding was found"
            ),
        }

        delegation_party_views: dict[tuple[str, str], dict[str, Any]] = {}
        delegation_items: list[dict[str, Any]] = []
        for row, relation, active in delegation_records:
            delegation_id = _first(row, "delegation_id", "id")
            delegation_evidence_ref = self._ref_one(
                row, "delegations", ("delegation_id", "id"), ("starts_at",)
            )
            side_views: dict[str, dict[str, Any]] = {}
            for side, field in (
                ("grantor", "grantor_entity_id"),
                ("grantee", "grantee_entity_id"),
            ):
                view = self._delegation_party_identity_view(
                    _first(row, field),
                    read=party_identity_read,
                    identity_rows_by_id=party_identity_rows_by_id,
                    delegation_evidence_ref=delegation_evidence_ref,
                )
                side_views[side] = view
                if delegation_id is not None:
                    delegation_party_views[(delegation_id, side)] = view
            item = _safe_delegation(
                row,
                relation=relation,
                active=active,
                conflicted=delegation_id in active_delegation_conflicts,
            )
            item["grantorParty"] = side_views["grantor"]
            item["granteeParty"] = side_views["grantee"]
            if len(delegation_items) < limit:
                delegation_items.append(item)
        delegation_chain_context = self._observed_adjacent_delegation_paths(
            resolved_canonical_actor=resolved_canonical_actor,
            delegation_records=delegation_records,
            party_identity_views=delegation_party_views,
            actor_identity_evidence_refs=actor_identity_refs,
            incoming_read=data["incoming_delegations"],
            outgoing_read=data["outgoing_delegations"],
            party_identity_read=data["delegation_parties"],
            limit=limit,
        )
        action_scoped_decisions = [
            decision
            for row in execution_rows[:limit]
            if (
                decision := self._recorded_execution_decision(
                    row, canonical_delegations=canonical_delegations
                )
            )
            is not None
        ]
        if any(
            decision.get("decisionTimestampState") == "invalid"
            for decision in action_scoped_decisions
        ):
            degraded_reasons.append("agent_execution_decision_timestamp_invalid")
        authority_state = self._aggregate_read_state(
            [
                data["incoming_delegations"],
                data["outgoing_delegations"],
                data["active_delegations"],
                data["executions"],
                data["delegation_parties"],
                data["capability_access_profile"],
            ],
            has_rows=bool(
                delegation_items
                or action_scoped_decisions
                or configured_owner_identity_state == "resolved"
                or (
                    capability_profile_complete
                    and capability_profile_rows
                    and capability_profile_rows[0].get("not_applicable") is not True
                )
            ),
        )
        if configured_owner_identity_state != "resolved" and authority_state in {
            "available",
            "empty",
        }:
            authority_state = "degraded"
        if active_delegation_conflicts:
            authority_state = "degraded"
            degraded_reasons.append("agent_delegation_active_record_conflict")
        unresolved_party_identity = any(
            view["state"] == "unknown" for view in delegation_party_views.values()
        )
        conflicted_party_identity = any(
            view["state"] == "conflicted" for view in delegation_party_views.values()
        )
        if unresolved_party_identity or conflicted_party_identity:
            authority_state = "degraded"
            if unresolved_party_identity:
                degraded_reasons.append("agent_delegation_party_identity_unresolved")
            if conflicted_party_identity:
                degraded_reasons.append("agent_delegation_party_identity_conflicted")
        unresolved_delegation_reference = any(
            decision["delegationReferenceState"] == "unresolved"
            for decision in action_scoped_decisions
        )
        conflicted_delegation_reference = any(
            decision["delegationReferenceState"] == "conflicted"
            for decision in action_scoped_decisions
        )
        if unresolved_delegation_reference or conflicted_delegation_reference:
            if authority_state == "available":
                authority_state = "degraded"
            if unresolved_delegation_reference:
                degraded_reasons.append("agent_execution_delegation_reference_unresolved")
            if conflicted_delegation_reference:
                degraded_reasons.append("agent_execution_delegation_reference_conflicted")
        capability_access_profile_view = self._capability_access_profile_view(
            capability_profile_rows,
            data["capability_access_profile"],
            scope_mismatch=capability_profile_mismatch,
            tenant_id=tenant_id,
        )
        authority_content = {
            "state": authority_state,
            "configuredOwnerIdentity": actor_attribution["configuredOwnerIdentity"],
            "delegationRecords": delegation_items,
            "delegationChain": delegation_chain_context,
            "delegationReadConflicts": list(active_delegation_conflicts.values()),
            "actionScopedDecisions": action_scoped_decisions,
            "actionScopedDecisionState": self._aggregate_read_state(
                [data["executions"]], has_rows=bool(action_scoped_decisions)
            ),
            "effectiveAuthorizationDecision": "unknown",
            "capabilityAccessProfile": capability_access_profile_view,
            "decisionReason": (
                "recorded execution decisions describe only the action and resource evaluated "
                "at request time; stored delegation records do not authorize a new action. "
                "A delegation reference is canonically matched only when the execution and "
                "policy-log IDs agree and a tenant-scoped record matches the canonical Agent"
            ),
            "activeIncomingCount": (
                None
                if active_delegation_conflicts
                else self._count(data["active_delegations"], active_rows)
            ),
            "temporalSemantics": "current_repository_state; no historical replay",
            "truncated": any(
                data[name].truncated
                for name in (
                    "incoming_delegations",
                    "outgoing_delegations",
                    "active_delegations",
                    "executions",
                    "delegation_parties",
                )
            ),
            "evidenceRefs": [
                ref.model_dump(mode="json")
                for row, _, _ in delegation_records
                if (
                    ref := self._ref_one(
                        row, "delegations", ("delegation_id", "id"), ("starts_at",)
                    )
                )
            ]
            + configured_owner_identity_view["evidenceRefs"]
            + [
                ref.model_dump(mode="json")
                for row in party_identity_rows
                if (
                    ref := self._ref_one(
                        row,
                        "entities",
                        ("identity_evidence_id",),
                        ("identity_observed_at",),
                    )
                )
            ],
        }

        risk_items = [
            {
                "signalId": _first(row, "signal_id", "id"),
                "riskLevel": _first(row, "risk_level"),
                "reasonCodes": _safe_strings(row.get("reason_codes")),
                "policyFlags": _safe_strings(row.get("policy_flags")),
                "detectedAt": _first(row, "detected_at", "observed_at"),
                "evidenceRef": (
                    self._ref_one(
                        row,
                        "obs_agent_risk_signals",
                        ("signal_id", "id"),
                        ("detected_at", "observed_at"),
                    ).model_dump(mode="json")
                    if self._ref_one(
                        row,
                        "obs_agent_risk_signals",
                        ("signal_id", "id"),
                        ("detected_at", "observed_at"),
                    )
                    else None
                ),
            }
            for row in timeline_risks.rows[:limit]
        ]
        communication_items = [
            self._communication_view(row) for row in timeline_communications.rows[:limit]
        ]

        from actions.agent.invocation_receipts import validated_agent_receipt
        invocation_receipts: dict[str, dict[str, Any]] = {}
        receipt_execution_rows = (
            timeline_exec.rows[:limit]
            if resolved_canonical_actor is not None and not invalid_window
            and request.timeRange is None and data["executions"].available
            and data["executions"].scope_known and not data["executions"].scope_mismatch
            else []
        )
        for row in receipt_execution_rows:
            row_agent_id = _first(row, "agent_id")
            execution_id = _first(row, "execution_id", "id")
            if row_agent_id == agent_id and isinstance(execution_id, str):
                receipt = await validated_agent_receipt(
                    tenant_id=tenant_id, agent_id=row_agent_id, execution=row
                )
                if receipt is not None:
                    invocation_receipts[execution_id] = {**receipt, "executionId": execution_id}
        capability_access_profile_view["providerInvocationReceipts"] = list(invocation_receipts.values())
        resource_read_receipts = [
            receipt for receipt in invocation_receipts.values()
            if receipt.get("resourceOperation") == "read"
        ]
        capability_access_profile_view["invocationReceiptCoverage"] = "bounded_observed_receipts_only"
        if resource_read_receipts:
            capability_access_profile_view["actionResourceAuthority"] = {
                "state": "partial",
                "actions": {
                    "state": "unknown",
                    "reason": "agent360_action_specific_authority_source_unbound",
                },
                "resources": {
                    "state": "observed",
                    "supportedOperations": ["read"],
                    "receipts": [
                        {
                            "receiptId": receipt["receiptId"],
                            "executionId": receipt["executionId"],
                            "resourceId": receipt["resourceId"],
                            "resourceUri": receipt["resourceUri"],
                            "operation": "read",
                            "resultStatus": receipt["resultStatus"],
                            "providerResultDigest": receipt.get("providerResultDigest"),
                            "providerResultComplete": receipt.get("providerResultComplete"),
                            "grantId": receipt["grantId"],
                            "principalUserId": receipt["initiatingPrincipalUserId"],
                            "policyDecision": receipt["policyDecision"],
                            "invokedAt": receipt["invokedAt"],
                            "completedAt": receipt["completedAt"],
                        }
                        for receipt in resource_read_receipts
                    ],
                    "coverage": "bounded_observed_receipts_only",
                    "externalEffect": "unknown",
                    "mutation": "unknown",
                },
                "effectiveToolAuthorization": "unknown",
                "reason": "Server-owned receipts prove exact attempted MCP resource reads and returned content only when complete; producer coverage and standing authorization remain unknown.",
            }
            capability_access_profile_view["missingInputs"] = [
                item for item in capability_access_profile_view.get("missingInputs", [])
                if item != "agent360_resource_operation_authority_source_unbound"
            ]
        exec_items = [self._execution_view(row, invocation_receipts.get(_first(row, "execution_id", "id")))
                      for row in execution_rows[:limit]]
        activity_items = [self._activity_view(row) for row in timeline_activity.rows[:limit]]
        tool_items = [self._tool_view(row) for row in timeline_tools.rows[:limit]]
        timeline_items = (
            [
                {
                    "kind": "execution",
                    "timestamp": _first(row, "started_at", "created_at"),
                    **self._execution_view(row, invocation_receipts.get(_first(row, "execution_id", "id"))),
                }
                for row in timeline_exec.rows[:limit]
            ]
            + [{"kind": "agentic_observation", **item} for item in activity_items]
            + [{"kind": "tool_invocation", **item} for item in tool_items]
            + [{"kind": "agent_message_observation", **item} for item in communication_items]
        )
        timeline_items.sort(key=lambda item: item.get("timestamp") or item.get("observedAt") or "")

        all_sources_available = all(read.available for read in data.values())
        any_sources_available = any(read.available for read in data.values())
        incomplete_reads = any(
            not read.available or read.truncated or read.scope_mismatch or not read.scope_known
            for read in data.values()
        )
        any_agent_evidence = bool(
            config_rows
            or actor_identity_rows
            or execution_rows
            or activity_rows
            or tool_rows
            or risk_rows
            or communication_rows
            or delegation_records
        )
        identity_unresolved_with_evidence = resolved_canonical_actor is None and any_agent_evidence
        if (
            not any_sources_available
            or any(
                not read.available or read.truncated or read.scope_mismatch
                for read in data.values()
            )
            or scope_mismatch
            or identity_unresolved_with_evidence
        ):
            summary_state = "degraded"
        elif any_agent_evidence:
            summary_state = "available"
        else:
            summary_state = "unknown"

        summary_section = ProjectionSection(
            id="summary",
            state=summary_state,  # type: ignore[arg-type]
            title="Agent observation summary",
            content={
                "subject": {"kind": request.subject.kind, "id": agent_id},
                "profileKnown": config is not None,
                "identity": identity_content,
                "sourceStates": source_states,
                "counts": {
                    "executions": self._count(data["executions"], execution_rows),
                    "delegationRecords": self._count(
                        _merge_reads(data["incoming_delegations"], data["outgoing_delegations"]),
                        delegation_records,
                    ),
                    "activities": self._count(data["activities"], activity_rows),
                    "toolInvocations": self._count(data["tools"], tool_rows),
                    "riskSignals": None,
                    "riskSummary": risk_summary_state,
                    "communicationMessages": self._count(
                        data["communications"], communication_rows
                    ),
                },
                "truncatedSources": [name for name, read in data.items() if read.truncated],
                "unsupportedSlots": self._unsupported_slots(),
                "interpretation": (
                    "Counts describe bounded tenant-scoped repository reads. They do not imply "
                    "complete history when a source is truncated, unavailable, or has cross-scope rows omitted."
                ),
            },
            warnings=self._warnings(data, scope_mismatch, evidence_rows_missing),
        )

        state_section = ProjectionSection(
            id="state",
            state="degraded"
            if incomplete_reads or scope_mismatch or not any_sources_available
            else "available",  # type: ignore[arg-type]
            title="Agent identity, authority, and observed posture",
            content={
                "dimensions": [
                    {"id": "agent_identity", "state": identity_state, "content": identity_content},
                    {
                        "id": "actor_attribution",
                        "state": actor_identity_state,
                        "content": actor_attribution,
                    },
                    {
                        "id": "authority_and_delegation",
                        "state": authority_state,
                        "content": authority_content,
                    },
                    {
                        "id": "execution_lifecycle",
                        "state": self._aggregate_read_state(
                            [data["executions"]], has_rows=bool(execution_rows)
                        ),
                        "content": {
                            "records": exec_items,
                            "truncated": data["executions"].truncated,
                        },
                    },
                    {
                        "id": "risk_and_contagion",
                        "state": risk_summary_state,
                        "content": {
                            "riskSignals": {
                                "state": "unknown",
                                "signals": [],
                                "reason": "raw obs_agent_risk_signals are omitted without exact canonical identity, evidence, and policy joins",
                            },
                            "riskAssessment": risk_summary_content,
                            "contagionState": "unknown",
                            "reason": risk_summary_reason,
                        },
                    },
                ],
                "identityAndAuthorityTemporalSemantics": "current repository state; not reconstructed at the requested event time",
                "unsupportedSlots": self._unsupported_slots(),
            },
            warnings=self._warnings(data, scope_mismatch, evidence_rows_missing),
            # risk_summary follows its own inputs, not the section aggregate:
            # an incomplete sibling read (for example an agent with no observed
            # capability installations) says nothing about its risk.
            slotStates=self._risk_summary_slot_states(
                data, risk_summary_state, scope_mismatch=scope_mismatch
            ),
        )

        timeline_reads = [data[name] for name in ("executions", "activities", "tools")]
        timeline_reads.append(data["communications"])
        timeline_incomplete = any(
            not read.available or read.truncated or read.scope_mismatch for read in timeline_reads
        )
        timeline_state = (
            "degraded"
            if historical_unavailable
            or invalid_window
            or timeline_incomplete
            or not any_sources_available
            else "available"
            if timeline_items
            else "empty"
            if all(
                data[name].available
                for name in ("executions", "activities", "tools", "communications")
            )
            else "unknown"
        )
        timeline_section = ProjectionSection(
            id="timeline",
            state=timeline_state,  # type: ignore[arg-type]
            title="Observed execution and agent activity timeline",
            content={
                "entries": timeline_items,
                "count": len(timeline_items)
                if not any(
                    data[name].truncated or data[name].scope_mismatch
                    for name in ("executions", "activities", "tools", "communications")
                )
                else None,
                "order": "event_timestamp_ascending",
                "causalRelationsDeclared": False,
                "timeMode": request.temporalMode or "window",
                "timeSemantics": (
                    "historical_replay_unavailable"
                    if historical_unavailable
                    else "invalid_window"
                    if invalid_window
                    else "event_time_window"
                    if request.timeRange
                    else "current_bounded_repository_read"
                ),
                "undatedRowsOmittedFromBoundedWindow": temporal_omitted or None,
                "truncated": any(
                    data[name].truncated
                    for name in ("executions", "activities", "tools", "communications")
                ),
                "reason": (
                    "agent execution repositories do not expose bitemporal replay"
                    if historical_unavailable
                    else "time range must contain timezone-aware ISO-8601 bounds"
                    if invalid_window
                    else None
                ),
            },
            warnings=self._warnings(data, scope_mismatch, evidence_rows_missing),
        )

        evidence_section = ProjectionSection(
            id="evidence",
            state=(
                "degraded"
                if incomplete_reads or scope_mismatch
                else "available"
                if evidence_refs
                else "empty"
                if all_sources_available and not evidence_rows_missing
                else "unknown"
                if any_sources_available
                else "degraded"
            ),  # type: ignore[arg-type]
            title="Agent source evidence",
            content={
                "count": None if incomplete_reads or scope_mismatch else len(evidence_refs),
                "evidence": [ref.model_dump(mode="json") for ref in evidence_refs],
                "evidenceMissingRows": evidence_rows_missing or None,
                "sourceStates": source_states,
                "sourceProvenance": agentic_provenance_content,
            },
            warnings=self._warnings(data, scope_mismatch, evidence_rows_missing),
        )

        interaction_items = [{"kind": "observed_activity", **item} for item in activity_items] + [
            {"kind": "observed_tool_invocation", **item} for item in tool_items
        ]
        interaction_items.extend(self._execution_interactions(timeline_exec.rows[:limit]))
        interaction_items.extend(
            {"kind": "agent_message_observation", **item} for item in communication_items
        )
        interaction_reads = [
            data[name] for name in ("activities", "tools", "executions", "communications")
        ]
        interaction_incomplete = any(
            not read.available or read.truncated for read in interaction_reads
        )
        interaction_scope_mismatch = any(read.scope_mismatch for read in interaction_reads)
        interaction_state = (
            "degraded"
            if interaction_scope_mismatch or (interaction_items and interaction_incomplete)
            else "available"
            if interaction_items
            else "empty"
            if data["activities"].available
            and data["tools"].available
            and data["executions"].available
            and data["communications"].available
            else "unknown"
            if any_sources_available
            else "degraded"
        )
        interactions_section = ProjectionSection(
            id="interactions",
            state=interaction_state,  # type: ignore[arg-type]
            title="Observed actions and tool activity",
            content={
                "items": interaction_items,
                "communications": {
                    "state": self._aggregate_read_state(
                        [data["communications"]], has_rows=bool(communication_items)
                    ),
                    "messages": communication_items,
                    "count": self._count(
                        data["communications"], timeline_communications.rows
                    ),
                    "truncated": data["communications"].truncated,
                    "binding": "exact_tenant_inbox_agent_id_to_observed_message",
                    "temporalSemantics": (
                        "message_observation_event_time_window; inbox_agent_binding_is_an_observed_source_reference_without_historical_ownership_replay"
                        if request.timeRange is not None
                        else "current_bounded_observation_read; inbox_agent_binding_is_an_observed_source_reference"
                    ),
                    "contentPolicy": "metadata_only; addresses_subjects_and_message_bodies_omitted",
                    "reason": (
                        "agent messages are observed through exact tenant inbox agent_id references after the requested Agent reference resolves to a canonical tenant Agent; inbox ownership remains a source assertion and provider communication history is incomplete"
                        if communication_items
                        else "requested Agent identity is unresolved; observed communication rows were not read"
                        if resolved_canonical_actor is None
                        else "no linked agent message observation was admitted by the requested event-time window"
                        if request.timeRange is not None
                        else "no observed agent messages are linked through tenant-scoped inbox records"
                    ),
                },
                "resources": {
                    "state": "partial",
                    "reason": "resource names are shown only when present in execution policy logs",
                },
                "truncated": any(
                    data[name].truncated
                    for name in ("activities", "tools", "executions", "communications")
                ),
                "unsupportedSlots": [
                    "communications: provider-spine completeness and message bodies are not available from observed agent message records",
                    "social_context: no subject-bound social projection in this provider",
                ],
            },
            warnings=self._warnings(data, scope_mismatch, evidence_rows_missing),
        )

        outcome_dep = self._dependency_state(context, "outcome360")
        outcomes_section = ProjectionSection(
            id="outcomes",
            state="unknown",  # type: ignore[arg-type]
            title="Measured business outcomes",
            content={
                "state": "unknown",
                "outcomeProjectionState": outcome_dep,
                "measuredOutcomeAuthority": {
                    "projection": "outcome360",
                    "dependencyState": outcome_dep,
                    "factState": "unknown",
                    "subject": {
                        "tenantId": tenant_id,
                        "kind": "agent",
                        "id": resolved_canonical_actor,
                        "bindingState": (
                            "resolved" if resolved_canonical_actor is not None else "unknown"
                        ),
                        "evidenceRefs": actor_identity_refs,
                    },
                    "readByAgent360": False,
                },
                "sourceReportedEvidence": {
                    "state": "not_used_for_measurement",
                    "fields": [
                        "agent_outcome_recorded",
                        "execution_status",
                        "outcome_ref",
                        "caller_actor_type",
                    ],
                    "reason": (
                        "agent callbacks, execution status, opaque outcome references, and "
                        "caller-supplied actor types are source assertions; they do not "
                        "establish a measured business outcome or value attribution"
                    ),
                },
                "reason": (
                    "execution status is not a business outcome; this provider reads no "
                    "measured outcome fact, and Outcome360 must match a durable fact to "
                    "the exact tenant and canonical Agent subject"
                ),
                "claims": [],
            },
            warnings=[
                "measured outcomes are delegated to outcome360; no causal or success inference is made"
            ],
        )

        claims = (
            []
            if invalid_window
            else self._claims(
                request=request,
                principal_identity_by_user_id=execution_principal_identity[
                    "resolvedByPrincipal"
                ],
                config=config if request.timeRange is None else None,
                config_ref=config_ref if request.timeRange is None else None,
                configured_owner_identity=(
                    actor_attribution["configuredOwnerIdentity"]
                    if request.timeRange is None
                    else None
                ),
                owner_relationship_rows=(
                    owner_relationship_rows if request.timeRange is None else []
                ),
                agent_identity_rows=(
                    actor_identity_rows if resolved_canonical_actor is not None else []
                ),
                execution_rows=timeline_exec.rows,
                delegation_records=delegation_records if request.timeRange is None else [],
                delegation_party_identity_views=delegation_party_views,
                active_delegation_conflicts=(
                    list(active_delegation_conflicts.values()) if request.timeRange is None else []
                ),
                activity_rows=timeline_activity.rows,
                tool_rows=timeline_tools.rows,
                risk_rows=timeline_risks.rows,
                communication_rows=timeline_communications.rows,
            )
        )
        if not invalid_window:
            claims.extend(canonical_risk_claims)
            claims.extend(social_risk_claims)
        if claim_evidence_refs:
            claims.append(
                ClaimEnvelope(
                    id=f"agent360:validated-evidence-trace:{agent_id}",
                    kind="agent360_validated_evidence_trace",
                    subject=request.subject,
                    evidenceRefs=claim_evidence_refs[:MAX_READ_LIMIT],
                    claims=[
                        "Tenant-scoped Agent360 source rows contributed the cited stable evidence references. Canonical Bronze lineage is included only for exact joined records; the bounded trace does not establish complete source coverage, verified source identity, freshness, or an authorization decision."
                    ],
                    claimState=EpistemicStatus.OBSERVED,
                    domainSlotIds=["evidence_trace"],
                )
            )
        capability_access_refs: list[EvidenceRef] = []
        for execution_id, receipt in invocation_receipts.items():
            resource_read = receipt.get("resourceOperation") == "read"
            claims.append(ClaimEnvelope(
                id=f"agent360.provider_invocation:{receipt['receiptId']}",
                kind=("agent_provider_resource_read_result" if resource_read else "agent_provider_tool_invocation_result"), subject=request.subject,
                evidenceRefs=[
                    EvidenceRef(id=receipt["receiptId"], type="event", source="agent_invocation_receipts",
                                observedAt=receipt["completedAt"]),
                    EvidenceRef(id=execution_id, type="event", source="agent_executions"),
                ],
                claims=[("A server-owned MCP resources/read receipt binds this Agent execution to its exact observed resource URI, dedicated resource-read grant, authenticated initiating principal and invocation-time policy decision. It proves returned content only when the result is complete; mutation and external effects remain unknown."
                         if resource_read and receipt.get("providerResultComplete") is True else
                         "A server-owned MCP resources/read receipt binds this Agent execution to an exact attempted resource URI, dedicated resource-read grant, authenticated initiating principal and invocation-time policy decision; returned content is unverified. Mutation and external effects remain unknown."
                         if resource_read else "A server-owned MCP completion receipt binds this Agent execution to its exact tool, invoke grant and invocation-time policy decision. Resource operations, standing authorization and external effects remain unknown.")],
                claimState=EpistemicStatus.OBSERVED, domainSlotIds=["capabilities", "evidence_trace"],
            ))
        for raw_ref in capability_access_profile_view.get("evidenceRefs", []):
            try:
                capability_access_refs.append(EvidenceRef.model_validate(raw_ref))
            except Exception:  # noqa: BLE001 - malformed authority evidence is omitted
                continue
        if (
            not invalid_window
            and capability_access_profile_view.get("state") == "available"
            and capability_access_refs
        ):
            claims.append(
                ClaimEnvelope(
                    id="capability_access_profile",
                    kind="agent_capability_access_profile",
                    subject=request.subject,
                    evidenceRefs=_dedupe_refs(capability_access_refs),
                    claims=[
                        "Tenant-scoped capability reach is joined to exact active invoke-grant records and bounded prior capability.invoke policy evaluations for the resolved canonical Agent. Evaluation records retain their exact capability, grant, and timestamp; they do not establish current authorization or prove a tool invocation occurred."
                    ],
                    claimState=EpistemicStatus.OBSERVED,
                    domainSlotIds=["capabilities"],
                )
            )
        policy_boundary_claims = [
            claim
            for claim in claims
            if claim.kind == "server_recorded_delegation_decision"
            and "policy_boundary" in (claim.domainSlotIds or [])
        ]
        execution_read = data["executions"]
        incoming_delegation_ids = {
            row_id
            for row in incoming_rows
            if (row_id := _first(row, "delegation_id", "id")) is not None
        }
        active_read_has_unmatched_record = any(
            (row_id := _first(row, "delegation_id", "id")) is None
            or row_id not in incoming_delegation_ids
            for row in active_rows
        )
        standing_scope_records: list[dict[str, Any]] = []
        standing_scope_identity_incomplete = False
        if not invalid_window and request.timeRange is None:
            for record in delegation_items:
                if (
                    record["relationToSubject"] != "incoming"
                    or record["recordState"] != "active_as_reported_by_repository"
                    or record["granteeEntityId"] != resolved_canonical_actor
                ):
                    continue
                grantor = record["grantorParty"]
                grantee = record["granteeParty"]
                if (
                    grantor["state"] != "resolved"
                    or grantee["state"] != "resolved"
                    or record["scope"] is None
                    or record["evidenceRef"] is None
                ):
                    standing_scope_identity_incomplete = True
                    continue
                evidence_refs = _dedupe_json_refs(
                    [
                        record["evidenceRef"],
                        *grantor.get("evidenceRefs", []),
                        *grantee.get("evidenceRefs", []),
                        *actor_identity_refs,
                    ]
                )
                if not evidence_refs:
                    standing_scope_identity_incomplete = True
                    continue
                standing_scope_records.append(
                    {
                        "delegationId": record["delegationId"],
                        "grantorParty": grantor["party"],
                        "granteeParty": grantee["party"],
                        "scope": record["scope"],
                        "authorizationKind": record["authorizationKind"],
                        "startsAt": record["startsAt"],
                        "endsAt": record["endsAt"],
                        "recordState": "active_as_reported_by_repository",
                        "effectiveAuthorization": "unknown",
                        "evidenceRefs": evidence_refs,
                    }
                )
                claims.append(
                    ClaimEnvelope(
                        id=f"agent_standing_delegation_scope.{record['delegationId']}",
                        kind="observed_standing_delegation_scope",
                        subject=request.subject,
                        evidenceRefs=[EvidenceRef.model_validate(ref) for ref in evidence_refs],
                        claims=[
                            "The tenant-scoped repository reports this delegation grant active and stores the cited scope. The record does not establish current action/resource authorization or complete standing policy."
                        ],
                        claimState=EpistemicStatus.OBSERVED,
                        domainSlotIds=["policy_boundary", "authority_envelope"],
                    )
                )
        standing_scope_read_complete = (
            resolved_canonical_actor is not None
            and request.timeRange is None
            and not invalid_window
            and len(delegation_records) <= limit
            and not standing_scope_identity_incomplete
            and not active_read_has_unmatched_record
            and not active_delegation_conflicts
            and all(
                read.available
                and not read.truncated
                and not read.scope_mismatch
                and read.scope_known
                for read in (
                    data["incoming_delegations"],
                    data["active_delegations"],
                    data["delegation_parties"],
                )
            )
        )
        policy_boundary_warnings = [
            "standing_policy_boundary_incomplete"
            if standing_scope_records
            else "standing_policy_boundary_not_exposed"
        ]
        if standing_scope_records and not standing_scope_read_complete:
            policy_boundary_warnings.append("standing_delegation_scope_read_incomplete")
        if execution_read.truncated:
            policy_boundary_warnings.append("action_scoped_policy_decision_read_truncated")
        if execution_read.scope_mismatch or not execution_read.scope_known:
            policy_boundary_warnings.append("action_scoped_policy_decision_read_scope_incomplete")
        if invalid_window:
            policy_boundary_warnings.append("action_scoped_policy_decision_window_invalid")
        # A complete exact read of the stored scopes and recorded decisions, with
        # every decision's delegation reference resolved, is the slot's whole
        # declared scope; standing policy beyond it stays disclosed as unknown.
        policy_boundary_complete = bool(
            standing_scope_read_complete
            and execution_read.available
            and not execution_read.truncated
            and not execution_read.scope_mismatch
            and execution_read.scope_known
            and not invalid_window
            and not unresolved_delegation_reference
            and not conflicted_delegation_reference
        )
        if policy_boundary_claims or standing_scope_records:
            policy_boundary_section = ProjectionSection(
                id="policy_boundary",
                state="available" if policy_boundary_complete else "degraded",
                title="Observed delegation scopes and action-scoped decisions",
                content={
                    "state": "complete_exact_read" if policy_boundary_complete else "partial",
                    "effectivePolicyState": "unknown",
                    "decisionScope": (
                        "historical_action_scoped_only"
                        if policy_boundary_claims
                        else "no_action_scoped_decision_observed"
                    ),
                    "decisions": [
                        claim.model_dump(mode="json", by_alias=True, exclude_none=True)
                        for claim in policy_boundary_claims
                    ],
                    "standingDelegationScopes": standing_scope_records,
                    "standingDelegationReadComplete": standing_scope_read_complete,
                    "limitations": [
                        "Stored delegation scopes are repository observations and may lag revocation; they do not establish the full standing policy or authorize a new action.",
                        "A recorded decision is evidence about one request at its recorded time; it does not establish current authorization.",
                    ],
                },
                warnings=policy_boundary_warnings,
                canonicalAuthorityRefs=(
                    ["agent_executions", "delegations", "entities"]
                    if standing_scope_records
                    else ["agent_executions"]
                ),
            )
        elif not execution_read.available:
            policy_boundary_section = ProjectionSection(
                id="policy_boundary",
                state="degraded",
                title="Policy boundary evidence unavailable",
                content=None,
                warnings=["action_scoped_policy_decision_source_unavailable"],
                canonicalAuthorityRefs=["agent_executions"],
            )
        elif (
            execution_read.truncated
            or execution_read.scope_mismatch
            or not execution_read.scope_known
            or invalid_window
        ):
            policy_boundary_section = ProjectionSection(
                id="policy_boundary",
                state="degraded",
                title="Policy boundary evidence is incomplete",
                content=None,
                warnings=policy_boundary_warnings,
                canonicalAuthorityRefs=["agent_executions"],
            )
        else:
            policy_boundary_section = ProjectionSection(
                id="policy_boundary",
                state="unknown",
                title="Policy boundary not established",
                content=None,
                warnings=["standing_policy_boundary_not_exposed"],
                canonicalAuthorityRefs=["agent_executions"],
            )
        behavior_sections, behavior_claims, behavior_reasons = await self._behavior_sections(
            request, context, tenant_id, agent_id, canonical_agent_id=delegation_agent_id
        )
        claims = [*claims, *behavior_claims]
        degraded_reasons.extend(behavior_reasons)
        lineage_section = await self._lineage_section(request, context, tenant_id, agent_id)
        from actions.agent_attribution.section import agent_timeline_section

        agent_timeline, agent_timeline_claims = agent_timeline_section(
            await self._attribution_timeline(request, context, tenant_id, delegation_agent_id),
            request.subject, AGENT_TIMELINE_SLOT,
        )
        claims = [*claims, *agent_timeline_claims]
        sections = [
            summary_section,
            state_section,
            timeline_section,
            evidence_section,
            interactions_section,
            outcomes_section,
            policy_boundary_section,
            *behavior_sections,
            lineage_section,
            agent_timeline,
        ]
        # WO-15: agent ↔ agent communication joined through the canonical Agent
        # (additive under interactions.agentToAgent; current bounded read only).
        from actions.agent_communication.projection import (
            agent_view, attach, communication_authorized, not_authorized,
        )

        if communication_authorized(context, tenant_id, self.projection_id, request.subject):
            attach(sections, await agent_view(
                tenant_id, delegation_agent_id, historical=request.timeRange is not None))
        else:
            attach(sections, not_authorized())
        # WO-17: the agent's recorded attempts and review verdicts. Attempts carry the
        # executor's source agent ref, so the join is exact on the frame's source agent
        # id (as given and as ``agent:<id>``) and on the canonical id identity bound.
        from intelligence.work_evidence import projection as work_evidence

        if work_evidence.work_evidence_authorized(context, tenant_id, self.projection_id, request.subject):
            work_evidence.attach(sections, await work_evidence.agent_view(
                tenant_id, work_evidence.agent_refs(agent_id, delegation_agent_id),
                historical=request.timeRange is not None))
        else:
            work_evidence.attach(sections, work_evidence.not_authorized())
        return ProjectionResult(
            projectionId=self.projection_id,
            tenantId=tenant_id,
            contractVersion=self.contract_version,
            sections=sections,
            claims=claims if request.includeClaims is not False else [],
            dependencyState=list(context.dependencyState),
            asOf=None,
            generatedAt=_utc_now_iso(),
            degradedReasons=sorted(set(degraded_reasons)),
            temporalMode=request.temporalMode or "window",
            lensIds=request.lensIds,
        )

    async def _attribution_timeline(
        self,
        request: ProjectionRequest,
        context: ProjectionContext,
        tenant_id: str,
        canonical_agent_id: Optional[str],
    ) -> dict[str, Any]:
        """The shared WO-13 timeline for this one canonical agent.

        Same gates as the lineage section (telemetry on, ``agent:manage`` read
        authorization, current state only). It needs the exact canonical agent:
        a runtime reference that does not resolve to one is ``unknown``.
        """
        from config.settings import settings

        telemetry = settings.external_agent_telemetry
        if not (telemetry.enabled or telemetry.registry_enabled):
            return {"state": "not_applicable", "reason": "external agent telemetry is not enabled"}
        authorized = any(
            auth.capabilityKey == BEHAVIOR_CAPABILITY
            and auth.policyState == "allowed"
            and auth.tenantId == tenant_id
            and auth.targetProjectionId == self.projection_id
            and auth.sourceSubject.kind == request.subject.kind
            and auth.sourceSubject.id == request.subject.id
            for auth in context.experience360ReadAuthorizations
        )
        if not authorized:
            return {"state": "suppressed", "reason": "the agent timeline requires an agent:manage read authorization"}
        if request.timeRange is not None or request.asOf is not None or context.asOf is not None:
            return {"state": "unknown", "reason": "the agent timeline holds current state; time anchors are not applied"}
        if not canonical_agent_id:
            return {"state": "unknown", "reason": "this agent does not resolve to exactly one canonical agent"}
        from actions.agent_attribution.reads import read_attribution_timeline

        return await read_attribution_timeline(
            tenant_id, agent_entity_id=canonical_agent_id,
            reads=self._attribution_timeline_reads,
        )

    async def _lineage_section(
        self,
        request: ProjectionRequest,
        context: ProjectionContext,
        tenant_id: str,
        agent_id: str,
    ) -> ProjectionSection:
        """Parent chain, descendant counts and principals from the lineage read model.

        Same gates as the behavior sections, which read the same Silver facts. An
        agent missing from the projection is ``unknown``: not projected yet says
        nothing about whether it has a parent or descendants."""

        def section(
            state: str, reason: Optional[str], *, warnings: Optional[list[str]] = None, **extra: Any,
        ) -> ProjectionSection:
            return ProjectionSection(
                id=LINEAGE_SECTION,
                state=state,  # type: ignore[arg-type]
                title="Delegation lineage",
                content={"state": state, "reason": reason, **extra},
                warnings=warnings,
                canonicalAuthorityRefs=["observations", "delegations"],
            )

        from config.settings import settings

        telemetry = settings.external_agent_telemetry
        if not (telemetry.enabled or telemetry.registry_enabled):
            return section("not_applicable", "external agent telemetry is not enabled")
        authorized = any(
            auth.capabilityKey == BEHAVIOR_CAPABILITY
            and auth.policyState == "allowed"
            and auth.tenantId == tenant_id
            and auth.targetProjectionId == self.projection_id
            and auth.sourceSubject.kind == request.subject.kind
            and auth.sourceSubject.id == request.subject.id
            for auth in context.experience360ReadAuthorizations
        )
        if not authorized:
            return section("suppressed", "agent lineage requires an agent:manage read authorization")
        if request.timeRange is not None or request.asOf is not None or context.asOf is not None:
            return section("unknown", "the lineage read model holds current state; time anchors are not applied")
        from actions.agent_lineage.service import get_service

        try:
            detail = await (await get_service()).agent_detail(tenant_id, agent_id)
        except Exception as exc:  # noqa: BLE001 - degrade this section only
            return section("unknown", f"the lineage read model could not be read: {type(exc).__name__}")
        disclosure = detail["disclosure"]
        if detail["node"] is None:
            return section("unknown", "this agent is not in the lineage projection yet", disclosure=disclosure)
        state = "available" if disclosure["completeness"] == "complete" else "degraded"
        node = detail["node"]
        strongest = node.get("strongest_execution_verification")
        # Signed (attested) facts are high reliability; registry-validated
        # deployments medium-high; unsigned producer reports are shown as
        # source_reported so they are never read as verified.
        execution_verification = {
            "states": node.get("execution_verification_states") or [],
            "strongest": strongest,
            "hasSourceReported": bool(node.get("has_source_reported_facts")),
            "label": (
                "signed" if strongest in ("attested", "reconciled")
                else "registry_validated" if strongest == "deployment_verified"
                else "source_reported" if strongest == "source_reported"
                else "unknown"
            ),
        }
        warnings = (
            ["Some of this agent's events are unsigned (source_reported); sign them with an "
             "attestation key registered on the deployment to make them verifiable."]
            if execution_verification["hasSourceReported"] else None
        )
        return section(
            state, None, warnings=warnings, data=detail, disclosure=disclosure,
            executionVerification=execution_verification,
        )

    async def _behavior_sections(
        self,
        request: ProjectionRequest,
        context: ProjectionContext,
        tenant_id: str,
        agent_id: str,
        *,
        canonical_agent_id: Optional[str] = None,
    ) -> tuple[list[ProjectionSection], list[ClaimEnvelope], list[str]]:
        """Behavior sections from the shared behavior read model (WO-110).

        The model is a derived, rebuildable projection over source-reported
        Silver agent facts (ADR-AB-002); it is not an identity resolution and
        never writes facts (ADR-AB-008). A missing or failing source degrades
        every behavior section instead of inventing absence.

        Behavior facts are keyed by the runtime agent reference a deployment
        reports. When the subject is itself the canonical Agent, the facts are
        read under the one runtime reference a tenant admin explicitly bound to
        it (WO-13 decision 1, the same crosswalk the capability profile uses).
        An unreadable binding store degrades the sections, and several bound
        references are ``unknown``: one is never picked."""

        def uniform(
            state: str, reason: str, warning: Optional[str] = None
        ) -> list[ProjectionSection]:
            return [
                ProjectionSection(
                    id=section_id,
                    state=state,  # type: ignore[arg-type]
                    title=_BEHAVIOR_TITLES[section_id],
                    content={"state": state, "reason": reason},
                    warnings=[warning] if warning else None,
                    canonicalAuthorityRefs=_BEHAVIOR_AUTHORITIES.get(section_id, ["observations"]),
                )
                for section_id in BEHAVIOR_SECTIONS
            ]

        if request.subject.kind != "agent":
            return uniform(
                "not_applicable",
                "behavior facts are keyed by the source-reported runtime agent reference; "
                "a canonical Agent entity subject has no exact join to them",
            ), [], []
        # Gate parity with GET /v1/agent/agents/{agent_ref}/behavior: the
        # external agent registry must be enabled, and the caller must hold an
        # explicit server-derived ``agent_behavior`` read authorization (the
        # route requires agent:manage). Without both the sections fail closed.
        from config.settings import settings

        telemetry = settings.external_agent_telemetry
        if not (telemetry.enabled or telemetry.registry_enabled):
            return uniform(
                "not_applicable", "external agent telemetry is not enabled",
                REASON_BEHAVIOR_DISABLED,
            ), [], [REASON_BEHAVIOR_DISABLED]
        authorized = any(
            auth.capabilityKey == BEHAVIOR_CAPABILITY
            and auth.policyState == "allowed"
            and auth.tenantId == tenant_id
            and auth.targetProjectionId == self.projection_id
            and auth.sourceSubject.kind == request.subject.kind
            and auth.sourceSubject.id == request.subject.id
            for auth in context.experience360ReadAuthorizations
        )
        if not authorized:
            return uniform(
                "suppressed", "agent behavior requires an agent:manage read authorization",
                REASON_BEHAVIOR_NOT_AUTHORIZED,
            ), [], [REASON_BEHAVIOR_NOT_AUTHORIZED]
        if request.timeRange is not None or request.asOf is not None or context.asOf is not None:
            return uniform(
                "unknown",
                "the behavior read model is a current bounded rebuild; event-time windows and "
                "as-of anchors are not applied to it",
                "agent_behavior_window_not_applied",
            ), [], []
        runtime_ref = agent_id
        binding_basis = "source_reported"
        bound: Optional[set[str]] = set()
        if canonical_agent_id and agent_id == canonical_agent_id:
            refs_reader = getattr(self._source, "bound_runtime_refs", None)
            if callable(refs_reader):
                try:
                    bound = await refs_reader(tenant_id, canonical_agent_id)
                except Exception:  # noqa: BLE001 - an unreadable binding is unknown, not empty
                    bound = None
            if bound is None:
                return uniform(
                    "degraded",
                    "the runtime binding for this canonical agent could not be read",
                    REASON_BEHAVIOR_BINDING_UNREADABLE,
                ), [], [REASON_BEHAVIOR_BINDING_UNREADABLE]
            if len(bound) > 1:
                return uniform(
                    "unknown",
                    "several runtime references are bound to this canonical agent; "
                    "behavior is not merged across them and none is picked",
                    REASON_BEHAVIOR_BINDING_AMBIGUOUS,
                ), [], []
            if bound:
                runtime_ref = next(iter(bound))
                binding_basis = "tenant_admin_explicit_binding"
        loader = getattr(self._source, "behavior_read_model", None)
        model: Optional[dict[str, Any]] = None
        truncated = False
        if callable(loader):
            try:
                # A bound canonical Agent reads only the deployments its bindings name.
                scope = {"canonical_agent_id": canonical_agent_id} if bound else {}
                batch = await loader(tenant_id, runtime_ref, **scope)
                rows = batch.rows if isinstance(batch, Agent360ReadBatch) else batch
                truncated = bool(getattr(batch, "truncated", False))
                if (
                    isinstance(rows, list)
                    and len(rows) == 1
                    and isinstance(rows[0], dict)
                    and rows[0].get("agent_ref") == runtime_ref
                    and isinstance(rows[0].get("sections"), dict)
                ):
                    model = rows[0]
            except Exception:  # fail-isolate with a content-free source state
                model = None
        if model is None:
            return uniform(
                "degraded",
                "agent behavior source unavailable",
                REASON_BEHAVIOR_UNAVAILABLE,
            ), [], [REASON_BEHAVIOR_UNAVAILABLE]
        truncated = truncated or bool(model.get("source_truncated"))
        binding = {
            "agentRef": runtime_ref,
            "agentRefBasis": binding_basis,
            "identityResolution": (
                "not_performed" if runtime_ref == agent_id else "exact_runtime_binding"
            ),
            "canonicalAgentEntityId": canonical_agent_id if runtime_ref != agent_id else None,
            "model": model.get("model"),
            "readModelVersion": model.get("read_model_version"),
            "sourceTruncated": truncated,
        }
        sections: list[ProjectionSection] = []
        for section_id, key in BEHAVIOR_SECTIONS.items():
            part = model["sections"].get(key) or {}
            rm_state = part.get("state")
            warnings: list[str] = []
            if rm_state == "available" and not truncated:
                state = "available"
            elif rm_state in {"available", "partial"}:
                state = "degraded"
                warnings.append(REASON_BEHAVIOR_TRUNCATED)
            elif rm_state == "unavailable":
                # Absence in a capped read is not proof of absence.
                state = "unknown" if truncated else "empty"
                if truncated:
                    warnings.append(REASON_BEHAVIOR_TRUNCATED)
            else:
                state = "unknown"
            sections.append(
                ProjectionSection(
                    id=section_id,
                    state=state,  # type: ignore[arg-type]
                    title=_BEHAVIOR_TITLES[section_id],
                    content={
                        "state": state,
                        "readModelState": rm_state,
                        "reason": part.get("reason"),
                        "data": part.get("data"),
                        "binding": binding,
                        "evidence": (
                            _behavior_evidence_refs(part.get("data"))
                            if state in {"available", "degraded"} else []
                        ),
                    },
                    warnings=warnings or None,
                    canonicalAuthorityRefs=_BEHAVIOR_AUTHORITIES.get(section_id, ["observations"]),
                )
            )
        claims: list[ClaimEnvelope] = []
        decisions = (model["sections"].get("decisions") or {}).get("data") or []
        for decision in decisions[:MAX_READ_LIMIT]:
            refs = [
                EvidenceRef(id=event_id, type="event", source="silver_agent_execution_facts")
                for event_id in (decision.get("evidence") or [])[:MAX_READ_LIMIT]
                if isinstance(event_id, str) and event_id
            ]
            if not refs or not decision.get("decision_id"):
                continue
            # Two runs can reuse one local decision id; each keeps its own claim.
            run_id = (decision.get("scope") or {}).get("run_id")
            claims.append(
                ClaimEnvelope(
                    id=f"agent360:behavior-decision:{decision['decision_id']}" + (f":{run_id}" if run_id else ""),
                    kind="agent_behavior_decision",
                    subject=request.subject,
                    evidenceRefs=refs,
                    claims=[
                        "A decision envelope was reconstructed from source-reported agent facts. "
                        f"Disposition: {decision.get('disposition')}. It records what was observed, "
                        "not the agent's internal reasoning, and is not an authorization decision."
                    ],
                    claimState=EpistemicStatus.DERIVED,
                )
            )
        return sections, claims, ([REASON_BEHAVIOR_TRUNCATED] if truncated else [])

    async def _safe_read(self, name: str, loader: Any, limit: int) -> _Read:
        try:
            value = await loader()
            batch_truncated = False
            batch_scope_mismatch = False
            batch_scope_known = True
            if isinstance(value, Agent360ReadBatch):
                batch_truncated = value.truncated
                batch_scope_mismatch = value.scope_mismatch
                batch_scope_known = value.scope_known
                value = value.rows
            if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
                return _Read(rows=None, available=False)
            truncated = batch_truncated or len(value) > limit
            return _Read(
                rows=value[:limit],
                available=True,
                truncated=truncated,
                scope_mismatch=batch_scope_mismatch,
                scope_known=batch_scope_known,
            )
        except Exception:  # fail-isolate with a content-free source state
            return _Read(rows=None, available=False)

    async def _risk_slot_authorized(
        self,
        *,
        tenant_id: str,
        request_subject: ProjectionSubject,
        canonical_agent_entity_id: str,
        context: ProjectionContext,
    ) -> bool:
        """Require the outer slot and capability decision before nested reads.

        The frame runtime passes a per-call, server-derived authorization
        envelope only after the outer ``risk_summary`` slot is explicitly
        allowed and bound to a projection declaring ``risk360.read``. A test or
        alternate runtime may inject an equivalent exact-scope gate. Unknown,
        malformed, or failing decisions deny the Risk360 read.
        """
        gate = self._risk_slot_authorizer
        if callable(gate):
            try:
                decision = gate(
                    tenant_id=tenant_id,
                    request_subject=request_subject,
                    canonical_agent_entity_id=canonical_agent_entity_id,
                    slot_id="risk_summary",
                    capability="risk360.read",
                )
                if hasattr(decision, "__await__"):
                    decision = await decision
                return decision is True
            except Exception:  # noqa: BLE001 - authorization failures deny by default
                return False

        if context.projectionId != self.projection_id or context.tenantId != tenant_id:
            return False
        for authorization in context.experience360ReadAuthorizations:
            if (
                authorization.tenantId == tenant_id
                and authorization.sourceSurfaceId == "agent360"
                and authorization.sourceSubject == request_subject
                and authorization.sourceSlotId == "risk_summary"
                and authorization.consumerProjectionId == self.projection_id
                and authorization.targetProjectionId == "risk360"
                and authorization.capabilityKey == "risk360.read"
                and authorization.policyState == "allowed"
                and bool(authorization.policyIds)
                and bool(authorization.policyEvaluatedAt)
            ):
                # canonical_agent_entity_id was resolved by this provider from
                # the same tenant-scoped subject before this gate is reached.
                return bool(canonical_agent_entity_id)
        return False

    @staticmethod
    def _reason_for(name: str) -> str:
        return {
            "config": REASON_CONFIG_UNAVAILABLE,
            "actor_identity": "agent_identity_binding_source_unavailable",
            "principal_identities": "agent_principal_identity_source_unavailable",
            "executions": REASON_EXECUTION_UNAVAILABLE,
            "incoming_delegations": REASON_DELEGATION_UNAVAILABLE,
            "outgoing_delegations": REASON_DELEGATION_UNAVAILABLE,
            "active_delegations": REASON_DELEGATION_UNAVAILABLE,
            "owner_relationships": "agent_owner_relationship_source_unavailable",
            "activities": REASON_ACTIVITY_UNAVAILABLE,
            "tools": REASON_TOOL_UNAVAILABLE,
            "capability_access_profile": "agent_capability_access_profile_unavailable",
            "risk_signals": REASON_RISK_UNAVAILABLE,
            "risk_summary": REASON_RISK_UNAVAILABLE,
            "communications": REASON_COMMUNICATION_UNAVAILABLE,
        }.get(name, "agent_source_unavailable")

    @staticmethod
    def _tenant_agent_rows(
        read: _Read, tenant_id: str, agent_id: str
    ) -> tuple[list[dict[str, Any]], bool]:
        if not read.available or read.rows is None:
            return [], False
        rows: list[dict[str, Any]] = []
        mismatch = False
        for row in read.rows:
            if row.get("tenant_id") != tenant_id:
                mismatch = True
                continue
            if row.get("agent_id") != agent_id:
                # A source query is not enough when the stored row cannot bind
                # itself back to the requested agent. Omit rather than infer.
                mismatch = True
                continue
            rows.append(row)
        return rows, mismatch

    @staticmethod
    def _tenant_agent_risk_summary(
        read: _Read,
        *,
        tenant_id: str,
        agent_id: str,
        canonical_agent_entity_id: Optional[str],
    ) -> tuple[list[dict[str, Any]], bool]:
        """Admit only a consented, evidence-backed Risk360 row for this Agent."""
        if not read.available or read.rows is None:
            return [], read.scope_mismatch
        mismatch = read.scope_mismatch
        if not canonical_agent_entity_id:
            return [], mismatch or bool(read.rows)
        if len(read.rows) > 1:
            return [], True
        if not read.rows:
            return [], mismatch

        row = read.rows[0]
        if (
            row.get("tenant_id") != tenant_id
            or row.get("agent_id") != agent_id
            or row.get("canonical_agent_entity_id") != canonical_agent_entity_id
            or row.get("subject_kind") != "agent"
            or row.get("subject_id") != canonical_agent_entity_id
        ):
            return [], True

        state = row.get("state")
        allowed_states = {"suppressed", "unknown", "partial", "degraded"}
        reason = row.get("reason")
        if state not in allowed_states or not isinstance(reason, str) or not reason.strip():
            return [], True

        claims = row.get("claims", [])
        if not isinstance(claims, list):
            return [], True
        if state != "partial" and claims:
            # No claim may survive an unknown, denied, or degraded assessment.
            return [], True
        if state == "partial" and not claims:
            return [], True

        normalized_claims: list[ClaimEnvelope] = []
        for claim_value in claims:
            try:
                claim = (
                    claim_value
                    if isinstance(claim_value, ClaimEnvelope)
                    else ClaimEnvelope.model_validate(claim_value)
                )
            except Exception:  # noqa: BLE001 - malformed claims fail closed
                return [], True
            if (
                claim.subject.kind != "agent"
                or claim.subject.id != canonical_agent_entity_id
                or "risk_summary" not in (claim.domainSlotIds or [])
                or not claim.evidenceRefs
                or any(not ref.id.strip() or not ref.source.strip() for ref in claim.evidenceRefs)
            ):
                return [], True
            normalized_claims.append(claim)

        if state == "partial":
            summary = row.get("summary")
            if (
                not isinstance(summary, dict)
                or summary.get("tenantId") != tenant_id
                or summary.get("subject")
                != {"kind": "agent", "id": canonical_agent_entity_id}
                or not isinstance(row.get("dimension_states"), list)
                or not isinstance(row.get("assessment_coverage"), dict)
                or not isinstance(row.get("canonical_authorities"), list)
            ):
                return [], True
            try:
                evidence_refs = [
                    EvidenceRef.model_validate(ref) for ref in row.get("evidence_refs", [])
                ]
                consent_ref = EvidenceRef.model_validate(row.get("consent_evidence_ref"))
            except Exception:  # noqa: BLE001 - invalid evidence fails closed
                return [], True
            if (
                not evidence_refs
                or any(not ref.id.strip() or not ref.source.strip() for ref in evidence_refs)
                or consent_ref.type != "event"
                or consent_ref.source != "governance.consent.authority"
                or not consent_ref.id.strip()
            ):
                return [], True
            evidence_keys = {(ref.source, ref.id) for ref in evidence_refs}
            if any(
                (ref.source, ref.id) not in evidence_keys
                for claim in normalized_claims
                for ref in claim.evidenceRefs
            ):
                return [], True
            # Consent receipt URIs are generated from the actual authoritative
            # receipt id and must bind back to it exactly.
            from urllib.parse import quote

            if consent_ref.uri != f"store://consent_receipts/{quote(consent_ref.id, safe='')}":
                return [], True
            row = {
                **row,
                "evidence_refs": [ref.model_dump(mode="json") for ref in _dedupe_refs(evidence_refs)],
                "consent_evidence_ref": consent_ref.model_dump(mode="json"),
                "claims": normalized_claims,
            }
        else:
            row = {**row, "claims": []}
        return [row], mismatch

    @staticmethod
    def _tenant_agent_identity(
        read: _Read, tenant_id: str, agent_id: str
    ) -> tuple[list[dict[str, Any]], bool]:
        if not read.available or read.rows is None:
            return [], read.scope_mismatch
        rows: list[dict[str, Any]] = []
        mismatch = read.scope_mismatch
        for row in read.rows:
            if (
                row.get("tenant_id") != tenant_id
                or row.get("agent_id") != agent_id
                or not _first(row, "canonical_agent_entity_id")
                or not _first(row, "identity_evidence_id")
                or not _first(row, "identity_evidence_source")
            ):
                mismatch = True
                continue
            rows.append(row)
        return rows, mismatch

    @staticmethod
    def _tenant_owner_relationship_rows(
        read: _Read,
        tenant_id: str,
        owner_entity_id: Optional[str],
        canonical_agent_entity_id: Optional[str],
    ) -> tuple[list[dict[str, Any]], bool]:
        """Admit only exact tenant graph ownership edges for the resolved pair."""
        if not read.available or read.rows is None:
            return [], read.scope_mismatch
        if not owner_entity_id or not canonical_agent_entity_id:
            return [], read.scope_mismatch
        rows: list[dict[str, Any]] = []
        mismatch = read.scope_mismatch
        seen_edge_refs: set[tuple[str, str]] = set()
        for row in read.rows:
            if (
                row.get("tenant_id") != tenant_id
                or row.get("owner_entity_id") != owner_entity_id
                or row.get("canonical_agent_entity_id") != canonical_agent_entity_id
                or row.get("relationship_type") not in {"OWNS", "OWNS_AGENT"}
            ):
                mismatch = True
                continue
            try:
                ref = EvidenceRef.model_validate(row.get("evidence_ref"))
            except Exception:  # noqa: BLE001 - invalid graph evidence is not projected
                mismatch = True
                continue
            if ref.source != "graph" or ref.type != "relationship" or not ref.id.strip():
                mismatch = True
                continue
            ref_key = (ref.source, ref.id)
            if ref_key in seen_edge_refs:
                mismatch = True
                continue
            seen_edge_refs.add(ref_key)
            rows.append(
                {
                    **row,
                    "evidence_ref": ref.model_dump(mode="json"),
                }
            )
        return rows, mismatch

    @staticmethod
    def _tenant_principal_identity_rows(
        read: _Read, tenant_id: str, principal_user_ids: set[str]
    ) -> tuple[list[dict[str, Any]], bool]:
        if not read.available or read.rows is None:
            return [], read.scope_mismatch
        rows: list[dict[str, Any]] = []
        mismatch = read.scope_mismatch
        for row in read.rows:
            principal_id = _first(row, "principal_user_id")
            canonical_id = _first(row, "canonical_human_entity_id")
            evidence_refs = row.get("identity_evidence_refs")
            normalized_refs: list[dict[str, Any]] = []
            ref_sources: set[str] = set()
            if isinstance(evidence_refs, list):
                for raw_ref in evidence_refs:
                    try:
                        evidence_ref = EvidenceRef.model_validate(raw_ref)
                        if (
                            evidence_ref.source not in {"identity_aliases", "identity_subjects"}
                            or evidence_ref.type != "entity"
                        ):
                            mismatch = True
                            continue
                        ref_sources.add(evidence_ref.source)
                        normalized_refs.append(evidence_ref.model_dump(mode="json"))
                    except Exception:  # noqa: BLE001 - malformed identity evidence fails closed
                        mismatch = True
            if (
                row.get("tenant_id") != tenant_id
                or principal_id not in principal_user_ids
                or canonical_id is None
                or not normalized_refs
                or ref_sources != {"identity_aliases", "identity_subjects"}
                or len(normalized_refs) != len(evidence_refs or [])
            ):
                mismatch = True
                continue
            rows.append({**row, "identity_evidence_refs": normalized_refs})
        return rows, mismatch

    @staticmethod
    def _tenant_capability_access_profile_rows(
        read: _Read,
        tenant_id: str,
        agent_id: str,
        canonical_agent_entity_id: Optional[str],
    ) -> tuple[list[dict[str, Any]], bool]:
        """Accept only the exact runtime profile and canonical-agent grant read."""
        if not read.available or read.rows is None:
            return [], read.scope_mismatch
        rows: list[dict[str, Any]] = []
        mismatch = read.scope_mismatch
        for row in read.rows:
            not_applicable = row.get("not_applicable") is True
            if (
                row.get("tenant_id") != tenant_id
                or row.get("agent_id") != agent_id
                or (
                    not not_applicable
                    and (
                        not canonical_agent_entity_id
                        or row.get("canonical_agent_entity_id") != canonical_agent_entity_id
                        or not isinstance(row.get("profile"), dict)
                    )
                )
            ):
                mismatch = True
                continue
            profile = row.get("profile")
            if isinstance(profile, dict):
                subject = profile.get("subject")
                if not isinstance(subject, dict) or subject != {"kind": "agent", "id": agent_id}:
                    mismatch = True
                    continue
            rows.append(row)
        if len(rows) > 1:
            mismatch = True
            return [], mismatch
        return rows, mismatch

    @staticmethod
    def _validate_capability_grant_records(
        records: Any,
        tenant_id: Any,
        canonical_agent_entity_id: Any,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Validate canonical grant rows and their invoke scope before projection."""
        from actions.agent_access_intelligence.authority import (
            AUTHORIZATION_KIND,
            MCP_RESOURCE_PREFIX,
            RESOURCE_READ_ACTION,
        )

        if (
            not isinstance(records, list)
            or not isinstance(tenant_id, str)
            or not isinstance(canonical_agent_entity_id, str)
        ):
            return [], False
        validated: list[dict[str, Any]] = []
        complete = True
        seen_ids: set[str] = set()
        for row in records:
            if not isinstance(row, dict):
                complete = False
                continue
            record_id = _first(row, "authorization_id", "delegation_id", "id")
            scope = row.get("scope")
            actions = scope.get("actions") if isinstance(scope, dict) else None
            resources = scope.get("resources") if isinstance(scope, dict) else None
            capability_id = row.get("capability_id")
            server_ref = row.get("server_ref")
            boundaries_valid = all(
                value is None
                or (isinstance(value, str) and try_parse_instant(value)[0] is not None)
                for value in (row.get("starts_at"), row.get("ends_at"), row.get("revoked_at"))
            )
            # Resource-read grants share the canonical capability authorization
            # repository, but they do not contribute to invoke-grant coverage.
            # Validate their identity and scope, then leave them out of this view.
            if (
                isinstance(record_id, str)
                and record_id
                and record_id == record_id.strip()
                and record_id not in seen_ids
                and row.get("tenant_id") == tenant_id
                and row.get("agent_id") == canonical_agent_entity_id
                and row.get("grantee_entity_id") == canonical_agent_entity_id
                and row.get("authorization_kind") == AUTHORIZATION_KIND
                and isinstance(capability_id, str)
                and bool(capability_id)
                and not server_ref
                and actions == [RESOURCE_READ_ACTION]
                and resources == [f"{MCP_RESOURCE_PREFIX}{capability_id}"]
                and boundaries_valid
                and row.get("state") in {"active", "pending", "revoked", "expired"}
            ):
                seen_ids.add(record_id)
                continue
            expected_resource = (
                f"capability:{capability_id}"
                if isinstance(capability_id, str) and capability_id
                else f"capability-server:{server_ref}"
                if isinstance(server_ref, str) and server_ref
                else None
            )
            exact = bool(
                row.get("tenant_id") == tenant_id
                and row.get("agent_id") == canonical_agent_entity_id
                and row.get("grantee_entity_id") == canonical_agent_entity_id
                and row.get("authorization_kind") == AUTHORIZATION_KIND
                and isinstance(record_id, str)
                and record_id
                and record_id == record_id.strip()
                and record_id not in seen_ids
                and bool(capability_id) != bool(server_ref)
                and all(
                    value is None
                    or (
                        isinstance(value, str)
                        and value
                        and value == value.strip()
                        and len(value) <= 256
                        and not any(ord(char) < 32 or ord(char) == 127 for char in value)
                    )
                    for value in (capability_id, server_ref)
                )
                and isinstance(actions, list)
                and actions == ["invoke"]
                and isinstance(resources, list)
                and expected_resource is not None
                and resources == [expected_resource]
                and expected_resource == expected_resource.strip()
                and "*" not in expected_resource
                and boundaries_valid
                and row.get("state") in {"active", "pending", "revoked", "expired"}
            )
            if not exact:
                complete = False
                continue
            seen_ids.add(record_id)
            validated.append(row)
        return validated, complete

    @staticmethod
    def _validate_capability_policy_decisions(
        records: Any, tenant_id: Any, canonical_agent_entity_id: Any,
    ) -> tuple[list[dict[str, Any]], bool]:
        if (not isinstance(records, list) or not isinstance(tenant_id, str)
                or not isinstance(canonical_agent_entity_id, str)):
            return [], False
        now = datetime.now(timezone.utc)
        validated: list[dict[str, Any]] = []
        seen: set[str] = set()
        complete = True
        for row in records:
            context = row.get("context") if isinstance(row, dict) else None
            decision_id = row.get("decision_id") if isinstance(row, dict) else None
            capability_id = row.get("resource_id") if isinstance(row, dict) else None
            evaluated_at = row.get("evaluated_at") if isinstance(row, dict) else None
            evaluated, error = try_parse_instant(evaluated_at)
            context_agent_id = context.get("agent_id") if isinstance(context, dict) else None
            valid = bool(
                isinstance(row, dict)
                and isinstance(decision_id, str) and decision_id.strip()
                and decision_id == decision_id.strip() and decision_id not in seen
                and row.get("tenant_id") == tenant_id
                and row.get("policy_key") == "capability.invoke"
                and row.get("actor_type") == "tenant_user"
                and row.get("resource_type") == "capability"
                and row.get("action") == "invoke"
                and isinstance(row.get("allowed"), bool)
                and isinstance(capability_id, str) and capability_id.strip()
                and capability_id == capability_id.strip()
                and isinstance(context, dict)
                and isinstance(context_agent_id, str) and context_agent_id.strip()
                and context_agent_id == context_agent_id.strip()
                and context.get("capability_id") == capability_id
                and isinstance(context.get("capability_observed"), bool)
                and evaluated is not None and error is None and evaluated <= now
                and (not row.get("allowed") or (
                    isinstance(context.get("capability_grant_record_id"), str)
                    and bool(context["capability_grant_record_id"].strip())
                    and context["capability_grant_record_id"]
                    == context["capability_grant_record_id"].strip()
                ))
            )
            if not valid:
                complete = False
                continue
            seen.add(decision_id)
            if context_agent_id != canonical_agent_entity_id:
                # The repository read is tenant scoped, so valid decisions for
                # other agents do not make this agent's scoped history incomplete.
                continue
            validated.append({
                "decision_id": decision_id,
                "capability_id": capability_id,
                "allowed": row["allowed"],
                "evaluated_at": evaluated.isoformat(),
                "grant_record_id": context.get("capability_grant_record_id"),
            })
        return validated, complete

    @staticmethod
    def _capability_evaluation_within_grant(
        evaluation: dict[str, Any], grant: dict[str, Any],
    ) -> bool:
        """Require an allowed evaluation to fall inside its grant's recorded interval."""
        evaluated, error = try_parse_instant(evaluation.get("evaluated_at"))
        if evaluated is None or error is not None:
            return False
        starts_at, starts_error = try_parse_instant(grant.get("starts_at"))
        if grant.get("starts_at") is not None and (starts_at is None or starts_error is not None):
            return False
        if starts_at is not None and evaluated < starts_at:
            return False
        for field in ("ends_at", "revoked_at"):
            boundary, boundary_error = try_parse_instant(grant.get(field))
            if grant.get(field) is not None and (boundary is None or boundary_error is not None):
                return False
            if boundary is not None and evaluated >= boundary:
                return False
        return True

    @staticmethod
    def _capability_profile_complete(
        rows: list[dict[str, Any]],
        read: _Read,
        *,
        scope_mismatch: bool,
    ) -> bool:
        """Whether observed reach and canonical-grant inputs can be counted."""
        if not read.available or read.truncated or scope_mismatch or read.scope_mismatch:
            return False
        if len(rows) != 1 or rows[0].get("not_applicable") is True:
            return False
        row = rows[0]
        profile = row.get("profile")
        if not isinstance(profile, dict):
            return False
        missing = profile.get("missing_inputs")
        if missing is not None and not isinstance(missing, list):
            return False
        missing = [item for item in missing or [] if isinstance(item, str)]
        # The profile's aggregate grant scan is runtime-keyed. Its status does not
        # substitute for, or invalidate, the separate canonical-grantee scan.
        reach_missing = [
            item for item in missing if not item.startswith("capability_authorizations:")
        ]
        profile_known_for_reach = profile.get("profile_known") is True or (
            bool(missing) and not reach_missing
        )
        reach = profile.get("reach")
        identity = profile.get("identity")
        grants = row.get("canonical_grant_records")
        _, grants_valid = Agent360Provider._validate_capability_grant_records(
            grants, row.get("tenant_id"), row.get("canonical_agent_entity_id")
        )
        return bool(
            not reach_missing
            and profile_known_for_reach
            and isinstance(reach, dict)
            and isinstance(reach.get("capabilities"), list)
            and isinstance(identity, dict)
            and isinstance(identity.get("installation_ids"), list)
            and identity.get("installation_ids")
            and row.get("canonical_grant_read_complete") is True
            and grants_valid
        )

    @staticmethod
    def _capability_access_profile_view(
        rows: list[dict[str, Any]],
        read: _Read,
        *,
        scope_mismatch: bool,
        tenant_id: str,
    ) -> dict[str, Any]:
        """Project observed capability reach and invoke-grant coverage without
        turning it into an authorization verdict for an arbitrary new action.
        """
        # Keep unsupported authority explicit even when the capability profile
        # itself is unavailable or conflicted.
        action_resource_authority = {
            "state": "unknown",
            "actions": {
                "state": "unknown",
                "reason": "agent360_action_specific_authority_source_unbound",
            },
            "resources": {
                "state": "unknown",
                "reason": "no_validated_resource_read_receipt_for_selected_execution_window",
            },
            "effectiveToolAuthorization": "unknown",
            "reason": (
                "persisted capability.invoke evaluations cover only invoke on a capability resource; "
                "no validated resource-read receipt matched the selected execution window"
            ),
        }
        authority_gap_inputs = ["agent360_action_specific_authority_source_unbound"]
        if not read.available:
            return {
                "state": "unavailable",
                "profileKnown": None,
                "counts": None,
                "capabilities": [],
                "authorization": {"known": False, "activeGrantRecordIds": []},
                "actionResourceAuthority": action_resource_authority,
                "missingInputs": authority_gap_inputs,
                "evidenceRefs": [],
                "reason": "capability access profile authority was unavailable",
            }
        if scope_mismatch or read.scope_mismatch:
            return {
                "state": "conflicted",
                "profileKnown": None,
                "counts": None,
                "capabilities": [],
                "authorization": {"known": False, "activeGrantRecordIds": []},
                "actionResourceAuthority": action_resource_authority,
                "missingInputs": authority_gap_inputs,
                "evidenceRefs": [],
                "reason": "capability access profile did not match the requested tenant and agent",
            }
        if not rows:
            return {
                "state": "unknown",
                "profileKnown": None,
                "counts": None,
                "capabilities": [],
                "authorization": {"known": False, "activeGrantRecordIds": []},
                "actionResourceAuthority": action_resource_authority,
                "missingInputs": authority_gap_inputs,
                "evidenceRefs": [],
                "reason": "no exact capability access profile was returned",
            }
        row = rows[0]
        if row.get("not_applicable") is True:
            return {
                "state": "not_applicable",
                "profileKnown": None,
                "counts": None,
                "capabilities": [],
                "authorization": {"known": False, "activeGrantRecordIds": []},
                "actionResourceAuthority": action_resource_authority,
                "missingInputs": authority_gap_inputs,
                "evidenceRefs": [],
                "reason": "capability installations are keyed by runtime agent ID, not entity ID",
            }
        profile = row.get("profile")
        if not isinstance(profile, dict):
            return {
                "state": "unknown",
                "profileKnown": False,
                "counts": None,
                "capabilities": [],
                "authorization": {"known": False, "activeGrantRecordIds": []},
                "actionResourceAuthority": action_resource_authority,
                "missingInputs": authority_gap_inputs,
                "evidenceRefs": [],
                "reason": "capability access profile returned no profile object",
            }

        missing_inputs = profile.get("missing_inputs")
        if not isinstance(missing_inputs, list):
            missing_inputs = []
        missing_inputs = [item for item in missing_inputs if isinstance(item, str)]
        reach_missing = [
            item for item in missing_inputs if not item.startswith("capability_authorizations:")
        ]
        profile_known_for_reach = profile.get("profile_known") is True or (
            bool(missing_inputs) and not reach_missing
        )

        reach = profile.get("reach")
        reach = reach if isinstance(reach, dict) else {}
        raw_capabilities = reach.get("capabilities")
        from actions.agent_access_intelligence.models import capability_id_for

        capabilities = [
            {
                "capabilityId": item.get("capability_id"),
                "serverKey": item.get("server_key"),
                "provider": item.get("provider"),
                "toolName": item.get("tool_name"),
                "capabilityKind": item.get("capability_kind"),
                "basis": item.get("basis"),
                "invokeGrantCoversCapability": None,
                "activeGrantRecordIds": [],
            }
            for item in raw_capabilities
            if isinstance(item, dict) and isinstance(item.get("capability_id"), str)
        ] if isinstance(raw_capabilities, list) else []

        for capability in capabilities:
            provider = capability["provider"]
            server_key = capability["serverKey"]
            tool_name = capability["toolName"]
            exact_tool = (
                capability["capabilityKind"] == "mcp_tool"
                and isinstance(server_key, str) and bool(server_key)
                and isinstance(tool_name, str) and bool(tool_name)
                and (provider is None or isinstance(provider, str))
                and capability["capabilityId"] == capability_id_for(
                    tenant_id, provider, server_key, tool_name
                )
            )
            capability["toolIdentity"] = {
                "state": "resolved_observed_catalog" if exact_tool else "unknown",
                "catalogCapabilityId": capability["capabilityId"] if exact_tool else None,
                "evidenceRef": (
                    EvidenceRef(
                        id=capability["capabilityId"], type="entity",
                        source="capability_catalog",
                    ).model_dump(mode="json", exclude_none=True)
                    if exact_tool else None
                ),
                "effectiveToolAuthorization": "unknown",
            }

        canonical_agent_entity_id = row.get("canonical_agent_entity_id")
        grant_rows, grant_rows_valid = Agent360Provider._validate_capability_grant_records(
            row.get("canonical_grant_records"),
            tenant_id,
            canonical_agent_entity_id,
        )
        grant_read_complete = bool(
            row.get("canonical_grant_read_complete") is True
            and not read.truncated
            and grant_rows_valid
        )
        policy_rows, policy_rows_valid = Agent360Provider._validate_capability_policy_decisions(
            row.get("capability_policy_decisions"), tenant_id, canonical_agent_entity_id,
        )
        from actions.agent_access_intelligence.authority import server_ref_for

        grant_by_id = {
            _first(grant, "authorization_id", "delegation_id", "id"): grant
            for grant in grant_rows
        }
        policy_grants_valid = all(
            not evaluation["allowed"]
            or (
                (grant := grant_by_id.get(evaluation["grant_record_id"])) is not None
                and Agent360Provider._capability_evaluation_within_grant(
                    evaluation, grant
                )
                and (
                    grant.get("capability_id") == evaluation["capability_id"]
                    or (
                        grant.get("server_ref") is not None
                        and any(
                            capability.get("capabilityId") == evaluation["capability_id"]
                            and capability.get("serverKey")
                            and grant.get("server_ref") == server_ref_for(
                                tenant_id, capability["serverKey"]
                            )
                            for capability in capabilities
                        )
                    )
                )
            )
            for evaluation in policy_rows
        )
        if not policy_grants_valid:
            policy_rows = []
        policy_read_complete = bool(
            row.get("capability_policy_decision_read_complete") is True
            and policy_rows_valid
            and policy_grants_valid
        )
        active_grants = [grant for grant in grant_rows if grant.get("state") == "active"]

        for capability in capabilities:
            server_key = capability.get("serverKey")
            server_ref = (
                server_ref_for(tenant_id, server_key)
                if isinstance(server_key, str) and server_key
                else None
            )
            matching = [
                grant
                for grant in active_grants
                if grant.get("capability_id") == capability["capabilityId"]
                or (server_ref is not None and grant.get("server_ref") == server_ref)
            ]
            capability["invokeGrantCoversCapability"] = (
                bool(matching) if grant_read_complete else None
            )
            capability["activeGrantRecordIds"] = [
                record_id
                for grant in matching[:MAX_READ_LIMIT]
                if isinstance(
                    (record_id := _first(grant, "authorization_id", "delegation_id", "id")),
                    str,
                )
            ]
            capability["activeGrantRecordIdsTruncated"] = len(matching) > MAX_READ_LIMIT
            capability["invokeGrantScopes"] = [
                {
                    "grantRecordId": _first(grant, "authorization_id", "delegation_id", "id"),
                    "actions": list(grant["scope"]["actions"]),
                    "resources": list(grant["scope"]["resources"]),
                    "evidenceRef": EvidenceRef(
                        id=_first(grant, "authorization_id", "delegation_id", "id"),
                        type="document",
                        source="delegations",
                    ).model_dump(mode="json", exclude_none=True),
                }
                for grant in matching[:MAX_READ_LIMIT]
            ] if grant_read_complete else []
            evaluations = [
                evaluation for evaluation in policy_rows
                if evaluation["capability_id"] == capability["capabilityId"]
            ]
            capability["invokePolicyEvaluations"] = [
                {
                    **evaluation,
                    "evidenceRef": EvidenceRef(
                        id=evaluation["decision_id"], type="event",
                        source="security_policy_decisions", observedAt=evaluation["evaluated_at"],
                    ).model_dump(mode="json", exclude_none=True),
                }
                for evaluation in evaluations[:MAX_READ_LIMIT]
            ]
            capability["invokePolicyEvaluationHistoryComplete"] = policy_read_complete

        evidence_refs: list[dict[str, Any]] = []
        identity = profile.get("identity")
        identity = identity if isinstance(identity, dict) else {}
        observation = profile.get("observation")
        observation = observation if isinstance(observation, dict) else {}
        last_seen_at = observation.get("last_seen_at")
        for installation_id in identity.get("installation_ids", []):
            if isinstance(installation_id, str) and installation_id:
                evidence_refs.append(
                    EvidenceRef(
                        id=installation_id,
                        type="event",
                        source="capability_installations",
                        observedAt=last_seen_at if isinstance(last_seen_at, str) else None,
                    ).model_dump(mode="json", exclude_none=True)
                )
        for item in capabilities:
            evidence_refs.append(
                EvidenceRef(
                    id=item["capabilityId"],
                    type="entity",
                    source="capability_catalog",
                ).model_dump(mode="json", exclude_none=True)
            )
            evidence_refs.extend(
                evaluation["evidenceRef"]
                for evaluation in item.get("invokePolicyEvaluations", [])
            )
        active_record_ids = [
            record_id
            for grant in active_grants
            if isinstance(
                (record_id := _first(grant, "authorization_id", "delegation_id", "id")),
                str,
            )
        ]
        visible_active_records = active_grants[:MAX_READ_LIMIT] if grant_read_complete else []
        for grant in visible_active_records:
            evidence_refs.append(
                EvidenceRef(
                    id=_first(grant, "authorization_id", "delegation_id", "id"),
                    type="relationship",
                    source="delegations",
                    observedAt=_first(grant, "created_at", "starts_at"),
                ).model_dump(mode="json", exclude_none=True)
            )

        installation_ids = identity.get("installation_ids")
        reach_complete = bool(
            not reach_missing
            and profile_known_for_reach
            and isinstance(installation_ids, list)
            and installation_ids
            and isinstance(raw_capabilities, list)
        )
        complete = reach_complete and grant_read_complete
        state = (
            "available"
            if complete
            else "partial"
            if reach_complete
            or isinstance(raw_capabilities, list)
            or isinstance(row.get("canonical_grant_records"), list)
            else "unknown"
        )
        servers = identity.get("servers_observed")
        invoked_count = sum(1 for item in capabilities if item.get("basis") == "invoked")
        covered_count = sum(
            1 for item in capabilities if item.get("invokeGrantCoversCapability") is True
        )
        uncovered_count = sum(
            1 for item in capabilities if item.get("invokeGrantCoversCapability") is False
        )
        counts = (
            {
                "servers_observed": len(servers) if isinstance(servers, list) else None,
                "capabilities_reachable": len(capabilities),
                "capabilities_invoked": invoked_count,
                "capabilities_authorized": covered_count,
                "capabilities_unauthorized": uncovered_count,
                "authorizations_active": len(active_grants),
            }
            if complete
            else None
        )
        last_observed_at = observation.get("last_seen_at")
        visible_active_record_ids = active_record_ids[:MAX_READ_LIMIT] if grant_read_complete else []

        return {
            "state": state,
            "profileKnown": complete,
            "basis": profile.get("basis") or "observed_only",
            "counts": counts,
            "capabilities": capabilities,
            "authorization": {
                "known": grant_read_complete,
                "canonicalAgentEntityId": canonical_agent_entity_id,
                "activeGrantCount": len(active_grants) if grant_read_complete else None,
                "activeGrantRecordIds": visible_active_record_ids,
                "activeGrantRecordIdsTruncated": (
                    read.truncated or len(active_record_ids) > MAX_READ_LIMIT
                ),
                "activeGrantRecords": [
                    {
                        "recordId": _first(grant, "authorization_id", "delegation_id", "id"),
                        "state": grant.get("state"),
                        "capabilityId": grant.get("capability_id"),
                        "serverRef": grant.get("server_ref"),
                        "action": "invoke",
                        "evidenceRef": {
                            "id": _first(grant, "authorization_id", "delegation_id", "id"),
                            "type": "relationship",
                            "source": "delegations",
                            **(
                                {"observedAt": _first(grant, "created_at", "starts_at")}
                                if _first(grant, "created_at", "starts_at")
                                else {}
                            ),
                        },
                    }
                    for grant in visible_active_records
                ],
                "action": "invoke",
                "effectiveAuthorizationDecision": "unknown",
                "reason": (
                    "active capability grants describe observed invoke-scope coverage; "
                    "they do not evaluate a new action/resource request"
                ),
            },
            # Agent360 currently reads capability.invoke history only. Tool-call
            # lifecycle edges, catalog/install rows, and invoke grants do not
            # provide action-specific or resource-operation authority evidence.
            # Keep these blockers explicit until a canonical producer is joined.
            "actionResourceAuthority": action_resource_authority,
            "missingInputs": (
                reach_missing
                + ([] if grant_read_complete else ["canonical_capability_grant_read_incomplete"])
                + authority_gap_inputs
            ),
            "evidenceRefs": _dedupe_json_refs(evidence_refs),
            "freshnessSemantics": "current_repository_state; active grant state is derived at read time; no historical replay",
            "lastObservedAt": last_observed_at if isinstance(last_observed_at, str) else None,
            "reason": None if complete else "exact canonical reach or grant evidence is incomplete",
        }

    @staticmethod
    def _resolve_execution_principal_identity(
        principals: dict[str, Any],
        *,
        read: _Read,
        identity_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Resolve principals only when every bounded tenant lookup is complete."""
        by_principal: dict[str, dict[str, Any]] = {}
        for row in identity_rows:
            principal_id = _first(row, "principal_user_id")
            canonical_id = _first(row, "canonical_human_entity_id")
            if principal_id is None or canonical_id is None:
                continue
            candidate = by_principal.setdefault(
                principal_id,
                {"canonicalHumanEntityIds": set(), "evidenceRefs": []},
            )
            candidate["canonicalHumanEntityIds"].add(canonical_id)
            candidate["evidenceRefs"].extend(row.get("identity_evidence_refs", []))

        principal_ids = {
            _first(candidate.get("principal", {}), "id")
            for candidate in principals.get("candidates", [])
            if isinstance(candidate, dict) and isinstance(candidate.get("principal"), dict)
        }
        principal_ids.discard(None)
        evidence_refs = _dedupe_json_refs(
            [
                ref
                for principal_id in principal_ids
                for ref in by_principal.get(principal_id, {}).get("evidenceRefs", [])
            ]
        )
        complete = read.available and not read.truncated and not read.scope_mismatch and read.scope_known
        per_principal_ids = {
            principal_id: by_principal.get(principal_id, {}).get("canonicalHumanEntityIds", set())
            for principal_id in principal_ids
        }
        all_canonical_ids = {
            canonical_id
            for canonical_ids in per_principal_ids.values()
            for canonical_id in canonical_ids
        }
        if not principal_ids:
            state = "unknown"
            canonical_id = None
            reason = "no_authenticated_execution_principal_was_observed"
        elif not read.available:
            state = "unavailable"
            canonical_id = None
            reason = "tenant human identity authority could not be read"
        elif read.scope_mismatch:
            state = "conflicted"
            canonical_id = None
            reason = "principal identity rows did not match their tenant or subject scope"
        elif read.truncated or not read.scope_known:
            state = "partial"
            canonical_id = None
            reason = "the bounded principal identity read was incomplete"
        elif any(len(canonical_ids) > 1 for canonical_ids in per_principal_ids.values()):
            state = "ambiguous"
            canonical_id = None
            reason = "an authenticated principal resolves to multiple canonical human entities"
        elif len(all_canonical_ids) > 1:
            state = "ambiguous"
            canonical_id = None
            reason = "observed executions were initiated by multiple canonical human entities"
        elif any(not canonical_ids for canonical_ids in per_principal_ids.values()):
            state = "unresolved"
            canonical_id = None
            reason = "no active tenant USER_ID alias resolved every observed principal"
        elif complete and len(all_canonical_ids) == 1:
            state = "resolved"
            canonical_id = next(iter(all_canonical_ids))
            reason = None
        else:
            state = "unknown"
            canonical_id = None
            reason = "canonical human identity could not be established"

        enriched_candidates: list[dict[str, Any]] = []
        for candidate in principals.get("candidates", []):
            principal = candidate.get("principal") if isinstance(candidate, dict) else None
            principal_id = _first(principal, "id") if isinstance(principal, dict) else None
            canonical_ids = per_principal_ids.get(principal_id or "", set())
            candidate_identity_state = (
                "ambiguous"
                if len(canonical_ids) > 1
                else "resolved"
                if complete and len(canonical_ids) == 1
                else "unresolved"
                if complete and not canonical_ids
                else "partial"
                if read.truncated or not read.scope_known
                else "unavailable"
                if not read.available
                else "conflicted"
                if read.scope_mismatch
                else "unknown"
            )
            enriched_candidates.append(
                {
                    **candidate,
                    "canonicalHumanEntityId": (
                        next(iter(canonical_ids))
                        if candidate_identity_state == "resolved"
                        else None
                    ),
                    "canonicalIdentityState": candidate_identity_state,
                    "canonicalIdentityEvidenceRefs": _dedupe_json_refs(
                        by_principal.get(principal_id or "", {}).get("evidenceRefs", [])
                    ),
                }
            )

        return {
            "canonicalIdentity": {
                "state": state,
                "canonicalHumanEntityId": canonical_id,
                "candidateEntityIds": sorted(all_canonical_ids),
                "evidenceRefs": evidence_refs,
                "reason": reason,
            },
            "evidenceRefs": evidence_refs,
            "resolvedByPrincipal": {
                principal_id: {
                    "canonicalHumanEntityId": next(iter(canonical_ids)),
                    "evidenceRefs": _dedupe_json_refs(
                        by_principal.get(principal_id, {}).get("evidenceRefs", [])
                    ),
                }
                for principal_id, canonical_ids in per_principal_ids.items()
                if complete and len(canonical_ids) == 1
            },
            "candidates": enriched_candidates,
        }

    @staticmethod
    def _tenant_agent_communications(
        read: _Read, tenant_id: str, agent_id: str
    ) -> tuple[list[dict[str, Any]], bool]:
        if not read.available or read.rows is None:
            return [], read.scope_mismatch
        rows: list[dict[str, Any]] = []
        mismatch = read.scope_mismatch
        for row in read.rows:
            inbox_id = _first(row, "inbox_obs_id")
            try:
                inbox_ref = EvidenceRef.model_validate(row.get("inbox_evidence_ref"))
            except Exception:  # noqa: BLE001 - missing join evidence fails closed
                mismatch = True
                continue
            if (
                row.get("tenant_id") != tenant_id
                or row.get("agent_id") != agent_id
                or row.get("subject_binding_basis") != "exact_tenant_inbox_agent_id"
                or not inbox_id
                or inbox_ref.source != "obs_agent_inboxes"
                or inbox_ref.id != inbox_id
                or inbox_ref.type != "event"
            ):
                mismatch = True
                continue
            rows.append(row)
        return rows, mismatch

    @staticmethod
    def _tenant_delegation_rows(
        read: _Read, tenant_id: str, agent_id: str, party_field: str
    ) -> tuple[list[dict[str, Any]], bool]:
        if not read.available or read.rows is None:
            return [], False
        rows: list[dict[str, Any]] = []
        mismatch = False
        for row in read.rows:
            if row.get("tenant_id") != tenant_id or row.get(party_field) != agent_id:
                mismatch = True
                continue
            rows.append(row)
        return rows, mismatch

    @staticmethod
    def _tenant_delegation_party_identity_rows(
        read: _Read, tenant_id: str, requested_entity_ids: set[str]
    ) -> tuple[list[dict[str, Any]], bool]:
        if not read.available or read.rows is None:
            return [], read.scope_mismatch
        rows: list[dict[str, Any]] = []
        mismatch = read.scope_mismatch
        for row in read.rows:
            entity_id = _first(row, "party_entity_id")
            if (
                row.get("tenant_id") != tenant_id
                or entity_id not in requested_entity_ids
                or row.get("identity_evidence_source") != "entities"
                or _first(row, "identity_evidence_id") != entity_id
            ):
                mismatch = True
                continue
            rows.append(row)
        return rows, mismatch

    @classmethod
    def _delegation_party_identity_view(
        cls,
        entity_id: Optional[str],
        *,
        read: _Read,
        identity_rows_by_id: dict[str, list[dict[str, Any]]],
        delegation_evidence_ref: Optional[EvidenceRef],
    ) -> dict[str, Any]:
        evidence_refs = (
            [delegation_evidence_ref.model_dump(mode="json")]
            if delegation_evidence_ref is not None
            else []
        )
        if entity_id is None:
            return {
                "state": "unknown",
                "party": None,
                "evidenceRefs": evidence_refs,
                "reason": "delegation record does not contain a party entity ID",
            }

        matches = identity_rows_by_id.get(entity_id, [])
        party_refs = [
            ref.model_dump(mode="json")
            for row in matches
            if (
                ref := cls._ref_one(
                    row,
                    "entities",
                    ("identity_evidence_id",),
                    ("identity_observed_at",),
                )
            )
        ]
        evidence_refs = _dedupe_json_refs([*evidence_refs, *party_refs])
        if not read.available or not read.scope_known or read.truncated or read.scope_mismatch:
            return {
                "state": "unknown",
                "party": None,
                "evidenceRefs": evidence_refs,
                "reason": "tenant-scoped entity identity read is incomplete",
            }
        if len(matches) > 1:
            return {
                "state": "conflicted",
                "party": None,
                "evidenceRefs": evidence_refs,
                "reason": "multiple tenant-scoped entity rows matched this party ID",
            }
        if not matches:
            return {
                "state": "unknown",
                "party": None,
                "evidenceRefs": evidence_refs,
                "reason": "no tenant-scoped canonical entity row resolved this party ID",
            }

        entity_type = _first(matches[0], "party_entity_type")
        actor_kind = {
            "agent": "agent",
            "human": "human",
            "organization": "org",
            "system": "system",
        }.get(entity_type or "")
        if actor_kind is None:
            return {
                "state": "unknown",
                "party": None,
                "evidenceRefs": evidence_refs,
                "reason": "tenant-scoped entity type is not a supported actor kind",
            }
        party = Experience360ActorParty(kind=actor_kind, id=entity_id)
        return {
            "state": "resolved",
            "party": party.model_dump(mode="json", exclude_none=True),
            "evidenceRefs": evidence_refs,
            "reason": None,
        }

    @staticmethod
    def _observed_adjacent_delegation_paths(
        *,
        resolved_canonical_actor: Optional[str],
        delegation_records: list[tuple[dict[str, Any], str, bool]],
        party_identity_views: dict[tuple[str, str], dict[str, Any]],
        actor_identity_evidence_refs: list[dict[str, Any]],
        incoming_read: _Read,
        outgoing_read: _Read,
        party_identity_read: _Read,
        limit: int,
    ) -> dict[str, Any]:
        """Join stored incoming/outgoing records at one resolved Agent entity.

        These paths describe adjacent tenant-scoped records only. They do not
        assert that delegation is transitive, combine scopes, or establish an
        effective authorization decision.
        """
        if resolved_canonical_actor is None:
            return {
                "state": "unknown",
                "intermediateCanonicalAgentEntityId": None,
                "observedAdjacentPaths": [],
                "observedAdjacentPathCount": None,
                "boundedReadComplete": False,
                "transitiveAuthority": "unknown",
                "effectiveAuthorizationDecision": "unknown",
                "temporalSemantics": "current_bounded_repository_records; no historical replay",
                "reason": "a unique tenant-owned canonical Agent identity is required to join the records",
            }

        reads_complete = all(
            read.available
            and not read.truncated
            and not read.scope_mismatch
            and read.scope_known
            for read in (incoming_read, outgoing_read, party_identity_read)
        )
        incoming = [
            row
            for row, relation, _ in delegation_records
            if relation == "incoming" and row.get("grantee_entity_id") == resolved_canonical_actor
        ]
        outgoing = [
            row
            for row, relation, _ in delegation_records
            if relation == "outgoing" and row.get("grantor_entity_id") == resolved_canonical_actor
        ]
        record_shape_complete = all(
            _first(row, "delegation_id", "id") and _first(row, "grantor_entity_id")
            for row in incoming_read.rows or []
        ) and all(
            _first(row, "delegation_id", "id") and _first(row, "grantee_entity_id")
            for row in outgoing_read.rows or []
        )

        paths: list[dict[str, Any]] = []
        paths_truncated = False
        for incoming_row in incoming:
            incoming_id = _first(incoming_row, "delegation_id", "id")
            incoming_ref = Agent360Provider._ref_one(
                incoming_row,
                "delegations",
                ("delegation_id", "id"),
                ("starts_at",),
            )
            incoming_party_id = _first(incoming_row, "grantor_entity_id")
            if incoming_id is None or incoming_ref is None or incoming_party_id is None:
                continue
            for outgoing_row in outgoing:
                outgoing_id = _first(outgoing_row, "delegation_id", "id")
                outgoing_ref = Agent360Provider._ref_one(
                    outgoing_row,
                    "delegations",
                    ("delegation_id", "id"),
                    ("starts_at",),
                )
                outgoing_party_id = _first(outgoing_row, "grantee_entity_id")
                if (
                    outgoing_id is None
                    or outgoing_id == incoming_id
                    or outgoing_ref is None
                    or outgoing_party_id is None
                ):
                    continue
                if len(paths) >= max(1, limit):
                    paths_truncated = True
                    break

                incoming_party = party_identity_views.get((incoming_id, "grantor"), {})
                intermediary_party = party_identity_views.get((incoming_id, "grantee"), {})
                outgoing_intermediary = party_identity_views.get(
                    (outgoing_id, "grantor"), {}
                )
                outgoing_party = party_identity_views.get((outgoing_id, "grantee"), {})
                path_party_views = (
                    incoming_party,
                    intermediary_party,
                    outgoing_intermediary,
                    outgoing_party,
                )
                identity_refs = [
                    ref
                    for view in path_party_views
                    for ref in view.get("evidenceRefs", [])
                    if isinstance(ref, dict)
                ]
                identity_refs.extend(actor_identity_evidence_refs)
                evidence_refs = _dedupe_json_refs(
                    [
                        incoming_ref.model_dump(mode="json"),
                        outgoing_ref.model_dump(mode="json"),
                        *identity_refs,
                    ]
                )
                paths.append(
                    {
                        "kind": "observed_adjacent_delegation_records",
                        "delegationRecordIds": [incoming_id, outgoing_id],
                        "partyEntityIds": [
                            incoming_party_id,
                            resolved_canonical_actor,
                            outgoing_party_id,
                        ],
                        "partyIdentities": [
                            {
                                "entityId": incoming_party_id,
                                **incoming_party,
                            },
                            {
                                "entityId": resolved_canonical_actor,
                                "state": "resolved",
                                "party": {"kind": "agent", "id": resolved_canonical_actor},
                                "evidenceRefs": _dedupe_json_refs(
                                    [
                                        *intermediary_party.get("evidenceRefs", []),
                                        *outgoing_intermediary.get("evidenceRefs", []),
                                        *actor_identity_evidence_refs,
                                    ]
                                ),
                                "reason": None,
                            },
                            {
                                "entityId": outgoing_party_id,
                                **outgoing_party,
                            },
                        ],
                        "evidenceRefs": evidence_refs,
                        "interpretation": (
                            "Two distinct tenant-scoped delegation records share this resolved "
                            "canonical Agent as an intermediate party; no transitive scope or "
                            "effective authorization is inferred."
                        ),
                    }
                )
            if paths_truncated:
                break

        endpoint_identity_complete = all(
            path["partyIdentities"][index].get("state") == "resolved"
            for path in paths
            for index in (0, 2)
        )
        bounded_read_complete = reads_complete and record_shape_complete and not paths_truncated
        if paths:
            state = (
                "partial"
                if bounded_read_complete and endpoint_identity_complete
                else "degraded"
            )
        elif reads_complete and record_shape_complete:
            state = "empty"
        else:
            state = "unknown"
        return {
            "state": state,
            "intermediateCanonicalAgentEntityId": resolved_canonical_actor,
            "observedAdjacentPaths": paths,
            "observedAdjacentPathCount": (
                len(paths) if bounded_read_complete else None
            ),
            "boundedReadComplete": bounded_read_complete,
            "transitiveAuthority": "unknown",
            "effectiveAuthorizationDecision": "unknown",
            "temporalSemantics": "current_bounded_repository_records; no historical replay",
            "reason": (
                "stored adjacent records do not establish transitive delegation, combined scope, "
                "or effective authorization"
                if state == "partial"
                else "delegation path evidence or endpoint identity is incomplete"
                if state == "degraded"
                else "no adjacent incoming and outgoing records were observed in the complete bounded read"
                if state == "empty"
                else "tenant-scoped delegation inputs are incomplete"
            ),
        }

    @staticmethod
    def _read_state(read: _Read) -> str:
        if not read.available:
            return "unavailable"
        if not read.scope_known:
            return "unknown"
        if read.scope_mismatch:
            return "degraded"
        if read.truncated:
            return "truncated"
        return "available"

    @staticmethod
    def _risk_summary_slot_states(
        data: dict[str, "_Read"], risk_summary_state: str, *, scope_mismatch: bool
    ) -> Optional[dict[str, str]]:
        """``risk_summary``'s own state where its inputs are complete, else None.

        The shared ``state`` section degrades when any of its reads is
        incomplete, including reads that say nothing about risk (an agent with
        no observed capability installations has an unknown capability profile).
        ``risk_summary`` depends only on the exact identity join and its own
        canonical Risk360 read. When both are complete and that read returned
        exact Risk360 evidence (``partial``: agent freshness unassessed, a
        disclosed limitation), the slot is stated ``available`` so an unrelated
        read does not cap it. Otherwise nothing is overridden and the slot
        follows the section aggregate as before: an unresolved, historical,
        suppressed (no policy decision or no analytics consent), degraded or
        unknown risk read is never promoted.
        """
        if scope_mismatch or risk_summary_state != "partial":
            return None
        inputs = [data.get("actor_identity"), data.get("risk_summary")]
        if any(
            read is None or not read.available or read.truncated
            or read.scope_mismatch or not read.scope_known
            for read in inputs
        ):
            return None
        return {"risk_summary": "available"}

    @staticmethod
    def _aggregate_read_state(reads: list[_Read], *, has_rows: bool) -> str:
        if any(not read.available for read in reads):
            return "degraded" if any(read.available for read in reads) else "unknown"
        if any(read.truncated or read.scope_mismatch for read in reads):
            return "degraded"
        if any(not read.scope_known for read in reads):
            return "degraded" if has_rows else "unknown"
        return "available" if has_rows else "empty"

    @staticmethod
    def _count(read: _Read, rows: list[Any]) -> Optional[int]:
        if not read.available or read.truncated or read.scope_mismatch or not read.scope_known:
            return None
        return len(rows)

    @staticmethod
    def _warnings(
        data: dict[str, _Read], scope_mismatch: bool, evidence_missing: int
    ) -> Optional[list[str]]:
        warnings = [f"{name}_read_unavailable" for name, read in data.items() if not read.available]
        warnings.extend(f"{name}_read_truncated" for name, read in data.items() if read.truncated)
        warnings.extend(
            f"{name}_scope_mismatch" for name, read in data.items() if read.scope_mismatch
        )
        warnings.extend(
            f"{name}_scope_unknown" for name, read in data.items() if not read.scope_known
        )
        if scope_mismatch:
            warnings.append("cross_scope_rows_omitted")
        if evidence_missing:
            warnings.append("rows_without_stable_evidence_id_omitted_from_claims")
        return warnings or None

    @staticmethod
    def _ref_one(
        row: Optional[dict[str, Any]],
        source: str,
        id_keys: tuple[str, ...],
        time_keys: tuple[str, ...],
    ) -> Optional[EvidenceRef]:
        return (
            _evidence_ref(row, source=source, id_keys=id_keys, time_keys=time_keys) if row else None
        )

    @classmethod
    def _collect_evidence(
        cls,
        *,
        config_rows: list[dict[str, Any]],
        agent_identities: list[dict[str, Any]],
        principal_identities: list[dict[str, Any]],
        executions: list[dict[str, Any]],
        delegations: list[tuple[dict[str, Any], str, bool]],
        delegation_party_identities: list[dict[str, Any]],
        activities: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        risks: list[dict[str, Any]],
        communications: list[dict[str, Any]],
    ) -> tuple[list[EvidenceRef], int]:
        refs: list[EvidenceRef] = []
        rows_missing = 0
        groups = (
            (config_rows, "agent_configs", ("agent_id",), ("created_at",)),
            (executions, "agent_executions", ("execution_id", "id"), ("started_at", "created_at")),
            (
                [row for row, _, _ in delegations],
                "delegations",
                ("delegation_id", "id"),
                ("starts_at",),
            ),
            (
                activities,
                "obs_agent_activities",
                ("observation_id", "activity_id", "id"),
                ("observed_at", "occurred_at"),
            ),
            (
                tools,
                "obs_agent_tools",
                ("invocation_id", "tool_id", "id"),
                ("observed_at", "occurred_at"),
            ),
            (risks, "obs_agent_risk_signals", ("signal_id", "id"), ("detected_at", "observed_at")),
            (
                communications,
                "obs_agent_messages",
                ("message_obs_id", "id"),
                ("observed_at", "received_at"),
            ),
        )
        for rows, source, id_keys, time_keys in groups:
            for row in rows:
                ref = _evidence_ref(row, source=source, id_keys=id_keys, time_keys=time_keys)
                if ref is None:
                    rows_missing += 1
                else:
                    refs.append(ref)
        for row in communications:
            try:
                inbox_ref = EvidenceRef.model_validate(row.get("inbox_evidence_ref"))
            except Exception:  # noqa: BLE001 - malformed binding evidence is omitted
                rows_missing += 1
                continue
            refs.append(inbox_ref)
        for row in agent_identities:
            source = _first(row, "identity_evidence_source")
            ref = (
                _evidence_ref(
                    row,
                    source=source,
                    id_keys=("identity_evidence_id",),
                    time_keys=("identity_bound_at",),
                )
                if source
                else None
            )
            if ref is None:
                rows_missing += 1
            else:
                refs.append(ref)
        for row in delegation_party_identities:
            ref = _evidence_ref(
                row,
                source="entities",
                id_keys=("identity_evidence_id",),
                time_keys=("identity_observed_at",),
            )
            if ref is None:
                rows_missing += 1
            else:
                refs.append(ref)
        for row in principal_identities:
            raw_refs = row.get("identity_evidence_refs")
            if not isinstance(raw_refs, list) or not raw_refs:
                rows_missing += 1
                continue
            for raw_ref in raw_refs:
                try:
                    refs.append(EvidenceRef.model_validate(raw_ref))
                except Exception:  # noqa: BLE001 - malformed identity evidence is omitted
                    rows_missing += 1
        return _dedupe_refs(refs), rows_missing

    def _execution_view(self, row: dict[str, Any], invocation_receipt: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        ref = self._ref_one(
            row, "agent_executions", ("execution_id", "id"), ("started_at", "created_at")
        )
        return {
            "executionId": _first(row, "execution_id", "id"),
            "status": _first(row, "status"),
            "startedAt": _first(row, "started_at", "created_at"),
            "endedAt": _first(row, "ended_at"),
            "delegationId": _first(row, "delegation_id"),
            "triggeredByEventId": _first(row, "triggered_by_event_id"),
            "initiatingPrincipalUserId": _first(row, "initiating_principal_user_id"),
            "evidenceRef": ref.model_dump(mode="json") if ref else None,
            "toolInvocationReceipt": invocation_receipt or {"state": "unknown"},
        }

    def _recorded_execution_decision(
        self,
        row: dict[str, Any],
        *,
        canonical_delegations: dict[str, dict[str, Any]],
    ) -> Optional[dict[str, Any]]:
        policy_log = row.get("policy_log") if isinstance(row.get("policy_log"), dict) else {}
        if not row.get("tenant_id") or policy_log.get("delegation_check_tenant_id") != row["tenant_id"]:
            return None
        decision = policy_log.get("delegation_check")
        if not isinstance(decision, dict) or not isinstance(decision.get("allowed"), bool):
            return None
        evidence = self._ref_one(
            row, "agent_executions", ("execution_id", "id"), ("started_at", "created_at")
        )
        execution_id = _first(row, "execution_id", "id")
        if evidence is None or execution_id is None:
            return None
        raw_decision_at = decision.get("evaluated_at")
        parsed_decision_at, decision_at_error = (
            try_parse_instant(raw_decision_at)
            if isinstance(raw_decision_at, str)
            else (None, "timestamp_invalid")
        )
        record_created_at = _first(row, "created_at")
        parsed_record_created_at, _ = (
            try_parse_instant(record_created_at)
            if record_created_at is not None
            else (None, "timestamp_invalid")
        )
        if raw_decision_at is None:
            decision_at = None
            decision_timestamp_state = "unknown"
        elif (
            decision_at_error is not None
            or parsed_decision_at is None
            or (
                parsed_record_created_at is not None
                and parsed_decision_at > parsed_record_created_at
            )
        ):
            decision_at = None
            decision_timestamp_state = "invalid"
        else:
            decision_at = parsed_decision_at.isoformat()
            decision_timestamp_state = "recorded"
        snapshot = row.get("input_snapshot")
        snapshot = snapshot if isinstance(snapshot, dict) else {}
        asserted_delegation_id = _first(row, "delegation_id")
        decision_delegation_id = _first(decision, "delegation_id")
        # A deny names no grant; the run's reported delegation is then the
        # stored grant the engine found not to cover this request.
        denied_against_asserted = (
            decision["allowed"] is False
            and decision_delegation_id is None
            and asserted_delegation_id is not None
        )
        delegation_record = (
            canonical_delegations.get(asserted_delegation_id)
            if asserted_delegation_id is not None
            and (asserted_delegation_id == decision_delegation_id or denied_against_asserted)
            else None
        )
        delegation_evidence = self._ref_one(
            delegation_record,
            "delegations",
            ("delegation_id", "id"),
            ("starts_at",),
        )
        if asserted_delegation_id is None and decision_delegation_id is None:
            delegation_reference_state = "not_associated"
        elif (
            asserted_delegation_id is not None
            and decision_delegation_id is not None
            and asserted_delegation_id != decision_delegation_id
        ):
            delegation_reference_state = "conflicted"
        elif delegation_record is not None and delegation_evidence is not None:
            delegation_reference_state = (
                "asserted_record_does_not_cover_request"
                if denied_against_asserted
                else "matched_canonical_record"
            )
        else:
            delegation_reference_state = "unresolved"
        return {
            "executionId": execution_id,
            "decision": "allow" if decision["allowed"] else "deny",
            "assertedDelegationId": asserted_delegation_id,
            "recordedDecisionDelegationId": decision_delegation_id,
            "delegationId": (
                _first(delegation_record, "delegation_id", "id")
                if delegation_reference_state == "matched_canonical_record"
                else None
            ),
            "delegationReferenceState": delegation_reference_state,
            "delegationEvidenceRef": (
                delegation_evidence.model_dump(mode="json") if delegation_evidence else None
            ),
            "action": _first(snapshot, "action"),
            "resource": _first(snapshot, "resource"),
            "reason": _first(decision, "reason"),
            "decisionAt": decision_at,
            "decisionTimestampState": decision_timestamp_state,
            "scope": "action_scoped_request_time_only",
            "evidenceRef": evidence.model_dump(mode="json"),
        }

    @classmethod
    def _execution_principals(cls, rows: list[dict[str, Any]], *, read: _Read) -> dict[str, Any]:
        candidates: dict[str, dict[str, Any]] = {}
        for row in rows:
            principal_id = _first(row, "initiating_principal_user_id")
            if principal_id is None:
                continue
            ref = cls._ref_one(
                row,
                "agent_executions",
                ("execution_id", "id"),
                ("started_at", "created_at"),
            )
            if ref is None:
                continue
            candidate = candidates.setdefault(
                principal_id,
                {
                    "principal": {"kind": "human", "id": principal_id},
                    "executionIds": [],
                    "evidenceRefs": [],
                },
            )
            execution_id = _first(row, "execution_id", "id")
            if execution_id is not None:
                candidate["executionIds"].append(execution_id)
            candidate["evidenceRefs"].append(ref.model_dump(mode="json"))

        complete = read.available and not read.truncated and not read.scope_mismatch
        state = (
            "unknown"
            if not read.available or not candidates
            else "partial"
            if not complete
            else "ambiguous"
            if len(candidates) > 1
            else "available"
        )
        principal = next(iter(candidates.values()))["principal"] if state == "available" else None
        evidence_refs = _dedupe_json_refs(
            [ref for candidate in candidates.values() for ref in candidate["evidenceRefs"]]
        )
        return {
            "state": state,
            "executionPrincipal": principal,
            "candidates": list(candidates.values()),
            "evidenceRefs": evidence_refs,
        }

    def _activity_view(self, row: dict[str, Any]) -> dict[str, Any]:
        action = row.get("action") if isinstance(row.get("action"), dict) else {}
        ref = self._ref_one(
            row,
            "obs_agent_activities",
            ("observation_id", "activity_id", "id"),
            ("observed_at", "occurred_at"),
        )
        return {
            "observationId": _first(row, "observation_id", "activity_id", "id"),
            "eventName": _first(row, "event_name"),
            "actionName": _first(action, "name"),
            "actionStatus": _first(action, "status"),
            "observedAt": _first(row, "observed_at", "occurred_at"),
            "sourceProvider": _first(
                row.get("source", {}) if isinstance(row.get("source"), dict) else {}, "provider"
            ),
            "evidenceRef": ref.model_dump(mode="json") if ref else None,
        }

    def _tool_view(self, row: dict[str, Any]) -> dict[str, Any]:
        ref = self._ref_one(
            row,
            "obs_agent_tools",
            ("invocation_id", "tool_id", "id"),
            ("observed_at", "occurred_at"),
        )
        return {
            "invocationId": _first(row, "invocation_id", "tool_id", "id"),
            "toolName": _first(row, "tool_name"),
            "status": _first(row, "status"),
            "durationMs": row.get("duration_ms")
            if isinstance(row.get("duration_ms"), int)
            else None,
            "observedAt": _first(row, "observed_at", "occurred_at"),
            "evidenceRef": ref.model_dump(mode="json") if ref else None,
        }

    def _communication_view(self, row: dict[str, Any]) -> dict[str, Any]:
        ref = self._ref_one(
            row,
            "obs_agent_messages",
            ("message_obs_id", "id"),
            ("observed_at", "received_at"),
        )
        inbox_ref = EvidenceRef.model_validate(row["inbox_evidence_ref"])
        return {
            "messageObservationId": _first(row, "message_obs_id", "id"),
            "inboxObservationId": _first(row, "inbox_obs_id"),
            "threadObservationId": _first(row, "thread_obs_id"),
            "direction": (
                _first(row, "direction")
                if _first(row, "direction") in {"inbound", "outbound"}
                else None
            ),
            "hasAttachments": (
                row.get("has_attachments") if isinstance(row.get("has_attachments"), bool) else None
            ),
            "observedAt": _first(row, "observed_at"),
            "receivedAt": _first(row, "received_at"),
            "subjectBindingBasis": _first(row, "subject_binding_basis"),
            "evidenceRef": ref.model_dump(mode="json") if ref else None,
            "bindingEvidenceRefs": [
                inbox_ref.model_dump(mode="json"),
                *([ref.model_dump(mode="json")] if ref else []),
            ],
            "contentBoundary": "observed_message_metadata_only",
        }

    def _execution_interactions(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        interactions: list[dict[str, Any]] = []
        for row in rows:
            ref = self._ref_one(
                row, "agent_executions", ("execution_id", "id"), ("started_at", "created_at")
            )
            if ref is None:
                continue
            policy_log = row.get("policy_log") if isinstance(row.get("policy_log"), dict) else {}
            for tool_name in _safe_strings(policy_log.get("tools_used")):
                interactions.append(
                    {
                        "kind": "execution_policy_log_tool_reference",
                        "toolName": tool_name,
                        "executionId": _first(row, "execution_id", "id"),
                        "evidenceRef": ref.model_dump(mode="json"),
                        "interpretation": "policy-log reference; not independently verified invocation",
                    }
                )
            for resource_name in _safe_strings(policy_log.get("resources")):
                interactions.append(
                    {
                        "kind": "execution_policy_log_resource_reference",
                        "resourceName": resource_name,
                        "executionId": _first(row, "execution_id", "id"),
                        "evidenceRef": ref.model_dump(mode="json"),
                        "interpretation": "policy-log reference; not independently verified resource use",
                    }
                )
        return interactions

    def _claims(
        self,
        *,
        request: ProjectionRequest,
        principal_identity_by_user_id: dict[str, dict[str, Any]],
        config: Optional[dict[str, Any]],
        config_ref: Optional[EvidenceRef],
        configured_owner_identity: Optional[dict[str, Any]],
        owner_relationship_rows: list[dict[str, Any]],
        agent_identity_rows: list[dict[str, Any]],
        execution_rows: list[dict[str, Any]],
        delegation_records: list[tuple[dict[str, Any], str, bool]],
        delegation_party_identity_views: dict[tuple[str, str], dict[str, Any]],
        active_delegation_conflicts: list[dict[str, Any]],
        activity_rows: list[dict[str, Any]],
        tool_rows: list[dict[str, Any]],
        risk_rows: list[dict[str, Any]],
        communication_rows: list[dict[str, Any]],
    ) -> list[ClaimEnvelope]:
        subject = ProjectionSubject(kind=request.subject.kind, id=request.subject.id)
        claims: list[ClaimEnvelope] = []
        for row in agent_identity_rows:
            source = _first(row, "identity_evidence_source")
            ref = (
                self._ref_one(
                    row,
                    source,
                    ("identity_evidence_id",),
                    ("identity_bound_at",),
                )
                if source
                else None
            )
            canonical_id = _first(row, "canonical_agent_entity_id")
            if ref is None or canonical_id is None:
                continue
            authority = _first(row, "identity_binding_authority")
            if authority == "canonical_agent_entity":
                claim_text = (
                    f"Subject {request.subject.id} is a tenant-scoped canonical Agent entity."
                )
            else:
                claim_text = f"A tenant-admin identity binding resolves the source agent reference to canonical Agent {canonical_id}."
            claims.append(
                ClaimEnvelope(
                    id=f"agent_identity_binding.{ref.id}",
                    kind="canonically_resolved_agent_identity",
                    subject=subject,
                    evidenceRefs=[ref],
                    claims=[claim_text],
                    claimState=EpistemicStatus.RESOLVED,
                    domainSlotIds=["identity", "actor_attribution"],
                )
            )
        if config is not None and config_ref is not None:
            claims.append(
                ClaimEnvelope(
                    id=f"agent_config.{request.subject.id}",
                    kind="agent_configuration_observation",
                    subject=subject,
                    evidenceRefs=[config_ref],
                    claims=["A tenant-scoped agent configuration record is present."],
                    claimState=EpistemicStatus.OBSERVED,
                )
            )
        if config is not None and config_ref is not None and configured_owner_identity is not None:
            owner_entity_id = _first(config, "owner_entity_id")
            identity_state = configured_owner_identity.get("state")
            owner_refs: list[EvidenceRef] = [config_ref]
            raw_owner_refs = configured_owner_identity.get("evidenceRefs")
            if isinstance(raw_owner_refs, list):
                for raw_ref in raw_owner_refs:
                    try:
                        owner_refs.append(EvidenceRef.model_validate(raw_ref))
                    except Exception:  # noqa: BLE001 - malformed identity evidence is omitted
                        continue
            owner_refs = _dedupe_refs(owner_refs)
            resolved_party = configured_owner_identity.get("canonicalParty")
            owner_kind = (
                resolved_party.get("kind")
                if isinstance(resolved_party, dict)
                else "canonical"
            )
            if identity_state == "resolved" and isinstance(resolved_party, dict):
                claim_text = (
                    f"The tenant-scoped agent configuration stores owner reference "
                    f"{owner_entity_id}, which resolves by exact tenant entity ID to "
                    f"canonical {owner_kind} entity {resolved_party.get('id')}; the "
                    "configuration reference does not independently establish legal "
                    "ownership, historical validity, or effective action authorization."
                )
                claim_state = EpistemicStatus.RESOLVED
                claim_kind = "configured_agent_owner_identity"
            else:
                claim_text = (
                    f"The tenant-scoped agent configuration owner reference "
                    f"{owner_entity_id or 'is absent'} was not resolved to one tenant-owned "
                    f"canonical entity: {configured_owner_identity.get('reason') or 'identity is unknown'}."
                )
                claim_state = (
                    EpistemicStatus.DISPUTED
                    if identity_state == "conflicted"
                    else EpistemicStatus.UNKNOWN
                )
                claim_kind = "agent_owner_identity_resolution"
            claims.append(
                ClaimEnvelope(
                    id=f"agent_owner_identity.{request.subject.id}",
                    kind=claim_kind,
                    subject=subject,
                    evidenceRefs=owner_refs,
                    claims=[claim_text],
                    claimState=claim_state,
                    domainSlotIds=["owner_delegator", "actor_attribution"],
                )
            )
        for row in owner_relationship_rows:
            try:
                relationship_ref = EvidenceRef.model_validate(row["evidence_ref"])
            except Exception:  # noqa: BLE001 - malformed graph refs cannot back a claim
                continue
            owner_refs = [relationship_ref]
            if config_ref is not None:
                owner_refs.append(config_ref)
            if configured_owner_identity is not None:
                configured_owner_refs = configured_owner_identity.get("evidenceRefs")
                if isinstance(configured_owner_refs, list):
                    for raw_ref in configured_owner_refs:
                        try:
                            owner_refs.append(EvidenceRef.model_validate(raw_ref))
                        except Exception:  # noqa: BLE001 - malformed identity refs cannot back a claim
                            continue
            owner_refs.extend(
                ref
                for identity_row in agent_identity_rows
                if _first(identity_row, "canonical_agent_entity_id")
                == row.get("canonical_agent_entity_id")
                and (
                    ref := self._ref_one(
                        identity_row,
                        _first(identity_row, "identity_evidence_source") or "",
                        ("identity_evidence_id",),
                        ("identity_bound_at",),
                    )
                )
                is not None
            )
            owner_refs = _dedupe_refs(owner_refs)
            claims.append(
                ClaimEnvelope(
                    id=f"agent_owner_relationship.{relationship_ref.id}",
                    kind="observed_agent_owner_relationship",
                    subject=subject,
                    evidenceRefs=owner_refs,
                    claims=[
                        f"The tenant-scoped graph stores {row['relationship_type']} from configured owner entity {row['owner_entity_id']} to resolved canonical Agent {row['canonical_agent_entity_id']}; this stored relationship does not establish legal or effective ownership, historical validity, freshness, or action authorization."
                    ],
                    claimState=EpistemicStatus.OBSERVED,
                    domainSlotIds=["owner_delegator", "actor_attribution"],
                )
            )
        for row in execution_rows:
            ref = self._ref_one(
                row, "agent_executions", ("execution_id", "id"), ("started_at", "created_at")
            )
            if ref is None:
                continue
            execution_id = _first(row, "execution_id", "id")
            status = _first(row, "status")
            claims.append(
                ClaimEnvelope(
                    id=f"execution.{execution_id}",
                    kind="agent_execution_record",
                    subject=subject,
                    evidenceRefs=[ref],
                    claims=[
                        f"Execution record {execution_id} is stored."
                        + (
                            f" Stored status: {status}."
                            if status
                            else " Stored status is unavailable."
                        )
                    ],
                    claimState=EpistemicStatus.OBSERVED,
                )
            )
            principal_user_id = _first(row, "initiating_principal_user_id")
            if principal_user_id is not None:
                claims.append(
                    ClaimEnvelope(
                        id=f"agent_execution_principal.{execution_id}",
                        kind="authenticated_execution_principal",
                        subject=subject,
                        evidenceRefs=[ref],
                        claims=[
                            f"AETHER recorded authenticated tenant user {principal_user_id} as the initiating principal for execution {execution_id}; this does not make that user the acting agent or establish a canonical human entity link."
                        ],
                        claimState=EpistemicStatus.OBSERVED,
                        domainSlotIds=["actor_attribution"],
                    )
                )
                principal_binding = principal_identity_by_user_id.get(principal_user_id)
                canonical_human_id = (
                    _first(principal_binding, "canonicalHumanEntityId")
                    if isinstance(principal_binding, dict)
                    else None
                )
                identity_refs = (
                    principal_binding.get("evidenceRefs", [])
                    if isinstance(principal_binding, dict)
                    else []
                )
                if canonical_human_id and isinstance(identity_refs, list):
                    claims.append(
                        ClaimEnvelope(
                            id=f"agent_execution_principal_identity.{execution_id}",
                            kind="canonically_resolved_execution_principal",
                            subject=subject,
                            evidenceRefs=[ref, *identity_refs],
                            claims=[
                                f"The authenticated principal for execution {execution_id} resolves through a tenant-scoped USER_ID alias to canonical Human entity {canonical_human_id}; this identity link does not establish action authorization."
                            ],
                            claimState=EpistemicStatus.RESOLVED,
                            domainSlotIds=["actor_attribution"],
                        )
                    )
            policy_log = row.get("policy_log") if isinstance(row.get("policy_log"), dict) else {}
            delegation_check = policy_log.get("delegation_check")
            if (row.get("tenant_id") and policy_log.get("delegation_check_tenant_id") == row["tenant_id"]
                and isinstance(delegation_check, dict) and isinstance(
                delegation_check.get("allowed"), bool
            )):
                decision = "allow" if delegation_check["allowed"] else "deny"
                snapshot = row.get("input_snapshot")
                snapshot = snapshot if isinstance(snapshot, dict) else {}
                action = _first(snapshot, "action") or "unknown action"
                resource = _first(snapshot, "resource") or "unknown resource"
                claims.append(
                    ClaimEnvelope(
                        id=f"agent_execution_delegation_decision.{execution_id}",
                        kind="server_recorded_delegation_decision",
                        subject=subject,
                        evidenceRefs=[ref],
                        claims=[
                            f"AETHER recorded a {decision} delegation-engine decision for {action} on {resource} in execution {execution_id}; this decision was action-scoped at request time and does not establish standing authority or prove external execution."
                        ],
                        claimState=EpistemicStatus.OBSERVED,
                        domainSlotIds=[
                            "authority_envelope",
                            "authority_check",
                            "policy_boundary",
                        ],
                    )
                )
        for row, _, active in delegation_records:
            ref = self._ref_one(row, "delegations", ("delegation_id", "id"), ("starts_at",))
            if ref is None:
                continue
            delegation_id = _first(row, "delegation_id", "id")
            claim_text = f"Delegation record {delegation_id} is stored."
            if active:
                claim_text += (
                    " The tenant-scoped delegation repository lists it in the active incoming set."
                )
            claim_text += " Effective action/resource authorization was not evaluated."
            claims.append(
                ClaimEnvelope(
                    id=f"delegation.{delegation_id}",
                    kind="agent_delegation_record",
                    subject=subject,
                    evidenceRefs=[ref],
                    claims=[claim_text],
                    claimState=EpistemicStatus.OBSERVED,
                )
            )
            for side, field in (
                ("grantor", "grantor_entity_id"),
                ("grantee", "grantee_entity_id"),
            ):
                party_view = delegation_party_identity_views.get(
                    (delegation_id, side),
                    {
                        "state": "unknown",
                        "party": None,
                        "evidenceRefs": [ref.model_dump(mode="json")],
                        "reason": "tenant-scoped canonical party identity was not resolved",
                    },
                )
                party_id = _first(row, field)
                party_evidence: list[EvidenceRef] = []
                for raw_ref in party_view.get("evidenceRefs", []):
                    try:
                        party_evidence.append(EvidenceRef.model_validate(raw_ref))
                    except Exception:  # noqa: BLE001 - malformed identity evidence is omitted
                        continue
                party_state = party_view.get("state")
                resolved = party_state == "resolved" and isinstance(
                    party_view.get("party"), dict
                )
                claim_state = (
                    EpistemicStatus.RESOLVED
                    if resolved
                    else EpistemicStatus.DISPUTED
                    if party_state == "conflicted"
                    else EpistemicStatus.UNKNOWN
                )
                kind = (
                    "canonically_resolved_delegation_party"
                    if resolved
                    else "delegation_party_identity_resolution"
                )
                claims.append(
                    ClaimEnvelope(
                        id=f"delegation_party.{delegation_id}.{side}",
                        kind=kind,
                        subject=subject,
                        evidenceRefs=_dedupe_refs(party_evidence),
                        claims=[
                            (
                                f"The stored {side} party reference for delegation {delegation_id} resolves to a tenant-owned canonical {party_view['party']['kind']} entity; this identity link does not evaluate effective authorization."
                                if resolved
                                else f"The stored {side} party reference {party_id or 'missing'} for delegation {delegation_id} could not be uniquely resolved to a tenant-owned canonical entity: {party_view.get('reason') or 'identity is unknown'}."
                            )
                        ],
                        claimState=claim_state,
                        domainSlotIds=["owner_delegator", "delegation_chain", "actor_attribution"],
                    )
                )
        for conflict in active_delegation_conflicts:
            delegation_id = conflict.get("delegationId")
            raw_refs = conflict.get("evidenceRefs")
            if not isinstance(delegation_id, str) or not isinstance(raw_refs, list):
                continue
            refs: list[EvidenceRef] = []
            for raw_ref in raw_refs:
                try:
                    refs.append(EvidenceRef.model_validate(raw_ref))
                except Exception:  # noqa: BLE001 - malformed conflict evidence is omitted
                    continue
            refs = _dedupe_refs(refs)
            if not refs:
                continue
            claims.append(
                ClaimEnvelope(
                    id=f"delegation_active_state_conflict.{delegation_id}",
                    kind="agent_delegation_active_state_conflict",
                    subject=subject,
                    evidenceRefs=refs,
                    claims=[
                        f"Tenant-scoped delegation reads disagreed on fields for record {delegation_id}; its active state is unknown."
                    ],
                    claimState=EpistemicStatus.DISPUTED,
                    domainSlotIds=["delegation_chain", "authority_check"],
                )
            )
        for row in activity_rows:
            ref = self._ref_one(
                row,
                "obs_agent_activities",
                ("observation_id", "activity_id", "id"),
                ("observed_at", "occurred_at"),
            )
            if ref is None:
                continue
            event_name = _first(row, "event_name")
            claims.append(
                ClaimEnvelope(
                    id=f"observation.{ref.id}",
                    kind="agentic_observation_record",
                    subject=subject,
                    evidenceRefs=[ref],
                    claims=[
                        f"An agentic observation record is stored{f' for event {event_name}' if event_name else ''}."
                    ],
                    claimState=EpistemicStatus.OBSERVED,
                )
            )
        for row in tool_rows:
            ref = self._ref_one(
                row,
                "obs_agent_tools",
                ("invocation_id", "tool_id", "id"),
                ("observed_at", "occurred_at"),
            )
            if ref is None:
                continue
            tool_name = _first(row, "tool_name")
            claims.append(
                ClaimEnvelope(
                    id=f"tool.{ref.id}",
                    kind="agent_tool_invocation_record",
                    subject=subject,
                    evidenceRefs=[ref],
                    claims=[
                        f"A tool invocation observation is stored{f' for {tool_name}' if tool_name else ''}."
                    ],
                    claimState=EpistemicStatus.OBSERVED,
                )
            )
        for row in risk_rows:
            ref = self._ref_one(
                row, "obs_agent_risk_signals", ("signal_id", "id"), ("detected_at", "observed_at")
            )
            if ref is None:
                continue
            level = _first(row, "risk_level")
            claims.append(
                ClaimEnvelope(
                    id=f"risk_signal.{ref.id}",
                    kind="agent_risk_signal_record",
                    subject=subject,
                    evidenceRefs=[ref],
                    claims=[
                        f"An agent risk-signal record is stored{f' with level {level}' if level else ''}; it is not a composite risk assessment."
                    ],
                    claimState=EpistemicStatus.OBSERVED,
                )
            )
        communication_identity_refs = _dedupe_refs(
            [
                ref
                for identity in agent_identity_rows
                if (
                    source := _first(identity, "identity_evidence_source")
                ) in {"entities", "agent_deployment_identity_bindings"}
                and (
                    ref := self._ref_one(
                        identity,
                        source,
                        ("identity_evidence_id",),
                        ("identity_bound_at",),
                    )
                ) is not None
            ]
        )
        for row in communication_rows:
            if not communication_identity_refs:
                continue
            ref = self._ref_one(
                row,
                "obs_agent_messages",
                ("message_obs_id", "id"),
                ("observed_at", "received_at"),
            )
            if ref is None:
                continue
            inbox_ref = EvidenceRef.model_validate(row["inbox_evidence_ref"])
            direction = _first(row, "direction")
            if direction not in {"inbound", "outbound"}:
                direction = None
            claims.append(
                ClaimEnvelope(
                    id=f"agent_message.{ref.id}",
                    kind="agent_communication_observation",
                    subject=subject,
                    evidenceRefs=[*communication_identity_refs, inbox_ref, ref],
                    claims=[
                        "A requested Agent reference resolves to a tenant-owned canonical Agent; a tenant-scoped observed inbox names that reference and is linked by exact inbox ID to an observed message record"
                        + (f" with direction {direction}." if direction else ".")
                    ],
                    claimState=EpistemicStatus.OBSERVED,
                    domainSlotIds=["communications"],
                )
            )
        return claims

    @staticmethod
    def _unsupported_slots() -> list[dict[str, str]]:
        return [
            {
                "slot": "actor_attribution",
                "state": "partial",
                "reason": "authenticated initiating users resolve to canonical Humans only when an active tenant USER_ID alias exists; service principals and configured owner references remain unresolved",
            },
            {
                "slot": "authority_envelope",
                "state": "unknown",
                "reason": "stored grants and historical action-scoped decisions do not establish a current standing authority envelope",
            },
            {
                "slot": "delegation_chain",
                "state": "partial",
                "reason": "exact incoming/outgoing records may be linked through a canonical Agent; transitive delegation and combined authority remain unknown",
            },
            {
                "slot": "policy_boundary",
                "state": "unknown",
                "reason": "the provider exposes no tenant policy snapshot or current effective authorization boundary",
            },
            {
                "slot": "communications",
                "state": "partial",
                "reason": "observed messages are joined through tenant agent inbox records; provider completeness and message bodies are unavailable",
            },
            {
                "slot": "business_outcomes",
                "state": "unknown",
                "reason": "execution status is not a measured business outcome; outcome360 owns that binding",
            },
            {
                "slot": "economic_cost_and_settlement",
                "state": "unknown",
                "reason": "economic360 owns payment and settlement facts; no canonical economic fact is joined here",
            },
            {
                "slot": "risk_summary",
                "state": "partial",
                "reason": "current canonical Risk360 summaries require an explicit outer risk_summary policy and risk360.read capability decision, resolved Agent identity, and affirmative analytics consent; freshness and causal contagion remain unknown",
            },
            {
                "slot": "spawned_agents",
                "state": "unknown",
                "reason": "sub-agents are read by Relationship360 from the agent lineage fold (tasks delegated inside the deployment) and from graph spawn edges; a partial fold or a ledger-only answer stays degraded",
            },
        ]

    @staticmethod
    def _dependency_state(context: ProjectionContext, projection_id: str) -> str:
        for dependency in context.dependencyState:
            if dependency.projectionId == projection_id:
                return dependency.state
        return "unknown"

    def _unsupported_subject(
        self,
        request: ProjectionRequest,
        context: ProjectionContext,
        *,
        reason: Optional[str] = None,
        degraded_reason: Optional[str] = None,
    ) -> ProjectionResult:
        reason = reason or "Agent360 accepts agent or verified canonical Agent entity subjects only"
        sections = [
            ProjectionSection(
                id=section_id,
                state="unknown",
                title=section_id,
                content={"state": "unknown", "reason": reason},
            )
            for section_id in OUTPUT_SECTIONS
        ]
        return ProjectionResult(
            projectionId=self.projection_id,
            tenantId=request.tenantId,
            contractVersion=self.contract_version,
            sections=sections,
            claims=[],
            dependencyState=list(context.dependencyState),
            generatedAt=_utc_now_iso(),
            degradedReasons=[degraded_reason] if degraded_reason else [],
            temporalMode=request.temporalMode,
            lensIds=request.lensIds,
        )

    def _unsupported_temporal_mode(
        self, request: ProjectionRequest, context: ProjectionContext
    ) -> ProjectionResult:
        reason = "Agent 360 repositories do not expose bitemporal replay; current rows are not served as an as-of or compare answer"
        sections = [
            ProjectionSection(
                id=section_id,
                state="unknown" if section_id != "timeline" else "degraded",  # type: ignore[arg-type]
                title=section_id,
                content={
                    "state": "unknown",
                    "requestedTemporalMode": request.temporalMode,
                    "reason": reason,
                },
                warnings=["historical_agent_state_unavailable"],
            )
            for section_id in OUTPUT_SECTIONS
        ]
        return ProjectionResult(
            projectionId=self.projection_id,
            tenantId=request.tenantId,
            contractVersion=self.contract_version,
            sections=sections,
            claims=[],
            dependencyState=list(context.dependencyState),
            generatedAt=_utc_now_iso(),
            degradedReasons=[REASON_TEMPORAL_REPLAY_UNAVAILABLE],
            temporalMode=request.temporalMode,
            lensIds=request.lensIds,
        )


def _merge_reads(*reads: _Read) -> _Read:
    if any(not read.available for read in reads):
        return _Read(
            rows=None,
            available=False,
            truncated=any(read.truncated for read in reads),
            scope_mismatch=any(read.scope_mismatch for read in reads),
            scope_known=all(read.scope_known for read in reads),
        )
    rows = [row for read in reads for row in (read.rows or [])]
    return _Read(
        rows=rows,
        available=True,
        truncated=any(read.truncated for read in reads),
        scope_mismatch=any(read.scope_mismatch for read in reads),
        scope_known=all(read.scope_known for read in reads),
    )


def register_provider(registry: ProviderRegistry) -> None:
    """Register explicitly from central projection wiring; never at import time."""
    registry.register(Agent360Provider(), source="services/api/actions/agent")


__all__ = [
    "Agent360Provider",
    "Agent360Source",
    "BEHAVIOR_SECTIONS",
    "CORE_SECTIONS",
    "OUTPUT_SECTIONS",
    "RepositoryAgent360Source",
    "register_provider",
]

