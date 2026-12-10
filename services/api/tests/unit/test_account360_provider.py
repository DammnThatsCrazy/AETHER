"""Focused tests for the Account360 product-frame provider."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from graph.operational_intelligence.models import EvidenceRef  # noqa: E402
from identity.account360_provider import (  # noqa: E402
    ACCOUNT_CONTRACTS_SLOT,
    ACCOUNT_AGENTS_SLOT,
    ACCOUNT_JOURNEYS_SLOT,
    ACCOUNT_MEMBERS_SLOT,
    ACCOUNT_PROFILES_SLOT,
    ACCOUNT_RISK_SLOT,
    ACCOUNT_IDENTITY_SLOT,
    Account360Provider,
    AccountContractRecord,
    AccountContractsRead,
    AccountIdentityRead,
    AccountMember,
    AccountMembersRead,
    LEGACY_ACCOUNT_IDENTITY_SLOT,
    RepositoryAccount360Source,
)
from shared.intelligence_projections.composition import (  # noqa: E402
    PRODUCT_360_SURFACE_DEFINITIONS,
    compose_experience360_frame,
)
from shared.intelligence_projections.contracts import (  # noqa: E402
    ClaimEnvelope,
    Experience360Frame,
    Experience360FrameRequest,
    Experience360PolicyDisposition,
    ProjectionResult,
    ProjectionSection,
    ProjectionSubject,
)
from shared.intelligence_projections.errors import ProjectionError  # noqa: E402
from shared.intelligence_projections.generated_registry import (  # noqa: E402
    INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
)


TENANT_ID = "tenant-account360-test"
SUBJECT = ProjectionSubject(kind="entity", id="organization-1")
EVIDENCE = EvidenceRef(
    id="account360-evidence-1",
    type="entity",
    source="account360/test-fixture",
    observedAt="2026-10-17T10:00:00Z",
)
IDENTITY_EVIDENCE = EvidenceRef(
    id=SUBJECT.id,
    type="entity",
    source="entity_registry",
    observedAt="2026-10-17T09:59:00Z",
)


class _Source:
    def __init__(self, response: AccountIdentityRead) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    async def canonical_entity(
        self, tenant_id: str, entity_id: str
    ) -> AccountIdentityRead:
        self.calls.append((tenant_id, entity_id))
        return self.response


class _MembersSource(_Source):
    def __init__(
        self,
        identity: AccountIdentityRead,
        members: AccountMembersRead,
    ) -> None:
        super().__init__(identity)
        self.members_response = members
        self.member_calls: list[tuple[str, str]] = []

    async def account_members(
        self, tenant_id: str, organization_entity_id: str
    ) -> AccountMembersRead:
        self.member_calls.append((tenant_id, organization_entity_id))
        return self.members_response


class _ContractsSource(_Source):
    def __init__(
        self,
        identity: AccountIdentityRead,
        contracts: AccountContractsRead,
    ) -> None:
        super().__init__(identity)
        self.contracts_response = contracts
        self.contract_calls: list[tuple[str, str, int]] = []

    async def account_contracts(
        self, tenant_id: str, account_entity_id: str, *, limit: int
    ) -> AccountContractsRead:
        self.contract_calls.append((tenant_id, account_entity_id, limit))
        return self.contracts_response


class _RiskProvider:
    def __init__(self, response: ProjectionResult) -> None:
        self.response = response
        self.calls: list[tuple[object, object]] = []

    async def project(self, request, context) -> ProjectionResult:
        self.calls.append((request, context))
        return self.response


def _risk_result(
    *,
    tenant_id: str = TENANT_ID,
    subject: ProjectionSubject = SUBJECT,
    with_evidence: bool = True,
    risk_id: str = "risk-assessment-1",
) -> ProjectionResult:
    risk_evidence = EvidenceRef(
        id=risk_id,
        type="model_output",
        source="risk_assessments",
        observedAt="2026-10-17T09:55:00Z",
    )
    return ProjectionResult(
        projectionId="risk360",
        tenantId=tenant_id,
        contractVersion=INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
        sections=[
            ProjectionSection(
                id="summary",
                state="degraded",
                content={
                    "tenantId": tenant_id,
                    "subject": {"kind": subject.kind, "id": subject.id},
                    "assessment": {
                        "assessmentId": risk_id,
                        "evidenceRefs": (
                            [risk_evidence.model_dump(mode="json", by_alias=True)]
                            if with_evidence
                            else []
                        ),
                    },
                },
                warnings=["profile context is unavailable"],
            ),
            ProjectionSection(
                id="state",
                state="degraded",
                content={
                    "tenantId": tenant_id,
                    "subject": {"kind": subject.kind, "id": subject.id},
                    "dimensionStates": [],
                },
                warnings=["cluster context is unavailable"],
            ),
        ],
        claims=(
            [
                ClaimEnvelope(
                    id=f"risk360.assessment.{risk_id}",
                    kind="risk_assessment",
                    subject=subject,
                    evidenceRefs=[risk_evidence],
                    claims=["A canonical risk assessment was observed."],
                    claimState="observed",
                    domainSlotIds=["risk_summary", "evidence_trace"],
                )
            ]
            if with_evidence
            else []
        ),
        dependencyState=[],
        generatedAt="2026-10-17T10:01:00Z",
        degradedReasons=[],
    )


def _member_risk_frame(
    member: AccountMember,
    *,
    tenant_id: str = TENANT_ID,
    policy_state: str = "allowed",
    frame_policy_state: str = "allowed",
) -> Experience360Frame:
    subject = ProjectionSubject(
        kind="agent" if member.entity_type == "agent" else "entity",
        id=member.entity_id,
    )
    request = Experience360FrameRequest(
        surfaceId="risk360",
        tenantId=tenant_id,
        subject=subject,
        includeEvidence=True,
        requestedSlotIds=["risk_summary"],
    )
    disposition = Experience360PolicyDisposition(state=policy_state)
    return compose_experience360_frame(
        request,
        [_risk_result(tenant_id=tenant_id, subject=subject, risk_id=f"risk-{member.entity_id}")],
        frame_policy=Experience360PolicyDisposition(state=frame_policy_state),
        policy_by_slot={"risk_summary": disposition},
    )


def _member_journey_frame(
    member: AccountMember,
    *,
    tenant_id: str = TENANT_ID,
    policy_state: str = "allowed",
    complete: bool = True,
) -> Experience360Frame:
    evidence = EvidenceRef(
        id=f"journey-version-{member.entity_id}",
        type="document",
        source="journey_versions",
        observedAt="2026-10-17T09:40:00Z",
    )
    subject = ProjectionSubject(kind="entity", id=member.entity_id)
    request = Experience360FrameRequest(
        surfaceId="profile360",
        tenantId=tenant_id,
        subject=subject,
        includeEvidence=True,
        requestedSlotIds=["journey_participation"],
    )
    result = ProjectionResult(
        projectionId="profile360",
        tenantId=tenant_id,
        contractVersion=INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
        sections=[
            ProjectionSection(
                id="journeys",
                state="available",
                content={
                    "currentOnly": True,
                    "complete": complete,
                    "count": 1,
                    "items": [
                        {
                            "journeyId": f"journey-{member.entity_id}",
                            "versionId": evidence.id,
                            "journeyState": "open",
                            "computedAt": evidence.observedAt,
                            "evidenceRef": evidence.model_dump(
                                mode="json", by_alias=True
                            ),
                        }
                    ],
                },
                canonicalAuthorityRefs=["journeys"],
            )
        ],
        claims=[
            ClaimEnvelope(
                id=f"profile360.journey.{evidence.id}",
                kind="current_profile_journey_version",
                subject=subject,
                evidenceRefs=[evidence],
                claims=["A current tenant-scoped journey version records this exact profile ID."],
                claimState="observed",
                domainSlotIds=["journey_participation"],
            )
        ],
        dependencyState=[],
        generatedAt="2026-10-17T10:01:00Z",
        degradedReasons=[],
    )
    disposition = Experience360PolicyDisposition(state=policy_state)
    return compose_experience360_frame(
        request,
        [result],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot={"journey_participation": disposition},
    )


def _request(
    *,
    as_of: str | None = None,
    include_evidence: bool = True,
    subject: ProjectionSubject = SUBJECT,
    requested_slot_ids: list[str] | None = None,
) -> Experience360FrameRequest:
    return Experience360FrameRequest(
        surfaceId="account360",
        tenantId=TENANT_ID,
        subject=subject,
        asOf=as_of,
        includeEvidence=include_evidence,
        requestedSlotIds=requested_slot_ids,
    )


def _section(section_id: str, *, state: str = "available") -> ProjectionSection:
    return ProjectionSection(
        id=section_id,
        state=state,
        content=(
            {
                "observed": True,
                "evidenceRefs": [EVIDENCE.model_dump(mode="json", by_alias=True)],
            }
            if state == "available"
            else None
        ),
        warnings=["outcome_projection_unavailable"] if state == "degraded" else None,
    )


def _projection(
    projection_id: str,
    section_ids: list[str],
    *,
    tenant_id: str = TENANT_ID,
) -> ProjectionResult:
    slot_ids = {
        "relationship360": ["relationships"],
        "profile360": ["evidence_trace"],
    }.get(projection_id, [])
    return ProjectionResult(
        projectionId=projection_id,
        tenantId=tenant_id,
        contractVersion=INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
        sections=[
            _section(section_id, state="degraded" if section_id == "outcomes" else "available")
            for section_id in section_ids
        ],
        claims=[
            ClaimEnvelope(
                id=f"{projection_id}.fixture.{slot_id}",
                kind="fixture_observation",
                subject=SUBJECT,
                evidenceRefs=[EVIDENCE],
                claims=["A fixture source explicitly supports this slot."],
                domainSlotIds=[slot_id],
            )
            for slot_id in slot_ids
        ],
        dependencyState=[],
        generatedAt="2026-10-17T10:01:00Z",
        asOf="2026-10-17T10:00:00Z",
        degradedReasons=[],
    )


def _results(*, tenant_id: str = TENANT_ID) -> list[ProjectionResult]:
    sections_by_projection: dict[str, set[str]] = {}
    definition = PRODUCT_360_SURFACE_DEFINITIONS["account360"]
    for slot in definition["domainSlots"]:
        for binding in slot.get("projectionBindings", []):
            projection_id = binding.get("projectionId")
            if not isinstance(projection_id, str):
                continue
            sections = binding.get("sectionIds", [])
            sections_by_projection.setdefault(projection_id, set()).update(
                section for section in sections if isinstance(section, str)
            )
    return [
        _projection(projection_id, sorted(section_ids), tenant_id=tenant_id)
        for projection_id, section_ids in sorted(sections_by_projection.items())
    ]


def _allowed_slots() -> dict[str, Experience360PolicyDisposition]:
    slots = PRODUCT_360_SURFACE_DEFINITIONS["account360"]["domainSlots"]
    return {
        slot["id"]: Experience360PolicyDisposition(state="allowed")
        for slot in slots
    }


def _identity_slot_id() -> str:
    slot_ids = {
        slot["id"]
        for slot in PRODUCT_360_SURFACE_DEFINITIONS["account360"]["domainSlots"]
    }
    return (
        ACCOUNT_IDENTITY_SLOT
        if ACCOUNT_IDENTITY_SLOT in slot_ids
        else LEGACY_ACCOUNT_IDENTITY_SLOT
    )


def _catalog_slot_id(*candidates: str) -> str:
    slot_ids = {
        slot["id"]
        for slot in PRODUCT_360_SURFACE_DEFINITIONS["account360"]["domainSlots"]
    }
    return next(slot_id for slot_id in candidates if slot_id in slot_ids)


def _ensure_members_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise exact §11.13 membership slots before catalog integration lands."""

    definition = PRODUCT_360_SURFACE_DEFINITIONS["account360"]
    slots = definition["domainSlots"]
    slot_ids = {slot.get("id") for slot in slots}
    missing = {ACCOUNT_MEMBERS_SLOT, ACCOUNT_AGENTS_SLOT} - slot_ids
    if not missing:
        return
    additions = []
    if ACCOUNT_MEMBERS_SLOT in missing:
        additions.append(
            {
                "id": ACCOUNT_MEMBERS_SLOT,
                "requirement": "required",
                "description": "Known tenant-scoped account membership facts.",
                "canonicalAuthorityRefs": ["graph", "entity_registry"],
            }
        )
    if ACCOUNT_AGENTS_SLOT in missing:
        additions.append(
            {
                "id": ACCOUNT_AGENTS_SLOT,
                "requirement": "required",
                "description": "Known tenant-scoped agent membership facts.",
                "canonicalAuthorityRefs": ["graph", "entity_registry"],
            }
        )
    monkeypatch.setitem(
        definition,
        "domainSlots",
        [*slots, *additions],
    )


