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
