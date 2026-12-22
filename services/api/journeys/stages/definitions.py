"""Tenant-declared journey stage definitions.

Journeys are observed per person, so there is no journey definition to hang
stages on. Instead a tenant declares one ordered stage taxonomy for its
journeys (``PUT /v1/journeys/stage-definitions``). Each stage names the step
activity types and/or the typed source roles (closed v3.0 vocabulary) that
enter it. Every write records a new immutable version and moves the tenant's
current pointer; reads cite the exact version they used.

Mapping is deterministic and never inferred: a journey step enters the stage
that lists its ``activity_type``; failing that, the stage that lists its typed
source role. An activity type or role may appear in at most one stage, so a
step matches at most one stage per rule. A stage's boundary is the first step
(by step position) that enters it. A stage with no entering step is
``not_reached`` only when the journey's current-version step inventory is
complete; otherwise it is ``unknown``. Steps no stage lists stay unstaged and
are counted, never forced into a stage.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from journeys.measurement.episodes.related_authorities import JourneyAcquisitionRole
from repositories.repos import TenantOwnedRepository

DEFINITIONS_TABLE = "journey_stage_definitions"
DEFINITION_SOURCE = "journey_stage_definitions"
MAX_STAGES = 20
MAX_MATCHERS_PER_STAGE = 25
MAX_RECORD_ATTEMPTS = 5
# Version ids already taken past the current pointer (a declaration that
# wrote its version row but never moved the pointer) are skipped, not retried.
MAX_VERSION_PROBES = 64
_STAGE_ID = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")
_ROLES = {role.value for role in JourneyAcquisitionRole}


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


class StageDefinitionConflict(RuntimeError):
    """Concurrent declarations kept moving the current pointer."""


class JourneyStageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_id: str
    name: str = Field(min_length=1, max_length=80)
    activity_types: list[str] = Field(default_factory=list, max_length=MAX_MATCHERS_PER_STAGE)
    journey_roles: list[str] = Field(default_factory=list, max_length=MAX_MATCHERS_PER_STAGE)

    @field_validator("stage_id")
    @classmethod
    def stage_id_is_a_slug(cls, value: str) -> str:
        if not _STAGE_ID.match(value):
            raise ValueError("stage_id must be lowercase letters, digits and underscores (1-64)")
        return value

    @field_validator("activity_types")
    @classmethod
    def activity_types_are_bounded(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value or len(value) > 64 for value in cleaned):
            raise ValueError("each activity type must be 1-64 characters")
        return list(dict.fromkeys(cleaned))

    @field_validator("journey_roles")
    @classmethod
    def roles_are_typed(cls, values: list[str]) -> list[str]:
        unknown = sorted(set(values) - _ROLES)
        if unknown:
            raise ValueError(f"journey_roles must be typed source roles {sorted(_ROLES)}; got {unknown}")
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def stage_has_a_matcher(self) -> "JourneyStageInput":
        if not self.activity_types and not self.journey_roles:
            raise ValueError(f"stage {self.stage_id!r} needs at least one activity type or journey role")
        return self


class JourneyStageDefinitionInput(BaseModel):
    """An ordered stage taxonomy: list order is stage order."""

    model_config = ConfigDict(extra="forbid")

    stages: list[JourneyStageInput] = Field(min_length=1, max_length=MAX_STAGES)

    @model_validator(mode="after")
    def matchers_are_unambiguous(self) -> "JourneyStageDefinitionInput":
        seen_ids: set[str] = set()
        owners: dict[tuple[str, str], str] = {}
        for stage in self.stages:
            if stage.stage_id in seen_ids:
                raise ValueError(f"duplicate stage_id {stage.stage_id!r}")
            seen_ids.add(stage.stage_id)
            for kind, values in (("activity_type", stage.activity_types),
                                 ("journey_role", stage.journey_roles)):
                for value in values:
                    owner = owners.setdefault((kind, value), stage.stage_id)
                    if owner != stage.stage_id:
                        raise ValueError(
                            f"{kind} {value!r} is listed by both {owner!r} and {stage.stage_id!r}"
                        )
        return self


class JourneyStageDefinitionRepository(TenantOwnedRepository):
    """Immutable version rows plus one current pointer row per tenant."""

    def __init__(self) -> None:
        super().__init__(DEFINITIONS_TABLE)

    @staticmethod
    def _current_id(tenant_id: str) -> str:
        return f"jsd_current_{_digest(tenant_id)}"

    async def current(self, tenant_id: str) -> Optional[dict[str, Any]]:
        row = await self.for_tenant(tenant_id).find_by_id(self._current_id(tenant_id))
        if not isinstance(row, dict) or row.get("tenant_id") != tenant_id:
            return None
        return row

    async def record(
        self,
        tenant_id: str,
        definition: JourneyStageDefinitionInput,
        *,
        declared_by: str,
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        if not tenant_id:
            raise ValueError("a stage definition needs a tenant")
        declared_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        stages = [stage.model_dump() for stage in definition.stages]
        repo = self.for_tenant(tenant_id)
        current_id = self._current_id(tenant_id)
        # Version rows are immutable: each is created only if absent, so two
        # overlapping declarations can never share (or rewrite) a version id.
        # The current pointer moves by compare-and-set from the version that
        # was read; a writer that loses either race re-reads and tries again.
        next_version = 1
        for _ in range(MAX_RECORD_ATTEMPTS):
            previous = await self.current(tenant_id)
            version = max(int(previous.get("version") or 0) + 1 if previous else 1, next_version)
            payload: dict[str, Any] = {}
            # An occupied id is either a concurrent writer's version (whose
            # pointer move then fails our compare-and-set below) or an orphan
            # left by an interrupted declaration. Either way the next free id
            # is above it, so allocation advances instead of re-deriving the
            # same occupied id from the pointer forever.
            for _probe in range(MAX_VERSION_PROBES):
                version_id = f"jsd_{_digest(tenant_id, str(version))}"
                payload = {
                    "tenant_id": tenant_id,
                    "version": version,
                    "version_id": version_id,
                    "stages": stages,
                    "declared_by": declared_by,
                    "declared_at": declared_at.isoformat(),
                }
                if await repo.insert_if_absent(
                    version_id, {**payload, "definition_id": version_id}, tenant_id
                ):
                    break
                version += 1
            else:
                raise StageDefinitionConflict("no free stage definition version id; retry")
            next_version = version + 1
            pointer = {**payload, "definition_id": current_id}
            if previous is None:
                moved = await repo.insert_if_absent(current_id, pointer, tenant_id)
            else:
                moved = await repo.replace_if_matches(
                    current_id,
                    {**pointer, "created_at": previous.get("created_at")},
                    tenant_id,
                    {"version_id": previous.get("version_id")},
                )
            if moved:
                return dict(pointer)
            # The pointer moved under us; this version row stays as an
            # immutable, never-current version and the next attempt goes on top.
        raise StageDefinitionConflict("stage definition changed concurrently; retry")


def definition_evidence_uri(definition: dict[str, Any]) -> str:
    return f"store://{DEFINITIONS_TABLE}/{definition['version_id']}"


def map_steps_to_stages(
    definition: dict[str, Any],
    steps: list[dict[str, Any]],
    *,
    typed_roles_by_step: dict[str, str],
    evidence_step_ids: set[str],
    inventory_complete: bool,
) -> dict[str, Any]:
    """Place each evidenced step in at most one declared stage.

    ``typed_roles_by_step`` holds only roles that validated against the closed
    taxonomy; an untyped role never enters a stage.
    """
    stages = [stage for stage in definition.get("stages") or [] if isinstance(stage, dict)]
    by_type = {value: stage["stage_id"] for stage in stages for value in stage.get("activity_types") or []}
    by_role = {value: stage["stage_id"] for stage in stages for value in stage.get("journey_roles") or []}
    entries: dict[str, list[dict[str, Any]]] = {stage["stage_id"]: [] for stage in stages}
    unstaged = 0
    missing_evidence = 0
    ordered = sorted(
        (row for row in steps if isinstance(row, dict)),
        key=lambda row: (int(row.get("step_position") or 0), str(row.get("step_id") or "")),
    )
    for row in ordered:
        step_id = str(row.get("step_id") or "")
        stage_id = by_type.get(str(row.get("activity_type") or ""))
        matched_by = "activity_type"
        if stage_id is None and step_id in typed_roles_by_step:
            stage_id = by_role.get(typed_roles_by_step[step_id])
            matched_by = "journey_role"
        if stage_id is None:
            unstaged += 1
            continue
        if step_id not in evidence_step_ids:
            missing_evidence += 1
            continue
        entries[stage_id].append({
            "stepId": step_id,
            "position": int(row.get("step_position") or 0),
            "occurredAt": row.get("occurred_at"),
            "matchedBy": matched_by,
        })
    rendered = []
    for position, stage in enumerate(stages):
        entered = entries[stage["stage_id"]]
        status = "reached" if entered else "not_reached" if inventory_complete else "unknown"
        rendered.append({
            "stageId": stage["stage_id"],
            "name": stage.get("name"),
            "position": position,
            "status": status,
            "boundaryStepId": entered[0]["stepId"] if entered else None,
            "enteredAt": entered[0]["occurredAt"] if entered else None,
            "enteringStepIds": [entry["stepId"] for entry in entered],
            "matchedBy": entered[0]["matchedBy"] if entered else None,
        })
    boundaries = [stage["boundaryStepId"] for stage in rendered if stage["boundaryStepId"]]
    positions = {entry["stepId"]: entry["position"] for values in entries.values() for entry in values}
    boundary_positions = [positions[step_id] for step_id in boundaries]
    return {
        "stages": rendered,
        "unstagedStepCount": unstaged,
        "unevidencedStageStepCount": missing_evidence,
        "reachedInDeclaredOrder": boundary_positions == sorted(boundary_positions),
    }
