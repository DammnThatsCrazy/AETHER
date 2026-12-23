"""Ghost Market's reads, mounted only behind ``CHOICE360_ENABLED``.

``GET /v1/choice360/ghosts`` needs ``agent:manage`` and reads the workspace's own tracked
agents. ``GET /v1/choice360/ghosts/sessions`` reads the signed-in person's own imported
sessions. The two are never added up. Both only read.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime

from actions.agent.behavior_read_model import load_tenant_facts
from actions.agent_sessions.store import AgentSessionStore
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from intelligence.agent_choice.ghosts import market, session_ghosts
from intelligence.agent_choice.routes import refuse
from intelligence.agent_choice.runs import read_run
from shared.auth.auth import signed_in_person
from shared.logger.logger import get_logger

logger = get_logger("aether.choice360.ghosts")
router = APIRouter(prefix="/v1/choice360/ghosts", tags=["Choice 360"])

MAX_SESSIONS = 50
Name = Annotated[Optional[str], Query(min_length=1, max_length=256)]


@router.get("")
async def read_ghosts(
    request: Request, option: Name = None, agent: Name = None,
    kind: Annotated[Optional[Literal["passed_over", "blocked", "tried"]], Query()] = None,
    start: Annotated[Optional[AwareDatetime], Query(alias="from")] = None,
    end: Annotated[Optional[AwareDatetime], Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    if start is not None and end is not None and start >= end:
        raise refuse(422, "window_invalid")
    telemetry = settings.external_agent_telemetry
    if not (telemetry.enabled or telemetry.registry_enabled):
        raise refuse(404, "not_found")
    try:
        read = await load_tenant_facts(tenant_id, start.isoformat() if start else None, end.isoformat() if end else None)
    except Exception as error:  # noqa: BLE001 - facts that were not read are not an empty market
        logger.warning("ghost market facts unavailable (%s)", type(error).__name__)
        raise refuse(503, "facts_unavailable") from error
    # In a thread: many facts take long enough to hold up every other request.
    found = await asyncio.to_thread(
        market, read.facts, read.start, read.end, option=option, kind=kind, agent=agent, limit=limit, truncated=read.truncated)
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated,
            "trust": "reported_not_verified", **found}


@router.get("/sessions")
async def read_session_ghosts(request: Request) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "read")
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise refuse(403, "person_required")
    runs, more = [], False
    if settings.agent_session_import.enabled:
        async for row in AgentSessionStore().each_for(tenant_id, person_id, now=datetime.now(timezone.utc)):
            if len(runs) == MAX_SESSIONS:
                more = True
                break
            run = await asyncio.to_thread(read_run, row)
            runs.append({"decisions": run["decisions"], "gaps": run["gaps"]})
    return {"trust": "reported_not_verified", **session_ghosts(runs, more=more)}