def _account_member(
    entity_id: str,
    entity_type: str,
    edge_id: str,
    *,
    role: str | None = None,
) -> AccountMember:
    return AccountMember(
        tenant_id=TENANT_ID,
        organization_entity_id=SUBJECT.id,
        entity_id=entity_id,
        entity_type=entity_type,
        role=role,
        membership_evidence_ref=EvidenceRef(
            id=edge_id,
            type="relationship",
            source="graph_mutation_ledger",
            observedAt="2026-10-17T09:50:00Z",
        ),
        entity_evidence_ref=EvidenceRef(
            id=entity_id,
            type="entity",
            source="entity_registry",
            observedAt="2026-10-17T09:45:00Z",
        ),
    )


def _member_edge_ledger_row(
    member_id: str,
    *,
    mutation_id: str,
    ledger_offset: int,
    role: str | None,
    idempotency_key: str,
    kind: str = "edge",
) -> dict:
    from shared.graph.graph import EdgeType

    row = {
        "tenant_id": TENANT_ID,
        "aggregate_type": "edge",
        "aggregate_id": f"{EdgeType.MEMBER_OF}:{member_id}:{SUBJECT.id}",
        "mutation_id": mutation_id,
        "ledger_offset": ledger_offset,
        "recorded_at": f"2026-10-17T09:{50 + ledger_offset % 10:02d}:00Z",
        "idempotency_key": idempotency_key,
        "payload": {
            "kind": kind,
            "edge_type": EdgeType.MEMBER_OF,
            "from_vertex_id": member_id,
            "to_vertex_id": SUBJECT.id,
        },
    }
    if kind == "edge":
        row["payload"]["properties"] = {
            "tenant_id": TENANT_ID,
            "role": role,
            "idempotency_key": idempotency_key,
        }
    return row


@pytest.mark.asyncio
async def test_account360_composes_only_canonical_tenant_scoped_projection_results():
    source = _Source(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
            display_name="Aether Org",
        )
    )
    provider = Account360Provider(source)

    frame = await provider.compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        generated_at="2026-10-17T10:02:00Z",
    )

    assert source.calls == [(TENANT_ID, SUBJECT.id)]
    assert frame.surfaceId == "account360"
    assert frame.tenantId == TENANT_ID
    assert frame.subject == SUBJECT
    assert frame.ownsCanonicalTruth is False
    slots = {slot.id: slot for slot in frame.slots}
    identity_slot = slots[_identity_slot_id()]
    # account_summary's contract is the exact identity; lifecycle stays an
    # explicit unknown in content and limitations. The legacy identity-and-
    # state slot promised state, so it degrades without it.
    assert identity_slot.state == (
        "available" if _identity_slot_id() == "account_summary" else "degraded"
    )
    assert "account_lifecycle_state_not_exposed_by_entity_registry" in identity_slot.limitations
    assert identity_slot.content["canonicalEntity"] == {
        "kind": "entity",
        "id": SUBJECT.id,
        "entityType": "organization",
        "identityState": "resolved",
        "displayName": "Aether Org",
    }
    assert identity_slot.content["accountState"] == {
        "state": "unknown",
        "reason": "account_lifecycle_state_not_exposed_by_entity_registry",
    }
    assert "account_lifecycle_state_not_exposed_by_entity_registry" in identity_slot.reasonCodes
    assert identity_slot.freshness.state == "unknown"
    assert identity_slot.freshness.sourceAsOf == IDENTITY_EVIDENCE.observedAt
    assert EVIDENCE not in identity_slot.evidenceRefs
    assert IDENTITY_EVIDENCE in identity_slot.evidenceRefs
    assert any(
        provenance.sourceKind == "authority"
        and provenance.canonicalAuthorityRefs == ["entity_registry"]
        and IDENTITY_EVIDENCE in provenance.evidenceRefs
        for provenance in identity_slot.provenance
    )
    relationship_slot = slots[
        _catalog_slot_id("relationships", "account_relationships")
    ]
    value_slot = slots[_catalog_slot_id("value", "economic_context")]
    evidence_slot = slots[_catalog_slot_id("evidence_trace", "evidence_and_limitations")]
    # The relationships slot discloses its limits (relationships never recorded
    # in Aether stay unknown) without a build gap, so the available sections
    # present as available.
    assert relationship_slot.state == "available"
    assert "slot_disclosed_limitations" in relationship_slot.reasonCodes
    assert EVIDENCE in relationship_slot.evidenceRefs
    assert IDENTITY_EVIDENCE not in relationship_slot.evidenceRefs
    assert value_slot.state == "unknown"
    assert value_slot.content is None
    assert "exact_slot_claim_missing" in value_slot.reasonCodes
    assert evidence_slot.state == "available"
    assert all(slot.provenance for slot in frame.slots if slot.content is not None)
    assert all(slot.evidenceRefs for slot in frame.slots if slot.content is not None)
    assert frame.freshness.state == "unknown"
    assert "surface_contract_pending_source_alignment" not in frame.warnings


@pytest.mark.asyncio
@pytest.mark.parametrize("subject_kind", ["account", "workspace"])
async def test_non_entity_account_aliases_are_refused_without_source_reads(
    subject_kind: str,
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)
    subject = ProjectionSubject(kind=subject_kind, id=f"{subject_kind}-identifier")
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead(
            "degraded",
            TENANT_ID,
            subject.id,
            members=(_account_member("agent-private", "agent", "agent-private-edge"),),
        ),
    )

    # Account 360 no longer accepts account/workspace aliases (its provider
    # serves only entity subjects), so they are refused before any read.
    from shared.intelligence_projections.errors import ProjectionError

    with pytest.raises(ProjectionError, match="does not support the requested subject kind"):
        await Account360Provider(source).compose(
            _request(subject=subject),
            _results(),
            frame_policy=Experience360PolicyDisposition(state="allowed"),
            policy_by_slot=_allowed_slots(),
        )

    assert source.calls == []
    assert source.member_calls == []


@pytest.mark.asyncio
async def test_members_slot_projects_only_evidenced_tenant_member_of_facts(
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)
    member_edge = EvidenceRef(
        id="member-mutation-id",
        type="relationship",
        source="graph_mutation_ledger",
        observedAt="2026-10-17T09:50:00Z",
    )
    member_entity = EvidenceRef(
        id="human-member-1",
        type="entity",
        source="entity_registry",
        observedAt="2026-10-17T09:45:00Z",
    )
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead(
            "degraded",
            TENANT_ID,
            SUBJECT.id,
            members=(
                AccountMember(
                    tenant_id=TENANT_ID,
                    organization_entity_id=SUBJECT.id,
                    entity_id="human-member-1",
                    entity_type="human",
                    role="billing_admin",
                    membership_evidence_ref=member_edge,
                    entity_evidence_ref=member_entity,
                ),
            ),
            reason_codes=("account_member_edge_completeness_unproven",),
            source_as_of="2026-10-17T09:50:00Z",
        ),
    )

    frame = await Account360Provider(source).compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    assert source.calls == [(TENANT_ID, SUBJECT.id)]
    assert source.member_calls == [(TENANT_ID, SUBJECT.id)]
    slot = next(slot for slot in frame.slots if slot.id == ACCOUNT_MEMBERS_SLOT)
    assert slot.state == "degraded"
    assert slot.content == {
        "subject": {"kind": "entity", "id": SUBJECT.id},
        "membershipRelation": "MEMBER_OF",
        "members": [
            {
                "entity": {
                    "kind": "entity",
                    "id": "human-member-1",
                    "entityType": "human",
                },
                "role": "billing_admin",
                "evidenceRefIds": ["member-mutation-id", "human-member-1"],
            }
        ],
        "coverage": {
            "state": "unknown",
            "reason": "account_member_edge_completeness_unproven",
        },
    }
    assert member_edge in slot.evidenceRefs
    assert member_entity in slot.evidenceRefs
    assert slot.freshness.state == "unknown"
    assert slot.freshness.sourceAsOf == "2026-10-17T09:50:00Z"
    assert any(
        item.sourceKind == "authority"
        and item.canonicalAuthorityRefs == ["graph", "entity_registry"]
        and member_edge in item.evidenceRefs
        for item in slot.provenance
    )
    assert "email" not in str(slot.content).lower()


