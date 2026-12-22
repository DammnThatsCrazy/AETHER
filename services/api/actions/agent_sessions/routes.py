"""Agent session routes: a person inspects a session file, then imports it.

* ``POST   /v1/agent-sessions/inspect``: check a file and show everything in it.
  Stores nothing.
* ``POST   /v1/agent-sessions?confirmed_digest=``: import exactly the file that
  was inspected.
* ``GET    /v1/agent-sessions`` and ``.../{session_ref}``: the person's own sessions.
* ``GET    /v1/agent-sessions/{session_ref}/run?as_of=``: one as an ordered run, now
  or as Aether knew it at an earlier moment. Shown by the Flight Recorder.
* ``DELETE /v1/agent-sessions/{session_ref}``: delete one.

Only a signed-in person may call these, never an API key or a connected agent.
The file is the raw request body. A refusal names the field, never its value.
Mounted only when ``AGENT_SESSION_IMPORT_ENABLED`` is true.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Optional

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from pydantic import AwareDatetime

from actions.agent_sessions.contract import (
    MAX_BYTES, RecordRefused, SessionRecord, parse_record, record_digest, summarize,
)
from actions.agent_sessions.store import (
    MAX_LISTED, AgentSessionStore, ImportBlocked, RecordConflict, RecordOnHold, SessionOwnedByAnother, TooManySessions,
)
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from intelligence.agent_choice.alerts import alert_repeated_switch
from intelligence.agent_choice.runs import read_run
from shared.auth.auth import signed_in_person

router = APIRouter(prefix="/v1/agent-sessions", tags=["Agent Sessions"])

_STORED_FIELDS = ("digest", "imported_at", "replaced_at", "expires_at", "arrivals", "summary", "record")

# Why a readable file still cannot be imported. The two conflicts look the same on
# purpose: which one it is would say that someone else holds this session.
_REFUSED = {
    RecordConflict: "conflict", SessionOwnedByAnother: "conflict",
    ImportBlocked: "import_blocked", TooManySessions: "too_many_sessions",
}

SessionRef = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def _refuse(status: int, code: str, where: str = "") -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "where": where})


def _person(request: Request, permission: str) -> tuple[str, str]:
    """The tenant and the signed-in person making this request."""
    tenant_id = active_tenant_id(request)
    require_permission(request, permission)
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise _refuse(403, "person_required")
    return tenant_id, person_id


async def _read_body(request: Request) -> bytes:
    """The body, dropped as soon as it passes the limit."""
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BYTES:
            raise _refuse(413, "too_large")
        chunks.append(chunk)
    return b"".join(chunks)


async def _record(request: Request, now: datetime) -> SessionRecord:
    body = await _read_body(request)
    refused = None
    try:
        return parse_record(body, now=now)
    except RecordRefused as error:
        refused = _refuse(422, error.code, error.where)
    raise refused


@router.post("/inspect")
async def inspect_session(request: Request) -> dict[str, Any]:
    tenant_id, person_id = _person(request, "write")
    now = datetime.now(timezone.utc)
    record = await _record(request, now)
    try:
        would: str = await AgentSessionStore().compare(tenant_id, person_id, record, now=now)
    except tuple(_REFUSED) as error:
        would = _REFUSED[type(error)]
    return {"digest": record_digest(record), "summary": summarize(record), "record": record.as_dict(), "would": would}


@router.post("")
async def import_session(
    request: Request, confirmed_digest: Annotated[str, Query(pattern=r"^[0-9a-f]{64}$")],
) -> dict[str, Any]:
    tenant_id, person_id = _person(request, "write")
    now = datetime.now(timezone.utc)
    record = await _record(request, now)
    if record_digest(record) != confirmed_digest:
        raise _refuse(409, "digest_changed")
    try:
        result = await AgentSessionStore().save(tenant_id, person_id, record, now=now)
    except tuple(_REFUSED) as error:
        raise _refuse(409, _REFUSED[type(error)]) from None
    if result in ("imported", "replaced"):
        await alert_repeated_switch(tenant_id, person_id, record.as_dict())
    return {"result": result, "summary": summarize(record)}


@router.get("")
async def list_sessions(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=MAX_LISTED)] = MAX_LISTED,
    cursor: Annotated[Optional[str], Query(pattern=r"^[0-9T:.+Z-]{10,40}~[0-9a-f]{64}$")] = None,
) -> dict[str, Any]:
    tenant_id, person_id = _person(request, "read")
    return await AgentSessionStore().list_for(
        tenant_id, person_id, now=datetime.now(timezone.utc), limit=limit, cursor=cursor)


async def _own_session(request: Request, session_ref: str) -> dict[str, Any]:
    tenant_id, person_id = _person(request, "read")
    row = await AgentSessionStore().get(tenant_id, person_id, session_ref, now=datetime.now(timezone.utc))
    if row is None:
        raise _refuse(404, "not_found")
    return row


@router.get("/{session_ref}/run")
async def read_session_run(
    session_ref: SessionRef, request: Request, as_of: Annotated[Optional[AwareDatetime], Query()] = None,
) -> dict[str, Any]:
    # Nothing in Aether confirms the file, so every run says that it is only reported.
    return {"run": read_run(await _own_session(request, session_ref), as_of=as_of), "trust": "reported_not_verified"}


@router.get("/{session_ref}")
async def read_session(session_ref: SessionRef, request: Request) -> dict[str, Any]:
    row = await _own_session(request, session_ref)
    return {field: row.get(field) for field in _STORED_FIELDS}


@router.delete("/{session_ref}", status_code=204)
async def delete_session(session_ref: SessionRef, request: Request) -> Response:
    tenant_id, person_id = _person(request, "write")
    try:
        deleted = await AgentSessionStore().delete(tenant_id, person_id, session_ref)
    except RecordOnHold:
        raise _refuse(409, "legal_hold") from None
    if not deleted:
        raise _refuse(404, "not_found")
    return Response(status_code=204)
