"""Parallel Worlds: ``/v1/choice360/worlds``, mounted only behind ``CHOICE360_ENABLED``.

One recorded rule is changed on paper, and the workspace's own past decisions are replayed up
to the fork. Nothing here changes a real rule. A saved what-if keeps the question only, and
its answer is worked out again each time. Reading needs ``agent:manage``; saving and deleting
need ``write`` as well.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Path, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from actions.agent.behavior_read_model import TenantFacts
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from intelligence.agent_choice import world_recipes
from intelligence.agent_choice.ghost_routes import read_facts
from intelligence.agent_choice.routes import refuse
from intelligence.agent_choice.worlds import Change, choices, replay
from shared.temporal.instant import coerce_utc_lenient

router = APIRouter(prefix="/v1/choice360/worlds", tags=["Choice 360"])

Ref = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Name = Annotated[Optional[str], Field(min_length=1, max_length=256)]
Limit = Annotated[int, Query(ge=1, le=500)]
#: What each change needs, and all that it may name.
_NEEDS = {"rule": {"rule"}, "permission": {"option", "allowed"}, "limit": {"amount", "currency"}, "option": {"option"}}


class Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change: Literal["rule", "permission", "limit", "option"]
    rule: Name = None
    version: Name = None
    option: Name = None
    allowed: Optional[bool] = None
    amount: Annotated[Optional[Decimal], Field(ge=0, max_digits=30)] = None
    currency: Annotated[Optional[str], Field(min_length=1, max_length=64)] = None
    agent: Name = None


class RecipeBody(Asked):
    start: Annotated[Optional[AwareDatetime], Field(alias="from")] = None
    end: Annotated[Optional[AwareDatetime], Field(alias="to")] = None


class Query_(RecipeBody):
    limit: Annotated[int, Field(ge=1, le=500)] = 50


def _change(asked: Asked) -> Change:
    named = {key for key in world_recipes.CHANGE[1:] if getattr(asked, key) is not None}
    needs = _NEEDS[asked.change]
    if not needs <= named or named - needs - ({"version"} if asked.change == "rule" else set()):
        raise refuse(422, "change_incomplete")
    return Change(asked.change, **{key: getattr(asked, key) for key in world_recipes.CHANGE[1:]})


def _plain(asked: Asked) -> dict[str, Any]:
    amount = None if asked.amount is None else str(asked.amount)
    return {key: amount if key == "amount" else getattr(asked, key) for key in (*world_recipes.CHANGE, "agent")}


async def _answer(read: TenantFacts, asked: Asked, limit: int = 50) -> dict[str, Any]:
    # In a thread: many facts take long enough to hold up every other request.
    found = await asyncio.to_thread(replay, read.facts, read.start, read.end, _change(asked), agent=asked.agent, limit=limit,
                                    truncated=read.truncated, earlier=read.earlier)
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated, "trust": "reported_not_verified",
            "asked": _plain(asked), **found}


@router.get("")
async def read_world(request: Request, asked: Annotated[Query_, Query()]) -> dict[str, Any]:
    require_permission(request, "agent:manage")
    _change(asked)
    return await _answer(await read_facts(request, asked.start, asked.end), asked, asked.limit)


@router.get("/choices")
async def read_choices(request: Request, start: Annotated[Optional[AwareDatetime], Query(alias="from")] = None,
                       end: Annotated[Optional[AwareDatetime], Query(alias="to")] = None) -> dict[str, Any]:
    read = await read_facts(request, start, end)
    found = await asyncio.to_thread(choices, read.facts, read.start, read.end, earlier=read.earlier)
    return {"window": {"start": read.start, "end": read.end}, "source_truncated": read.truncated, "trust": "reported_not_verified", **found}


# ── Saved what-ifs ───────────────────────────────────────────────────────────

def _summary(row: dict[str, Any]) -> dict[str, Any]:
    return {"recipe_ref": row["id"], "saved_at": row["saved_at"], "window": {"start": row["window_start"], "end": row["window_end"]},
            "asked": {key: row[key] for key in (*world_recipes.CHANGE, "agent")}}


async def _recipe(request: Request, ref: str) -> dict[str, Any]:
    row = await world_recipes.find(active_tenant_id(request), ref)
    if row is None:
        raise refuse(404, "not_found")
    return row


@router.post("/recipes", status_code=201)
async def save_recipe(request: Request, body: RecipeBody) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    require_permission(request, "write")
    _change(body)
    if await world_recipes.count(tenant_id) >= world_recipes.MAX_RECIPES:
        raise refuse(409, "too_many_recipes")
    read = await read_facts(request, body.start, body.end)
    answer = await _answer(read, body)
    if not answer["evidence"]["facts"] or read.start is None or read.end is None:
        raise refuse(409, "nothing_to_replay")
    return _summary(await world_recipes.keep(tenant_id, answer["asked"], start=read.start, end=read.end, digest=answer["evidence"]["digest"]))


@router.get("/recipes")
async def list_recipes(request: Request) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    require_permission(request, "agent:manage")
    rows = await world_recipes.newest(tenant_id)
    return {"recipes": [_summary(row) for row in rows], "room": max(0, world_recipes.MAX_RECIPES - len(rows)),
            "can_change": request.state.tenant.has_permission("write")}


def _moment(at: str) -> Optional[datetime]:
    return coerce_utc_lenient(at)


@router.get("/recipes/{ref}")
async def read_recipe(request: Request, ref: Ref, limit: Limit = 50) -> dict[str, Any]:
    require_permission(request, "agent:manage")
    row = await _recipe(request, ref)
    asked = Asked(**{key: row[key] for key in (*world_recipes.CHANGE, "agent")})
    answer = await _answer(await read_facts(request, _moment(row["window_start"]), _moment(row["window_end"])), asked, limit)
    return {**_summary(row), "evidence_changed": answer["evidence"]["digest"] != row["evidence_digest"], **answer}


@router.delete("/recipes/{ref}")
async def delete_recipe(request: Request, ref: Ref) -> dict[str, Any]:
    require_permission(request, "agent:manage")
    require_permission(request, "write")
    row = await _recipe(request, ref)
    if await world_recipes.on_hold(row):
        raise refuse(409, "legal_hold")
    await world_recipes.remove(row)
    return {"deleted": True}