@pytest.mark.asyncio
async def test_members_slot_does_not_read_when_slot_policy_is_denied(
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead("unknown", TENANT_ID, SUBJECT.id),
    )
    policy = _allowed_slots()
    policy[ACCOUNT_MEMBERS_SLOT] = Experience360PolicyDisposition(state="denied")
    policy[ACCOUNT_AGENTS_SLOT] = Experience360PolicyDisposition(state="denied")
    policy[ACCOUNT_PROFILES_SLOT] = Experience360PolicyDisposition(state="denied")

    frame = await Account360Provider(source).compose(
        _request(
            requested_slot_ids=[
                ACCOUNT_MEMBERS_SLOT,
                ACCOUNT_AGENTS_SLOT,
                ACCOUNT_PROFILES_SLOT,
                ACCOUNT_IDENTITY_SLOT,
            ]
        ),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=policy,
    )

    assert source.calls == [(TENANT_ID, SUBJECT.id)]
    assert source.member_calls == []
    slot = next(slot for slot in frame.slots if slot.id == ACCOUNT_MEMBERS_SLOT)
    assert slot.state == "suppressed"
    assert slot.content is None
    assert slot.evidenceRefs == []


@pytest.mark.asyncio
async def test_membership_slots_stay_unknown_without_evidence_and_skip_member_read(
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead("degraded", TENANT_ID, SUBJECT.id),
    )

    frame = await Account360Provider(source).compose(
        _request(
            include_evidence=False,
            requested_slot_ids=[ACCOUNT_MEMBERS_SLOT, ACCOUNT_AGENTS_SLOT],
        ),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    assert source.member_calls == []
    for slot_id in (ACCOUNT_MEMBERS_SLOT, ACCOUNT_AGENTS_SLOT):
        slot = next(slot for slot in frame.slots if slot.id == slot_id)
        assert slot.state == "unknown"
        assert slot.content is None
        assert slot.evidenceRefs == []
        assert "account_membership_evidence_not_requested" in slot.reasonCodes


@pytest.mark.asyncio
async def test_agents_slot_projects_only_validated_agent_membership_facts(
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)
    agent = _account_member("agent-1", "agent", "agent-member-edge", role="operator")
    human = _account_member("human-1", "human", "human-member-edge", role="owner")
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead(
            "degraded",
            TENANT_ID,
            SUBJECT.id,
            members=(human, agent),
            reason_codes=("account_member_edge_completeness_unproven",),
            source_as_of="2026-10-17T09:50:00Z",
        ),
    )

    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_AGENTS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    slot = next(slot for slot in frame.slots if slot.id == ACCOUNT_AGENTS_SLOT)
    assert source.member_calls == [(TENANT_ID, SUBJECT.id)]
    assert slot.state == "degraded"
    assert slot.content == {
        "subject": {"kind": "entity", "id": SUBJECT.id},
        "membershipRelation": "MEMBER_OF",
        "agents": [
            {
                "entity": {"kind": "entity", "id": "agent-1", "entityType": "agent"},
                "role": "operator",
                "evidenceRefIds": ["agent-member-edge", "agent-1"],
            }
        ],
        "coverage": {
            "state": "unknown",
            "reason": "account_agent_member_edge_completeness_unproven",
        },
    }
    assert {ref.id for ref in slot.evidenceRefs} == {"agent-member-edge", "agent-1"}
    assert slot.freshness.state == "unknown"
    assert slot.freshness.sourceAsOf == "2026-10-17T09:50:00Z"
    assert any(
        provenance.canonicalAuthorityRefs == ["graph", "entity_registry"]
        and {ref.id for ref in provenance.evidenceRefs}
        == {"agent-member-edge", "agent-1"}
        for provenance in slot.provenance
    )
    assert "delegation" not in str(slot.content).lower()
    assert "authority" not in str(slot.content).lower()


@pytest.mark.asyncio
async def test_agents_slot_policy_cannot_be_bypassed_through_members_slot(
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)
    agent = _account_member("agent-private", "agent", "agent-private-edge")
    human = _account_member("human-visible", "human", "human-visible-edge")
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead(
            "degraded",
            TENANT_ID,
            SUBJECT.id,
            members=(human, agent),
            source_as_of="2026-10-17T09:50:00Z",
        ),
    )
    policy = _allowed_slots()
    policy[ACCOUNT_AGENTS_SLOT] = Experience360PolicyDisposition(state="denied")

    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_MEMBERS_SLOT, ACCOUNT_AGENTS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=policy,
    )

    members_slot = next(slot for slot in frame.slots if slot.id == ACCOUNT_MEMBERS_SLOT)
    agents_slot = next(slot for slot in frame.slots if slot.id == ACCOUNT_AGENTS_SLOT)
    assert source.member_calls == [(TENANT_ID, SUBJECT.id)]
    assert members_slot.state == "degraded"
    assert [item["entity"]["id"] for item in members_slot.content["members"]] == [
        "human-visible"
    ]
    assert {ref.id for ref in members_slot.evidenceRefs} == {
        "human-visible-edge",
        "human-visible",
    }
    assert agents_slot.state == "suppressed"
    assert agents_slot.content is None
    assert agents_slot.evidenceRefs == []
    assert "agent-private" not in str(frame.model_dump(mode="json", by_alias=True))


@pytest.mark.asyncio
async def test_agents_without_validated_agent_members_remain_unknown_not_empty(
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead(
            "degraded",
            TENANT_ID,
            SUBJECT.id,
            members=(_account_member("human-1", "human", "human-edge"),),
        ),
    )

    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_AGENTS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    slot = next(slot for slot in frame.slots if slot.id == ACCOUNT_AGENTS_SLOT)
    assert source.member_calls == [(TENANT_ID, SUBJECT.id)]
    assert slot.state == "unknown"
    assert slot.content is None
    assert slot.evidenceRefs == []
    assert "account_agent_membership_not_observed_completeness_unknown" in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_profiles_policy_denial_skips_membership_and_profile_reads(
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)
    member = _account_member("member-profile-denied", "human", "member-edge-denied")
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
            tenant_id=TENANT_ID,
            entity_id=SUBJECT.id,
        ),
        AccountMembersRead(
            "degraded", TENANT_ID, SUBJECT.id, members=(member,)
        ),
    )
    profile_reader_calls: list[str] = []

    async def profile_reader(member, _request):
        profile_reader_calls.append(member.entity_id)
        raise AssertionError("denied Account360 profile slot must not read profiles")

    policy = _allowed_slots()
    policy[ACCOUNT_PROFILES_SLOT] = Experience360PolicyDisposition(state="denied")
    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_PROFILES_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=policy,
        member_profile_reader=profile_reader,
    )

    assert source.member_calls == []
    assert profile_reader_calls == []
    slot = next(slot for slot in frame.slots if slot.id == ACCOUNT_PROFILES_SLOT)
    assert slot.policyDisposition.state == "denied"
    assert slot.content is None


@pytest.mark.asyncio
async def test_repository_member_read_uses_tenant_edges_and_exact_entity_joins(
    monkeypatch: pytest.MonkeyPatch,
):
    from repositories.repos import EntityRepository
    from shared.graph.graph import Edge, EdgeType

    class _Graph:
        def __init__(self) -> None:
            self.calls: list[tuple[str, int, list[str]]] = []

        async def get_edges_for_tenant(
            self, tenant_id: str, *, limit: int, edge_types: list[str]
        ):
            self.calls.append((tenant_id, limit, edge_types))
            return [
                Edge(
                    EdgeType.MEMBER_OF,
                    "human-member-1",
                    SUBJECT.id,
                    {
                        "tenant_id": TENANT_ID,
                        "role": "billing_admin",
                        "idempotency_key": "member-edge-key",
                        "recorded_at": "2026-10-17T09:50:00Z",
                    },
                ),
                Edge(
                    EdgeType.MEMBER_OF,
                    "agent-member-1",
                    SUBJECT.id,
                    {
                        "tenant_id": TENANT_ID,
                        "role": "operator",
                        "idempotency_key": "agent-edge-key",
                        "recorded_at": "2026-10-17T09:49:00Z",
                    },
                ),
                Edge(
                    EdgeType.MEMBER_OF,
                    "foreign-member",
                    SUBJECT.id,
                    {
                        "tenant_id": "tenant-foreign",
                        "role": "owner",
                        "idempotency_key": "foreign-edge-key",
                    },
                ),
                Edge(
                    EdgeType.MEMBER_OF,
                    "other-account-member",
                    "another-organization",
                    {
                        "tenant_id": TENANT_ID,
                        "role": "owner",
                        "idempotency_key": "other-account-edge-key",
                    },
                ),
            ], False

    graph = _Graph()

    class _Ledger:
        def __init__(self) -> None:
            self.calls: list[tuple[str, int]] = []
            self.rows = [
                _member_edge_ledger_row(
                    "human-member-1",
                    mutation_id="member-mutation-id",
                    ledger_offset=11,
                    role="billing_admin",
                    idempotency_key="member-edge-key",
                ),
                _member_edge_ledger_row(
                    "agent-member-1",
                    mutation_id="agent-mutation-id",
                    ledger_offset=12,
                    role="operator",
                    idempotency_key="agent-edge-key",
                ),
            ]

        async def list_records(self, tenant_id, aggregate_id=None, limit=1000):
            self.calls.append((tenant_id, limit))
            return self.rows

    ledger = _Ledger()
    entity_calls: list[tuple[str, set[str]]] = []

    async def find_many_for_tenant_entity_ids(self, tenant_id, entity_ids):
        entity_calls.append((tenant_id, set(entity_ids)))
        return [
            {
                "tenant_id": TENANT_ID,
                "entity_id": "human-member-1",
                "entity_type": "human",
                "display_name": "Private member name",
                "email": "private@example.test",
                "updated_at": "2026-10-17T09:45:00Z",
            },
            {
                "tenant_id": TENANT_ID,
                "entity_id": "agent-member-1",
                "entity_type": "agent",
                "display_name": "Private agent name",
                "updated_at": "2026-10-17T09:44:00Z",
            },
        ], False

    monkeypatch.setattr(
        EntityRepository,
        "find_many_for_tenant_entity_ids",
        find_many_for_tenant_entity_ids,
    )
    result = await RepositoryAccount360Source(graph=graph, ledger=ledger).account_members(
        TENANT_ID,
        SUBJECT.id,
    )

    assert graph.calls == [(TENANT_ID, 10_000, [EdgeType.MEMBER_OF])]
    assert ledger.calls == [(TENANT_ID, 100_001)]
    assert entity_calls == [(TENANT_ID, {"human-member-1", "agent-member-1"})]
    assert result.state == "degraded"
    assert len(result.members) == 2
    members_by_id = {member.entity_id: member for member in result.members}
    member = members_by_id["human-member-1"]
    assert member.entity_id == "human-member-1"
    assert member.entity_type == "human"
    assert member.role == "billing_admin"
    assert member.membership_evidence_ref.id == "member-mutation-id"
    assert member.membership_evidence_ref.source == "graph_mutation_ledger"
    assert member.entity_evidence_ref.id == "human-member-1"
    agent_member = members_by_id["agent-member-1"]
    assert agent_member.entity_type == "agent"
    assert agent_member.role == "operator"
    assert agent_member.membership_evidence_ref.id == "agent-mutation-id"
    assert agent_member.entity_evidence_ref.id == "agent-member-1"
    assert "account_member_graph_scope_mismatch" in result.reason_codes
    assert "Private member name" not in str(member)
    assert "Private agent name" not in str(agent_member)
    assert "private@example.test" not in str(member)


