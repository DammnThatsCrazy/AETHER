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
