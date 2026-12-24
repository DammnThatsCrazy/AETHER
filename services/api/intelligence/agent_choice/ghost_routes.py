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

from actions.agent.behavior_read_model import TenantFacts, load_tenant_facts
from actions.agent_sessions.store import AgentSessionStore
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from intelligence.agent_choice.decisions import session_decision
from intelligence.agent_choice.ghosts import market, session_ghosts
from intelligence.agent_choice.routes import refuse
from intelligence.agent_choice.runs import read_run
from shared.auth.auth import signed_in_person
from shared.logger.logger import get_logger

logger = get_logger("aether.choice360.ghosts")
router = APIRouter(prefix="/v1/choice360/ghosts", tags=["Choice 360"])

MAX_SESSIONS = 50
#: Steps read for all decisions together: explaining one decision reads its whole session. About three seconds.
MAX_WORK = 2_000_000
Name = Annotated[Optional[str], Query(min_length=1, max_length=256)]


async def read_facts(request: Request, start: Optional[datetime], end: Optional[datetime], **more: bool) -> TenantFacts:
    """The facts of the caller's own agents in a window, or a refusal."""
    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    if start is not None and end is not None and start >= end:
        raise refuse(422, "window_invalid")
    telemetry = settings.external_agent_telemetry
    if not (telemetry.enabled or telemetry.registry_enabled):
        raise refuse(404, "not_found")
    try:
        return await load_tenant_facts(tenant_id, start.isoformat() if start else None, end.isoformat() if end else None, **more)
    except Exception as error:  # noqa: BLE001 - facts that were not read are not an empty workspace
        logger.warning("choice360 agent facts unavailable (%s)", type(error).__name__)
        raise refuse(503, "facts_unavailable") from error


def _explained(row: dict[str, Any], work: int) -> tuple[dict[str, Any], int, bool]:
    """The session's newest decisions that ``work`` allows, at least one, then what is left of it and whether any was left out."""
    run = read_run(row)
    steps = len(run["marks"]) or 1
    made = run["decisions"][-max(1, work // steps):]
    return ({"gaps": run["gaps"], "decisions": [session_decision(run, item["decision_ref"]) for item in made]},
            work - steps * len(made), len(made) < len(run["decisions"]))


@router.get("")
async def read_ghosts(
    request: Request, option: Name = None, agent: Name = None,
    kind: Annotated[Optional[Literal["passed_over", "blocked", "tried"]], Query()] = None,
    start: Annotated[Optional[AwareDatetime], Query(alias="from")] = None,
    end: Annotated[Optional[AwareDatetime], Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    read = await read_facts(request, start, end)
    # In a thread: many facts take long enough to hold up every other request.
    found = await asyncio.to_thread(
        market, read.facts, read.start, read.end, option=option, kind=kind, agent=agent, limit=limit, truncated=read.truncated,
        earlier=read.earlier)
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated,
            "trust": "reported_not_verified", **found}


@router.get("/sessions")
async def read_session_ghosts(request: Request) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "read")
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise refuse(403, "person_required")
    runs, more, work = [], False, MAX_WORK
    if settings.agent_session_import.enabled:
        async for row in AgentSessionStore().each_for(tenant_id, person_id, now=datetime.now(timezone.utc)):
            if len(runs) == MAX_SESSIONS or work <= 0:
                more = True
                break
            run, work, cut = await asyncio.to_thread(_explained, row, work)
            runs.append(run)
            more = more or cut
    return {"trust": "reported_not_verified", **session_ghosts(runs, more=more)}
