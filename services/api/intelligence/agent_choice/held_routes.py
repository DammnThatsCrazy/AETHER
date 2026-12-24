"""Reads about what became of agents' work, mounted only behind ``CHOICE360_ENABLED``.

``GET /v1/choice360/leaderboard`` (and ``/held``, the same answer), ``/rewind`` and ``/echoes`` need ``agent:manage`` and read the
workspace's own tracked agents. ``GET /v1/choice360/leaderboard/sessions`` reads the signed-in
person's own imported sessions, whose files do not say whether work was accepted. All only read.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Annotated, Any, Callable, Optional

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime

from actions.agent.behavior_read_model import TenantFacts, agent_decision_began
from actions.agent_sessions.store import AgentSessionStore
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from intelligence.agent_choice.ghost_routes import Name, read_facts
from intelligence.agent_choice.held import left_out, works
from intelligence.agent_choice.leaderboard import board, effort, session_effort
from intelligence.agent_choice.rewind import echoes, rewind
from intelligence.agent_choice.routes import refuse
from shared.auth.auth import signed_in_person

router = APIRouter(prefix="/v1/choice360", tags=["Choice 360"])

MAX_SESSIONS = 200
From = Annotated[Optional[AwareDatetime], Query(alias="from")]
To = Annotated[Optional[AwareDatetime], Query(alias="to")]
Known = Annotated[str, Query(min_length=1, max_length=256)]


def _now() -> str:
    """Facts after the period are read too, so what is known ends now and not with the period."""
    return datetime.now(timezone.utc).isoformat()


async def _around(ask: Callable[..., Optional[dict[str, Any]]], request: Request, agent: str, decision: str, run: Optional[str],
                  start: Optional[datetime], end: Optional[datetime]) -> dict[str, Any]:
    """The answer about one decision. Without a period, one that is older than the usual one is looked for where it began."""
    read = await read_facts(request, start, end, whole_tasks=True)
    found = await asyncio.to_thread(ask, read)
    if found is None:
        began = await agent_decision_began(active_tenant_id(request), agent, decision, run) if start is None and end is None else None
        if began is None:
            raise refuse(404, "decision_not_found")
        read = await read_facts(request, datetime.fromisoformat(began), None, whole_tasks=True)
        found = await asyncio.to_thread(ask, read) or {"state": "unknown", "reason": "not_read"}
    return _answer(read, found)


def _answer(read: TenantFacts, found: dict[str, Any]) -> dict[str, Any]:
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated, "trust": "reported_not_verified", **found}


async def _held(request: Request, start: Optional[datetime], end: Optional[datetime]) -> tuple[TenantFacts, dict[str, Any], dict[str, Any]]:
    read = await read_facts(request, start, end, whole_tasks=True)

    def work() -> tuple[dict[str, Any], dict[str, Any]]:
        made = works(read.facts, read.start, read.end, earlier=read.earlier, begun=read.begun, as_of=_now())
        return board(made), {"effort": effort(made), "began_earlier": left_out(read.facts, read.start, read.end, made)}

    return read, *await asyncio.to_thread(work)


@router.get("/leaderboard")
async def read_leaderboard(request: Request, start: From = None, end: To = None) -> dict[str, Any]:
    read, ranked, returned = await _held(request, start, end)
    return _answer(read, {**ranked, **returned})


@router.get("/held")
async def read_held(request: Request, start: From = None, end: To = None) -> dict[str, Any]:
    """The same answer as the leaderboard, with the ranking under ``board``."""
    read, ranked, returned = await _held(request, start, end)
    return _answer(read, {"board": ranked, **returned})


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
    return await _around(lambda read: rewind(read.facts, read.start, read.end, agent, decision, run=run, earlier=read.earlier, begun=read.begun),
                         request, agent, decision, run, start, end)


@router.get("/echoes")
async def read_echoes(request: Request, agent: Known, decision: Known, run: Name = None, start: From = None, end: To = None,
                      limit: Annotated[int, Query(ge=1, le=100)] = 20) -> dict[str, Any]:
    return await _around(lambda read: echoes(read.facts, read.start, read.end, agent, decision, run=run, limit=limit, earlier=read.earlier,
                                             begun=read.begun, as_of=_now()), request, agent, decision, run, start, end)
