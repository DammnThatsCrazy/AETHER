"""Agent Weather's reads, mounted only behind ``CHOICE360_ENABLED``.

``GET /v1/choice360/weather`` needs ``agent:manage`` and reads the workspace's own tracked
agents. ``GET /v1/choice360/weather/sessions`` reads the signed-in person's own imported
sessions. The two are never added up. Both only read.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime

from actions.agent_sessions.store import AgentSessionStore
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from intelligence.agent_choice.ghost_routes import Name, read_facts
from intelligence.agent_choice.routes import refuse
from intelligence.agent_choice.weather import session_weather, weather
from shared.auth.auth import signed_in_person

router = APIRouter(prefix="/v1/choice360/weather", tags=["Choice 360"])

MAX_SESSIONS = 200


@router.get("")
async def read_weather(
    request: Request, kind: Annotated[Optional[Literal["provider", "model", "rule", "instruction"]], Query()] = None, name: Name = None,
    version: Annotated[Optional[str], Query(min_length=1, max_length=64)] = None,
    start: Annotated[Optional[AwareDatetime], Query(alias="from")] = None,
    end: Annotated[Optional[AwareDatetime], Query(alias="to")] = None,
) -> dict[str, Any]:
    if (kind is None) != (name is None) or version is not None and name is None:
        raise refuse(422, "change_incomplete")
    read = await read_facts(request, start, end)
    front = (kind, name, version) if kind and name else None
    now = datetime.now(timezone.utc)
    found = await asyncio.to_thread(weather, read.facts, read.start, read.end, front=front, truncated=read.truncated,
                                    as_of=min(end or now, now).isoformat(), earlier=read.earlier)
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated,
            "trust": "reported_not_verified", **found}


@router.get("/sessions")
async def read_session_weather(request: Request) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "read")
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise refuse(403, "person_required")
    summaries: list[dict[str, Any]] = []
    more = settings.agent_session_import.enabled
    cursor: Optional[str] = None
    while more and len(summaries) < MAX_SESSIONS:
        page = await AgentSessionStore().list_for(tenant_id, person_id, now=datetime.now(timezone.utc), cursor=cursor)
        summaries += [row["summary"] for row in page["sessions"]]
        cursor = page["next_cursor"]
        more = cursor is not None
    return {"trust": "reported_not_verified", **session_weather(summaries, more=more)}
