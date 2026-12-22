"""Entity and Relationship Records (C5): composed from governed frames, actor kept."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from actions.agent_lineage.evidence import PrincipalBinding
from actions.agent_lineage.repository import InMemoryLineageRepository
from identity.records import service as R
from tests.agent_lineage.test_action_trail import HUMAN, T, _facts
from tests.agent_lineage.test_lineage_service import _service


def _fixture():
    binding = PrincipalBinding(tenant_id=T, kind="claim", principal_entity_id=HUMAN, namespace="human",
                               claim_ref=HUMAN, evidence_class="PROVIDER_ASSERTED", evidence_refs=("b",))
    return SimpleNamespace(facts=_facts(), authorities=[], bindings=[binding])


class _Frames:
    """Stands in for the governed frame runtime; records each call."""

    def __init__(self, missing_surfaces=(), failing=()):
        self.calls = []
        self.missing = set(missing_surfaces)
        self.failing = set(failing)

    async def __call__(self, surface, kind, subject, slots):
        self.calls.append((surface, kind, subject, tuple(slots)))
        if surface in self.failing:
            raise RuntimeError("store down")
        if surface in self.missing:
            return None
        return {"state": "partial", "slots": [
            {"id": s, "requirement": "required", "state": "ready" if i == 0 else "unavailable",
             "content": {"slot": s} if i == 0 else None, "evidenceRefs": [{"id": f"ev-{s}", "type": "event"}],
             "limitations": [] if i == 0 else ["no source"], "secret_internal": "dropped"}
            for i, s in enumerate(slots)]}


@pytest.fixture
async def lineage():
    service = _service(InMemoryLineageRepository(), _fixture())
    await service.reconcile(T)
    return service


async def test_entity_record_copies_slots_and_never_fills_them(lineage):
    frames = _Frames()
    record = await R.entity_record(T, "entity", HUMAN, frame_builder=frames, lineage=lineage)
    # One frame per surface, carrying only the slots the record asks for.
    surfaces = [c[0] for c in frames.calls]
    assert sorted(surfaces) == sorted(set(surfaces)) == ["profile360", "risk360", "value360"]
    identity = next(s for s in record["sections"] if s["section"] == "identity")
    assert identity["source_surface"] == "profile360"
    assert [slot["id"] for slot in identity["slots"]] == ["identity_spine", "known_unknown_resolution"]
    assert identity["slots"][0]["content"] == {"slot": "identity_spine"}
    assert identity["slots"][1]["content"] is None and identity["slots"][1]["limitations"] == ["no source"]
    assert "secret_internal" not in identity["slots"][0]
    assert record["owns_canonical_truth"] is False


async def test_entity_activity_splits_delegated_and_downstream_with_the_actor(lineage):
    record = await R.entity_record(T, "entity", HUMAN, frame_builder=_Frames(), lineage=lineage)
    split = record["activity"]["split"]
    delegated = {row["actor_entity_id"] for row in split["delegated"]["items"]}
    downstream = {row["actor_entity_id"]: row for row in split["downstream"]["items"]}
    assert "A" in delegated
    assert {"B", "C", "D"} <= set(downstream)
    assert downstream["C"]["through_agent_id"] == "B" and downstream["C"]["acting_for"] == HUMAN
    assert all(row["relationship"] == "downstream" for row in downstream.values())
    assert split["direct"]["items"] == []  # the entity's own activity lives in its identity/journeys


async def test_agent_record_splits_its_own_children_and_deeper_descendants(lineage):
    record = await R.entity_record(T, "agent", "A", frame_builder=_Frames(), lineage=lineage)
    split = record["activity"]["split"]
    assert [r["run_id"] for r in split["direct"]["items"]] == ["rA1"]
    assert [r["actor_entity_id"] for r in split["delegated"]["items"]] == ["B"]
    assert {r["actor_entity_id"] for r in split["downstream"]["items"]} == {"C", "D"}
    assert split["downstream"]["agent_count"] == 2
    assert {s["section"] for s in record["sections"]} >= {"identity", "delegation", "lineage", "execution"}


async def test_a_failing_or_missing_surface_degrades_only_its_section(lineage):
    record = await R.entity_record(T, "entity", HUMAN, frame_builder=_Frames(missing_surfaces={"risk360"},
                                                                              failing={"value360"}),
                                   lineage=lineage)
    by_section = {s["section"]: s for s in record["sections"]}
    assert by_section["risk"]["state"] == "unavailable"
    assert by_section["risk"]["reason"] == "surface_unavailable_for_subject"
    assert by_section["value"]["reason"] == "surface_error:RuntimeError"
    assert by_section["identity"]["state"] == "partial"
    assert record["state"] == "partial"


async def test_relationship_record_reads_grants_both_ways_and_lineage_attribution(lineage):
    class _Delegations:
        async def find_many(self, filters, limit):
            if filters["grantor_entity_id"] == HUMAN and filters["grantee_entity_id"] == "C":
                return [{"delegation_id": "g1", "scope": {"actions": ["read"]},
                         "asserted_by_entity_id": HUMAN}]
            return []

    frames = _Frames()
    record = await R.relationship_record(T, HUMAN, "C", frame_builder=frames, lineage=lineage,
                                         delegations=_Delegations())
    assert record["subject"] == {"kind": "relationship", "id": f"{HUMAN}::C", "source": HUMAN, "target": "C"}
    assert {c[2] for c in frames.calls} == {f"{HUMAN}::C"}
    assert record["delegation"]["grants"] == [{"delegation_id": "g1", "grantor": HUMAN, "grantee": "C",
                                               "scope": {"actions": ["read"]}, "starts_at": None,
                                               "ends_at": None, "revoked_at": None, "verified": True}]
    attribution = record["lineage_attribution"]["items"]
    assert [(a["actor_entity_id"], a["relationship"]) for a in attribution] == [("C", "downstream")]
    assert record["communications"]["state"] == "not_available"


# ── WO-06: Records in the 360 catalog and the Access Kit ──────────────────────

def test_every_record_slot_exists_on_its_surface_for_that_subject_kind():
    from identity.records.service import RECORD_DEFINITIONS, record_catalog
    from shared.intelligence_projections.generated_registry import PRODUCT_360_SURFACE_DEFINITIONS

    for entry in record_catalog():
        for kind, sections in entry["subjectKinds"].items():
            for section in sections:
                surface = PRODUCT_360_SURFACE_DEFINITIONS[section["surfaceId"]]
                slot_ids = {s["id"] for s in surface["domainSlots"]}
                missing = set(section["slotIds"]) - slot_ids
                assert not missing, (entry["id"], kind, section["surfaceId"], missing)
                if kind != "relationship":  # relationship pairs are read as entities
                    assert kind in surface["subjectKinds"], (entry["id"], kind, section["surfaceId"])
    assert {d["id"] for d in RECORD_DEFINITIONS} == {"entity_record", "relationship_record"}


async def test_the_360_catalog_lists_the_records():
    from types import SimpleNamespace

    from shared.intelligence_projections import routes

    request = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(tenant_id="t1")))
    original = routes._tenant_id_for_read
    routes._tenant_id_for_read = lambda _r: "t1"
    try:
        catalog = await routes.get_experience360_catalog(request)
    finally:
        routes._tenant_id_for_read = original
    records = {r["id"]: r for r in catalog["records"]}
    assert records["entity_record"]["route"] == "GET /v1/profile/{entity_id}/record"
    assert set(records["entity_record"]["subjectKinds"]) == {"entity", "agent"}
    assert records["relationship_record"]["accessCapability"] == "records.relationship.read"


def test_records_are_access_kit_capabilities_readable_by_delegated_mcp():
    from middleware import middleware

    assert middleware._ACCESS_KIT_CAPABILITIES[("GET", "/v1/profile/{entity_id:path}/record")] == "records.entity.read"
    route = "/v1/relationships/{source_entity_id}/{target_entity_id}/record"
    assert middleware._ACCESS_KIT_CAPABILITIES[("GET", route)] == "records.relationship.read"
    assert {"/v1/profile/{entity_id:path}/record", route} <= middleware._MCP_OAUTH_READ_ROUTES


def test_a_deployment_scoped_agent_id_reaches_the_entity_record_route():
    # Codex review on #909: ``orch/worker`` must not 404 on a single-segment param.
    from starlette.routing import Match

    from identity.records.routes import profile_records_router

    route = next(r for r in profile_records_router.routes if r.path.endswith("/record"))
    scope = {"type": "http", "path": "/v1/profile/orch/worker/record", "method": "GET", "root_path": ""}
    match, child = route.matches(scope)
    assert match is Match.FULL and child["path_params"]["entity_id"] == "orch/worker"


async def test_a_rights_denial_refuses_the_whole_record_and_reads_nothing_else():
    # Codex review on #909: a 403 from a frame must not degrade to one section
    # while lineage, grants and attribution are still read directly.
    from fastapi import HTTPException

    from tenancy.rights_authority.projection_shadow import RightsRestricted

    class _Lineage:
        async def summary(self, *_a, **_k):
            raise AssertionError("lineage read after a rights denial")

    denial = RightsRestricted("projection_read", ["src-1"], ["grant_revoked"])
    for exc in (denial, HTTPException(status_code=403, detail=denial.detail())):
        async def denied(*_a, _exc=exc):
            raise _exc
        with pytest.raises(type(exc)):
            await R.entity_record(T, "entity", HUMAN, frame_builder=denied, lineage=_Lineage())
        with pytest.raises(type(exc)):
            await R.relationship_record(T, "a", "b", frame_builder=denied, lineage=_Lineage(),
                                        delegations=None)


async def test_the_record_route_decides_rights_before_composing(monkeypatch):
    from fastapi import HTTPException

    from identity.records import routes
    from tenancy.rights_authority import projection_shadow as S

    seen = []

    async def govern(request, *, scope_id, subject_kind, subject_id, **_):
        seen.append((scope_id, subject_kind, subject_id))
        raise S.RightsRestricted("projection_read", ["src-1"], ["no_grant"])

    async def never(*_a, **_k):
        raise AssertionError("composed after a rights denial")

    monkeypatch.setattr(S, "govern_read", govern)
    monkeypatch.setattr(R, "entity_record", never)
    monkeypatch.setattr(R, "relationship_record", never)
    tenant = SimpleNamespace(tenant_id=T, require_permission=lambda _p: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=tenant))
    with pytest.raises(HTTPException) as err:
        await routes.get_entity_record("ent-1", request, subject_kind="entity")
    assert err.value.status_code == 403 and err.value.detail["code"] == "rights_restricted"
    with pytest.raises(HTTPException) as err:
        await routes.get_relationship_record("a", "b", request)
    assert err.value.status_code == 403
    assert seen == [("record:entity_record", "entity", "ent-1"),
                    ("record:relationship_record", "relationship", "a::b")]