@pytest.mark.asyncio
async def test_repository_member_read_rejects_graph_edge_after_ledger_revocation(
    monkeypatch: pytest.MonkeyPatch,
):
    from repositories.repos import EntityRepository
    from shared.graph.graph import Edge, EdgeType

    class _Graph:
        async def get_edges_for_tenant(self, tenant_id, *, limit, edge_types):
            return [
                Edge(
                    EdgeType.MEMBER_OF,
                    "revoked-member",
                    SUBJECT.id,
                    {
                        "tenant_id": TENANT_ID,
                        "idempotency_key": "revoked-member-edge",
                    },
                )
            ], False

    class _Ledger:
        async def list_records(self, tenant_id, aggregate_id=None, limit=1000):
            return [
                _member_edge_ledger_row(
                    "revoked-member",
                    mutation_id="member-add-mutation",
                    ledger_offset=21,
                    role="owner",
                    idempotency_key="revoked-member-edge",
                ),
                _member_edge_ledger_row(
                    "revoked-member",
                    mutation_id="member-revoke-mutation",
                    ledger_offset=22,
                    role=None,
                    idempotency_key="revoked-member-edge",
                    kind="edge_revocation",
                ),
            ]

    async def entity_lookup_must_not_run(self, tenant_id, entity_ids):
        raise AssertionError("revoked membership must not join a member entity")

    monkeypatch.setattr(
        EntityRepository,
        "find_many_for_tenant_entity_ids",
        entity_lookup_must_not_run,
    )
    result = await RepositoryAccount360Source(graph=_Graph(), ledger=_Ledger()).account_members(
        TENANT_ID,
        SUBJECT.id,
    )

    assert result.state == "unknown"
    assert result.members == ()
    assert "account_member_graph_ledger_membership_not_live" in result.reason_codes


@pytest.mark.asyncio
async def test_repository_member_read_withholds_members_when_ledger_window_is_truncated(
    monkeypatch: pytest.MonkeyPatch,
):
    from repositories.repos import EntityRepository
    from shared.graph.graph import Edge, EdgeType

    class _Graph:
        async def get_edges_for_tenant(self, tenant_id, *, limit, edge_types):
            return [
                Edge(
                    EdgeType.MEMBER_OF,
                    "member-in-large-tenant",
                    SUBJECT.id,
                    {"tenant_id": TENANT_ID, "idempotency_key": "membership-edge"},
                )
            ], False

    class _Ledger:
        async def list_records(self, tenant_id, aggregate_id=None, limit=1000):
            assert limit == 100_001
            return [{}] * limit

    async def entity_lookup_must_not_run(self, tenant_id, entity_ids):
        raise AssertionError("truncated ledger state cannot establish membership")

    monkeypatch.setattr(
        EntityRepository,
        "find_many_for_tenant_entity_ids",
        entity_lookup_must_not_run,
    )
    result = await RepositoryAccount360Source(graph=_Graph(), ledger=_Ledger()).account_members(
        TENANT_ID,
        SUBJECT.id,
    )

    assert result.state == "truncated"
    assert result.members == ()
    assert "account_member_graph_ledger_scan_truncated" in result.reason_codes


@pytest.mark.asyncio
async def test_members_without_verified_edges_remain_unknown_not_empty(
    monkeypatch: pytest.MonkeyPatch,
):
    _ensure_members_slot(monkeypatch)

    class _EmptyMembersSource(_MembersSource):
        async def account_members(self, tenant_id: str, organization_entity_id: str):
            self.member_calls.append((tenant_id, organization_entity_id))
            return AccountMembersRead(
                "unknown",
                tenant_id,
                organization_entity_id,
                reason_codes=("account_member_edges_not_observed_completeness_unknown",),
            )

    source = _EmptyMembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead("unknown", TENANT_ID, SUBJECT.id),
    )

    frame = await Account360Provider(source).compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    slot = next(slot for slot in frame.slots if slot.id == ACCOUNT_MEMBERS_SLOT)
    assert source.member_calls == [(TENANT_ID, SUBJECT.id)]
    assert slot.state == "unknown"
    assert slot.content is None
    assert "account_member_edges_not_observed_completeness_unknown" in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_summary_uses_registry_identity_when_profile_sections_are_unknown():
    source = _Source(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        )
    )
    results = _results()
    for index, result in enumerate(results):
        if result.projectionId != "profile360":
            continue
        results[index] = result.model_copy(
            update={
                "sections": [
                    section.model_copy(update={"state": "unknown", "content": None})
                    if section.id in {"summary", "state"}
                    else section
                    for section in result.sections
                ]
            }
        )

    frame = await Account360Provider(source).compose(
        _request(),
        results,
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    summary = next(slot for slot in frame.slots if slot.id == _identity_slot_id())
    assert summary.state == ("available" if _identity_slot_id() == "account_summary" else "degraded")
    assert summary.content["sections"] == []
    assert summary.content["canonicalEntity"]["id"] == SUBJECT.id
    assert summary.content["accountState"]["state"] == "unknown"
    assert IDENTITY_EVIDENCE in summary.evidenceRefs
    assert any(
        provenance.canonicalAuthorityRefs == ["entity_registry"]
        and IDENTITY_EVIDENCE in provenance.evidenceRefs
        for provenance in summary.provenance
    )


@pytest.mark.asyncio
async def test_missing_policy_defaults_to_unknown_and_does_not_read_or_expose_results():
    source = _Source(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        )
    )
    provider = Account360Provider(source)

    frame = await provider.compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot={
            _identity_slot_id(): Experience360PolicyDisposition(
                state="allowed"
            )
        },
    )

    assert source.calls == [(TENANT_ID, SUBJECT.id)]
    slots = {slot.id: slot for slot in frame.slots}
    assert slots[_identity_slot_id()].state == (
        "available" if _identity_slot_id() == "account_summary" else "degraded"
    )
    assert slots[_identity_slot_id()].content is not None
    for slot in frame.slots:
        if slot.id == _identity_slot_id():
            continue
        slot_id = slot.id
        assert slots[slot_id].state == "suppressed"
        assert slots[slot_id].content is None
        assert "policy_not_evaluated" in slots[slot_id].reasonCodes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("include_evidence", "identity_policy"),
    [(True, "denied"), (False, "allowed")],
)
async def test_account_identity_evidence_respects_slot_policy_and_evidence_request(
    include_evidence: bool, identity_policy: str
):
    source = _Source(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        )
    )
    policy = _allowed_slots()
    policy[_identity_slot_id()] = Experience360PolicyDisposition(state=identity_policy)

    frame = await Account360Provider(source).compose(
        _request(include_evidence=include_evidence),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=policy,
    )

    identity_slot = next(slot for slot in frame.slots if slot.id == _identity_slot_id())
    assert IDENTITY_EVIDENCE not in identity_slot.evidenceRefs


@pytest.mark.asyncio
async def test_frame_policy_unknown_skips_entity_read_and_suppresses_all_content():
    source = _Source(AccountIdentityRead("resolved"))
    provider = Account360Provider(source)

    frame = await provider.compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(
            state="unknown", reasonCodes=["policy_not_evaluated"]
        ),
        policy_by_slot=_allowed_slots(),
    )

    assert source.calls == []
    assert all(slot.state == "suppressed" for slot in frame.slots)
    assert all(slot.content is None for slot in frame.slots)


@pytest.mark.asyncio
async def test_unresolved_canonical_subject_discards_projection_results():
    source = _Source(AccountIdentityRead("unknown", "account_entity_scope_mismatch"))
    provider = Account360Provider(source)

    frame = await provider.compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    assert source.calls == [(TENANT_ID, SUBJECT.id)]
    assert "account_entity_scope_mismatch" in frame.warnings
    assert all(slot.content is None for slot in frame.slots)
    assert all(slot.evidenceRefs == [] for slot in frame.slots)
    assert all(slot.state in {"missing", "unknown"} for slot in frame.slots)


@pytest.mark.asyncio
async def test_resolved_entity_without_registry_evidence_does_not_expose_sibling_projections():
    source = _Source(AccountIdentityRead("resolved", entity_type="organization"))

    frame = await Account360Provider(source).compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    assert source.calls == [(TENANT_ID, SUBJECT.id)]
    assert "account_entity_identity_evidence_missing_or_unscoped" in frame.warnings
    assert all(slot.content is None for slot in frame.slots)
    assert all(slot.evidenceRefs == [] for slot in frame.slots)


@pytest.mark.asyncio
async def test_pre_resolved_identity_from_another_tenant_is_rejected():
    source = _Source(AccountIdentityRead("resolved"))
    foreign_identity = AccountIdentityRead(
        "resolved",
        evidence_refs=(IDENTITY_EVIDENCE,),
        entity_type="organization",
        tenant_id="tenant-foreign",
        entity_id=SUBJECT.id,
    )

    frame = await Account360Provider(source).compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        identity_read=foreign_identity,
        policy_by_slot=_allowed_slots(),
    )

    assert source.calls == []
    assert "account_entity_scope_mismatch" in frame.warnings
    assert all(slot.content is None for slot in frame.slots)
    assert all(slot.evidenceRefs == [] for slot in frame.slots)


