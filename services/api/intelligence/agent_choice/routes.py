"""Choice 360: explain one agent decision.

``GET /v1/choice360/decisions/{decision_ref}?agent=&run=&as_of=``

* With ``agent``, a tracked agent's decision. Needs ``agent:manage``, like the
  agent behavior routes. An id used by several runs asks for ``run``.
* Without ``agent``, a decision in a session file the caller imported. Only
  that signed-in person can read it: never a connected agent, an API key or
  someone else.

The answer covers what people did around agent work ("work only"). A person the
caller may not read is ``withheld``, before anything is counted. The caller
cannot ask for a wider setting. Mounted only when ``CHOICE360_ENABLED`` is true.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any, Optional

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import AwareDatetime

from actions.agent_sessions.store import AgentSessionStore
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from governance.security.access_control import access_control
from governance.security.request_context import tenant_actor
from intelligence.agent_choice.decisions import session_decision, tracked_decision
from intelligence.agent_choice.runs import read_run
from shared.auth.auth import signed_in_person

router = APIRouter(prefix="/v1/choice360", tags=["Choice 360"])

_SESSION_DECISION = re.compile(r"([0-9a-f]{32})-[0-9]{1,9}")


def _refuse(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code})


async def _may_read_people(request: Request, decision_ref: str) -> bool:
    """Whether the caller's own role may read identities in this tenant."""
    actor = tenant_actor(request)
    decision = await access_control.evaluate(
        actor_id=actor.actor_id, actor_type=actor.actor_type, roles=actor.roles, domain="profile", action="read",
        actor_tenant=actor.tenant_id, target_tenant=actor.tenant_id, resource_type="choice360_person",
        resource_id=decision_ref, ip_address=actor.ip_address, user_agent=actor.user_agent)
    return decision.allowed


async def _from_session(request: Request, decision_ref: str, as_of: Optional[datetime]) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "read")
    person_id = signed_in_person(request.state.tenant)
    if person_id is None:
        raise _refuse(403, "person_required")
    named = _SESSION_DECISION.fullmatch(decision_ref)
    if named is None:
        raise _refuse(422, "decision_ref_invalid")
    row = None
    if settings.agent_session_import.enabled:
        row = await AgentSessionStore().get(tenant_id, person_id, named[1], now=datetime.now(timezone.utc))
    run = read_run(row, as_of=as_of) if row is not None else None
    decision = session_decision(run, decision_ref) if run else None
    if decision is None:
        raise _refuse(404, "not_found")
    return {"decision": decision, "source_truncated": False, "arrivals": run["knowledge"]["arrivals"]}


async def _from_agent(
    request: Request, decision_ref: str, agent_ref: str, run_id: Optional[str], as_of: Optional[datetime],
) -> dict[str, Any]:
    from actions.agent.behavior_read_model import load_decision_detail

    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    if as_of is not None:
        # The agent's facts do not say when Aether learned them.
        raise _refuse(422, "as_of_not_supported")
    telemetry = settings.external_agent_telemetry
    if not (telemetry.enabled or telemetry.registry_enabled):
        raise _refuse(404, "not_found")
    detail, truncated = await load_decision_detail(tenant_id, agent_ref, decision_ref, run_id=run_id)
    if detail is None:
        raise _refuse(404, "not_found")
    show_people = await _may_read_people(request, decision_ref)
    return {"decision": tracked_decision(detail, show_people=show_people), "source_truncated": truncated,
            "arrivals": []}


@router.get("/decisions/{decision_ref}")
async def read_decision(
    decision_ref: Annotated[str, Path(min_length=1, max_length=256)],
    request: Request,
    agent: Annotated[Optional[str], Query(min_length=1, max_length=256)] = None,
    run: Annotated[Optional[str], Query(min_length=1, max_length=256)] = None,
    as_of: Annotated[Optional[AwareDatetime], Query()] = None,
) -> dict[str, Any]:
    if agent is None:
        found = await _from_session(request, decision_ref, as_of)
    else:
        found = await _from_agent(request, decision_ref, agent, run, as_of)
    # Nothing here was checked by Aether: a session file or an agent's own reports say it.
    return {**found, "people": "work_only", "trust": "reported_not_verified"}
