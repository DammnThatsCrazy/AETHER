"""Sealed case files: keep one tracked decision, and show it to one named outside person.

``/v1/choice360/case-files``: seal, list, read, delete. ``…/{file_ref}/releases``: an admin
lets one named person outside the workspace read it for a limited time.
``GET /v1/choice360/shared/{release_ref}``: that person reads it, signed in to Aether with the
named, verified address. Anybody else is told that there is nothing.

There is no download. Every opening is in the owner's audit log before it shows anything.
Mounted only when ``CHOICE360_ENABLED`` is true.
"""
from __future__ import annotations

import secrets
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from governance.security.audit_ledger import audit_ledger
from governance.security.request_context import tenant_actor
from intelligence.agent_choice import case_files
from intelligence.agent_choice.decisions import tracked_decision
from intelligence.agent_choice.routes import may_read_people, people_rules_or_refuse, refuse
from repositories.repos import AdminRepository
from shared.auth.auth import signed_in_person
from shared.logger.logger import get_logger
from tenancy.rights_authority.projection_shadow import govern_export, may_release

logger = get_logger("aether.case_files")
router = APIRouter(prefix="/v1/choice360", tags=["Choice 360"])

Ref = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


class SealBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str = Field(min_length=1, max_length=256)
    decision: str = Field(min_length=1, max_length=256)
    run: Optional[str] = Field(default=None, min_length=1, max_length=256)


class ReleaseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254, pattern=r"^\s*[^\s@]+@[^\s@]+\.[^\s@]+\s*$")
    days: int = Field(default=14, ge=1, le=90)
    show_person: bool = False


def _person(request: Request) -> str:
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise refuse(403, "person_required")
    return person_id


async def _log(kind: str, *, tenant_id: str, actor_id: str, resource_id: str, action: str, **metadata: Any) -> str:
    """Record it, or refuse: what is not logged does not happen."""
    try:
        entry = await audit_ledger.record(
            actor_id=actor_id, actor_type="tenant_user", event_type=kind, resource_type="agent_case_file", action=action,
            outcome="allowed", tenant_id=tenant_id, resource_id=resource_id, metadata=metadata)
    except Exception as error:  # noqa: BLE001
        logger.warning("a case file could not write its audit entry (%s)", type(error).__name__)
        raise refuse(503, "case_file_log_unavailable") from error
    return entry.audit_event_id


async def _file(request: Request, file_ref: str) -> dict[str, Any]:
    row = await case_files.find(active_tenant_id(request), file_ref)
    if row is None:
        raise refuse(404, "not_found")
    return row


def _summary(row: dict[str, Any]) -> dict[str, Any]:
    return {"file_ref": row["id"], "sealed_at": row["sealed_at"], "agent": row["agent_ref"], "decision": row["decision_ref"],
            "digest": row["digest"]}


def _release_answer(release: dict[str, Any], file: dict[str, Any], opened: dict[str, Any]) -> dict[str, Any]:
    return {"release_ref": release["id"], **{key: release[key] for key in ("email", "show_person", "released_at", "expires_at")},
            "state": case_files.release_state(release, file), **opened}


# ── Inside the workspace ─────────────────────────────────────────────────────

@router.post("/case-files", status_code=201)
async def seal_decision(request: Request, body: SealBody) -> dict[str, Any]:
    from actions.agent.behavior_read_model import load_decision_detail

    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    require_permission(request, "write")
    person_id = _person(request)
    telemetry = settings.external_agent_telemetry
    if not (telemetry.enabled or telemetry.registry_enabled):
        raise refuse(404, "not_found")
    detail, truncated = await load_decision_detail(tenant_id, body.agent, body.decision, run_id=body.run)
    if detail is None:
        raise refuse(404, "not_found")
    if detail["envelope"] is None:
        raise refuse(409, "decision_not_settled")       # several runs used this ID, or not everything was read
    if await case_files.is_full(tenant_id):
        raise refuse(409, "too_many_case_files")
    worked_for = ((detail["responsibility"] or {}).get("beneficiary_actor") or {}).get("value")
    try:
        row = case_files.compose(tenant_id, agent_ref=body.agent, run_id=body.run, truncated=truncated, person_ref=worked_for,
                                 decision=tracked_decision(detail, show_people=False))
    except case_files.NamesThePerson as error:
        raise refuse(422, "person_in_content") from error
    entry = await _log(case_files.SEALED, tenant_id=tenant_id, actor_id=person_id, resource_id=row["id"], action="create",
                       digest=row["digest"])
    return _summary(await case_files.keep(row, entry))


@router.get("/case-files")
async def list_case_files(request: Request, offset: Annotated[int, Query(ge=0, le=case_files.MAX_FILES)] = 0) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    rows, more = await case_files.newest(tenant_id, offset)
    return {"files": [_summary(row) for row in rows], "more": more}


