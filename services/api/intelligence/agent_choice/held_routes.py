"""Work that held: the read, mounted only behind ``CHOICE360_ENABLED``.

``GET /v1/choice360/held`` needs ``agent:manage`` and reads the workspace's own tracked
agents. It ranks agents by accepted work that nothing took back within seven days
(``leaderboard.board``) and counts what came back to people for each kind of work
(``leaderboard.effort``). It only reads, stores nothing and names no person.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime

from intelligence.agent_choice.ghost_routes import read_facts
from intelligence.agent_choice.held import works
from intelligence.agent_choice.leaderboard import board, effort

router = APIRouter(prefix="/v1/choice360/held", tags=["Choice 360"])


def _answer(facts: list, start: Optional[str], end: Optional[str], earlier: frozenset) -> dict[str, Any]:
    made = works(facts, start, end, earlier=earlier)
    return {"board": board(made), "effort": effort(made)}


@router.get("")
async def read_held(
    request: Request,
    start: Annotated[Optional[AwareDatetime], Query(alias="from")] = None,
    end: Annotated[Optional[AwareDatetime], Query(alias="to")] = None,
) -> dict[str, Any]:
    read = await read_facts(request, start, end)
    found = await asyncio.to_thread(_answer, read.facts, read.start, read.end, read.earlier)
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated,
            "trust": "reported_not_verified", **found}