@pytest.mark.asyncio
async def test_current_entity_identity_is_not_reused_for_historical_account_frame():
    source = _Source(AccountIdentityRead("resolved"))
    provider = Account360Provider(source)

    frame = await provider.compose(
        _request(as_of="2026-10-01T00:00:00Z"),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    assert source.calls == []
    assert "account_entity_temporal_identity_unavailable" in frame.warnings
    assert all(slot.content is None for slot in frame.slots)


@pytest.mark.asyncio
async def test_projection_from_another_tenant_is_rejected_after_subject_validation():
    source = _Source(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        )
    )
    provider = Account360Provider(source)

    with pytest.raises(ProjectionError, match="projection result tenant"):
        await provider.compose(
            _request(),
            _results(tenant_id="tenant-foreign"),
            frame_policy=Experience360PolicyDisposition(state="allowed"),
            policy_by_slot=_allowed_slots(),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_type", ["account", "organization"])
async def test_repository_source_resolves_canonical_organization_account_and_discards_raw_fields(
    monkeypatch: pytest.MonkeyPatch, entity_type: str
):
    from repositories.repos import EntityRepository

    calls: list[tuple[dict[str, str], int]] = []

    async def find_many(self, *, filters, limit=50, **_kwargs):
        calls.append((filters, limit))
        return [
            {
                "tenant_id": TENANT_ID,
                "entity_id": SUBJECT.id,
                "entity_type": entity_type,
                "display_name": "Aether Org",
                "updated_at": "2026-10-17T09:59:00Z",
                "email": "private@example.test",
                "metadata": {"secret": "must-not-project"},
            }
        ]

    monkeypatch.setattr(EntityRepository, "find_many", find_many)
    identity = await RepositoryAccount360Source().canonical_entity(TENANT_ID, SUBJECT.id)

    assert calls == [({"tenant_id": TENANT_ID, "entity_id": SUBJECT.id}, 2)]
    assert identity.state == "resolved"
    assert identity.reason_code is None
    assert identity.evidence_refs == (IDENTITY_EVIDENCE,)
    assert identity.entity_type == entity_type
    assert identity.display_name == "Aether Org"
    assert identity.tenant_id == TENANT_ID
    assert identity.entity_id == SUBJECT.id
    assert "private@example.test" not in str(identity)
    assert "must-not-project" not in str(identity)


@pytest.mark.asyncio
async def test_same_tenant_non_account_entity_cannot_expose_account_projection_data(
    monkeypatch: pytest.MonkeyPatch,
):
    from repositories.repos import EntityRepository

    calls: list[tuple[dict[str, str], int]] = []

    async def find_many(self, *, filters, limit=50, **_kwargs):
        calls.append((filters, limit))
        return [
            {
                "tenant_id": TENANT_ID,
                "entity_id": SUBJECT.id,
                "entity_type": "agent",
                "display_name": "Private agent profile",
            }
        ]

    monkeypatch.setattr(EntityRepository, "find_many", find_many)
    provider = Account360Provider(RepositoryAccount360Source())
    frame = await provider.compose(
        _request(),
        _results(),
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    assert calls == [({"tenant_id": TENANT_ID, "entity_id": SUBJECT.id}, 2)]
    assert "account_entity_type_mismatch" in frame.warnings
    assert all(slot.state in {"missing", "unknown"} for slot in frame.slots)
    assert all(slot.content is None for slot in frame.slots)
    assert all(slot.evidenceRefs == [] for slot in frame.slots)
    assert "Private agent profile" not in str(frame.model_dump(mode="json"))


@pytest.mark.asyncio
async def test_account_risk_reuses_exact_entity_risk_provider_under_slot_policy():
    risk_provider = _RiskProvider(_risk_result())
    source = _Source(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        )
    )

    frame = await Account360Provider(
        source,
        risk_provider=risk_provider,
    ).compose(
        _request(requested_slot_ids=[ACCOUNT_RISK_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    assert source.calls == [(TENANT_ID, SUBJECT.id)]
    assert len(risk_provider.calls) == 1
    projection_request, projection_context = risk_provider.calls[0]
    assert projection_request.projectionId == "risk360"
    assert projection_request.tenantId == TENANT_ID
    assert projection_request.subject == ProjectionSubject(kind="entity", id=SUBJECT.id)
    assert projection_request.temporalMode == "window"
    assert projection_context.tenantId == TENANT_ID
    assert {
        item.projectionId: item.state for item in projection_context.dependencyState
    } == {"profile360": "unknown", "cluster360": "unknown"}

    slot = next(item for item in frame.slots if item.id == ACCOUNT_RISK_SLOT)
    risk_evidence = EvidenceRef(
        id="risk-assessment-1",
        type="model_output",
        source="risk_assessments",
        observedAt="2026-10-17T09:55:00Z",
    )
    assert slot.state == "available"  # evidenced direct assessment; context limits disclosed
    assert slot.content["scope"] == "direct_account_entity_only"
    assert slot.content["coverage"] == {
        "state": "partial",
        "reason": "account_risk_related_entity_join_not_available",
    }
    assert risk_evidence in slot.evidenceRefs
    assert slot.claims[0].domainSlotIds == [ACCOUNT_RISK_SLOT]
    assert any(
        provenance.projectionId == "risk360"
        and provenance.canonicalAuthorityRefs == ["risk_outputs"]
        for provenance in slot.provenance
    )
    assert slot.freshness.state == "unknown"
    assert "account_risk_freshness_sla_unconfigured" in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_risk_composes_exact_member_risk_only_after_member_policy_allows():
    allowed_member = _account_member("member-risk-allowed", "human", "edge-risk-allowed")
    denied_member = _account_member("member-risk-denied", "agent", "edge-risk-denied")
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead(
            "degraded",
            TENANT_ID,
            SUBJECT.id,
            members=(allowed_member, denied_member),
            reason_codes=("account_member_edge_completeness_unproven",),
            source_as_of="2026-10-17T09:50:00Z",
        ),
    )
    risk_provider = _RiskProvider(_risk_result())
    member_reader_calls: list[str] = []

    async def read_member_risk(member, _request):
        member_reader_calls.append(member.entity_id)
        return _member_risk_frame(
            member,
            policy_state=("allowed" if member.entity_id == allowed_member.entity_id else "denied"),
        )

    frame = await Account360Provider(
        source,
        risk_provider=risk_provider,
    ).compose(
        _request(requested_slot_ids=[ACCOUNT_RISK_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_risk_reader=read_member_risk,
    )

    assert source.member_calls == [(TENANT_ID, SUBJECT.id)]
    assert member_reader_calls == ["member-risk-allowed", "member-risk-denied"]
    slot = next(item for item in frame.slots if item.id == ACCOUNT_RISK_SLOT)
    entries = slot.content["memberRiskContext"]
    assert [entry["member"]["id"] for entry in entries] == ["member-risk-allowed"]
    nested_frame = entries[0]["riskFrame"]
    assert nested_frame["surfaceId"] == "risk360"
    assert nested_frame["tenantId"] == TENANT_ID
    assert nested_frame["subject"] == {"kind": "entity", "id": "member-risk-allowed"}
    assert nested_frame["policyDisposition"]["state"] == "allowed"
    assert {ref.id for ref in slot.evidenceRefs} == {
        "risk-assessment-1",
        "risk-member-risk-allowed",
        "edge-risk-allowed",
        "member-risk-allowed",
    }
    assert any(
        provenance.canonicalAuthorityRefs == ["graph", "entity_registry"]
        and any(ref.id == "edge-risk-allowed" for ref in provenance.evidenceRefs)
        for provenance in slot.provenance
    )
    assert "account_risk_member_roster_completeness_unknown" in slot.reasonCodes
    assert "account_risk_member_freshness_sla_unconfigured" in slot.reasonCodes
    assert slot.content["memberCoverage"]["state"] == "unknown"
    assert slot.freshness.state == "unknown"
    assert "member-risk-denied" not in str(entries)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure, expected_state", [
    (None, "available"),
    ("raise", "degraded"),  # a member's risk read failed
    ("denied", "available"),  # policy-withheld member is a disclosed limit
])
async def test_a_failed_member_risk_read_keeps_account_risk_degraded(failure, expected_state):
    first = _account_member("member-risk-ok", "human", "edge-risk-ok")
    second = _account_member("member-risk-x", "human", "edge-risk-x")
    source = _MembersSource(
        AccountIdentityRead("resolved", evidence_refs=(IDENTITY_EVIDENCE,),
                            entity_type="organization"),
        AccountMembersRead("degraded", TENANT_ID, SUBJECT.id, members=(first, second),
                           source_as_of="2026-10-17T09:50:00Z"),
    )

    async def read_member_risk(member, _request):
        if member.entity_id == second.entity_id and failure == "raise":
            raise RuntimeError("risk store down")
        if member.entity_id == second.entity_id and failure == "denied":
            return _member_risk_frame(member, policy_state="denied")
        return _member_risk_frame(member)

    frame = await Account360Provider(source, risk_provider=_RiskProvider(_risk_result())).compose(
        _request(requested_slot_ids=[ACCOUNT_RISK_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_risk_reader=read_member_risk,
    )
    slot = next(item for item in frame.slots if item.id == ACCOUNT_RISK_SLOT)
    assert slot.state == expected_state
    if failure == "raise":
        assert "account_member_risk_read_unavailable" in slot.content["memberCoverage"]["reasonCodes"]


@pytest.mark.asyncio
async def test_account_member_risk_fanout_deduplicates_and_obeys_local_cap(
    monkeypatch: pytest.MonkeyPatch,
):
    from identity import account360_provider as account360_provider_module

    monkeypatch.setattr(
        account360_provider_module, "_MAX_ACCOUNT_MEMBER_RISK_FRAMES", 2
    )
    first = _account_member("member-risk-a", "human", "edge-risk-a")
    second = _account_member("member-risk-b", "human", "edge-risk-b")
    third = _account_member("member-risk-c", "human", "edge-risk-c")
    members_read = AccountMembersRead(
        "degraded",
        TENANT_ID,
        SUBJECT.id,
        members=(first, first, second, third),
        source_as_of="2026-10-17T09:50:00Z",
    )
    calls: list[str] = []

    async def read_member_risk(member, _request):
        calls.append(member.entity_id)
        return _member_risk_frame(member)

    result = await Account360Provider._read_member_risks(
        _request(requested_slot_ids=[ACCOUNT_RISK_SLOT]),
        members_read,
        member_risk_reader=read_member_risk,
    )

    assert result.state == "degraded"
    assert calls == ["member-risk-a", "member-risk-b"]
    assert len(result.risks) == 2
    assert result.truncated is True
    assert "account_member_risk_duplicate_members_deduplicated" in result.reason_codes
    assert "account_member_risk_fanout_truncated" in result.reason_codes
    assert len({ref.id for ref in result.evidence_refs}) == len(result.evidence_refs)
    assert result.source_as_of == "2026-10-17T09:50:00Z"


@pytest.mark.asyncio
async def test_account_risk_read_is_skipped_when_slot_policy_denies_it():
    risk_provider = _RiskProvider(_risk_result())
    policy = _allowed_slots()
    policy[ACCOUNT_RISK_SLOT] = Experience360PolicyDisposition(state="denied")

    frame = await Account360Provider(
        _Source(
            AccountIdentityRead(
                "resolved",
                evidence_refs=(IDENTITY_EVIDENCE,),
                entity_type="organization",
            )
        ),
        risk_provider=risk_provider,
    ).compose(
        _request(requested_slot_ids=[ACCOUNT_RISK_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=policy,
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_RISK_SLOT)
    assert risk_provider.calls == []
    assert slot.state == "suppressed"
    assert slot.content is None
    assert slot.evidenceRefs == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("as_of", "include_evidence", "expected_reason"),
    [
        (
            "2026-10-01T00:00:00Z",
            True,
            "account_entity_temporal_identity_unavailable",
        ),
        (None, False, "account_risk_evidence_not_requested"),
    ],
)
async def test_account_risk_read_stays_unknown_when_time_or_evidence_is_unsupported(
    as_of: str | None,
    include_evidence: bool,
    expected_reason: str,
):
    risk_provider = _RiskProvider(_risk_result())

    frame = await Account360Provider(
        _Source(
            AccountIdentityRead(
                "resolved",
                evidence_refs=(IDENTITY_EVIDENCE,),
                entity_type="organization",
            )
        ),
        risk_provider=risk_provider,
    ).compose(
        _request(
            as_of=as_of,
            include_evidence=include_evidence,
            requested_slot_ids=[ACCOUNT_RISK_SLOT],
        ),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_RISK_SLOT)
    assert risk_provider.calls == []
    assert slot.state == "unknown"
    assert slot.content is None
    assert expected_reason in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_risk_result_without_evidenced_claims_remains_unknown():
    risk_provider = _RiskProvider(_risk_result(with_evidence=False))

    frame = await Account360Provider(
        _Source(
            AccountIdentityRead(
                "resolved",
                evidence_refs=(IDENTITY_EVIDENCE,),
                entity_type="organization",
            )
        ),
        risk_provider=risk_provider,
    ).compose(
        _request(requested_slot_ids=[ACCOUNT_RISK_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_RISK_SLOT)
    assert slot.state == "unknown"
    assert slot.content is None
    assert slot.evidenceRefs == []
    assert "account_risk_evidence_missing" in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_journeys_join_exact_human_member_frames_with_graph_evidence():
    human = _account_member("member-journey-human", "human", "membership-human")
    agent = _account_member("member-journey-agent", "agent", "membership-agent")
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
            tenant_id=TENANT_ID,
            entity_id=SUBJECT.id,
        ),
        AccountMembersRead(
            "degraded",
            TENANT_ID,
            SUBJECT.id,
            members=(human, agent),
            reason_codes=("account_member_edge_completeness_unproven",),
            source_as_of="2026-10-17T09:50:00Z",
        ),
    )
    reader_calls: list[str] = []

    async def read_member_journey(member, _request):
        reader_calls.append(member.entity_id)
        return _member_journey_frame(member)

    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_JOURNEYS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_journey_reader=read_member_journey,
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_JOURNEYS_SLOT)
    assert source.member_calls == [(TENANT_ID, SUBJECT.id)]
    assert reader_calls == [human.entity_id]
    assert slot.state == "degraded"
    assert slot.content["association"] == "current_member_to_current_journey_participation"
    assert [item["member"]["id"] for item in slot.content["journeys"]] == [human.entity_id]
    assert slot.content["journeys"][0]["journeys"][0]["journeyId"] == "journey-member-journey-human"
    assert {ref.id for ref in slot.evidenceRefs} == {
        "membership-human",
        human.entity_id,
        f"journey-version-{human.entity_id}",
    }
    assert "account_member_journey_membership_temporal_scope_unproven" in slot.reasonCodes
    assert "account_member_journey_roster_completeness_unknown" in slot.reasonCodes
    assert slot.freshness.state == "unknown"
    assert "member-journey-agent" not in str(slot.content)


@pytest.mark.asyncio
async def test_account_journeys_withheld_when_nested_profile_policy_denies():
    member = _account_member("member-journey-denied", "human", "membership-denied")
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead("degraded", TENANT_ID, SUBJECT.id, members=(member,)),
    )

    async def read_member_journey(member, _request):
        return _member_journey_frame(member, policy_state="denied")

    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_JOURNEYS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_journey_reader=read_member_journey,
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_JOURNEYS_SLOT)
    assert slot.state == "unknown"
    assert slot.content is None
    assert slot.evidenceRefs == []
    assert "account_member_journey_profile_policy_withheld_or_unknown" in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_journeys_policy_denial_skips_membership_and_member_reads():
    source = _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
        ),
        AccountMembersRead("degraded", TENANT_ID, SUBJECT.id),
    )
    reader_calls: list[str] = []

    async def read_member_journey(member, _request):
        reader_calls.append(member.entity_id)
        raise AssertionError("denied Account360 journeys slot must not read members")

    policy = _allowed_slots()
    policy[ACCOUNT_JOURNEYS_SLOT] = Experience360PolicyDisposition(state="denied")
    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_JOURNEYS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=policy,
        member_journey_reader=read_member_journey,
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_JOURNEYS_SLOT)
    assert source.member_calls == []
    assert reader_calls == []
    assert slot.policyDisposition.state == "denied"
    assert slot.content is None


