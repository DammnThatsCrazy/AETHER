"""Tenant-declared journey stages and the step-to-stage mapping."""

from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError

from journeys.stages.definitions import (
    JourneyStageDefinitionInput,
    JourneyStageDefinitionRepository,
    map_steps_to_stages,
)

DEFINITION = {"stages": [
    {"stage_id": "visit", "name": "Visit", "journey_roles": ["entry"]},
    {"stage_id": "browse", "name": "Browse", "activity_types": ["page_view"]},
    {"stage_id": "buy", "name": "Buy", "activity_types": ["order_completed"]},
]}


def _step(index: int, activity_type: str) -> dict:
    return {"step_id": f"s{index}", "step_position": index, "activity_type": activity_type,
            "occurred_at": f"2026-11-01T00:0{index}:00+00:00"}


def _map(steps, *, roles=None, evidence=None, complete=True):
    definition = JourneyStageDefinitionInput.model_validate(DEFINITION).model_dump()
    return map_steps_to_stages(
        definition, steps, typed_roles_by_step=roles or {},
        evidence_step_ids=evidence if evidence is not None else {s["step_id"] for s in steps},
        inventory_complete=complete,
    )


def test_activity_type_wins_over_role_and_first_step_is_the_boundary():
    steps = [_step(0, "page_view"), _step(1, "page_view"), _step(2, "signup")]
    result = _map(steps, roles={"s0": "entry", "s2": "entry"})
    stages = {stage["stageId"]: stage for stage in result["stages"]}
    assert stages["browse"]["boundaryStepId"] == "s0" and stages["browse"]["enteringStepIds"] == ["s0", "s1"]
    assert stages["visit"]["boundaryStepId"] == "s2" and stages["visit"]["matchedBy"] == "journey_role"
    assert stages["buy"]["status"] == "not_reached"
    assert result["reachedInDeclaredOrder"] is False  # visit entered after browse
    assert result["unstagedStepCount"] == 0


def test_unreached_stages_are_unknown_on_an_incomplete_inventory():
    result = _map([_step(0, "page_view")], complete=False)
    assert {s["stageId"]: s["status"] for s in result["stages"]}["buy"] == "unknown"


def test_unevidenced_and_unlisted_steps_never_enter_a_stage():
    result = _map([_step(0, "page_view"), _step(1, "refund")], evidence=set())
    assert result["unevidencedStageStepCount"] == 1 and result["unstagedStepCount"] == 1
    assert all(stage["status"] == "not_reached" for stage in result["stages"])


@pytest.mark.parametrize("body", [
    {"stages": []},
    {"stages": [{"stage_id": "a", "name": "A"}]},
    {"stages": [{"stage_id": "a", "name": "A", "activity_types": ["x"]},
                {"stage_id": "b", "name": "B", "activity_types": ["x"]}]},
    {"stages": [{"stage_id": "a", "name": "A", "activity_types": ["x"]},
                {"stage_id": "a", "name": "A2", "activity_types": ["y"]}]},
    {"stages": [{"stage_id": "a", "name": "A", "journey_roles": ["checkout"]}]},
    {"stages": [{"stage_id": "Bad Id", "name": "A", "activity_types": ["x"]}]},
])
def test_ambiguous_or_untyped_definitions_are_rejected(body):
    with pytest.raises(ValidationError):
        JourneyStageDefinitionInput.model_validate(body)


def test_each_declaration_is_a_new_version_and_tenant_scoped():
    from repositories.repos import _IN_MEMORY_STORES

    _IN_MEMORY_STORES.pop("journey_stage_definitions", None)
    repo = JourneyStageDefinitionRepository()
    definition = JourneyStageDefinitionInput.model_validate(DEFINITION)
    first = asyncio.run(repo.record("t1", definition, declared_by="u1"))
    second = asyncio.run(repo.record("t1", definition, declared_by="u1"))
    assert (first["version"], second["version"]) == (1, 2)
    assert first["version_id"] != second["version_id"]
    assert asyncio.run(repo.current("t1"))["version"] == 2
    assert asyncio.run(repo.current("t2")) is None


