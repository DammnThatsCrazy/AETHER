"""Reads about what became of agents' work, mounted only behind ``CHOICE360_ENABLED``.

``GET /v1/choice360/leaderboard``, ``/rewind`` and ``/echoes`` need ``agent:manage`` and read the
workspace's own tracked agents. ``GET /v1/choice360/leaderboard/sessions`` reads the signed-in
person's own imported sessions, whose files do not say whether work was accepted. All only read.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime

from actions.agent.behavior_read_model import TenantFacts
from actions.agent_sessions.store import AgentSessionStore
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from intelligence.agent_choice.ghost_routes import Name, read_facts
from intelligence.agent_choice.held import works
from intelligence.agent_choice.leaderboard import board, effort, session_effort
from intelligence.agent_choice.rewind import echoes, rewind
from intelligence.agent_choice.routes import refuse
from shared.auth.auth import signed_in_person

router = APIRouter(prefix="/v1/choice360", tags=["Choice 360"])

MAX_SESSIONS = 200
From = Annotated[Optional[AwareDatetime], Query(alias="from")]
To = Annotated[Optional[AwareDatetime], Query(alias="to")]
Known = Annotated[str, Query(min_length=1, max_length=256)]


def _as_of(end: Optional[datetime]) -> str:
    now = datetime.now(timezone.utc)
    return min(end or now, now).isoformat()


def _answer(read: TenantFacts, found: dict[str, Any]) -> dict[str, Any]:
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated, "trust": "reported_not_verified", **found}


@router.get("/leaderboard")
async def read_leaderboard(request: Request, start: From = None, end: To = None) -> dict[str, Any]:
    read = await read_facts(request, start, end)

    def work() -> dict[str, Any]:
        made = works(read.facts, read.start, read.end, earlier=read.earlier, as_of=_as_of(end))
        return {**board(made), "effort": effort(made)}

    return _answer(read, await asyncio.to_thread(work))


@router.get("/leaderboard/sessions")
async def read_session_effort(request: Request) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "read")
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise refuse(403, "person_required")
    requests: list[int] = []
    more = False
    if settings.agent_session_import.enabled:
        async for row in AgentSessionStore().each_for(tenant_id, person_id, now=datetime.now(timezone.utc)):
            if len(requests) == MAX_SESSIONS:
                more = True
                break
            requests.append(sum(event["kind"] == "request_received" for event in row["record"]["events"]))
    return {"trust": "reported_not_verified", **session_effort(requests, more=more)}


@router.get("/rewind")
async def read_rewind(request: Request, agent: Known, decision: Known, run: Name = None, start: From = None, end: To = None) -> dict[str, Any]:
    read = await read_facts(request, start, end)
    found = await asyncio.to_thread(rewind, read.facts, read.start, read.end, agent, decision, run=run, earlier=read.earlier)
    if found is None:
        raise refuse(404, "decision_not_found")
    return _answer(read, found)


@router.get("/echoes")
async def read_echoes(request: Request, agent: Known, decision: Known, run: Name = None, start: From = None, end: To = None,
                      limit: Annotated[int, Query(ge=1, le=100)] = 20) -> dict[str, Any]:
    read = await read_facts(request, start, end)
    found = await asyncio.to_thread(echoes, read.facts, read.start, read.end, agent, decision, run=run, limit=limit,
                                    earlier=read.earlier, as_of=_as_of(end))
    if found is None:
        raise refuse(404, "decision_not_found")
    return _answer(read, found)