@pytest.mark.asyncio
async def test_account_contracts_join_only_exact_account_bound_commerce_records():
    evidence = EvidenceRef(
        id="contract-profile-1",
        type="document",
        source="tenant_contract_profiles",
        observedAt="2026-10-17T09:00:00Z",
    )
    contract = AccountContractRecord(
        tenant_id=TENANT_ID,
        account_id=SUBJECT.id,
        contract_profile_id=evidence.id,
        contract_status="active",
        billing_model="enterprise_contract",
        package_id="enterprise",
        plan_tier="enterprise",
        billing_period="annual",
        currency="USD",
        contract_start_date="2026-01-01",
        contract_end_date="2026-12-31",
        renewal_date="2027-01-01",
        evidence_ref=evidence,
    )
    source = _ContractsSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
            tenant_id=TENANT_ID,
            entity_id=SUBJECT.id,
        ),
        AccountContractsRead(
            "available",
            TENANT_ID,
            SUBJECT.id,
            records=(contract,),
            source_as_of=evidence.observedAt,
        ),
    )

    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_CONTRACTS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_CONTRACTS_SLOT)
    assert source.contract_calls == [(TENANT_ID, SUBJECT.id, 100)]
    assert slot.policyDisposition.state == "allowed"
    # A complete, timestamped, untruncated read is available; the freshness
    # SLA stays a disclosed limitation.
    assert slot.state == "available"
    assert slot.content["records"][0]["contractProfileId"] == "contract-profile-1"
    assert slot.content["records"][0]["status"] == "active"
    assert slot.content["records"][0]["contractEndDate"] == "2026-12-31"
    assert [(ref.source, ref.id) for ref in slot.evidenceRefs] == [
        ("tenant_contract_profiles", "contract-profile-1")
    ]
    assert "account_contract_freshness_sla_unconfigured" in slot.limitations
    assert "account_contract_freshness_sla_unconfigured" not in slot.reasonCodes
    assert "internal_notes" not in str(slot.content)