@router.get("/case-files/{file_ref}")
async def read_case_file(request: Request, file_ref: Ref) -> dict[str, Any]:
    require_permission(request, "agent:manage")
    row = await _file(request, file_ref)
    rules = await people_rules_or_refuse(row["tenant_id"])
    seal = await case_files.seal_of(row)
    show = seal != "changed" and rules.ceiling != "groups" and await may_read_people(request, row["decision_ref"])
    actor = tenant_actor(request)
    await _log("choice360.case_file_read", tenant_id=row["tenant_id"], actor_id=actor.actor_id, resource_id=row["id"], action="read")
    can_release = request.state.tenant.has_permission("admin") and signed_in_person(request.state.tenant) is not None
    releases = [_release_answer(item, row, await case_files.openings(item)) for item in await case_files.releases_of(row)] if can_release else None
    return {**_summary(row), "seal": seal, "content": case_files.content_of(row), "person": case_files.person_of(row, show=show),
            "releases": releases, "can_release": can_release, "trust": "reported_not_verified"}


@router.delete("/case-files/{file_ref}")
async def delete_case_file(request: Request, file_ref: Ref) -> dict[str, Any]:
    require_permission(request, "admin")
    person_id = _person(request)
    row = await _file(request, file_ref)
    try:
        await case_files.refuse_on_hold(row)
    except case_files.OnHold as error:
        raise refuse(409, "legal_hold") from error
    await _log("choice360.case_file_deleted", tenant_id=row["tenant_id"], actor_id=person_id, resource_id=row["id"], action="delete")
    await case_files.remove(row)
    return {"file_ref": row["id"], "deleted": True}


@router.post("/case-files/{file_ref}/releases", status_code=201)
async def release_case_file(request: Request, file_ref: Ref, body: ReleaseBody) -> dict[str, Any]:
    require_permission(request, "admin")
    person_id = _person(request)
    row = await _file(request, file_ref)
    await _needs_a_whole_seal(row)
    await govern_export(request, "case_file_release", artifact_id=file_ref)
    if body.show_person:
        if row["person_erased_at"]:
            raise refuse(409, "person_erased")
        if (await people_rules_or_refuse(row["tenant_id"])).ceiling == "groups":
            raise refuse(403, "people_above_ceiling")
    held = [item for item in await case_files.releases_of(row) if case_files.release_state(item, row) == "open"]
    if len(held) >= case_files.MAX_OPEN_RELEASES:
        raise refuse(409, "too_many_releases")
    release_ref = secrets.token_hex(16)
    await _log("choice360.case_file_released", tenant_id=row["tenant_id"], actor_id=person_id, resource_id=release_ref,
               action="release", file_ref=row["id"], days=body.days, show_person=body.show_person)
    kept = await case_files.release(row, release_ref, email=body.email, days=body.days, show_person=body.show_person)
    return _release_answer(kept, row, {"openings": 0, "last_opened_at": None})


@router.delete("/case-files/{file_ref}/releases/{release_ref}")
async def withdraw_release(request: Request, file_ref: Ref, release_ref: Ref) -> dict[str, Any]:
    require_permission(request, "admin")
    person_id = _person(request)
    row = await _file(request, file_ref)
    found = next((item for item in await case_files.releases_of(row) if item["id"] == release_ref), None)
    if found is None:
        raise refuse(404, "not_found")
    # Withdrawing comes first: a failing log must not keep a release open.
    await case_files.withdraw(found)
    await _log("choice360.case_file_withdrawn", tenant_id=row["tenant_id"], actor_id=person_id, resource_id=release_ref,
               action="withdraw", file_ref=row["id"])
    return {"release_ref": release_ref, "state": "withdrawn"}


async def _needs_a_whole_seal(row: dict[str, Any]) -> None:
    """Nothing leaves the workspace unless its seal checks."""
    seal = await case_files.seal_of(row)
    if seal == "changed":
        raise refuse(409, "seal_broken")
    if seal == "unchecked":
        raise refuse(503, "seal_unchecked")


# ── The named outside person ─────────────────────────────────────────────────

@router.get("/shared/{release_ref}")
async def read_shared_case_file(request: Request, release_ref: Ref) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "read")
    found = await case_files.for_outside_person(release_ref, user_id=_person(request), tenant_id=tenant_id)
    owner = await AdminRepository().find_by_id(found[1]["tenant_id"]) if found else None
    if found is None or owner is None or owner.get("status", "active") != "active":
        raise refuse(404, "not_found")      # a workspace that is gone shows nothing more
    release, row = found
    if not await may_release(row["tenant_id"], "case_file_release", row["id"]):
        raise refuse(404, "not_found")      # why is the owner's business
    await _needs_a_whole_seal(row)
    show = release["show_person"] and (await people_rules_or_refuse(row["tenant_id"])).ceiling != "groups"
    # The release already names the person. The owner's log gets no user ID or network address of another workspace.
    await _log(case_files.OPENED, tenant_id=row["tenant_id"], actor_id=f"release:{release_ref}", resource_id=release_ref,
               action="read", file_ref=row["id"], show_person=show)
    return {"content": case_files.content_of(row), "sealed_at": row["sealed_at"], "digest": row["digest"], "seal": "intact",
            "person": case_files.person_of(row, show=show), "expires_at": release["expires_at"],
            "shared_by": owner.get("name"), "trust": "reported_not_verified"}
