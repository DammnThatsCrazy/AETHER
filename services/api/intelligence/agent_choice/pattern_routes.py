"""Five readings of the workspace's own tracked agents, mounted only behind ``CHOICE360_ENABLED``.

``GET /v1/choice360/patterns/{about}`` needs ``agent:manage``. ``selection``: how options were selected, replaced
and fulfilled. ``instructions``: standing instructions and repeat requests. ``corrections``: which work relied on a
version that was corrected. ``dependencies``: what many tasks share, beside evidenced handoffs. ``commitments``:
work agreed with somebody outside. It only reads, and never names a person.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime

from actions.agent.behavior_read_model import bound_agents, load_grant_history
from actions.agentic_observability.foundation import active_tenant_id
from intelligence.agent_behavior.facts import AgentFact
from intelligence.agent_choice.commitments import commitments
from intelligence.agent_choice.corrections import corrections
from intelligence.agent_choice.exposure import exposure
from intelligence.agent_choice.ghost_routes import Name, read_facts
from intelligence.agent_choice.measures import measures
from intelligence.agent_choice.routes import refuse
from intelligence.agent_choice.standing import standing
from shared.logger.logger import get_logger

logger = get_logger("aether.choice360.patterns")
router = APIRouter(prefix="/v1/choice360/patterns", tags=["Choice 360"])

About = Literal["selection", "instructions", "corrections", "dependencies", "commitments"]
_AT_ONCE = 8


async def _grants(tenant_id: str, facts: list[AgentFact]) -> list[dict[str, Any]]:
    """The grants of every agent that cites one, ended ones included, and those of the Agent it is bound to."""
    gate = asyncio.Semaphore(_AT_ONCE)
    agents = sorted({f.agent_ref for f in facts if f.agent_ref and f.delegation_id})

    async def one(agent: str) -> list[dict[str, Any]]:
        async with gate:
            own = list(await load_grant_history(tenant_id, agent))
            for canonical, deployments in (await bound_agents(tenant_id, agent)).items():
                given = await load_grant_history(tenant_id, canonical) if canonical != agent else []
                own += [{**g, "grantee_entity_id": agent, "bound_deployment": place} for g in given for place in sorted(deployments)]
            return own

    try:
        found = await asyncio.gather(*(one(agent) for agent in agents))
    except Exception as error:  # noqa: BLE001 - grants that were not read are not missing grants
        logger.warning("choice360 grants unavailable (%s)", type(error).__name__)
        raise refuse(503, "grants_unavailable") from error
    return [grant for grants in found for grant in grants]


@router.get("/{about}")
async def read_pattern(
    request: Request, about: About, option: Name = None, agent: Name = None, used: Name = None,
    start: Annotated[Optional[AwareDatetime], Query(alias="from")] = None,
    end: Annotated[Optional[AwareDatetime], Query(alias="to")] = None,
) -> dict[str, Any]:
    """``option`` and ``agent`` narrow ``selection`` only, and ``used`` the list of ``dependencies``."""
    read = await read_facts(request, start, end, whole_tasks=about in ("instructions", "dependencies"))
    now = datetime.now(timezone.utc).isoformat()
    grants = await _grants(active_tenant_id(request), read.facts) if about == "instructions" else []

    def answer() -> dict[str, Any]:
        window = (read.facts, read.start, read.end)
        if about == "selection":
            return measures(*window, option=option, agent=agent, truncated=read.truncated, earlier=read.earlier)
        if about == "instructions":
            return standing(*window, grants=grants, as_of=now, truncated=read.truncated, begun=read.begun)
        if about == "corrections":
            return corrections(*window, truncated=read.truncated)
        if about == "dependencies":
            return exposure(*window, as_of=now, truncated=read.truncated, used=used, begun=read.begun)
        return commitments(*window)

    # In a thread: many facts take long enough to hold up every other request.
    found = await asyncio.to_thread(answer)
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated, "trust": "reported_not_verified", **found}