@pytest.mark.asyncio
async def test_account_contracts_do_not_join_without_exact_account_scope():
    evidence = EvidenceRef(
        id="contract-profile-foreign",
        type="document",
        source="tenant_contract_profiles",
        observedAt="2026-10-17T09:00:00Z",
    )
    source = _ContractsSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
            tenant_id=TENANT_ID,
            entity_id=SUBJECT.id,
        ),
        AccountContractsRead(
            "available",
            "tenant-foreign",
            SUBJECT.id,
            records=(
                AccountContractRecord(
                    tenant_id="tenant-foreign",
                    account_id=SUBJECT.id,
                    contract_profile_id=evidence.id,
                    contract_status="active",
                    billing_model="enterprise_contract",
                    package_id=None,
                    plan_tier=None,
                    billing_period="annual",
                    currency="USD",
                    contract_start_date=None,
                    contract_end_date=None,
                    renewal_date=None,
                    evidence_ref=evidence,
                ),
            ),
        ),
    )

    frame = await Account360Provider(source).compose(
        _request(requested_slot_ids=[ACCOUNT_CONTRACTS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_CONTRACTS_SLOT)
    assert slot.state == "unknown"
    assert slot.content is None
    assert slot.evidenceRefs == []
    assert "account_contract_scope_or_state_invalid" in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_contracts_respect_policy_and_temporal_boundaries():
    source = _ContractsSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
            tenant_id=TENANT_ID,
            entity_id=SUBJECT.id,
        ),
        AccountContractsRead("empty", TENANT_ID, SUBJECT.id),
    )
    provider = Account360Provider(source)
    denied_policy = _allowed_slots()
    denied_policy[ACCOUNT_CONTRACTS_SLOT] = Experience360PolicyDisposition(state="denied")
    denied = await provider.compose(
        _request(requested_slot_ids=[ACCOUNT_CONTRACTS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=denied_policy,
    )
    historical = await provider.compose(
        _request(as_of="2026-10-16T00:00:00Z", requested_slot_ids=[ACCOUNT_CONTRACTS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        identity_read=source.response,
    )

    denied_slot = next(item for item in denied.slots if item.id == ACCOUNT_CONTRACTS_SLOT)
    historical_slot = next(item for item in historical.slots if item.id == ACCOUNT_CONTRACTS_SLOT)
    assert denied_slot.policyDisposition.state == "denied"
    assert denied_slot.content is None
    assert historical_slot.state == "unknown"
    assert historical_slot.content is None
    assert "account_contract_temporal_replay_unavailable" in historical_slot.reasonCodes
    assert source.contract_calls == []


@pytest.mark.asyncio
async def test_repository_account_contract_source_uses_tenant_and_exact_account_id(
    monkeypatch: pytest.MonkeyPatch,
):
    from billing.billing.revops import TenantContractProfileRepository

    calls: list[tuple[dict[str, str], int]] = []

    async def find_many(self, *, filters, limit=50, **_kwargs):
        calls.append((filters, limit))
        return [
            {
                "contract_profile_id": "contract-profile-exact",
                "tenant_id": TENANT_ID,
                "account_id": SUBJECT.id,
                "contract_status": "active",
                "billing_model": "enterprise_contract",
                "package_id": "enterprise",
                "plan_tier": "enterprise",
                "billing_period": "annual",
                "currency": "USD",
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-10-17T09:00:00Z",
                "internal_notes": "must-not-project",
                "payment_terms": "must-not-project",
            }
        ]

    monkeypatch.setattr(TenantContractProfileRepository, "find_many", find_many)
    result = await RepositoryAccount360Source().account_contracts(
        TENANT_ID, SUBJECT.id, limit=7
    )

    assert calls == [({"tenant_id": TENANT_ID, "account_id": SUBJECT.id}, 8)]
    assert result.state == "available"
    assert result.records[0].contract_profile_id == "contract-profile-exact"
    assert result.records[0].evidence_ref.source == "tenant_contract_profiles"
    assert result.source_as_of == "2026-10-17T09:00:00Z"
    assert "must-not-project" not in str(result)


@pytest.mark.asyncio
async def test_repository_account_contract_source_requires_explicit_contract_profile_id(
    monkeypatch: pytest.MonkeyPatch,
):
    from billing.billing.revops import TenantContractProfileRepository

    async def find_many(self, *, filters, limit=50, **_kwargs):
        return [{
            "id": "generic-storage-row-id",
            "tenant_id": TENANT_ID,
            "account_id": SUBJECT.id,
            "updated_at": "2026-10-17T09:00:00Z",
        }]

    monkeypatch.setattr(TenantContractProfileRepository, "find_many", find_many)
    result = await RepositoryAccount360Source().account_contracts(
        TENANT_ID, SUBJECT.id, limit=7
    )

    assert result.state == "unknown"
    assert result.records == ()
    assert result.reason_codes == ("account_contract_record_identity_missing",)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("contract_status", "guess_active"),
        ("billing_model", "free_form"),
        ("billing_period", "weekly"),
        ("contract_start_date", "2026-02-30"),
        ("contract_end_date", "2026-12-31T00:00:00Z"),
        ("renewal_date", "not-a-date"),
        ("currency", "US dollars"),
    ],
)
async def test_repository_account_contract_source_fails_closed_on_invalid_typed_values(
    monkeypatch: pytest.MonkeyPatch, field: str, value: str
):
    from billing.billing.revops import TenantContractProfileRepository

    row = {
        "contract_profile_id": "contract-profile-invalid",
        "tenant_id": TENANT_ID,
        "account_id": SUBJECT.id,
        "contract_status": "active",
        "billing_model": "enterprise_contract",
        "billing_period": "annual",
        "currency": "USD",
        "contract_start_date": "2026-01-01",
        "contract_end_date": "2026-12-31",
        "renewal_date": "2027-01-01",
        "updated_at": "2026-10-17T09:00:00Z",
    }
    row[field] = value

    async def find_many(self, *, filters, limit=50, **_kwargs):
        return [row]

    monkeypatch.setattr(TenantContractProfileRepository, "find_many", find_many)
    result = await RepositoryAccount360Source().account_contracts(
        TENANT_ID, SUBJECT.id, limit=7
    )

    assert result.state == "unknown"
    assert result.records == ()
    assert result.reason_codes == ("account_contract_record_typed_value_invalid",)


def _complete_roster_source(*members: AccountMember) -> _MembersSource:
    return _MembersSource(
        AccountIdentityRead(
            "resolved",
            evidence_refs=(IDENTITY_EVIDENCE,),
            entity_type="organization",
            tenant_id=TENANT_ID,
            entity_id=SUBJECT.id,
        ),
        AccountMembersRead(
            "degraded",
            TENANT_ID,
            SUBJECT.id,
            members=members,
            source_as_of="2026-10-17T09:50:00Z",
            roster_complete=True,
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_member", [None, "member-complete-2"])
async def test_member_profiles_and_journeys_are_available_only_for_a_fully_read_complete_roster(
    failing_member: str | None,
):
    members = (
        _account_member("member-complete-1", "human", "membership-complete-1"),
        _account_member("member-complete-2", "human", "membership-complete-2"),
    )

    async def read_member(member, _request):
        if member.entity_id == failing_member:
            raise RuntimeError("member profile provider unavailable")
        return _member_journey_frame(member)

    frame = await Account360Provider(_complete_roster_source(*members)).compose(
        _request(requested_slot_ids=[ACCOUNT_PROFILES_SLOT, ACCOUNT_JOURNEYS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_profile_reader=read_member,
        member_journey_reader=read_member,
    )

    slots = {slot.id: slot for slot in frame.slots}
    profiles, journeys = slots[ACCOUNT_PROFILES_SLOT], slots[ACCOUNT_JOURNEYS_SLOT]
    if failing_member is None:
        assert profiles.state == "available"
        assert profiles.content["coverage"]["state"] == "complete_through_mutation_ledger"
        assert "account_member_profile_roster_completeness_unknown" not in profiles.reasonCodes
        assert "account_member_profiles_freshness_sla_unconfigured" in profiles.limitations
        assert journeys.state == "available"
        assert journeys.content["coverage"]["state"] == "complete_through_mutation_ledger"
        assert len(journeys.content["journeys"]) == 2
        # Historical membership stays a disclosed limit, never asserted.
        assert "account_member_journey_membership_temporal_scope_unproven" in journeys.limitations
        assert "account_member_journey_membership_temporal_scope_unproven" not in journeys.reasonCodes
    else:
        # One member's read failed: the other still presents, but the slot
        # cannot claim the whole roster.
        assert profiles.state == "degraded"
        assert "account_member_profile_read_unavailable" in profiles.reasonCodes
        assert "account_member_profile_roster_completeness_unknown" in profiles.reasonCodes
        assert journeys.state == "degraded"
        assert "account_member_journey_read_unavailable" in journeys.reasonCodes
        assert "account_member_journey_roster_completeness_unknown" in journeys.reasonCodes


@pytest.mark.asyncio
async def test_a_capped_member_journey_read_keeps_account_journeys_degraded():
    members = (
        _account_member("member-capped-1", "human", "membership-capped-1"),
        _account_member("member-capped-2", "human", "membership-capped-2"),
    )

    async def read_member(member, _request):
        # Profile360 hit its page limit for this member's current journeys.
        return _member_journey_frame(member, complete=member.entity_id != "member-capped-2")

    frame = await Account360Provider(_complete_roster_source(*members)).compose(
        _request(requested_slot_ids=[ACCOUNT_JOURNEYS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_journey_reader=read_member,
    )

    slot = next(item for item in frame.slots if item.id == ACCOUNT_JOURNEYS_SLOT)
    assert slot.state == "degraded"
    assert len(slot.content["journeys"]) == 2
    assert slot.content["coverage"]["state"] == "partial"
    assert "account_member_journey_member_read_partial" in slot.reasonCodes
    assert "account_member_journey_roster_completeness_unknown" in slot.reasonCodes


def _unassessed_risk_result(subject: ProjectionSubject) -> ProjectionResult:
    """Risk360 read the subject and holds no assessment for it."""
    return ProjectionResult(
        projectionId="risk360",
        tenantId=TENANT_ID,
        contractVersion=INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
        sections=[
            ProjectionSection(
                id=section_id,
                state="missing",
                content=None,
                warnings=["no risk assessment exists for the subject"],
            )
            for section_id in ("summary", "state")
        ],
        claims=[],
        dependencyState=[],
        generatedAt="2026-10-17T10:01:00Z",
        degradedReasons=[],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("second_member, expected_state, expected_reason", [
    # No assessment exists for the second member: a disclosed coverage gap.
    ("unassessed", "available", "account_member_risk_not_assessed"),
    # The second member's risk could not be read: degraded.
    ("raise", "degraded", "account_member_risk_read_unavailable"),
])
async def test_account_risk_reads_from_a_member_assessment_without_a_direct_one(
    second_member, expected_state, expected_reason,
):
    assessed = _account_member("member-risk-assessed", "human", "edge-risk-assessed")
    other = _account_member("member-risk-other", "agent", "edge-risk-other")
    source = _MembersSource(
        AccountIdentityRead("resolved", evidence_refs=(IDENTITY_EVIDENCE,),
                            entity_type="organization"),
        AccountMembersRead("degraded", TENANT_ID, SUBJECT.id, members=(assessed, other),
                           source_as_of="2026-10-17T09:50:00Z"),
    )

    async def read_member_risk(member, _request):
        if member.entity_id == assessed.entity_id:
            return _member_risk_frame(member)
        if second_member == "raise":
            raise RuntimeError("risk store down")
        subject = ProjectionSubject(kind="agent", id=member.entity_id)
        return compose_experience360_frame(
            Experience360FrameRequest(surfaceId="risk360", tenantId=TENANT_ID, subject=subject,
                                      includeEvidence=True, requestedSlotIds=["risk_summary"]),
            [_unassessed_risk_result(subject)],
            frame_policy=Experience360PolicyDisposition(state="allowed"),
            policy_by_slot={"risk_summary": Experience360PolicyDisposition(state="allowed")},
        )

    frame = await Account360Provider(
        source, risk_provider=_RiskProvider(_unassessed_risk_result(SUBJECT)),
    ).compose(
        _request(requested_slot_ids=[ACCOUNT_RISK_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_risk_reader=read_member_risk,
    )
    slot = next(item for item in frame.slots if item.id == ACCOUNT_RISK_SLOT)
    assert slot.state == expected_state, slot.reasonCodes
    assert expected_reason in slot.content["memberCoverage"]["reasonCodes"]
    assert slot.content["summary"] is None
    assert [entry["member"]["id"] for entry in slot.content["memberRiskContext"]] == [
        "member-risk-assessed"
    ]
    assert {"risk-member-risk-assessed", "edge-risk-assessed"} <= {
        ref.id for ref in slot.evidenceRefs
    }


@pytest.mark.asyncio
async def test_repository_account_contracts_join_tagged_provider_subscriptions(
    monkeypatch: pytest.MonkeyPatch,
):
    """Billing-provider subscriptions tagged with the exact account id join
    beside tenant contract profiles, cited under their own authority."""
    from billing.billing.revops import TenantContractProfileRepository
    from value.commerce.subscription_contracts import AccountSubscriptionContractRepository

    calls: list[tuple[str, dict[str, str]]] = []

    async def no_profiles(self, *, filters, limit=50, **_kwargs):
        calls.append(("profiles", filters))
        return []

    async def subscriptions(self, *, filters, limit=50, **_kwargs):
        calls.append(("subscriptions", filters))
        return [{
            "contract_profile_id": "stripe:sub_exact",
            "tenant_id": TENANT_ID,
            "account_id": SUBJECT.id,
            "contract_status": "active",
            "billing_model": "flat_subscription",
            "billing_period": "monthly",
            "package_id": "prod_team",
            "plan_tier": "team_monthly",
            "currency": "USD",
            "contract_start_date": "2026-11-01",
            "renewal_date": "2026-12-01",
            "updated_at": "2026-11-01T10:00:00+00:00",
        }]

    monkeypatch.setattr(TenantContractProfileRepository, "find_many", no_profiles)
    monkeypatch.setattr(AccountSubscriptionContractRepository, "find_many", subscriptions)
    result = await RepositoryAccount360Source().account_contracts(TENANT_ID, SUBJECT.id, limit=5)

    scope = {"tenant_id": TENANT_ID, "account_id": SUBJECT.id}
    assert calls == [("profiles", scope), ("subscriptions", scope)]
    assert result.state == "available"
    record = result.records[0]
    assert (record.contract_profile_id, record.billing_period) == ("stripe:sub_exact", "monthly")
    assert record.evidence_ref.source == "account_subscription_contracts"


@pytest.mark.asyncio
async def test_repository_account_contracts_reject_a_subscription_for_another_account(
    monkeypatch: pytest.MonkeyPatch,
):
    from billing.billing.revops import TenantContractProfileRepository
    from value.commerce.subscription_contracts import AccountSubscriptionContractRepository

    async def no_profiles(self, *, filters, limit=50, **_kwargs):
        return []

    async def foreign(self, *, filters, limit=50, **_kwargs):
        return [{"contract_profile_id": "stripe:sub_other", "tenant_id": TENANT_ID,
                 "account_id": "another-account"}]

    monkeypatch.setattr(TenantContractProfileRepository, "find_many", no_profiles)
    monkeypatch.setattr(AccountSubscriptionContractRepository, "find_many", foreign)
    result = await RepositoryAccount360Source().account_contracts(TENANT_ID, SUBJECT.id, limit=5)
    assert result.state == "unknown"
    assert result.reason_codes == ("account_contract_scope_mismatch",)


# ── Account communications: member fan-out through Profile360 ──────────────

from identity.account360_provider import ACCOUNT_COMMUNICATIONS_SLOT  # noqa: E402


def _member_communications_frame(
    member: AccountMember,
    *,
    section_state: str = "available",
    fact_source: str = "services/api/journeys/comms/silver_comms_facts",
) -> Experience360Frame:
    fact = EvidenceRef(
        id=f"comms-fact-{member.entity_id}",
        type="event",
        source=fact_source,
        uri=f"store://silver_comms_facts/comms-fact-{member.entity_id}",
    )
    subject = ProjectionSubject(kind="entity", id=member.entity_id)
    request = Experience360FrameRequest(
        surfaceId="profile360",
        tenantId=TENANT_ID,
        subject=subject,
        includeEvidence=True,
        requestedSlotIds=["communications"],
    )
    result = ProjectionResult(
        projectionId="profile360",
        tenantId=TENANT_ID,
        contractVersion=INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
        sections=[
            ProjectionSection(
                id="interactions",
                state=section_state,
                content={
                    "coverage": "recipient_message_spine_with_recorded_consent_only",
                    "complete": False,
                    "count": 1,
                    "items": [
                        {
                            "messageId": f"message-{member.entity_id}",
                            "occurredAt": "2026-10-17T09:30:00Z",
                            "channel": "email",
                            "direction": "outbound",
                            "evidenceRefs": [fact.model_dump(mode="json")],
                        }
                    ],
                },
                canonicalAuthorityRefs=["communication_facts"],
            )
        ],
        claims=[
            ClaimEnvelope(
                id=f"profile360.communication.message-{member.entity_id}",
                kind="profile_recipient_communication",
                subject=subject,
                evidenceRefs=[fact],
                claims=["A message is linked to this exact profile as its consent-bound recipient."],
                claimState="observed",
                domainSlotIds=["communications"],
            )
        ],
        dependencyState=[],
        generatedAt="2026-10-17T10:01:00Z",
        degradedReasons=[],
    )
    return compose_experience360_frame(
        request,
        [result],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot={"communications": Experience360PolicyDisposition(state="allowed")},
    )


async def _account_communications(reader, *members):
    frame = await Account360Provider(_complete_roster_source(*members)).compose(
        _request(requested_slot_ids=[ACCOUNT_COMMUNICATIONS_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_communications_reader=reader,
    )
    return next(slot for slot in frame.slots if slot.id == ACCOUNT_COMMUNICATIONS_SLOT)


@pytest.mark.asyncio
async def test_account_communications_join_every_member_of_a_complete_roster():
    members = (
        _account_member("member-comms-1", "human", "membership-comms-1"),
        _account_member("member-comms-2", "human", "membership-comms-2"),
        _account_member("member-comms-agent", "agent", "membership-comms-agent"),
    )
    read = []

    async def reader(member, _request):
        read.append(member.entity_id)
        return _member_communications_frame(member)

    slot = await _account_communications(reader, *members)
    assert slot.state == "available", slot.reasonCodes
    # Agents are never fanned out.
    assert sorted(read) == ["member-comms-1", "member-comms-2"]
    assert slot.content["coverage"]["state"] == "complete_through_mutation_ledger"
    assert [item["messages"][0]["factEvidenceRefId"] for item in slot.content["members"]] == [
        "comms-fact-member-comms-1", "comms-fact-member-comms-2"]
    ref_ids = {ref.id for ref in slot.evidenceRefs}
    assert {"comms-fact-member-comms-1", "membership-comms-1"} <= ref_ids
    assert "account_member_communication_membership_temporal_scope_unproven" in slot.limitations
    assert "account_member_communication_membership_temporal_scope_unproven" not in slot.reasonCodes


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["raise", "partial", "unscoped_fact"])
async def test_a_failed_partial_or_unscoped_member_read_keeps_account_communications_degraded(bad):
    members = (
        _account_member("member-comms-1", "human", "membership-comms-1"),
        _account_member("member-comms-2", "human", "membership-comms-2"),
    )

    async def reader(member, _request):
        if member.entity_id == "member-comms-2":
            if bad == "raise":
                raise RuntimeError("profile provider unavailable")
            if bad == "partial":
                return _member_communications_frame(member, section_state="degraded")
            return _member_communications_frame(member, fact_source="somewhere_else")
        return _member_communications_frame(member)

    slot = await _account_communications(reader, *members)
    assert slot.state == "degraded"
    assert slot.content["coverage"]["state"] == "partial"
    assert "account_member_communication_roster_completeness_unknown" in slot.reasonCodes
    expected = {
        "raise": "account_member_communication_read_unavailable",
        # A degraded member section is not carried in the slot content.
        "partial": "account_member_communication_profile_section_missing_or_ambiguous",
        "unscoped_fact": "account_member_communication_evidence_missing_or_unscoped",
    }[bad]
    assert expected in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_communications_without_a_reader_disclose_why():
    slot = await _account_communications(
        None, _account_member("member-comms-1", "human", "membership-comms-1"))
    assert slot.state != "available"
    assert "account_member_communication_reader_unavailable" in slot.reasonCodes


# ── Account value: member fan-out through Value360 ────────────────────────

from identity.account360_provider import ACCOUNT_VALUE_SLOT  # noqa: E402


def _member_value_frame(
    member: AccountMember,
    *,
    total_usd: str = "42.5",
    rollup_status: str = "complete",
    subject_id: str | None = None,
) -> Experience360Frame:
    value_ref = EvidenceRef(
        id=f"value-{member.entity_id}",
        type="model_output",
        source="services/api/value/economic/computed_results",
        uri="store://computed_results/measurement.net_value",
    )
    subject = ProjectionSubject(kind="entity", id=member.entity_id)
    request = Experience360FrameRequest(
        surfaceId="value360",
        tenantId=TENANT_ID,
        subject=subject,
        includeEvidence=True,
        requestedSlotIds=["value_summary"],
    )
    result = ProjectionResult(
        projectionId="economic360",
        tenantId=TENANT_ID,
        contractVersion=INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
        sections=[
            ProjectionSection(
                id="summary",
                state="available",
                content={
                    "subject": {"kind": "entity", "id": subject_id or member.entity_id},
                    "total_usd": total_usd,
                    "native_currency": "USD",
                    "rollup_status": rollup_status,
                    "valueEvidenceRefIds": [value_ref.id],
                },
                canonicalAuthorityRefs=["economic_facts"],
            )
        ],
        claims=[
            ClaimEnvelope(
                id=f"summary.total_value_observed.{member.entity_id}",
                kind="economic_rollup",
                subject=subject,
                evidenceRefs=[value_ref],
                claims=["entity-scoped trusted USD economic total observed"],
                claimState="observed",
                domainSlotIds=["value_summary"],
            )
        ],
        dependencyState=[],
        generatedAt="2026-10-17T10:01:00Z",
        degradedReasons=[],
    )
    return compose_experience360_frame(
        request,
        [result],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot={"value_summary": Experience360PolicyDisposition(state="allowed")},
    )


async def _account_value(reader, *members):
    frame = await Account360Provider(_complete_roster_source(*members)).compose(
        _request(requested_slot_ids=[ACCOUNT_VALUE_SLOT]),
        [],
        frame_policy=Experience360PolicyDisposition(state="allowed"),
        policy_by_slot=_allowed_slots(),
        member_value_reader=reader,
    )
    return next(slot for slot in frame.slots if slot.id == ACCOUNT_VALUE_SLOT)


def test_member_value_fixture_composes_an_available_value_summary():
    frame = _member_value_frame(_account_member("member-value-1", "human", "membership-value-1"))
    slot = next(slot for slot in frame.slots if slot.id == "value_summary")
    assert slot.state == "available", slot.reasonCodes


@pytest.mark.asyncio
async def test_account_value_sums_every_human_members_own_value():
    members = (
        _account_member("member-value-1", "human", "membership-value-1"),
        _account_member("member-value-2", "human", "membership-value-2"),
        _account_member("member-value-agent", "agent", "membership-value-agent"),
    )
    read = []

    async def reader(member, _request):
        read.append(member.entity_id)
        total = "42.5" if member.entity_id == "member-value-1" else "7.25"
        return _member_value_frame(member, total_usd=total)

    slot = await _account_value(reader, *members)
    assert slot.state == "available", slot.reasonCodes
    assert sorted(read) == ["member-value-1", "member-value-2"]
    assert slot.content["memberTotalUsd"] == "49.75"
    assert [m["totalUsd"] for m in slot.content["members"]] == ["42.5", "7.25"]
    ref_ids = {ref.id for ref in slot.evidenceRefs}
    assert {"value-member-value-1", "value-member-value-2", "membership-value-1"} <= ref_ids
    assert "account_member_value_observed_order_value_not_attributed" in slot.limitations


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["raise", "rollup_partial", "other_subject", "no_total"])
async def test_an_incomplete_member_value_read_withholds_the_account_total(bad):
    members = (
        _account_member("member-value-1", "human", "membership-value-1"),
        _account_member("member-value-2", "human", "membership-value-2"),
    )

    async def reader(member, _request):
        if member.entity_id == "member-value-2":
            if bad == "raise":
                raise RuntimeError("value provider unavailable")
            if bad == "rollup_partial":
                return _member_value_frame(member, rollup_status="partial")
            if bad == "other_subject":
                return _member_value_frame(member, subject_id="someone-else")
            return _member_value_frame(member, total_usd="not-a-number")
        return _member_value_frame(member)

    slot = await _account_value(reader, *members)
    assert slot.state == "degraded"
    assert slot.content["memberTotalUsd"] is None
    assert slot.content["coverage"]["state"] == "partial"
    expected = {
        "raise": "account_member_value_read_unavailable",
        "rollup_partial": "account_member_value_member_rollup_incomplete",
        "other_subject": "account_member_value_summary_subject_mismatch",
        "no_total": "account_member_value_usd_total_missing",
    }[bad]
    assert expected in slot.reasonCodes


@pytest.mark.asyncio
async def test_account_value_without_a_reader_discloses_why():
    slot = await _account_value(
        None, _account_member("member-value-1", "human", "membership-value-1"))
    assert slot.state != "available"
    assert "account_member_value_reader_unavailable" in slot.reasonCodes