def test_overlapping_declarations_never_share_or_rewrite_a_version(monkeypatch):
    import asyncio

    from journeys.stages import definitions as d
    from repositories.repos import _IN_MEMORY_STORES

    _IN_MEMORY_STORES.pop(d.DEFINITIONS_TABLE, None)
    repo = d.JourneyStageDefinitionRepository()
    first = d.JourneyStageDefinitionInput.model_validate(
        {"stages": [{"stage_id": "a", "name": "A", "activity_types": ["page_view"]}]}
    )
    second = d.JourneyStageDefinitionInput.model_validate(
        {"stages": [{"stage_id": "b", "name": "B", "activity_types": ["purchase"]}]}
    )
    original_current = d.JourneyStageDefinitionRepository.current
    stale: dict = {}

    async def racing_current(self, tenant_id):
        # Both writers read "no current version" before either writes.
        if "first_read" not in stale:
            stale["first_read"] = True
            return None
        return await original_current(self, tenant_id)

    async def run():
        a = await repo.record("tenant-race", first, declared_by="x")
        monkeypatch.setattr(d.JourneyStageDefinitionRepository, "current", racing_current)
        stale.clear()
        b = await repo.record("tenant-race", second, declared_by="y")
        return a, b

    a, b = asyncio.run(run())
    assert a["version_id"] != b["version_id"]
    # The loser's stale read leaves one never-current version row (v2); its
    # retry allocates above it instead of re-deriving an occupied id.
    assert (a["version"], b["version"]) == (1, 3)
    view = repo.for_tenant("tenant-race")
    stored_a = asyncio.run(view.find_by_id(a["version_id"]))
    assert [s["stage_id"] for s in stored_a["stages"]] == ["a"]
    current = asyncio.run(original_current(repo, "tenant-race"))
    assert current["version_id"] == b["version_id"]


def test_orphaned_version_rows_do_not_block_later_declarations():
    """A declaration that wrote its version row but never moved the pointer."""
    from journeys.stages import definitions as d
    from repositories.repos import _IN_MEMORY_STORES

    _IN_MEMORY_STORES.pop(d.DEFINITIONS_TABLE, None)
    repo = d.JourneyStageDefinitionRepository()
    definition = d.JourneyStageDefinitionInput.model_validate(DEFINITION)
    first = asyncio.run(repo.record("t-orphan", definition, declared_by="u1"))
    view = repo.for_tenant("t-orphan")
    for version in (2, 3, 4, 5, 6, 7):  # more orphans than MAX_RECORD_ATTEMPTS
        version_id = f"jsd_{d._digest('t-orphan', str(version))}"
        assert asyncio.run(view.insert_if_absent(version_id, {
            "tenant_id": "t-orphan", "version": version, "version_id": version_id,
            "definition_id": version_id, "stages": [],
        }, "t-orphan"))
    later = asyncio.run(repo.record("t-orphan", definition, declared_by="u2"))
    assert (first["version"], later["version"]) == (1, 8)
    assert asyncio.run(repo.current("t-orphan"))["version_id"] == later["version_id"]


def _stage_context(journey_id, version_id, *, role="entry", classifier="3.0"):
    from graph.operational_intelligence.models import EvidenceRef
    from journeys.measurement.episodes.provider import _journey_stage_context

    row = {"tenant_id": "t-roles", "journey_id": journey_id, "journey_version_id": version_id,
           "step_id": "s0", "activity_id": "act-0", "step_position": 0, "journey_role": role,
           "source_classifier_version": classifier, "activity_type": "signup",
           "occurred_at": "2026-11-01T00:00:00+00:00"}
    ref = EvidenceRef(id="s0", type="event", source="journey_steps", uri="store://journey_steps/s0")
    definition = {**JourneyStageDefinitionInput.model_validate(DEFINITION).model_dump(),
                  "version_id": "jsd-1", "declared_at": "2026-11-01T00:00:00+00:00"}
    return _journey_stage_context(steps=[row], step_refs=[ref], steps_available=True,
                                  step_inventory_complete=True, stage_definition=definition)


def _stage_status(context, stage_id):
    return {s["stageId"]: s["status"] for s in context["declaredStages"]}[stage_id]


def test_postgres_uuid_ids_still_type_role_markers():
    import uuid

    context = _stage_context(uuid.uuid4(), uuid.uuid4())
    assert _stage_status(context, "visit") == "reached"


def test_an_untyped_role_marker_never_makes_a_role_stage_unreached():
    context = _stage_context("j-1", "v-1", classifier="2.0")
    assert _stage_status(context, "visit") != "not_reached"
